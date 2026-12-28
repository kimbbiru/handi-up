"""Public feeds, archived playlist evidence and optional read-only metadata."""
from datetime import datetime, timedelta
import gzip
import json
import re
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from xml.etree import ElementTree as ET

import collect as c

CHANNEL = re.compile(r"UC[A-Za-z0-9_-]{22}")
LIST = re.compile(r"(?:PL[A-Za-z0-9_-]{10,80}|UU(?:SH|LF)[A-Za-z0-9_-]{22})")
BROADCAST = re.compile(r"\b(?:live|premiere|upcoming|streaming)\b|생중계|실시간|생방송|공개\s*예정|방송\s*예정", re.I)
FORM = {"UUSH": "short", "UULF": "long"}
ATOM = "{http://www.w3.org/2005/Atom}"
YT = "{http://www.youtube.com/xml/schemas/2015}"
MEDIA = "{http://search.yahoo.com/mrss/}"


def parse(raw, source, now):
    root = ET.fromstring(raw)
    channel = bool(CHANNEL.fullmatch(source))
    if root.tag != ATOM + "feed" or not (channel or LIST.fullmatch(source)):
        raise ValueError("Invalid Atom feed")
    if channel:
        if root.findtext(YT+"channelId") not in (source, source[2:]):
            raise ValueError("Channel mismatch")
    else:
        pid = root.findtext(YT+"playlistId") or root.findtext(ATOM+"id", "").removeprefix("yt:playlist:")
        if pid != source and not (source.startswith("PL") and pid == source[2:]):
            raise ValueError("Playlist mismatch")
    result = []
    for entry in root.findall(ATOM+"entry"):
        vid = entry.findtext(YT+"videoId", "")
        cid = entry.findtext(YT+"channelId", "")
        if not c.ID.fullmatch(vid) or not CHANNEL.fullmatch(cid):
            continue
        if channel and cid != source or source[:4] in FORM and cid[2:] != source[4:]:
            continue
        try:
            stamp = datetime.fromisoformat(entry.findtext(ATOM+"published", "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if not stamp.tzinfo or stamp > now:
            continue
        title = entry.findtext(ATOM+"title", "").strip()
        author = entry.findtext(ATOM+"author/"+ATOM+"name", "").strip()
        if not title or not author or title in ("Deleted video", "Private video"):
            continue
        links = {x.get("href") for x in entry.findall(ATOM+"link")}
        direct = "https://www.youtube.com/shorts/" + vid in links
        forms = {FORM[source[:4]]} if source[:4] in FORM else set()
        if direct:
            forms.add("short")
        stats = entry.find(".//"+MEDIA+"statistics")
        views = stats.get("views","") if stats is not None else ""
        result.append(dict(id=vid, channelId=cid, channel=author, title=title,
                           published=stamp.astimezone(c.KST).date().isoformat(),
                           publishedAt=stamp.isoformat(), forms=sorted(forms),
                           views=int(views) if re.fullmatch(r"\d{1,15}", views) else None))
    if not result and root.findall(ATOM+"entry"):
        raise ValueError("No usable video entries")
    return result


def fetch(source, now):
    field = "channel_id" if CHANNEL.fullmatch(source) else "playlist_id"
    if field == "playlist_id" and not LIST.fullmatch(source):
        raise ValueError("Bad feed ID")
    url = "https://www.youtube.com/feeds/videos.xml?" + field + "=" + source
    with urlopen(Request(url, headers={"User-Agent":"HandiUp/1.0 (public channel feeds)"}),timeout=10) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Oversized feed")
    return parse(raw, source, now)


def select(sources, checks, count, epoch):
    # Attempt timestamps, including failures, prevent an inaccessible channel blocking the queue.
    ready = [k for k in sources if checks.get(k, {}).get("next", 0) <= epoch]
    return sorted(ready, key=lambda k: checks.get(k, {}).get("at", 0))[:count]


def scan(sources, state, now, fetcher=fetch, sleep=time.sleep):
    epoch = int(now.timestamp())
    checks = state.setdefault("checks", {})
    successful = failed = consecutive = 0
    rows = []
    for key in dict.fromkeys(sources):
        if state.get("retryAfter", 0) > epoch or consecutive >= 4:
            break
        if successful + failed:
            sleep(1.1)
        try:
            batch = fetcher(key, now)
        except (OSError, ValueError, ET.ParseError) as exc:
            code = getattr(exc, "code", None)
            attempts = checks.get(key, {}).get("attempts", 0)+1
            delay = 86400*7 if code in (404,410) else min(86400,1800*2**min(attempts,6))
            checks[key] = dict(at=epoch, error=code or type(exc).__name__, attempts=attempts, next=epoch+delay)
            failed += 1
            if code not in (404,410):
                consecutive += 1
            if code in (403,429) or isinstance(exc, HTTPError) and exc.headers and exc.headers.get("Retry-After"):
                retry = exc.headers.get("Retry-After","") if exc.headers else ""
                if retry and not retry.isdigit():
                    from email.utils import parsedate_to_datetime
                    try:
                        retry = str(int(parsedate_to_datetime(retry).timestamp())-epoch)
                    except (TypeError,ValueError,OverflowError):
                        retry = ""
                state["retryAfter"] = epoch + max(21600,int(retry) if retry.isdigit() else 0)
                break
            continue
        checks[key] = dict(at=epoch, size=len(batch))
        successful += 1
        consecutive = 0
        rows.extend(batch)
    return rows, successful, failed


def merge(rows, pending, known, blocked, now, *, all_years=False, proofs=None):
    from lesson_history import relevant
    merged = {}
    for item in rows:
        k = item["id"]
        if k in known or k in blocked or (not all_years and item["published"] and item["published"] < (now.date()-timedelta(days=3652)).isoformat()):
            continue
        if BROADCAST.search(item["title"]) or (k not in (proofs or {}) and not relevant(item["title"],item["channel"])):
            continue
        prior = merged.get(k) or pending.get(k, {})
        if prior and prior["channelId"] != item["channelId"]:
            continue
        merged[k] = {**item, "forms":sorted(set(prior.get("forms",[])) | set(item["forms"]))}
    additions = {}
    for k,row in merged.items():
        if len(row["forms"]) != 1:
            pending[k] = row
            continue
        pending.pop(k,None)
        shots = c.tags(row["title"], c.SHOTS)
        topics = c.tags(row["title"], c.TOPICS)
        card = {key:row[key] for key in ("channel","channelId","title","published","id")}
        card.update(format=row["forms"][0], topics=topics or ([] if shots else ["종합 레슨"]),
                    shots=shots, caption="", remoteThumb=True, tagReview="title",
                    thumbnailUrl=f"https://i.ytimg.com/vi/{k}/hqdefault.jpg")
        if row.get("views") is not None:
            card.update(views=row["views"],viewsChecked=now.date().isoformat())
        if proofs and k in proofs and proofs[k].get("specialist"):
            card["evidence"] = "specialist+technical-title"
        elif proofs and k in proofs:
            proof = proofs[k]
            for key in ("shots", "topics"):
                card[key] = list(dict.fromkeys(card[key]+proof[key]))
            if card["shots"] or len(card["topics"]) > 1:
                card["topics"] = [t for t in card["topics"] if t != "종합 레슨"]
            card.update(tagReview="ocr", thumbnailReviewed=True, thumbnailEvidenceChecked=True,
                        thumbnailEvidence=proof["thumbnailEvidence"], evidence="title+thumbnail")
        additions[k] = card
    return additions


def lesson_queue(primary, old, history, pending, checks, epoch):
    from itertools import zip_longest

    def choose(keys, n):
        valid = dict.fromkeys(k for k in keys if CHANNEL.fullmatch(k) or LIST.fullmatch(k))
        return select(valid, checks, n, epoch)

    # Reserve eight of the 48 channel slots for recently active publishers.
    # The library is sorted newest first. Rotate within that group too.
    recent = list(dict.fromkeys(r["channelId"] for r in history if r.get("channelId") in primary))[:24]
    active = choose(recent, 8)
    regular = choose([k for k in primary if k not in active], 48-len(active))
    secondary = choose([k for k in old.get("channels", {}) if k not in primary], 20)
    lists = choose(old.get("curatedDiscovery",{}).get("lists",{}), 12)

    # A watch URL alone cannot confirm long form. Check the corresponding
    # public playlist early, even on a first run with no pending entries.
    long_lists = choose(["UULF"+cid[2:] for cid in active], 8)
    waiting = [prefix+v["channelId"][2:] for v in pending.values() for prefix in FORM]
    formats = choose([k for k in waiting if k not in long_lists], 24-len(long_lists))
    # Interleave archive and format checks. An outage late in the queue
    # shouldn't discard successful evidence or block all format checks.
    start = active[:3] + long_lists[:3]
    groups = zip_longest(regular[:20], secondary, lists, formats, active[3:], long_lists[3:], regular[20:])
    return start + [k for group in groups for k in group if k]


def main():
    from lesson_history import STATE, LIBRARY, PREFIX, atomic, packed
    from collection_updates import js_value, catalogue
    now = datetime.now(c.KST)
    epoch = int(now.timestamp())
    saved = json.loads(gzip.decompress(STATE.read_bytes()))
    old = saved.get("official", {})
    state = saved.setdefault("atom", {})
    pending = state.setdefault("pending", {})
    checks = state.setdefault("checks", {})
    known = set(catalogue())
    from lesson_quality import Screen
    blocked = set(saved.get("rejected", [])) | set(saved.get("heldLessonRecords", {})) | set(saved.get("teamLeagueClips", {}))
    blocked.update(set(saved.get("publicSourceReviews", {}))-known)
    import youtube_readonly
    mode = os.getenv("MODE","regular")
    regular = mode == "regular"
    resume_read = mode == "resume" and youtube_readonly.resume_due(state, now)
    screen = Screen(saved, blocked, now, limit=450 if regular or mode == "resume" else 0)
    existing = js_value(LIBRARY.read_text("utf8"))
    previous = len(existing)
    audited = screen.reconcile(existing, known)
    before = previous - audited
    for vid in list(pending):
        if vid in known or vid in blocked:
            del pending[vid]
    primary = json.loads((c.ROOT/"lesson-sources.json").read_text("utf8"))
    queue = lesson_queue(primary, old, existing, pending, checks, epoch)
    rows, ok, errors = scan(queue, state, now)
    # Failed and unattempted feeds also get an authenticated public-list lookup.
    missed = [k for k in queue if checks.get(k, {}).get("at") != epoch or checks.get(k, {}).get("error")]
    retry = [k for k,v in checks.items() if v.get("error") and v.get("next",0)>epoch and v.get("error") not in (404,410)]
    state["failedFeeds"] = list(dict.fromkeys(missed+retry))
    additions = merge(rows, pending, known, blocked, now)
    screen.filter(additions)
    if not ok and not errors and state.get("retryAfter",0)>epoch:
        errors = 1
    import public_history
    candidates = public_history.evidence(old,json.loads((c.ROOT/"public-history-seed.json").read_text("utf8")))
    candidates = {k:v for k,v in candidates.items() if k not in blocked}
    existing.extend(additions.values())
    known.update(additions)
    # Complete missing metadata only from a matching channel and ID.
    fresh = {r["id"]:r for r in rows}
    changed = False
    for item in existing:
        info = fresh.get(item["id"])
        if info and item.get("channelId")==info["channelId"] and not item.get("published"):
            item["published"] = info["published"]
            changed = True
    extra = {}
    oauth = {"status":"off"}
    if regular or resume_read:
        oauth = youtube_readonly.run_optional(saved,candidates,existing,known,blocked,now,screen=screen)
        if oauth["status"]=="off" and ok and state.get("retryAfter",0)<=epoch:
            extra = public_history.review(saved,candidates,known,blocked,now)
            screen.filter(extra)
            state["backfill"]["last"]["added"] = len(extra)
            existing.extend(extra.values())
            known.update(extra)
    elif "last" in state:
        oauth = state["last"].get("oauth",oauth)
    if changed or audited or len(existing) != before or oauth["status"]!="off":
        existing.sort(key=lambda row:row.get("published") or "",reverse=True)
        atomic(LIBRARY,PREFIX.encode()+packed(existing)+b";\n")
    backfill = state.get("backfill",{}).get("last",{})
    if oauth.get("status") != "off":
        official = state.get("officialRead", {})
        remaining = len(set(candidates)-known-set(official.get("reviewed", {})))
        backfill = dict(total=len(candidates), processed=len(candidates)-remaining,
                        remaining=remaining, added=oauth.get("sources", {}).get("seed", 0))
    state["last"] = dict(checked=now.isoformat(timespec="seconds"), success=ok, errors=errors,
                         pending=len(pending), added=len(existing)-before-screen.counts["restored"],
                         restored=screen.counts["restored"], removed=audited, feeds=len(checks),
                         history=backfill,oauth=oauth)
    atomic(STATE, gzip.compress(packed(saved), mtime=0))
    print("Lesson quality:", dict(screen.counts), "pending:", len(screen.pending),flush=True)
    print("Public YouTube Atom:", state["last"],flush=True)


if __name__ == "__main__":
    main()
