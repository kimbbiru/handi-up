"""Coordinate YouTube search reservations across the three GitHub Actions collectors."""
import base64
import gzip
import json
import os
import time
from datetime import datetime, time as midnight, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
DAILY_LIMIT = 90
HISTORY_DAILY_LIMIT = 40
HISTORY_RUN_LIMIT = HISTORY_DAILY_LIMIT
BRANCH = "broadcast-data"


class SearchWait(Exception):
    def __init__(self, reason, until, *, history_only=False):
        super().__init__(reason)
        self.until = until
        self.history_only = history_only


def reserve(state, now, owner, history):
    local = now.astimezone(PACIFIC)
    day = local.date().isoformat()
    if state.get("day") != day:
        state.update(day=day, used=0, historical=0)
    for key, reason in (("until", state.get("reason")), ("leaseUntil", "searchBusy")):
        if state.get(key) and now < datetime.fromisoformat(state[key]):
            raise SearchWait(reason, state[key])
    if state["used"] >= DAILY_LIMIT or history and (
            state["historical"] >= HISTORY_DAILY_LIMIT or state["used"] >= DAILY_LIMIT-20):
        reset = datetime.combine(local.date()+timedelta(days=1), midnight.min, PACIFIC)
        raise SearchWait("searchBudget", reset.isoformat(), history_only=history and state["used"] < DAILY_LIMIT)
    state.update(owner=owner, leaseUntil=(now+timedelta(seconds=90)).isoformat())
    state["used"] += 1
    state["historical"] += int(history)
    start = max(now, datetime.fromisoformat(state["nextCall"])) if state.get("nextCall") else now
    state["nextCall"] = (start+timedelta(seconds=2)).isoformat()
    return (start-now).total_seconds()


class SearchLedger:
    def __init__(self):
        repo = os.environ["GITHUB_REPOSITORY"]
        self.url = f"https://api.github.com/repos/{repo}/contents/youtube-search-budget.json"
        self.headers = {"Authorization": "Bearer "+os.environ["GH_TOKEN"],
                        "Accept": "application/vnd.github+json", "User-Agent": "handi-up-collector"}

    def change(self, update, seed=None):
        for attempt in range(5):
            try:
                try:
                    with urlopen(Request(self.url+"?ref="+BRANCH, headers=self.headers), timeout=15) as r:
                        file = json.load(r)
                    state = json.loads(base64.b64decode(file["content"]))
                except HTTPError as exc:
                    if exc.code != 404:
                        raise
                    file, state = {}, {}
                    # During rollout the lesson runner may still have a live provider cooldown.
                    snapshot = Path(__file__).with_name("history-state.json.gz")
                    old = json.loads(gzip.decompress(snapshot.read_bytes())) if snapshot.exists() else {}
                    waits = [w for w in (seed,old.get("official",{}).get("cooldowns",{}).get("search")) if w]
                    if waits:
                        state.update(max(waits,key=lambda w: datetime.fromisoformat(w["until"])))
                pending_wait = None
                try:
                    result = update(state)
                except SearchWait as wait:
                    if file:
                        raise
                    # Publish the legacy cooldown even when the first reservation is denied.
                    result, pending_wait = None, wait
                if result is False:
                    return
                payload = {"message": "Update YouTube search reservation", "branch": BRANCH,
                           "content": base64.b64encode(json.dumps(state).encode()).decode()}
                if file:
                    payload["sha"] = file["sha"]
                req = Request(self.url, data=json.dumps(payload).encode(), headers=self.headers, method="PUT")
                with urlopen(req,timeout=15):
                    if pending_wait:
                        raise pending_wait
                    return result
            except HTTPError as exc:
                if exc.code not in (409,422):
                    break
                time.sleep(0.25*(attempt+1))
            except (URLError,TimeoutError):
                break
        raise SearchWait("searchLedger", (datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())

    def call(self, fetch, history, seed, delay):
        owner = uuid4().hex
        deadline = time.monotonic() + 95
        while True:
            try:
                wait = self.change(lambda state: reserve(state,datetime.now(timezone.utc),owner,history), seed)
                break
            except SearchWait as exc:
                # A concurrent collector releases its short lease after reading one page.
                remaining = deadline - time.monotonic()
                if not history or str(exc) != "searchBusy" or remaining <= 0:
                    raise
                time.sleep(min(5, remaining))
        time.sleep(wait)
        try:
            response = fetch()
        except Exception as exc:
            def failed(state):
                if state.get("owner") != owner:
                    return False
                state.pop("leaseUntil",None)
                tries = state.get("attempts",0)+1
                until = delay(exc,tries)
                if until:
                    state.update(reason=str(exc),until=until.isoformat(),attempts=tries)
                    return until.isoformat()
            until = self.change(failed)
            if until:
                raise SearchWait(str(exc),until) from exc
            raise
        def succeeded(state):
            if state.get("owner") != owner:
                return False
            for key in ("leaseUntil","until","reason","attempts"):
                state.pop(key,None)
        self.change(succeeded)
        return response
