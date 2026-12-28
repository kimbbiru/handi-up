"""Record public catalogue additions and decide whether a checkpoint is due."""
import argparse
import gzip
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
UTC = timezone.utc
REPORT = ROOT / "collection-updates.js"
PREFIX = "window.HANDI_UPDATES = "


def js_value(raw):
    return json.loads(raw.split("=", 1)[1].strip().removesuffix(";"))


def catalogue():
    result = {}
    for filename in ("lessons.js", "history.js", "archive.js", "soop-lessons.js"):
        data = js_value((ROOT / filename).read_text("utf-8-sig"))
        rows = data["lessons"] if filename == "archive.js" else data
        result.update((row["id"], row["format"]) for row in rows)
    return result


def window_start(stamp, report=None):
    # Finish an already-open legacy bucket before switching to the :23 schedule.
    for entry in (report or {}).get("windows", [])[:1]:
        legacy = datetime.fromisoformat(entry["start"])
        if legacy.minute == 17 and legacy <= stamp < legacy + timedelta(hours=6, minutes=6):
            return entry["start"]
    utc = stamp.astimezone(UTC) - timedelta(minutes=23)
    start = utc.replace(hour=utc.hour // 6 * 6, minute=23, second=0, microsecond=0)
    return start.astimezone(KST).isoformat(timespec="minutes")


def load_report():
    return js_value(REPORT.read_text("utf8")) if REPORT.exists() else {"windows": [], "pauses": []}


def history_coverage(state, today):
    from lesson_history import QUERIES
    from youtube_history_api import historical_search_jobs, next_unstarted_year, resume_queue
    try:
        start = today.replace(year=today.year - 10)
    except ValueError:
        start = today.replace(year=today.year - 10, day=28)
    api = state.get("official", {})
    pages = api.get("pages", {})
    years = {}
    def tally(counts, task):
        counts["total"] += 1
        if task in pages:
            counts["done" if pages[task] is False else "started"] += 1
    daily = dict(total=0, done=0, started=0)
    jobs = list(historical_search_jobs(start, today, QUERIES, api.get("denseSearch", {})))
    queue = resume_queue(jobs, pages, api.get("historyPageReadAt", {}))
    resume = []
    windows = api.get("searchWindows", {})
    for task, query, left, right in queue:
        if task in windows:
            first, stop = windows[task]
            left = datetime.fromisoformat(first).date()
            right = datetime.fromisoformat(stop).date() - timedelta(days=1)
        resume.append(dict(query=query,start=left.isoformat(),end=right.isoformat()))
    for task, _, left, _ in jobs:
        tally(years.setdefault(str(left.year), dict(total=0, done=0, started=0)), task)
        if task.count("/") == 4:
            tally(daily, task)
    channels = []
    reader = state.get("atom", {}).get("officialRead", {})
    for cid, name in api.get("channels", {}).items():
        if len(cid) != 24 or not cid.startswith("UC"):
            continue
        counts = dict(total=0, done=0, started=0)
        playlists = {}
        for prefix, kind in (("UU","uploads"),("UUSH","short"),("UULF","long")):
            key = prefix + cid[2:]
            upload = reader.get("uploads", {}).get(cid, {})
            if kind == "uploads" and upload.get("at"):
                status = "ended" if upload.get("done") else "started"
                counts["done" if status == "ended" else "started"] += 1
                counts["total"] += 1
                playlists[kind] = status
                continue
            if api.get("missingPlaylists", {}).get(key):
                playlists[kind] = "unavailable"
                counts["unavailable"] = counts.get("unavailable", 0) + 1
                counts["total"] += 1
                continue
            tally(counts, key)
            if key not in pages:
                playlists[kind] = "pending"
            else:
                playlists[kind] = "ended" if pages[key] is False else "started"
        channels.append(dict(name=name, playlists=playlists, **counts))
    lists = api.get("curatedDiscovery", {}).get("lists", {})
    curated = dict(known=len(lists), checked=sum(bool(v.get("checked")) for v in lists.values()),
                   continuing=sum(bool(v.get("token")) for v in lists.values()))
    unopened = None if reader.get("cycle") else next_unstarted_year(jobs, pages)
    next_year = dict(query=unopened[1], start=unopened[2].isoformat(), end=unopened[3].isoformat()) if unopened else None
    return dict(years=years, channels=channels, curated=curated, nextUnstartedYear=next_year, daily=daily, resumeQueue=resume, awaitingFormat=len(reader.get("formatQueue", api.get("awaitingFormat", {}))),
                membership=api.get("lastMembershipCheck"), formatReview=api.get("lastFormatReview"), playlistScan=None if reader.get("cycle") else api.get("lastPlaylistScan"), progress=api.get("historicalProgress", {}))


def load_state():
    return json.loads(gzip.decompress((ROOT / "history-state.json.gz").read_bytes()))


def pauses(state, now):
    if "atom" in state:
        return []  # Keep historical API checkpoints offline, out of the public queue.
    waits = [{"scope": scope, "until": info["until"], "reason": info["reason"]}
             for scope, info in state.get("official", {}).get("cooldowns", {}).items()]
    return sorted(waits, key=lambda w: datetime.fromisoformat(w["until"]))


def choose_mode(event, state, report, now):
    if event == "workflow_dispatch":
        return "regular"
    retry_due = any(datetime.fromisoformat(p["until"]) <= now
                    for p in state.get("official", {}).get("cooldowns", {}).values())
    if "atom" in state:
        retry_due = False
        atom = state["atom"]
        last = atom.get("last", {})
        if last.get("errors") and last.get("checked"):
            due = datetime.fromisoformat(last["checked"]) + timedelta(hours=1)
            retry_due = now >= due and now.timestamp() >= atom.get("retryAfter", 0)
        from youtube_readonly import resume_due
        retry_due = retry_due or resume_due(atom, now)
    if event in ("schedule", "push") and report.get("lastRegularWindow") != window_start(now, report):
        return "regular"
    if retry_due:
        return "resume"
    return "publish" if event == "push" else "skip"


def scheduled_plan(state, report, failures, now):
    mode = choose_mode("schedule", state, report, now)
    hour = now.replace(minute=47, second=0, microsecond=0)
    if hour > now:
        hour -= timedelta(hours=1)
    checked = report.get("menus", {}).get("social", {}).get("checked")
    social = not checked or datetime.fromisoformat(checked) < hour
    # Retry failed sources once per scheduled :09/:39 interval, including catch-up triggers.
    previous_tick = (now - timedelta(minutes=9)).replace(second=0, microsecond=0)
    previous_tick = previous_tick.replace(minute=30 * (previous_tick.minute // 30)) + timedelta(minutes=9)
    menus = report.get("menus", {})
    needs_retry = False
    for source, menu in (("news", "news"), ("ranks", "ranking"), ("calendar", "schedule")):
        checked_at = menus.get(menu, {}).get("checked")
        if failures.get(source) and (not checked_at or datetime.fromisoformat(checked_at) < previous_tick):
            needs_retry = True
            break
    briefing = "full" if mode == "regular" else "retry" if needs_retry else "skip"
    if mode == "skip" and (social or briefing == "retry"):
        mode = "auxiliary"
    return mode, social, briefing


def add_window(report, start, before, after, checked, status, *, seen, event="", run_id="", regular=False):
    windows = {w["start"]: w for w in report["windows"]}
    row = windows.setdefault(start, {"start": start, "short": 0, "long": 0})
    if row.get("status") == "initial" or status == "initial":
        row["initial"] = True
    seen.update(before)
    additions = row.setdefault("addedIds", {"short": [], "long": []})
    for vid in sorted(after.keys() - seen):
        form = after[vid]
        additions[form].append(vid)
        row[form] += 1
    seen.update(after)
    if event in ("schedule", "workflow_dispatch", "push") and run_id.isascii() and run_id.isdecimal():
        run = {"id":run_id, "checked":checked}
        row.setdefault("lastRuns", {})[event] = run
        if regular:
            row.setdefault("regularRuns", {})[event] = run
    row.update(checked=checked, status=status)
    report["windows"] = [windows[key] for key in sorted(windows, reverse=True)[:120]]


def save(report):
    text = PREFIX + json.dumps(report, ensure_ascii=False, separators=(",", ":")) + ";\n"
    temp = REPORT.with_suffix(".tmp")
    temp.write_text(text, encoding="utf8")
    temp.replace(REPORT)


def record_health(report, event, mode, started):
    menus = report.setdefault("menus", {})
    def record(name, ok):
        info = menus.setdefault(name, {"since": started.isoformat()})
        info.update(checked=started.isoformat(), partial=not ok)
        if event == "schedule":
            info["scheduled"] = started.isoformat()
            run_id = os.getenv("GITHUB_RUN_ID", "")
            if run_id.isdecimal():
                info["scheduledRun"] = run_id
            else:
                info.pop("scheduledRun", None)
        if ok:
            info["success"] = started.isoformat()

    def fresh(source):
        checked = source.get("checked")
        return checked and datetime.fromisoformat(checked) >= started

    if mode in ("regular","resume"):
        record("lessons",os.getenv("HISTORY")=="success" and not report.get("pauses") and not report.get("atom", {}).get("errors") and report.get("atom", {}).get("success", 1) > 0)
    if mode == "regular" or os.getenv("BRIEFING_MODE") == "retry":
        data = js_value((ROOT/"briefing-data.js").read_text("utf8"))
        for name, key in (("news","news"),("ranking","ranks"),("schedule","calendar")):
            sources = data.get(key,{})
            if mode != "regular" and not data.get("attemptedSources", {}).get(key) and os.getenv("BRIEFING")=="success":
                continue
            cutoff = started if mode == "regular" else started - timedelta(hours=6)
            ok = os.getenv("BRIEFING")=="success" and sources and not data.get("failedSources",{}).get(key)
            record(name,ok and all(v.get("checked") and datetime.fromisoformat(v["checked"]) >= cutoff for v in sources.values()))
    if os.getenv("SOCIAL") in ("failure","success"):
        feeds = js_value((ROOT/"social-data.js").read_text("utf8")).get("feeds",{})
        record("social",os.getenv("SOCIAL")=="success" and feeds and all(
            fresh(v) and not v.get("failures") for v in feeds.values()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["gate", "schedule-plan", "begin", "finish", "health"])
    parser.add_argument("--started")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--event", default="")
    parser.add_argument("--mode", default="")
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    now = datetime.now(KST)
    report = load_report()
    if args.action == "gate":
        print(choose_mode(args.event, load_state(), report, now))
    elif args.action == "schedule-plan":
        data = js_value((ROOT/"briefing-data.js").read_text("utf8"))
        mode, social, briefing = scheduled_plan(load_state(), report, data.get("failedSources", {}), now)
        print(f"mode={mode}\nsocial={str(social).lower()}\nbriefing={briefing}")
    elif args.action == "health":
        record_health(report,args.event,args.mode,datetime.fromisoformat(args.started.replace("Z","+00:00")))
        save(report)
    elif args.action == "begin":
        args.snapshot.write_text(json.dumps({"start": window_start(now, report), "ids": list(catalogue())}), "utf8")
    else:
        baseline = json.loads(args.snapshot.read_text("utf8"))
        state = load_state()
        if "atom" in state:
            report["atom"] = state["atom"].get("last", {})
        report["pauses"] = pauses(state, now)
        report["coverage"] = history_coverage(state, now.date())
        from history_thumbnails import needs_evidence, review_url, second_pass
        historical = js_value((ROOT/"history.js").read_text("utf8"))
        report["historyMetrics"] = {
            "total": len(historical),
            "noViews": sum(row.get("views") is None for row in historical),
            "noDuration": sum(not row.get("seconds") for row in historical),
            "previousViews": sum(bool(row.get("viewsStatus")) and row.get("views") is not None for row in historical),
        }
        reviewable = [row for row in historical if row.get("tagReview") != "manual" and review_url(row)]
        report["thumbnailReview"] = {
            "total": len(reviewable),
            "evidence": sum(bool(row.get("thumbnailEvidence")) for row in reviewable),
            "legacyPending": sum(bool(needs_evidence(row)) for row in reviewable),
            "reviewed": sum(bool(row.get("thumbnailReviewed")) for row in reviewable),
            "retry": sum(bool(second_pass(row)) for row in reviewable),
        }
        if args.mode != "publish":
            status = "partial" if args.partial or report.get("atom", {}).get("errors") or not report.get("atom", {}).get("success", 1) else ("limited" if report["pauses"] else "checked")
            from lesson_history import STATE, atomic, packed
            seen = set(state.get("countedLessonIds", []))
            add_window(report, baseline["start"], set(baseline["ids"]), catalogue(), now.isoformat(timespec="minutes"), status, seen=seen,
                       event=os.getenv("GITHUB_EVENT_NAME", ""), run_id=os.getenv("GITHUB_RUN_ID", ""),
                       regular=args.mode == "regular" and not args.partial)
            state["countedLessonIds"] = sorted(seen)
            atomic(STATE, gzip.compress(packed(state), mtime=0))
            report.setdefault("dedupSince", now.isoformat(timespec="minutes"))
            if args.mode == "regular" and not args.partial:
                report["lastRegularWindow"] = baseline["start"]
        save(report)


if __name__ == "__main__":
    main()
