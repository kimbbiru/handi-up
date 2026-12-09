"""Publish tournament data independently of the lesson archive and Pages build."""
from concurrent.futures import ThreadPoolExecutor
import base64
import gzip
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import broadcasts

BRANCH = "broadcast-data"


def github(path, payload=None, method=None, accept="application/vnd.github+json"):
    repo = os.environ["GITHUB_REPOSITORY"]
    headers = {"Authorization":"Bearer "+os.environ["GH_TOKEN"], "Accept":accept,
               "Content-Type":"application/json", "User-Agent":"handi-up-broadcasts"}
    req = Request("https://api.github.com/repos/"+repo+"/"+path, headers=headers,
                  data=json.dumps(payload).encode() if payload is not None else None, method=method)
    with urlopen(req, timeout=25) as response:
        body = response.read()
        return json.loads(body) if body else None


def ensure_branch():
    try:
        github("git/ref/heads/"+BRANCH)
    except HTTPError as e:
        if e.code != 404:
            raise
        try:
            github("git/refs", {"ref":"refs/heads/"+BRANCH, "sha":os.environ["GITHUB_SHA"]})
        except HTTPError as conflict:
            if conflict.code not in (409,422):
                raise
            github("git/ref/heads/"+BRANCH)


def previous(filename):
    try:
        return github("contents/"+filename+"?ref="+BRANCH, accept="application/vnd.github.raw+json")
    except HTTPError as exc:
        if exc.code != 404:
            raise
        if filename == "broadcast-archive.json":
            return json.loads(gzip.decompress((broadcasts.ROOT/"broadcast-seed.json.gz").read_bytes()))
        return {}


def publish(filename, data):
    packed = json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
    payload = {"branch":BRANCH, "message":"Refresh "+filename,
               "content":base64.b64encode(packed).decode("ascii")}
    for attempt in range(3):
        try:
            meta = github("contents/"+filename+"?ref="+BRANCH)
            payload["sha"] = meta["sha"]
        except HTTPError as exc:
            if exc.code != 404:
                raise
        try:
            github("contents/"+filename, payload, "PUT")
            return
        except HTTPError as exc:
            if exc.code != 409 or attempt == 2:
                raise
            time.sleep(2)


def fresh_live(feed):
    checked = feed.get("checked")
    if not checked:
        return False
    age = datetime.now(timezone.utc) - datetime.fromisoformat(checked)
    return timedelta(0) <= age < timedelta(minutes=3)


def queue_successor():
    """Keep one viable replacement behind the active LIVE concurrency lock."""
    own_id = os.environ["GITHUB_RUN_ID"]
    workflow = "actions/workflows/broadcasts.yml"
    runs = github(workflow + "/runs?branch=main&per_page=50")["workflow_runs"]
    for run in runs:
        if str(run["id"]) == own_id or run["status"] == "completed" or run["event"] == "workflow_run":
            continue
        jobs = github(f"actions/runs/{run['id']}/jobs?filter=latest")["jobs"]
        if any(job["name"] == "live" and job["status"] != "completed" for job in jobs):
            print("LIVE replacement already queued:", run["id"], flush=True)
            return
    github(workflow + "/dispatches", {"ref":"main", "inputs":{"live_only":"true"}}, "POST")
    print("Requested a LIVE replacement", flush=True)


def freshness_window(published, checked, visible_at):
    """Accumulate time a reader of the origin feed had no check within 180 s."""
    prior = int(datetime.fromisoformat(published.get("checked") or checked).timestamp())
    cutoff = visible_at - 86400
    history = published.get("freshness", {})
    since = max(cutoff, int(history.get("since", prior)))
    gaps = [[max(a, cutoff), b] for a, b in history.get("gaps", []) if b > cutoff]
    start = max(prior + 180, since, cutoff)
    if visible_at > start:
        if gaps and gaps[-1][1] >= start:
            gaps[-1][1] = max(gaps[-1][1], visible_at)
        else:
            gaps.append([start, visible_at])
    return {"since":since, "gaps":gaps}


def main(mode):
    ensure_branch()
    filename = "broadcast-"+mode+".json"
    old = previous(filename)
    if mode == "live" and os.environ.get("GITHUB_EVENT_NAME") == "workflow_run" and fresh_live(old):
        print("Live feed already has a current check")
        return
    live_feed = previous("broadcast-live.json") if mode == "archive" else None
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    def collect():
        data = broadcasts.collect(mode,old,live_feed)
        health = dict(old.get("health",{}))
        health.setdefault("since",started)
        health.update(checked=data["checked"], partial=bool(data["errors"]))
        if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
            health["scheduled"] = started
        if not data["errors"]:
            health["success"] = data["checked"]
        data["health"] = health
        return data
    if mode == "archive":
        data = collect()
        publish(filename,data)
        print("Replay archive:",len(data["items"]),"source warnings:",data["errors"])
        return
    deadline = time.monotonic() + 55 * 60
    heartbeat = next_standby_check = 0
    published = old
    failures = 0
    standby = None
    has_published = False
    enabled = os.environ.get("LIVE_HANDOFF") == "on"
    with ThreadPoolExecutor(max_workers=1) as control:
        while time.monotonic() < deadline:
            start = time.monotonic()
            try:
                data = collect()
                handoff_changed = any(data["youtubeState"].get(k) != old.get("youtubeState", {}).get(k)
                                      for k in ("awaitingEnd", "endedStreams"))
                if handoff_changed or data["items"] != old.get("items") or data["errors"] != old.get("errors") or start >= heartbeat or deadline-start < 60:
                    data["health"]["runner"] = os.environ.get("GITHUB_RUN_ID")
                    data["freshness"] = freshness_window(published, data["checked"], int(time.time()))
                    publish(filename, data)
                    published = data
                    has_published = True
                    print(data["checked"], len(data["items"]), "live; source warnings:", data["errors"], flush=True)
                    heartbeat = time.monotonic() + 55
                old = data
                failures = 0
            except (OSError, ValueError, KeyError) as exc:
                failures += 1
                print("Live check failed:", type(exc).__name__, flush=True)
            if standby is not None and standby.done():
                try:
                    standby.result()
                    next_standby_check = start + 600
                except (OSError, ValueError, KeyError) as exc:
                    print("LIVE replacement check failed:", type(exc).__name__, getattr(exc, "code", ""), flush=True)
                    next_standby_check = start + 30
                standby = None
            if enabled and has_published and standby is None and start >= next_standby_check:
                standby = control.submit(queue_successor)
            time.sleep(min(max(1, 30-(time.monotonic()-start)), max(0, deadline-time.monotonic())))
    if failures:
        raise RuntimeError("Final live check did not complete")


if __name__ == "__main__":
    main(sys.argv[1])
