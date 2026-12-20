"""Find late, single-game KBF club recordings without using a YouTube API key."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import islice
import re
import subprocess
from xml.etree import ElementTree as ET

import broadcasts as b
from soop_lessons import pages

KBF = "UCkQXQeBialqae-PLPPcbw1g"


def compact(s):
    return re.sub(r"\s+", "", s).casefold()


def youtube(cid):
    root = ET.fromstring(b.read("https://www.youtube.com/feeds/videos.xml?channel_id=" + cid))
    for item in root.findall("{*}entry"):
        vid = item.findtext("{*}videoId", "")
        title = item.findtext("{*}title", "")
        # Publication alone is not proof a live broadcast has ended.
        if (item.findtext("{*}channelId") != cid or not b.ID.fullmatch(vid)
                or not re.search(r"다시보기|풀\s*(영상|경기)|full\s*match", title, re.I)
                or re.search(r"생중계|라이브|예정|\blive\b", title, re.I)):
            continue
        yield dict(id="yt:"+vid, title=title, source="YouTube",
                   url="https://www.youtube.com/watch?v="+vid,
                   publishedAt=item.findtext("{*}published",""))


def soop(name, start):
    for batch in islice(pages(name), 5):
        for item in batch:
            vid = str(item.get("title_no",""))
            if (not re.fullmatch(r"kbfsports\d*|afbilliards\d*", item.get("user_id",""))
                    or item.get("file_type") != "REVIEW" or item.get("auth") != "OPEN_ALL"
                    or str(item.get("grade")) != "0" or not vid.isdigit()):
                continue
            duration = int(item.get("vod_duration") or 0)//1000
            # Long table sessions need individual scoreboard/time checks.
            if not 300 <= duration <= 7200:
                continue
            yield dict(id="soop:"+vid, title=item["title"], source="SOOP", seconds=duration,
                       url="https://vod.sooplive.com/player/"+vid,
                       publishedAt=datetime.fromisoformat(item["reg_date"]).replace(tzinfo=b.KST).isoformat())
        if not batch or batch[-1]["reg_date"][:10] < start:
            break


def discover(tour, now):
    name, start = tour["name"], tour["start"]
    def scan(cid):
        try:
            for row in (youtube(cid) if cid else soop(name, start)):
                if compact(name) not in compact(row["title"]):
                    continue
                stamp = datetime.fromisoformat(row["publishedAt"].replace("Z","+00:00"))
                if stamp.tzinfo and start <= stamp.astimezone(b.KST).date().isoformat() and stamp <= now:
                    yield dict(row, event=name, date=stamp.astimezone(b.KST).date().isoformat())
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError, subprocess.SubprocessError) as exc:
            print("::warning::Club replay source unavailable", cid or "SOOP", type(exc).__name__)
    sources = [None, KBF, *(cid for cid, _ in b.CHANNELS.values())]
    with ThreadPoolExecutor(max_workers=3) as pool:
        return {r["id"]:r for rows in pool.map(lambda cid: list(scan(cid)), sources) for r in rows}


def identify(event, title):
    if (b.EXCLUDE.search(title) or re.search(r"전문선수|명장면|하이라이트|모음|shorts|전체\s*중계|통합|스케치", title, re.I)
            or not re.search("생활체육|동호인|동호회", title)):
        return
    name, part = event["title"].split(" · 생활체육 ", 1)
    if compact(name) not in compact(title) or compact(part) not in compact(title):
        return
    if ("단체전" in title) != ("rubbers" in event):
        return
    rounds = re.findall(r"준결승|결승|\d+강", compact(title))
    if len(rounds) != 1:
        return
    label = {"2강":"결승","4강":"준결승"}.get(rounds[0], rounds[0])
    # Strip bracketed metadata only. Both remaining names must match exactly.
    pair = re.sub(r"\[\[.*?\]\s*.*?\]|\[[^\]]+\]|【[^】]+】", " ", title)
    sides = sorted(compact(p) for p in re.split(r"\s*(?:vs\.?|:|대결)\s*", pair, flags=re.I))
    if len(sides) != 2 or not sides[0] or sides[0] == sides[1]:
        return
    indices = (map(int, event["rubbers"]) if "rubbers" in event else
               (g["index"] for g in event["draw"]))
    hits = [i for i in indices if event["matches"][i][1] == label and
            sorted(compact(p[0].split(" · ")[0]) for p in event["matches"][i][4]) == sides]
    if len(hits) == 1:
        return hits[0]


def attach(event, previous, candidates):
    # Re-identify even retained links on a reshuffled draw. Never overwrite
    # manual reviews, especially chapters of a multi-match broadcast.
    reserved = {ref.split("@")[0] for ref in event.get("reviewedReplays", {})}
    filled = {i for i, _ in event.get("reviewedReplays", {}).values()}
    found = []
    saved = {row["id"]:row for row in previous.get("clubReplays", [])}
    for vid, row in {**saved, **candidates}.items():
        if vid in reserved:
            continue
        index = identify(event, row["title"])
        if index is None or index in filled:
            continue
        filled.add(index)
        found.append(row)
        event.setdefault("reviewedReplays", {})[vid] = [index, row["title"]]
    if found:
        event["clubReplays"] = found
