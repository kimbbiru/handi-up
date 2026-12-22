"""Recheck public, format-specific archive entries without scraping watch pages."""
from collections import defaultdict
import json
import re
from urllib.request import Request, urlopen
from urllib.parse import urlencode

import public_lessons as feeds
from lesson_history import INSTRUCTION, relevant
import collect as c


def evidence(old, extra):
    sources = defaultdict(set)
    for key, data in old.get("recentPlaylists", {}).items():
        if key[:4] in feeds.FORM and feeds.LIST.fullmatch(key):
            for vid in data.get("head", []):
                if c.ID.fullmatch(vid):
                    sources[vid].add(key)
    for key, ids in extra.items():
        if key[:4] in feeds.FORM and feeds.LIST.fullmatch(key):
            for vid in ids:
                if c.ID.fullmatch(vid):
                    sources[vid].add(key)
    return {vid: next(iter(keys)) for vid, keys in sources.items() if len(keys) == 1}


def oembed(vid, now):
    query = urlencode(dict(url="https://www.youtube.com/watch?v="+vid, format="json"))
    with urlopen(Request("https://www.youtube.com/oembed?"+query,
                         headers={"User-Agent":"HandiUp/1.0"}), timeout=8) as r:
        item = json.loads(r.read(65536))
    if (not isinstance(item, dict) or item.get("provider_name") != "YouTube"
            or item.get("type") != "video" or not item.get("title") or not item.get("author_name")
            or not str(item.get("thumbnail_url", "")).startswith("https://i.ytimg.com/vi/"+vid+"/")):
        raise ValueError("Unverified video")
    return [dict(id=vid, title=item["title"].strip(), channel=item["author_name"].strip())]


def review(saved, candidates, known, blocked, now, fetcher=oembed, sleep=feeds.time.sleep, limit=72):
    atom = saved["atom"]
    history = atom.setdefault("backfill", {})
    checks = history.setdefault("checks", {})
    names = saved["official"]["channels"]
    pending = atom["pending"]
    epoch = int(now.timestamp())
    groups = defaultdict(list)
    for vid, pid in candidates.items():
        if vid in blocked or vid in known or "UC"+pid[4:] not in names:
            continue
        check = checks.get(vid, {})
        if not check.get("result") and check.get("next",0) <= epoch:
            groups[pid].append(vid)
    # Cover a range of channels instead of exhausting one publisher first.
    from itertools import zip_longest
    queue = [k for group in zip_longest(*groups.values()) for k in group if k]
    queue.sort(key=lambda k: (k not in pending, checks.get(k, {}).get("at",0)))
    history["retryAfter"] = max(atom.get("retryAfter",0),history.get("retryAfter",0))
    rows, ok, errors = feeds.scan(queue[:limit], history, now, fetcher, sleep)
    verified = []
    for row in rows:
        vid, title = row["id"],row["title"]
        pid = candidates[vid]
        cid = "UC"+pid[4:]
        check = checks[vid]
        prior = pending.get(vid, {})
        if row["channel"].casefold() != names[cid].strip().casefold() or prior.get("channelId",cid) != cid:
            check["result"] = "owner-review"
        elif (not relevant(title,row["channel"]) or feeds.BROADCAST.search(title)
              or re.search(r"\d+강|팀리그|준결승|결승|하이라이트|경기영상|풀영상|챔피언십|대회|중계|프리미어|리플레이|\bvs\b",title,re.I)
              or not (INSTRUCTION.search(title) or c.TEACH.search(title) or re.search(
                  r"sistema|técnica|leçon|système|hướng dẫn|kỹ thuật|bài tập|レッスン|練習|解説",title,re.I))):
            check["result"] = "filtered"
        else:
            check["result"] = "reviewed"
            verified.append({**row,"channelId":cid,"forms":[feeds.FORM[pid[:4]]],
                             "published":prior.get("published","")})
    additions = feeds.merge(verified,pending,known,blocked,now)
    for item in additions.values():
        item["evidence"] = "playlist-oembed"
    done = sum(bool(checks.get(vid,{}).get("result")) or vid in known or vid in blocked for vid in candidates)
    history["last"] = dict(total=len(candidates), processed=done, checked=ok, errors=errors,
                           added=len(additions), remaining=len(candidates)-done)
    return additions
