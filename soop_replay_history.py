"""Backfill public match VODs on the organizers' SOOP channels."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import time
from html import unescape
import re
from urllib.parse import urlsplit

import broadcasts as b
from soop_lessons import search_result
from soop_station import station_page

OWNERS = ("kpcsports", "pba01", "kbfsports", *(f"kbfsports{i}" for i in range(1,11)),
          *(f"afbilliards{i}" for i in range(1,6)))
OTHER = re.compile(r"포켓|스누커|예술구|잉글리시빌리어드|[49]볼|10볼|pool|snooker|artistic", re.I)


def bracketed_event(title,day):
    """KBF places the event after a nested discipline label and the players before it."""
    match = re.search(r"\[\s*\[[^]\[]+\]\s*([^]\[]+)\]\s*$",title)
    if not match:
        return ""
    event = re.split(r"\s+(?:일반부|선수부|동호인부|남자|여자|개인전|단체전|예선|본선|결승|준결승|\d+강)\b",match[1])[0]
    return b.canonical(event,day) if b.EVENT_WORD.search(event) else ""


def replay(item, owner):
    if item.get("user_id") != owner or item.get("auth") != "OPEN_ALL" or item.get("grade") not in ("0",0):
        return
    if item.get("file_type") not in ("REVIEW","NORMAL","HIGHLIGHT") or not str(item.get("title_no","")).isdigit():
        return
    raw = unescape(item.get("title") or "").strip()
    day = (item.get("reg_date") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", day) or OTHER.search(raw) or b.EXCLUDE.search(raw):
        return
    carom = re.search(r"3.?쿠션|쓰리쿠션|3.?cushion|캐롬|PBA|UMB",raw,re.I)
    if not carom and not (owner=="kpcsports" and "당구" in raw):
        return
    if not (b.MATCH.search(raw) or owner=="kpcsports" and "체육대회" in raw):
        return
    clean = re.sub(r"\[(?:전문선수|생활체육)[^\]]{0,25}\]", "", raw)
    clean = re.split(r"\s+LIVE\b", clean, flags=re.I)[0] if "PBA" in clean.upper() else clean
    evt = bracketed_event(raw,day) or b.event_name(clean,day,item.get("user_nick",""))
    if not evt and owner=="kpcsports":
        match = re.search(r"(제\s*\d+회\s*전국장애인체육대회)",raw)
        if match:
            evt = b.canonical(match[0],day)
    if not evt:
        return
    if owner.startswith("kbfsports"):
        evt = re.split(r"\s+(?:일반부|선수부|동호인부|남자|여자|개인전|단체전|예선|본선|결승|준결승|\d+강)\b",evt)[0]
    vid = str(item["title_no"])
    leagues=b.leagues(evt,raw,"KBF" if owner.startswith("kbfsports") else owner)
    row=dict(id="soop:"+vid,title=raw,event=evt,leagues=leagues,date=day,source="SOOP",
             url="https://vod.sooplive.com/player/"+vid,metricsChecked=b.now())
    thumb=urlsplit(item.get("thumbnail_path") or "")
    if thumb.hostname and thumb.hostname.endswith((".sooplive.com",".afreecatv.com",".sooplive.co.kr")):
        row["thumb"]=thumb._replace(scheme="https").geturl()
    if not str(item.get("vod_duration")).isdigit() or int(item["vod_duration"])<1000:
        return
    row["seconds"]=int(item["vod_duration"])//1000
    if str(item.get("view_cnt")).isdigit():
        row["views"]=int(item["view_cnt"])
    row["publishedAt"]=datetime.fromisoformat(item["reg_date"]).replace(tzinfo=b.KST).isoformat()
    return row


def collect(previous, rows):
    sources = [key for owner in OWNERS for key in (owner, "station:"+owner)]
    progress = {key:dict(previous.get(key, {})) for key in sources}
    for row in rows.values():
        if row.get("source") == "SOOP" and "KBF" in row.get("leagues",[]):
            event = bracketed_event(row["title"],row["date"])
            if event:
                row["event"] = event
    errors = []
    def scan(key):
        native = key.startswith("station:")
        owner = key.removeprefix("station:")
        state = progress[key]
        if state.get("done"):
            if time.time() < state.get("nextReview",0):
                return []
            state.update(page=1,done=False,last=[])
            state["stopAt"] = state.get("head", [])
            if time.time() >= state.get("fullReview",0):
                state["stopAt"] = []
        page = state.get("page",1)
        found = []
        for _ in range(5):
            try:
                result = station_page(owner,page) if native else search_result(owner,page)
                items = result["DATA"]
                marker = tuple(str(item["title_no"]) for item in items[:3])
                if (items and list(marker)==state.get("last")) or (not items and result["HAS_MORE_LIST"]):
                    raise ValueError("search pagination stalled")
                for item in items:
                    row = replay(item,owner)
                    if row:
                        found.append(row)
                if page == 1:
                    state["newHead"] = list(marker)
                reached_head = bool(set(state.get("stopAt",[])) & {str(item["title_no"]) for item in items})
                page += 1
                state.update(page=page,last=list(marker),done=reached_head or not result["HAS_MORE_LIST"])
                if state["done"]:
                    state.update(head=state.get("newHead",[]),nextReview=int(time.time())+3600)
                    if not state.get("stopAt"):
                        state["fullReview"]=int(time.time())+7*86400
                    if not native and int(result.get("TOTAL_CNT",0))>=10000:
                        state["capped"]=True
                    break
            except (OSError,ValueError,KeyError,b.subprocess.SubprocessError) as exc:
                print(owner,page,type(exc).__name__,flush=True)
                errors.append("SOOP 채널 "+owner)
                break
        return found
    with ThreadPoolExecutor(max_workers=3) as pool:
        for group in pool.map(scan, sources):
            for row in group:
                rows.setdefault(row["id"],row)
    return progress,errors
