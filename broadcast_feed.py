"""Publish tournament data independently of the lesson archive and Pages build."""
from concurrent.futures import ThreadPoolExecutor
import base64
import gzip
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import broadcasts

BRANCH = "broadcast-data"
RECENT = "broadcast-recent.json"
REPLAY_INTERVAL = 15 * 60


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


def publish(filename, data, known_sha=None):
    packed = json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()
    payload = {"branch":BRANCH, "message":"Refresh "+filename,
               "content":base64.b64encode(packed).decode("ascii")}
    for attempt in range(3):
        if known_sha is None:
            try:
                meta = github("contents/"+filename+"?ref="+BRANCH)
                known_sha = meta["sha"]
            except HTTPError as exc:
                if exc.code != 404:
                    raise
        if known_sha:
            payload["sha"] = known_sha
        else:
            payload.pop("sha", None)
        try:
            result = github("contents/"+filename, payload, "PUT")
            return result["content"]["sha"]
        except HTTPError as exc:
            if exc.code != 409 or attempt == 2:
                raise
            known_sha = None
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


def origin_history(repo, last_checked):
    """Rebuild the rolling window from checks and their actual public commit times."""
    since = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    with tempfile.TemporaryDirectory() as directory:
        def git(*args, stdin=None):
            return subprocess.run(["git", "-C", directory, *args], input=stdin, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, timeout=25, check=True).stdout
        git("init", "--bare", "--quiet")
        git("remote", "add", "origin", "https://github.com/" + repo + ".git")
        git("fetch", "--quiet", "--filter=blob:limit=150k", "--shallow-since=" + since, "origin", BRANCH)
        lines = git("log", "--first-parent", "--reverse", "--format=%ct %H",
                    "--grep=^Refresh broadcast-live[.]json$", "FETCH_HEAD").splitlines()
        entries = [line.split() for line in lines]
        query = b"".join(sha + b":broadcast-live.json\n" for _, sha in entries)
        records = io.BytesIO(git("cat-file", "--batch", stdin=query))
        published = {}
        for stamp, _ in entries:
            _, kind, size = records.readline().split()
            if kind != b"blob":
                raise ValueError("Missing public snapshot")
            checked = json.loads(records.read(int(size)))["checked"]
            records.readline()
            if published:
                window = freshness_window(published, checked, int(stamp))
            else:
                window = {"since":int(stamp), "gaps":[]}
            published = {"checked":checked, "freshness":window}
            if checked == last_checked:
                return {**window, "through":int(stamp)}
        raise ValueError("Latest public snapshot absent from history")


def publish_recent(updates, until, errors, *, cooldowns=None):
    """Small rolling feed. The hourly archive remains the source of older matches."""
    prior = previous(RECENT)
    rows = {r["id"]: r for r in prior.get("items", [])}
    rows.update(updates)
    try:
        listing = broadcasts.soop("games/titles")
        games = [g for g in listing["title_list"] if g.get("playlist_idx")
                 and not broadcasts.EXCLUDE.search(g["title_ko"])][:8]
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(broadcasts.soop_replays, g) for g in games]
            for job in jobs:
                try:
                    for row in job.result():
                        rows[row["id"]] = row
                except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                    errors.append("SOOP 다시보기")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        errors.append("SOOP")
    checked = datetime.now(broadcasts.KST)
    cutoff = (checked.date() - timedelta(days=1)).isoformat()
    items = sorted((r for r in rows.values() if r and r["date"] >= cutoff),
                   key=lambda r: (r["date"], r["event"], r["id"]), reverse=True)
    publish(RECENT, {"checked":checked.isoformat(timespec="seconds"), "until":until.isoformat(),
                     "errors":sorted(set(errors)), "items":items, "cooldowns":cooldowns or {}})
    print("Recent replays:", len(items), "warnings:", sorted(set(errors)), flush=True)


def include_recent(archive, recent):
    # Do not lose an upload that rotated out of a channel before the hourly scan.
    if not recent.get("checked") or (archive.get("checked") and
            datetime.fromisoformat(recent["checked"]) <= datetime.fromisoformat(archive["checked"])):
        return archive
    rows = {r["id"]:r for r in archive.get("items", [])}
    for row in recent["items"]:
        rows.setdefault(row["id"], row)
    return {**archive, "items":list(rows.values())}


def refresh_replays(feed, until):
    # Only this archive task can request VOD details. No new search requests.
    board = feed.get("billiboard", {})
    active = set(board.get("tables", {}).values())
    retired = set(board.get("retired", {})) - active
    candidates = {r["id"] for r in feed.get("candidates", [])}
    ids = {k[3:] for k in (candidates | retired) - active
           if k.startswith("yt:") and broadcasts.ID.fullmatch(k[3:])}
    updates = {key: None for key in active}
    errors = [e for e in feed.get("errors", []) if e != "SOOP"]
    cooldowns = dict(previous(RECENT).get("cooldowns", {}))
    if not fresh_live(feed):
        errors.append("중계 목록")
    elif ids:
        day = datetime.now(timezone.utc).date().isoformat()
        state = {"cooldowns": cooldowns, "awaitingEnd": {k[3:]: day for k in retired if k[3:] in ids}}
        result = broadcasts.collect("recent", {"youtubeState": state}, recent=updates, replay_ids=ids)
        errors.extend(result["errors"])
    publish_recent(updates, until, errors, cooldowns=cooldowns)


def queue_replays(until):
    github("actions/workflows/broadcasts.yml/dispatches",
           {"ref": "main", "inputs": {"recent_until": until.isoformat()}}, "POST")


def main(mode):
    ensure_branch()
    if mode == "recent":
        until = datetime.fromisoformat(os.environ["RECENT_UNTIL"])
        return refresh_replays(previous("broadcast-live.json"), until)
    filename = "broadcast-"+mode+".json"
    old = previous(filename)
    if mode == "live" and os.environ.get("GITHUB_EVENT_NAME") == "workflow_run" and fresh_live(old):
        print("Live feed already has a current check")
        return
    live_feed = previous("broadcast-live.json") if mode == "archive" else None
    if mode == "archive":
        try:
            old = include_recent(old, previous(RECENT))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print("Recent feed unavailable; continuing full scan:", type(exc).__name__, flush=True)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    until = None
    def collect():
        data = broadcasts.keyless_live(old) if mode == "live" else broadcasts.collect(mode,old,live_feed)
        if mode == "live":
            if until:
                data["replayUntil"] = until.isoformat()
        if mode == "archive":
            from soop_replay_history import collect as channel_history
            rows = {row["id"]:row for row in data["items"]}
            data["soopChannels"], warnings = channel_history(old.get("soopChannels", {}), rows)
            data["errors"].extend(warnings)
            data["items"] = sorted(rows.values(), key=lambda r:(r["date"],r["event"],r["id"]), reverse=True)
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
        deadline = time.monotonic() + 55 * 60
        def cursors(snapshot):
            return {name: snapshot.get(name, {}).get("history", {}).get("token")
                    for name in broadcasts.CHANNELS if not snapshot.get(name, {}).get("history", {}).get("done")}
        while True:
            before = cursors(old.get("youtubeState", {}))
            soop_before = old.get("soopChannels", {})
            data = collect()
            publish(filename, data)
            print("Replay archive:", len(data["items"]), "source warnings:", data["errors"], flush=True)
            state = data["youtubeState"]
            remaining = cursors(state)
            soop = data.get("soopChannels", {})
            soop_pending = any(not channel.get("done") for channel in soop.values())
            if (not remaining and not soop_pending) or data["errors"] or state.get("pendingDetails") or time.monotonic() >= deadline:
                return
            if remaining == before and soop == soop_before:
                return
            old = data
            live_feed = previous("broadcast-live.json")
    deadline = time.monotonic() + 55 * 60
    heartbeat = next_standby_check = 0
    published_sha = None
    published = old
    failures = 0
    standby = None
    has_published = False
    enabled = os.environ.get("LIVE_HANDOFF") == "on"
    checkpoint = old.get("checked")
    recent_task = None
    next_recent = old.get("nextReplayCheck", 0)
    with ThreadPoolExecutor(max_workers=3) as control:
        audit_task = None
        if checkpoint and os.environ.get("GITHUB_REPOSITORY"):
            audit_task = control.submit(origin_history, os.environ["GITHUB_REPOSITORY"], checkpoint)
        while time.monotonic() < deadline:
            start = time.monotonic()
            if recent_task is not None and recent_task.done():
                try:
                    recent_task.result()
                except Exception as exc:
                    print("Recent replay publish failed:", type(exc).__name__, flush=True)
                    next_recent = time.time() + 60
                recent_task = None
            if audit_task is not None and audit_task.done():
                try:
                    audit = audit_task.result()
                    tail = [[max(a, audit["through"]), b] for a, b in published.get("freshness", {}).get("gaps", [])
                            if b > audit["through"]]
                    published = {**published, "freshness":{"since":audit["since"], "gaps":audit["gaps"] + tail}}
                    heartbeat = 0
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    print("Public history audit unavailable; continuing from last feed:", type(exc).__name__, flush=True)
                audit_task = None
            try:
                until = broadcasts.replay_window(datetime.now(timezone.utc), old)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                print("Replay calendar unavailable:", type(exc).__name__, flush=True)
                until = None
            try:
                data = collect()
                if next_recent:
                    data["nextReplayCheck"] = next_recent
                handoff_changed = data["billiboard"]["tables"] != old.get("billiboard", {}).get("tables")
                if handoff_changed or data["items"] != old.get("items") or data["errors"] != old.get("errors") or start >= heartbeat or deadline-start < 60:
                    data["health"]["runner"] = os.environ.get("GITHUB_RUN_ID")
                    data["freshness"] = freshness_window(published, data["checked"], int(time.time()))
                    published_sha = publish(filename, data, published_sha)
                    published = data
                    has_published = True
                    print(data["checked"], len(data["items"]), "live; source warnings:", data["errors"], flush=True)
                    heartbeat = time.monotonic() + 55
                old = data
                failures = 0
                # VOD verification runs under its own concurrency lock and credentials.
                if until and recent_task is None and time.time() >= next_recent:
                    recent_task = control.submit(queue_replays, until)
                    next_recent = (int(time.time()) // REPLAY_INTERVAL + 1) * REPLAY_INTERVAL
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
        if recent_task is not None:
            recent_task.result()
    if failures:
        raise RuntimeError("Final live check did not complete")


if __name__ == "__main__":
    main(sys.argv[1])
