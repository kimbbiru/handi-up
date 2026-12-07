"""Public match replays and active broadcasts from tournament sources."""
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlencode

from collect import KST, data_var, walk
from youtube_history_api import with_checkpoint

ROOT = Path(__file__).resolve().parent
CHANNELS = {
    "pbatv": ("UCuXTHFVxa6tPC_jmqwpyOUA", "PBA TV"),
    "TV-ou4mv": ("UCuTdkEtpwkyWKGtR2KtjJRg", "PBA LIVE"),
    "BilliardsTV_Official": ("UC4n_ME6BVRofHr4fVoBTdNg", "빌리어즈TV"),
    "당구tvbillizone": ("UCDoGmgLZBiCVGPSnfqcMkcA", "당구TV & Billizone"),
}
DISABILITY = "장애인당구대회"
SOOP = "https://billiards.sooplive.com"
EVENT_WORD = re.compile(r"챔피언십|챔피언쉽|선수권|체육대회|당구대회|3쿠션\s*대회|월드컵|팀리그|투어|장애인체전|서바이벌|Festival|그랑프리", re.I)
EXCLUDE = re.compile(r"기자회견|인터뷰|기자단|예고편|하이라이트 예고|개회식|폐회식|레슨|시상식|스누커|포켓볼|9볼|10볼|예술구", re.I)
MATCH = re.compile(r"\bvs\.?\s|결승|\d+강|예선|하이라이트|다시보기|경기|세트|준결|테이블|풀매치", re.I)
ID = re.compile(r"[A-Za-z0-9_-]{11}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(url):
    cmd = ["curl.exe" if os.name == "nt" else "curl", "-fsSL", "--compressed", "--max-time", "15",
           "-A", "Mozilla/5.0", "-H", "Accept-Language: ko-KR,ko;q=0.9", url]
    return subprocess.run(cmd, check=True, capture_output=True, timeout=18).stdout.decode("utf8")


def soop(endpoint):
    return json.loads(read(SOOP + "/api/" + endpoint))


def tidy(value):
    return " ".join(unescape(value).replace("#", "").split()).strip(" |·-[]")


def canonical(name, day):
    name = tidy(name).replace("챔피언쉽", "챔피언십")
    name = re.sub(r"(?i)\b(?:LPBA|PBA)(?:\s*[-·/&]\s*(?:LPBA|PBA))?@?\s*(월드\s*)?챔피언십",
                  lambda m: "PBA·LPBA "+("월드 " if m[1] else "")+"챔피언십", name)
    if "하림" in name and "PBA·LPBA 챔피언십" in name and re.search(r"2026|26-27",name):
        return "2026 하림 The미식 장인라면 PBA·LPBA 챔피언십"
    adaptive = re.search(r"제\d+회\s*전국장애인체육대회",name)
    if adaptive:
        return adaptive[0]+" 당구"
    # The round belongs to the match, so all rounds stay on the same shelf.
    name = re.sub(r"\s+(?:\d+(?:강|R|라운드)|준결승|결승)(?:전)?\s*$", "", name, flags=re.I)
    year = re.search(r"(?<!\d)(20\d{2})(?!\d)", name)
    if year:
        name = year[0] + " " + tidy(name[:year.start()] + " " + name[year.end():])
    elif day and not re.search(r"제?\d+회|\d{2}[-/]\d{2}", name):
        name = day[:4] + " " + name
    return " ".join(name.split())


@lru_cache(maxsize=1)
def calendar():
    raw = (ROOT / "briefing-data.js").read_text("utf-8-sig")
    return json.loads(raw.split("=", 1)[1].strip().removesuffix(";"))["calendar"]


def event_name(title, day, source, description=""):
    chunks = re.findall(r"[\[【〈《]([^\]】〉》]{3,140})[\]】〉》]", title)
    plain = re.sub(r"\[[^\]]*\]", "", title)
    for part in chunks + re.split(r"\s*[|｜]\s*", plain):
        part = tidy(part)
        if EVENT_WORD.search(part) and not re.search(r"\bvs\.?\s", part, re.I):
            if part not in map(tidy, chunks):
                part = re.split(r"\s+(?:남자|여자|남녀|단식|복식|결승|준결승|\d+강|예선|하이라이트)", part)[0]
                if not EVENT_WORD.search(part):
                    continue
            if len(part) < 95:
                return canonical(part, day)
    if source in ("PBA TV", "PBA LIVE") and day and MATCH.search(title):
        choices = {canonical(e["name"], day) for tour in ("PBA", "LPBA")
                   for e in calendar().get(tour, {}).get("items", [])
                   if e.get("start", "~") <= day <= e.get("end", "")}
        if len(choices) == 1:
            return choices.pop()
    for part in re.findall(r"\[([^\]\n]{4,85})\]", description[:700]):
        if EVENT_WORD.search(part) and not MATCH.search(part):
            return canonical(part, day)
    return ""


def leagues(event, title, owner):
    text = event + " " + title
    if re.search(r"장애인|장애인체전|전국장애", text):
        return ["장애인"]
    if "PBA" in text.upper():
        match_title = re.sub(r"\[[^\]]*\]", "", title).upper()
        if re.search(r"(?<!L)PBA", match_title) and "LPBA" not in match_title:
            return ["PBA"]
        if "LPBA" in match_title and not re.search(r"(?<!L)PBA", match_title):
            return ["LPBA"]
        if "LPBA" in title.upper() and not re.search(r"(?<!L)PBA",title,re.I):
            return ["LPBA"]
        if re.search(r"(?<!L)PBA",title,re.I) and "LPBA" not in title.upper():
            return ["PBA"]
        return [league for league, pattern in (("PBA", r"(?<!L)PBA"), ("LPBA", "LPBA")) if re.search(pattern, text, re.I)]
    if re.search(r"UMB|월드컵|세계.*선수권", text, re.I):
        return ["UMB"]
    if re.search(r"KBF|대한당구연맹|대한체육회장배|K-Billiards", text + " " + owner, re.I):
        return ["KBF"]
    return ["기타"]


def youtube_row(vid, title, owner, day="", description="", confirmed_stream=False):
    if not ID.fullmatch(vid) or EXCLUDE.search(title) or not (MATCH.search(title) or confirmed_stream and EVENT_WORD.search(title)):
        return None
    event = event_name(title, day, owner, description)
    if not event:
        return None
    return dict(id="yt:"+vid, title=unescape(title), event=event, leagues=leagues(event, title, owner),
                source=owner, date=day, url="https://www.youtube.com/watch?v="+vid,
                thumb="https://i.ytimg.com/vi/"+vid+"/mqdefault.jpg")


def yt_page(handle, tab, live_only=False):
    if handle == DISABILITY:
        args = {"search_query": DISABILITY, "hl": "ko"}
        if live_only:
            args["sp"] = "EgJAAQ=="
        url = "https://www.youtube.com/results?" + urlencode(args)
    else:
        url = "https://www.youtube.com/@" + quote(handle) + "/" + tab + "?hl=ko"
    tree = data_var(read(url), "ytInitialData")
    if "contents" not in tree:
        raise ValueError("public list unavailable")
    out = {}
    for obj in walk(tree["contents"]):
        if "lockupViewModel" in obj:
            item = obj["lockupViewModel"]
            vid = item.get("contentId", "")
            title = item.get("metadata", {}).get("lockupMetadataViewModel", {}).get("title", {}).get("content", "")
        elif "videoRenderer" in obj:
            item = obj["videoRenderer"]
            vid = item.get("videoId", "")
            title = "".join(x["text"] for x in item.get("title", {}).get("runs", []))
        else:
            continue
        if not ID.fullmatch(vid):
            continue
        styles = {str(n[k]) for n in walk(item) for k in ("badgeStyle", "style") if k in n and isinstance(n[k], str)}
        live = bool(styles & {"LIVE","BADGE_STYLE_TYPE_LIVE_NOW","THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"})
        upcoming = any("UPCOMING" in s for s in styles) or "upcomingEventData" in item
        timed = any(re.fullmatch(r"\d{1,3}:\d\d(?::\d\d)?", str(n.get("text", n.get("simpleText","")))) for n in walk(item))
        owner = CHANNELS[handle][1] if handle in CHANNELS else "".join(n["text"] for n in item.get("ownerText",{}).get("runs",[]))
        out[vid] = (title, owner or "YouTube", "live" if live else "replay" if timed and not upcoming else "pending")
    return out


def soop_live():
    rows = []
    for m in soop("match/live")["official_live_list"]:
        user, bid = str(m.get("live_id", "")), str(m.get("broad_no", ""))
        if m.get("match_status") not in ("PLAYING","PAUSED") or not bid.isdigit() or int(bid)<=0 or not re.fullmatch(r"[\w-]+",user):
            continue
        day = m["match_datetime"][:10]
        event = canonical(m["title_ko"], day)
        players = " vs ".join(p.get("name_ko") or p.get("name_en") or p.get("nick","") for p in m.get("player_list",[]))
        title = " · ".join(filter(None,[m.get("stage_name"), players, str(m.get("match_table_no",""))+"번 테이블"]))
        rows.append(dict(id="soop-live:"+bid, title=title, event=event, leagues=leagues(event,title,user),
                         source="SOOP", date=day, url=f"https://play.sooplive.com/{user}/{bid}",
                         thumb="https://liveimg.sooplive.com/m/"+bid))
    return rows


def soop_replays(game):
    rows = []
    schedule = {}
    if game.get("game_no"):
        try:
            matches = soop(f"game/{int(game['game_no'])}/matches")
            schedule = {str(m["replay_no"]): m for m in walk(matches)
                        if m.get("replay_no") and m.get("match_status") == "FINISHED"}
        except (OSError, ValueError, subprocess.SubprocessError):
            print("Match schedule unavailable:", game["game_no"], flush=True)
    for vod in soop("games/vod/"+str(game["playlist_idx"])+"?file_type=REVIEW&order=title_no"):
        title = vod["title_name"]
        if vod.get("file_type") != "REVIEW" or EXCLUDE.search(title):
            continue
        day = vod["reg_date"][:10]
        event = canonical(game["title_ko"], game["match_min_datetime"][:10])
        vid = str(int(vod["title_no"]))
        row = dict(id="soop:"+vid, title=title,event=event,leagues=leagues(event,title,vod.get("user_nick","")),
                   date=day,source="SOOP",url="https://vod.sooplive.com/player/"+vid,thumb=vod.get("thumb",""))
        match = schedule.get(vid, {})
        for field, value in (("publishedAt",vod.get("reg_date")), ("matchAt",match.get("match_datetime"))):
            if value and len(value) >= 16:
                stamp = datetime.fromisoformat(value)
                row[field] = (stamp if stamp.tzinfo else stamp.replace(tzinfo=KST)).isoformat()
        if match.get("stage_name"):
            row["stage"] = match["stage_name"]
        rows.append(row)
    return rows


@lru_cache(maxsize=12)
def recent_uploads(cid, slot):
    return api_request()("playlistItems", part="contentDetails",
                       playlistId="UU"+cid[2:], maxResults=12)


@lru_cache(maxsize=1)
def api_request():
    from collection_updates import load_state
    return with_checkpoint(os.environ["YOUTUBE_API_KEY"], load_state().get("official", {}))


@lru_cache(maxsize=15)
def live_candidates(handle, slot):
    return yt_page(handle, "streams", True)


def collect(mode, previous=None):
    live = mode == "live"
    previous = previous or {}
    rows = {} if live else {r["id"]:r for r in previous.get("items",[])}
    errors = []
    candidates = {}
    def attempt(label, fn, *args):
        try:
            return fn(*args)
        except Exception as exc:
            errors.append(label)
            print(label, type(exc).__name__, flush=True)
            return None

    tasks = [(h, "streams") for h in CHANNELS] + [(DISABILITY, "search")]
    if not live:
        tasks += [(h, "videos") for h in CHANNELS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [(h, pool.submit(attempt, h, live_candidates, h, int(time.time()//90)) if live
                 else pool.submit(attempt, h, yt_page, h, tab)) for h,tab in tasks]
        for h, future in jobs:
            for vid, item in (future.result() or {}).items():
                if h == DISABILITY and "장애" not in item[0]:
                    continue
                candidates.setdefault(vid,item)
    if live:
        for r in attempt("SOOP", soop_live) or []:
            rows[r["id"]] = r
    else:
        games = attempt("SOOP", soop, "games/titles") or {}
        titles = [g for g in games.get("title_list",[]) if g.get("playlist_idx") and not EXCLUDE.search(g["title_ko"])]
        # The newest tournaments change every hour. Rotate older source playlists too.
        older = titles[8:]
        offset = int(datetime.now().timestamp()//3600)*4
        batch = titles[:8] + [older[(offset+i)%len(older)] for i in range(min(4,len(older)))]
        legacy = {r["event"] for r in rows.values() if r["id"].startswith("soop:") and not r.get("publishedAt")}
        batch += [g for g in older if g not in batch and canonical(g["title_ko"],g["match_min_datetime"][:10]) in legacy][:12]
        with ThreadPoolExecutor(max_workers=3) as pool:
            for group in pool.map(lambda g: attempt("SOOP 다시보기", soop_replays, g), batch):
                for r in group or []:
                    rows[r["id"]] = {**rows.get(r["id"], {}), **r}
    target = "live" if live else "replay"
    for vid,(title,owner,status) in candidates.items():
        if status != target:
            continue
        day = datetime.now(KST).date().isoformat() if live else ""
        r = youtube_row(vid,title,owner,day,confirmed_stream=live)
        if r and (live or r["id"] not in rows):
            rows[r["id"]] = r

    key = os.environ.get("YOUTUBE_API_KEY")
    if key:
        # The latest public uploads also cover channels when their HTML lists are unavailable.
        for handle,(cid,owner) in CHANNELS.items():
            def uploads():
                if live:
                    return recent_uploads(cid, int(time.time()//600))
                return api_request()("playlistItems",part="contentDetails",playlistId="UU"+cid[2:],maxResults=50)
            for item in (attempt(handle+" 업로드", uploads) or {}).get("items",[]):
                candidates.setdefault(item["contentDetails"]["videoId"],("",owner,"pending"))
        if not live and DISABILITY in errors:
            def disability_search():
                return api_request()("search",part="snippet",type="video",q=DISABILITY,maxResults=35,order="relevance")
            for item in (attempt("장애인 대회 검색",disability_search) or {}).get("items",[]):
                if "장애" in item["snippet"]["title"]:
                    candidates.setdefault(item["id"]["videoId"],("",item["snippet"]["channelTitle"],"pending"))
        if live:
            for old in previous.get("items",[]):
                if old["id"].startswith("yt:"):
                    candidates.setdefault(old["id"][3:],("",old["source"],"pending"))
        else:
            legacy_ids = [r["id"][3:] for r in rows.values() if r["id"].startswith("yt:") and not r.get("publishedAt")]
            for vid in legacy_ids[:100]:
                candidates.setdefault(vid, ("", rows["yt:"+vid]["source"], "pending"))
        ids = [v for v,(_,_,s) in candidates.items() if not live or s!="replay"]
        for i in range(0,len(ids),50):
            def details():
                return api_request()("videos",part="snippet,liveStreamingDetails,contentDetails,status",id=",".join(ids[i:i+50]))
            data = attempt("YouTube 방송 상태",details)
            if data is None:
                break
            for v in ids[i:i+50]:
                rows.pop("yt:"+v,None)
            for item in data.get("items",[]):
                s = item["snippet"]
                if s.get("liveBroadcastContent") == "upcoming" or item["status"].get("privacyStatus")!="public":
                    continue
                stream = item.get("liveStreamingDetails",{})
                is_live = s.get("liveBroadcastContent")=="live" and not stream.get("actualEndTime")
                if is_live != live or (not live and stream and not stream.get("actualEndTime")):
                    continue
                stamp = stream.get("actualStartTime") or s["publishedAt"]
                day = datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(KST).date().isoformat()
                r = youtube_row(item["id"],s["title"],s["channelTitle"],day,s.get("description",""),bool(stream) or is_live)
                if r:
                    if not live:
                        r["publishedAt"] = s["publishedAt"]
                        if stream.get("actualStartTime"):
                            r["airedAt"] = stream["actualStartTime"]
                    rows[r["id"]] = r
    return {"checked":now(),"errors":sorted(set(errors)), "items":sorted(rows.values(),key=lambda r:(r["date"],r["event"],r["id"]),reverse=True)}
