"""Read-only lesson discovery. Each search consumes exactly one search slot."""
from collections import defaultdict
from datetime import datetime, timedelta
import re

import collect as c
from lesson_history import QUERIES, INSTRUCTION, product_review, relevant, is_team_league_clip
from youtube_history_api import historical_search_jobs, duration, ApiError

LOCAL = [q for q in QUERIES if re.search("[가-힣]", q)]
FOREIGN = [q for q in QUERIES if q not in LOCAL]
SEARCHES = 16
DAILY_SEARCH = 80
DAILY_DATA = 5000


def search_plan(old, state, today):
    """Rotate both language groups and unfinished (query, year) pairs."""
    tick = state.get("cycle", 0)
    from creator_scan import video_queries
    for lane, group, slots in (("recent", LOCAL, 2), ("recent", FOREIGN, 2)):
        for i in range(slots):
            offset = slots * tick + i
            yield lane, None, group[offset % len(group)], today - timedelta(days=14) if lane == "recent" else None, today

    for query in video_queries(tick):
        yield "creators", None, query, None, today

    pages = old.setdefault("pages", {})
    touched = old.setdefault("historyPageReadAt", {})
    dense = old.setdefault("denseSearch", {})
    groups = defaultdict(list)
    for job in historical_search_jobs(today-timedelta(days=3652), today, QUERIES, dense):
        task, query, start, end = job
        if pages.get(task) is not False:
            groups[query, start.year].append(job)
    # Within each pair resume existing cursors before opening another window.
    for jobs in groups.values():
        jobs.sort(key=lambda j: (not pages.get(j[0]), touched.get(j[0], "")), reverse=True)
    turns = state.setdefault("turns", {})
    used = set()
    years = set()
    query_turn = state.setdefault("queryTurn", {})
    year_turn = state.setdefault("yearTurn", {})
    for _ in range(SEARCHES-7):
        if not groups:
            break
        q, y = min(groups, key=lambda pair: (pair[0] in used, pair[1] in years,
                    turns.get(f"{pair[1]}/{pair[0]}", ""),
                    query_turn.get(pair[0], ""), year_turn.get(str(pair[1]), ""), -pair[1]))
        used.add(q)
        years.add(y)
        jobs = groups[q, y]
        yield "history", *jobs.pop()
        if not jobs:
            del groups[q, y]


def search(request, old, state, now, consume, report):
    pages = old.setdefault("pages", {})
    windows = old.setdefault("searchWindows", {})
    progress = old.setdefault("historicalProgress", {})
    for lane, task, query, left, right in search_plan(old, state, now.date()):
        if getattr(request, "budget", {}).get("search", 0) >= DAILY_SEARCH:
            report["searchLimit"] = True
            break
        args = dict(part="snippet", type="video", q=query, maxResults=50,
                    order="relevance" if lane == "creators" else "date")
        if left:
            bounds = [left.isoformat(), (right+timedelta(days=1)).isoformat()]
            after, before = windows.setdefault(task, bounds) if task else bounds
            args.update(publishedAfter=after+"T00:00:00+09:00", publishedBefore=before+"T00:00:00+09:00")
        if task and pages.get(task):
            args["pageToken"] = pages[task]
        try:
            result = request("search", **args)
        except ApiError as exc:
            if task and str(exc) == "invalidPageToken":
                pages.pop(task, None)
                report["skips"]["expiredCursor"] += 1
                continue
            raise
        ids = [x["id"]["videoId"] for x in result["items"] if x["id"].get("videoId")]
        consume(ids, source=lane)
        report["searches"] += 1
        report["queries"].append([lane, query, left.isoformat() if left else "", len(ids)])
        if not task:
            continue
        if task.count("/") < 4 and result.get("pageInfo", {}).get("totalResults", 0) >= 450:
            old["denseSearch"][task] = True
        pages[task] = result.get("nextPageToken") or False
        stamp = now.isoformat()
        old["historyPageReadAt"][task] = stamp
        state["turns"][f"{left.year}/{query}"] = stamp
        state["queryTurn"][query] = stamp
        state["yearTurn"][str(left.year)] = stamp
        record = dict(year=str(left.year), query=query, checked=stamp, finished=not pages[task])
        progress["pagesRead"] = progress.get("pagesRead", 0)+1
        progress["lastRead"] = record
        if "pageToken" in args:
            progress["lastResume"] = record
        if task.count("/") == 4:
            progress["lastDaily"] = dict(record, day=left.isoformat())
        if not pages[task]:
            windows.pop(task, None)
    if report["searches"]:
        state["cycle"] = state.get("cycle", 0)+1


UNSUITABLE = re.compile(r"대회|결승|예선|챔피언|팀리그|경기|중계|리플레이|풀영상|아프리카TV|하이런|득점|하이라이트|판매|광고|후기|인터뷰|큐대|포켓|스누커|4구|사구|\d+강|pool|match|vs\b|snooker|live|replay|final|highlights?", re.I)
CONTEXT = re.compile(r"3\s*쿠션|쓰리쿠션|3구|three.?cushion|3.?cushion|당구|캐롬", re.I)


def recover(sn, vid, report):
    """Require billiard context AND independent instructional thumbnail evidence."""
    title, channel = sn["title"], sn["channelTitle"]
    if (report["ocrChecks"] >= 1000 or not CONTEXT.search(title+" "+channel)
            or UNSUITABLE.search(title) or product_review(title) or is_team_league_clip(title, channel)
            or c.EXCLUDED.search(title) or not c.ID.fullmatch(vid)):
        return None
    from history_thumbnails import inspect
    report["ocrChecks"] += 1
    evidence = dict(id=vid, title=title, remoteThumb=True, shots=[], topics=[])
    if not inspect(evidence):
        report["skips"]["thumbnailUnavailable"] += 1
        return None
    tags = evidence.get("thumbnailEvidence", {}).get("tags", [])
    if not tags or not (evidence["shots"] or any("시스템" in t for t in tags)):
        return None
    if not (INSTRUCTION.search(title) or any("시스템" in t for t in tags)
            or (evidence["shots"] and evidence["topics"])):
        return None
    if relevant(" ".join([title, *tags]), channel):
        return evidence


def replay_row(item, owner, now):
    import broadcasts as b
    sn = item["snippet"]
    stream = item.get("liveStreamingDetails", {})
    if (item.get("status", {}).get("privacyStatus") != "public"
            or sn.get("liveBroadcastContent") != "none" or sn["channelId"] != owner
            or (stream and not stream.get("actualEndTime"))
            or (not stream and (not b.RECORDED.search(sn["title"]) or b.RESERVED.search(sn["title"])))):
        return None
    stamp = lambda value: datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(c.KST)
    started = stamp(stream.get("actualStartTime") or sn["publishedAt"])
    if started > now or stamp(sn["publishedAt"]) > now:
        return None
    if stream and not started <= stamp(stream["actualEndTime"]) <= now:
        return None
    seconds = duration(item.get("contentDetails", {}).get("duration", ""))
    if not seconds or seconds <= 180:
        return None
    vid = item["id"]
    row = b.youtube_row(vid, sn["title"], sn["channelTitle"], started.date().isoformat(),
                        sn.get("description", ""), confirmed_stream=bool(stream))
    if row:
        row.update(seconds=seconds, publishedAt=sn["publishedAt"],
                   thumb=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
                   replayEvidence="ended-stream" if stream else "publisher-labelled-upload")
        if stream:
            row.update(airedAt=started.isoformat(), endedAt=stream["actualEndTime"])
        views = item.get("statistics", {}).get("viewCount")
        if str(views).isdigit():
            row.update(views=int(views), metricsChecked=now.isoformat())
    return row


def replays(request, state, now, report):
    import broadcasts as b
    from youtube_readonly import video_batch
    rows = state.setdefault("replays", {})
    feeds = state.setdefault("replayPages", {})
    for cid, _ in b.CHANNELS.values():
        entry = feeds.setdefault(cid, {})
        if entry.get("next", 0) > now.timestamp():
            continue
        for _ in range(3):
            try:
                result = request("playlistItems", part="contentDetails,status", playlistId="UU"+cid[2:],
                                 maxResults=50, pageToken=entry.get("cursor"))
            except ApiError as exc:
                if str(exc) not in {"invalidPageToken", "playlistNotFound", "playlistItemsNotAccessible"}:
                    raise
                entry.pop("cursor", None)
                report["skips"]["replayUnavailable"] += 1
                break
            ids = {x["contentDetails"]["videoId"] for x in result["items"]
                   if x.get("status", {}).get("privacyStatus") == "public"}
            for item in video_batch(request, sorted(ids)):
                if item["id"] not in ids:
                    continue
                row = replay_row(item, cid, now)
                if row:
                    report["replayFound"] += row["id"] not in rows
                    rows[row["id"]] = row
            report["replayPages"] += 1
            entry["cursor"] = result.get("nextPageToken")
            if not entry["cursor"]:
                entry["next"] = int(now.timestamp()) + 7*86400
                break


def merge_replays(path, rows):
    import json
    items = json.loads(path.read_text("utf8"))
    seen = {r["id"] for r in items}
    items.extend(row for key, row in rows.items() if key not in seen)
    path.write_text(json.dumps(items, ensure_ascii=False, separators=(",", ":")), "utf8")
