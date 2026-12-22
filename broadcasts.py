"""Public match replays and active broadcasts from tournament sources."""
import json
import os
import re
import subprocess
import time
from xml.etree import ElementTree
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from html import unescape
from pathlib import Path
from urllib.parse import urlencode

from collect import KST, walk
from youtube_history_api import ApiError, duration, recent_playlist_pages, thumbnail_url, with_checkpoint

ROOT = Path(__file__).resolve().parent
CHANNELS = {
    "pbatv": ("UCuXTHFVxa6tPC_jmqwpyOUA", "PBA TV"),
    "TV-ou4mv": ("UCuTdkEtpwkyWKGtR2KtjJRg", "PBA LIVE"),
    "BilliardsTV_Official": ("UC4n_ME6BVRofHr4fVoBTdNg", "빌리어즈TV"),
    "당구tvbillizone": ("UCDoGmgLZBiCVGPSnfqcMkcA", "당구TV & Billizone"),
    "CUESCO": ("UCI7Yi-z3P_Ss9O6oRblsZrA", "CUESCO"),
    "Kozoom Carom": ("UCOwcct1FjXWzlvmQxaR4Y8Q", "Kozoom Carom"),
}
ARCHIVE_PAGES_PER_CHANNEL = 50
DISABILITY = "장애인당구대회"
SOOP = "https://billiards.sooplive.com"
TEAM_LEAGUE = re.compile(r"팀\s*리그|team[\s-]*league",re.I)
EVENT_WORD = re.compile(r"챔피언십|챔피언쉽|선수권|체육대회|당구대회|3쿠션\s*대회|월드컵|팀\s*리그|team[\s-]*league|world (?:cup|championships?)|투어|장애인체전|서바이벌|Festival|그랑프리", re.I)
EXCLUDE = re.compile(r"기자회견|인터뷰|기자단|예고편|하이라이트 예고|개회식|폐회식|레슨|시상식|스누커|포켓볼|9볼|10볼|예술구", re.I)
MATCH = re.compile(r"\bvs\.?\s|\b(?:semi[- ]?|quarter[- ]?)?finals?\b|결승|\d+강|예선|하이라이트|다시보기|경기|세트|준결|테이블|풀매치", re.I)
ID = re.compile(r"[A-Za-z0-9_-]{11}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(url):
    cmd = ["curl.exe" if os.name == "nt" else "curl", "-fsSL", "--compressed", "--max-time", "15",
           "-A", "Mozilla/5.0", "-H", "Accept-Language: ko-KR,ko;q=0.9", url]
    return subprocess.run(cmd, check=True, capture_output=True, timeout=18).stdout.decode("utf8")


def soop(endpoint):
    return json.loads(read(SOOP + "/api/" + endpoint))


def apply_billiboard(data, previous):
    """Rebuild the current table roster from the PBA broadcaster on each LIVE check."""
    prior = previous.get("billiboard") or {}
    epoch = int(datetime.fromisoformat(data["checked"]).timestamp())
    retired = {key: until for key, until in prior.get("retired", {}).items() if until > epoch}
    last = prior.get("checked") or previous.get("checked") or previous.get("tableLastSuccess")
    # A missing table and an explicit N are different observations. Keep the last
    # good observation per ID across partial responses and runner handoffs.
    pending = dict(prior.get("pending", {}))
    for number, key in prior.get("tables", {}).items():
        pending.setdefault(key, {"table": number, "lastLiveAt": last})
    try:
        listing = json.loads(read("https://code.billiboard.co.kr/gni/youtube/"))
        if not isinstance(listing, dict) or listing.get("result") != "success" or not isinstance(listing.get("channel"), list):
            raise ValueError("Unexpected Billiboard listing")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print("Billiboard:", type(exc).__name__, flush=True)
        data["errors"].append("빌리보드")
        data["billiboard"] = {**prior, "checked": None, "retired": retired, "pending": pending}
        data["items"] = [row for row in data["items"] if row["id"] not in retired]
        return

    day = datetime.fromisoformat(data["checked"]).astimezone(KST).date().isoformat()
    rows = {row["id"]: row for row in data["items"]}
    metadata = {row["id"]: row for row in [*data.get("candidates", []), *rows.values()]}
    previous_rows = {row["id"]: row for row in previous.get("items", []) if row.get("table")}
    ended = set(data["youtubeState"].get("endedStreams", []))
    tables = {}
    stopped = {}
    roster_ids = set(prior.get("tables", {}).values())
    observed = {}
    incomplete = not listing["channel"]
    conflicts = set()
    owners = {}
    for table in listing["channel"]:
        if not isinstance(table, dict):
            incomplete = True
            continue
        number = str(table.get("channelNumber", ""))
        flag = table.get("liveYN")
        match = re.fullmatch(r"https://(?:(?:www\.|m\.)?youtube\.com/(?:watch\?v=|live/|embed/)|youtu\.be/)([\w-]{11})(?:[?&][^\s]*)?",
                             str(table.get("liveUrl") or "").strip(), re.ASCII)
        if not number.isdecimal() or flag not in ("Y", "N") or not match:
            incomplete |= flag != "N"
            continue
        key = "yt:" + match[1]
        if number in observed or key in owners:
            conflicts.update((number, owners.get(key, number)))
        owners[key] = number
        observed[number] = (key, table)
    incomplete |= bool(conflicts)
    for number, (key, table) in observed.items():
        if number in conflicts:
            continue
        vid = key[3:]
        if key in rows or key in metadata and table["liveYN"] == "N":
            roster_ids.add(key)
        if table["liveYN"] == "N":
            if key in pending:
                stopped[key] = data["checked"]
                pending.pop(key)
                roster_ids.add(key)
            continue
        players = [str(table.get(field) or "").strip() for field in ("player1", "player2")]
        if not all(players) or vid in ended:
            incomplete = True
            continue
        # The same watch URL can cover successive matches on one table.
        def current_players(item):
            if not item or item.get("retryTitleAt"):
                return False
            title = re.sub(r"\s+", "", item.get("title", "")).casefold()
            return all(re.sub(r"\s+", "", player).casefold() in title for player in players)

        row = next((r for r in (metadata.get(key), previous_rows.get(key)) if current_players(r)), None)
        old = previous_rows.get(key) or {}
        retry = old.get("retryTitleAt", 0)
        if row is None and retry <= epoch:
            # A new broadcast can reach the official tables before the channel's Atom feed.
            try:
                embed = json.loads(read("https://www.youtube.com/oembed?" + urlencode({
                    "url": "https://www.youtube.com/watch?v=" + vid, "format": "json"})))
                if isinstance(embed, dict) and isinstance(embed.get("title"), str) and isinstance(embed.get("author_name"), str):
                    row = youtube_row(vid, embed["title"], embed["author_name"], day, confirmed_stream=True)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if not current_players(row):
            stage = str(table.get("round", ""))
            title = f"{number}번 테이블 · " + (f"{stage}강 · " if stage.isdecimal() and int(stage) > 1 else "") + " vs ".join(players)
            # Do not show a cached opponent if oEmbed has not caught up.
            # A confirmed game must survive a missing calendar or delayed oEmbed.
            # Do not copy stale players or infer a tournament from another table.
            context = row or metadata.get(key) or old
            fallback = youtube_row(vid, title, "PBA LIVE", day)
            if context.get("date") == day and context.get("event") and context.get("event") != "빌리보드 · 대회명 확인 중":
                fallback = {"event": context["event"], "leagues": context["leagues"]}
            row = {**(fallback or {"event": "빌리보드 · 대회명 확인 중", "leagues": ["기타"]}),
                   "id": key, "url": "https://www.youtube.com/watch?v=" + vid,
                   "title": title, "source": "빌리보드", "retryTitleAt": retry if retry > epoch else epoch + 120}
        tables[number] = key
        if any(other["id"].startswith("soop") and other["event"] == row["event"] and
               all(name.casefold() in other["title"].casefold() for name in players) for other in rows.values()):
            rows.pop(key, None)
        else:
            rows[key] = {**row, "date": day, "table": number, "thumb": row.get("thumb") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"}
    active = set(tables.values())
    for key in active:
        retired.pop(key, None)
        pending.pop(key, None)
    # A replacement URL supersedes the slot without proving the old stream ended.
    pending = {k: v for k, v in pending.items() if v["table"] not in tables}
    if pending or incomplete:
        data["errors"].append("빌리보드")
    # The video API can continue returning the old ID after a table switches URLs.
    for key in roster_ids - active - pending.keys():
        retired[key] = epoch + 3 * 3600
    for key in retired.keys() | pending.keys():
        rows.pop(key, None)
    # A missing URL is no longer eligible for LIVE, but is not evidence of an end.
    stops = {**prior.get("stopped", {}), **stopped}
    data["billiboard"] = {"checked": now() if not (pending or incomplete) else None,
                          "tables": tables, "pending": pending, "retired": retired,
                          "stopped": {k: v for k, v in stops.items() if k in retired}}
    data["items"] = sorted(rows.values(), key=lambda row: (row["date"], row["event"], row["id"]), reverse=True)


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


def replay_window(at, live=None):
    """Inclusive tournament dates in Korea, plus three hours for late uploads."""
    until = None
    schedules = calendar()
    for tour in ("PBA", "LPBA", "KBF", "UMB"):
        for event in schedules.get(tour, {}).get("items", []):
            if event.get("cancelledBy") or event.get("cancellationUrl"):
                continue
            try:
                start = datetime.strptime(event["start"], "%Y-%m-%d").replace(tzinfo=KST)
                end = datetime.strptime(event.get("end") or event["start"], "%Y-%m-%d").replace(tzinfo=KST)
            except (KeyError, TypeError, ValueError):
                continue
            stop = end + timedelta(days=1, hours=3)
            if start <= end and start <= at < stop and (until is None or stop > until):
                until = stop
    # A calendar can drop its last event before the final upload arrives.
    if live:
        try:
            checked = datetime.fromisoformat(live["checked"])
            if not until and timedelta(0) <= at-checked < timedelta(minutes=3) and any(
                    set(row.get("leagues", [])) & {"PBA","LPBA","PBA 팀리그","KBF","UMB"}
                    for row in live.get("items", []) if not row.get("endedAt")):
                until = at + timedelta(hours=3)
            carry = datetime.fromisoformat(live.get("replayUntil", ""))
            if at < carry <= at + timedelta(hours=3):
                until = max(until or at, carry)
        except (ValueError, KeyError, TypeError):
            pass
    return until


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
    # Some live titles place both players directly after the tournament and round.
    prefix = re.split(r"\s+(?:결승|준결승|\d+강|예선)(?:전)?\s+", plain, maxsplit=1)
    if len(prefix)==2 and EVENT_WORD.search(prefix[0]) and re.search(r"\bvs\.?\s",prefix[1],re.I):
        event = tidy(prefix[0])
        if 3 <= len(event) < 95 and not re.search(r"\bvs\.?\s",event,re.I):
            return canonical(event, day)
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
    if TEAM_LEAGUE.search(text) and re.search(r"(?<![a-z])PBA",text,re.I):
        return ["PBA 팀리그"]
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
    if re.search(r"UMB|월드컵|세계.*선수권|world (?:cup|championships?)", text, re.I):
        return ["UMB"]
    if re.search(r"KBF|대한당구연맹|대한체육회장배|K-Billiards", text + " " + owner, re.I):
        return ["KBF"]
    return ["기타"]


def youtube_row(vid, title, owner, day="", description="", confirmed_stream=False):
    if "kozoom" in owner.lower() and not re.search(r"(?:3|three)[ -]?cushions?|3[ -]?(?:bandes|bandas)|3쿠션", title, re.I):
        return None
    if not ID.fullmatch(vid) or EXCLUDE.search(title) or not (MATCH.search(title) or confirmed_stream and EVENT_WORD.search(title)):
        return None
    event = event_name(title, day, owner, description)
    if not event:
        return None
    return dict(id="yt:"+vid, title=unescape(title), event=event, leagues=leagues(event, title, owner),
                source=owner, date=day, url="https://www.youtube.com/watch?v="+vid,
                thumb="")


def recent_channel_matches(channel_id, owner, checked):
    atom = "{http://www.w3.org/2005/Atom}"
    yt = "{http://www.youtube.com/xml/schemas/2015}"
    feed = ElementTree.fromstring(read("https://www.youtube.com/feeds/videos.xml?channel_id=" + channel_id))
    if feed.tag != atom + "feed" or feed.findtext(yt + "channelId") not in (channel_id, channel_id[2:]):
        raise ValueError("Unexpected YouTube channel feed")
    rows = []
    for entry in feed.findall(atom + "entry"):
        if entry.findtext(yt + "channelId") != channel_id:
            continue
        published = entry.findtext(atom + "published", "")
        try:
            stamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
            age = (checked - stamp).total_seconds()
        except (TypeError, ValueError):
            continue
        if not 0 <= age < 86400:
            continue
        vid = entry.findtext(yt + "videoId", "")
        row = youtube_row(vid, entry.findtext(atom + "title", ""), owner, stamp.astimezone(KST).date().isoformat())
        if row:
            row.update(publishedAt=published, thumb=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
            rows.append(row)
    return rows


def live_fallback(data, previous):
    """Publish discovery links separately from confirmed live and replay records."""
    errors = set(data["errors"])
    delayed = bool(errors & (set(CHANNELS) | {"YouTube 방송 상태", "YouTube API 키 미설정", "대회 생중계 검색", "장애인 대회 검색"}))
    keyless = data.get("discovery") == "atom"
    if not delayed and not keyless:
        data["youtubeLastSuccess"] = data["checked"]
        return
    last = previous.get("youtubeLastSuccess") or previous.get("health", {}).get("success")
    if last:
        data["youtubeLastSuccess"] = last
    checked = datetime.fromisoformat(data["checked"])
    epoch = int(checked.timestamp())
    state = data["youtubeState"]
    cache = {k: v for k, v in previous.get("channelFeedCache", {}).items() if not keyless or v.get("checked") or v.get("failed")}
    def refresh(channel):
        cid, owner = channel
        prior = cache.get(cid, {})
        if prior.get("next", 0) > epoch:
            return cid, prior
        try:
            rows = recent_channel_matches(cid, owner, checked)
            return cid, {"next": epoch + 300, "rows": rows, "checked": data["checked"]}
        except (OSError, ValueError, ElementTree.ParseError, subprocess.SubprocessError) as exc:
            print("Channel feed", owner, type(exc).__name__, flush=True)
            return cid, {**prior, "next": epoch + 120, "rows": prior.get("rows", []), "failed": True}
    with ThreadPoolExecutor(max_workers=3) as pool:
        data["channelFeedCache"] = dict(pool.map(refresh, CHANNELS.values()))
    if keyless:
        if any(feed.get("failed") for feed in data["channelFeedCache"].values()):
            data["errors"].append("YouTube 채널 피드")
        else:
            data["youtubeLastSuccess"] = min(channel["checked"] for channel in data["channelFeedCache"].values())
    excluded = {row["id"] for row in data["items"]} | {"yt:" + vid for vid in state.get("endedStreams", [])}
    candidates = {}
    for channel in data["channelFeedCache"].values():
        for row in channel["rows"]:
            age = (checked - datetime.fromisoformat(row["publishedAt"].replace("Z", "+00:00"))).total_seconds()
            if 0 <= age < 86400 and row["id"] not in excluded:
                candidates[row["id"]] = row
    pending = set(state.get("pendingLive", []))
    last_live = {r["id"]: {**r, "lastLiveAt": previous["checked"]} for r in previous.get("items", []) if r["id"].startswith("yt:")}
    for row in [*previous.get("candidates", []), *last_live.values()]:
        vid = row["id"]
        if not vid.startswith("yt:") or vid in excluded or not (vid[3:] in pending or "YouTube API 키 미설정" in errors):
            continue
        confirmed = row.get("lastLiveAt")
        if confirmed and (checked - datetime.fromisoformat(confirmed)).total_seconds() < 86400:
            candidates[vid] = {**row, "lastLiveAt": confirmed}
    data["candidates"] = sorted(candidates.values(), key=lambda row: row.get("lastLiveAt") or row["publishedAt"], reverse=True)


def keyless_live(previous):
    """Use public feeds and optionally supplement them with read-only OAuth."""
    data = {"checked": now(), "discovery": "atom", "items": [], "errors": [], "youtubeState": {}}
    try:
        data["items"] = list(soop_live())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print("SOOP:", type(exc).__name__, flush=True)
        data["errors"].append("SOOP")
    live_fallback(data, previous)
    apply_billiboard(data, previous)
    board = data["billiboard"]
    active = set(board.get("tables", {}).values()) | set(board["pending"])
    data["candidates"] = [r for r in data["candidates"] if r["id"] not in active and r["id"] not in board["retired"]]
    from youtube_readonly import supplement_live
    supplement_live(data,previous)
    data["tableLastSuccess"] = board.get("checked") or previous.get("tableLastSuccess") or previous.get("billiboard", {}).get("checked")
    return data


def soop_live():
    listing = soop("match/live")
    rows = []
    official_ids = {str(m.get("broad_no")) for m in listing["official_live_list"]}
    for m in listing["official_live_list"]:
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
    # PBA also broadcasts from its official station without a structured match row.
    for channel in listing.get("billiard_live_list", []):
        bid = str(channel.get("broad_no", ""))
        if channel.get("user_id") != "pba01" or not re.fullmatch(r"[1-9][0-9]*", bid) or bid in official_ids:
            continue
        if channel.get("is_password") != "N" or channel.get("broad_pwd") or str(channel.get("broad_grade")) != "0":
            continue
        title = unescape(channel.get("broad_title") or "").strip()
        parts = re.split(r"\bLIVE\b", title, maxsplit=1, flags=re.I)
        if len(parts) != 2 or not MATCH.search(parts[1]) or EXCLUDE.search(title) or re.search(r"재방|다시보기|하이라이트|녹화|replay|rerun", title, re.I):
            continue
        day = (channel.get("broad_start") or "")[:10]
        event = event_name(parts[0], day, "PBA")
        if not event:
            continue
        rows.append(dict(id="soop-live:"+bid, title=parts[1].strip(), event=event, leagues=leagues(event,title,"PBA"),
                         source="SOOP", date=day, url="https://play.sooplive.com/pba01/"+bid,
                         thumb="https://liveimg.sooplive.com/m/"+bid))
        official_ids.add(bid)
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
        row["metricsChecked"]=now()
        millis=vod.get("total_file_duration")
        if str(millis).isdigit() and int(millis)>0:
            row["seconds"]=max(1,int(millis)//1000)
        views=vod.get("read_cnt")
        if str(views).isdigit():
            row["views"]=int(views)
        match = schedule.get(vid, {})
        for field, value in (("publishedAt",vod.get("reg_date")), ("matchAt",match.get("match_datetime"))):
            if value and len(value) >= 16:
                stamp = datetime.fromisoformat(value)
                row[field] = (stamp if stamp.tzinfo else stamp.replace(tzinfo=KST)).isoformat()
        if match.get("stage_name"):
            row["stage"] = match["stage_name"]
        rows.append(row)
    return rows


def match_ids(request, live, state, attempt):
    # Persist the discovery cache across the hourly Actions runner handoff.
    now_seconds = int(time.time())
    candidates = set()
    def discover(name, interval, endpoint, **params):
        cache = state.get(name, {})
        if now_seconds >= cache.get("next", 0):
            data = attempt(name, lambda: request(endpoint, **params))
            if data is not None:
                items = data.get("items", [])
                ids = [i["contentDetails"]["videoId"] if endpoint == "playlistItems" else i["id"]["videoId"] for i in items]
                cache = state[name] = {"ids": ids, "next": now_seconds + interval}
        candidates.update(cache.get("ids", []))
    for handle, (cid, _) in CHANNELS.items():
        playlist = "UU" + cid[2:]
        if live:
            interval = 120 if handle in ("pbatv", "TV-ou4mv", "BilliardsTV_Official") else 600
            discover(handle, interval, "playlistItems", part="contentDetails", playlistId=playlist, maxResults=12)
            continue
        cache = state.setdefault(handle, {})
        head = cache.setdefault("recent", {})
        history = cache.setdefault("history", {})
        if now_seconds >= cache.get("next", 0) or "scan" in head or not head:
            def recent():
                last = cache.get("next")
                previous = datetime.fromtimestamp(last - 3600, KST).isoformat() if last else None
                for items in recent_playlist_pages(request, playlist, head, datetime.now(KST), previous, history=history):
                    candidates.update(item["contentDetails"]["videoId"] for item in items)
                if "scan" not in head and head.get("checked"):
                    cache["next"] = now_seconds + 3600
            attempt(handle, recent)
        # Each archive run advances unfinished sources independently of the latest-upload cache.
        if not history.get("done") and not state.get("pendingDetails"):
            def older():
                for _ in range(ARCHIVE_PAGES_PER_CHANNEL):
                    try:
                        data = request("playlistItems", part="contentDetails", playlistId=playlist,
                                       pageToken=history.get("token"), maxResults=50)
                    except ApiError as exc:
                        if str(exc) == "invalidPageToken" and history.get("token"):
                            history.pop("token")
                            return
                        raise
                    candidates.update(item["contentDetails"]["videoId"] for item in data.get("items", []))
                    token = data.get("nextPageToken")
                    history.update(token=token, done=not token)
                    if not token:
                        return
            attempt(handle+" 과거 영상", older)
    if live:
        discover("대회 생중계 검색", 4*3600, "search", part="id", type="video", eventType="live",
                 q="당구|billiards|3쿠션", maxResults=50)
    discover("장애인 대회 검색", 6*3600, "search", part="id", type="video", q=DISABILITY,
             order="date", eventType="live" if live else "", maxResults=35)
    return candidates


def next_upcoming_check(stream, now_seconds):
    try:
        start = int(datetime.fromisoformat(stream["scheduledStartTime"].replace("Z", "+00:00")).timestamp())
    except (KeyError, ValueError):
        return now_seconds + 30
    # Watch closely near the advertised start. Check for schedule changes even when far away.
    return now_seconds + max(30, min(300, start - now_seconds - 120))


# An Atom upload, a missed poll or a Billiboard stop is not proof of an archived stream.
# Only accept publisher-labelled recordings. Require a new, distinct upload for table streams.
RECORDED = re.compile(r"다시\s*보기|하이라이트|풀\s*(?:영상|경기|매치)|경기\s*영상|승부치기\s*(?:영상|모음)|\b(?:replay|highlights?|full\s+match)\b", re.I)
RESERVED = re.compile(r"생중계|예정|생방송|실시간|예고|공개\s*예정|예약|#(?:shorts?|쇼츠)|\b(?:live|upcoming|premiere|streaming)\b",re.I)


def protected_ids(feed):
    board = feed.get("billiboard", {})
    return (set(board.get("tables", {}).values()) | set(board.get("pending", {})) |
            set(board.get("stopped", {})) | set(board.get("retired", {})) |
            {x["id"] for x in feed.get("items", []) if x["id"].startswith("yt:")})


def recorded_uploads(candidates, feed):
    protected = protected_ids(feed)
    for row in candidates:
        key = row.get("id","")
        title = row.get("title","")
        if (not key.startswith("yt:") or not ID.fullmatch(key[3:]) or key in protected or
                row.get("url") != "https://www.youtube.com/watch?v="+key[3:] or
                not row.get("publishedAt") or row.get("table") or row.get("lastLiveAt") or
                not RECORDED.search(title) or RESERVED.search(title) or EXCLUDE.search(title)):
            continue
        yield {**row, "replayEvidence":"publisher-labelled-upload"}


def public_replays(feed, checked, *, full=False):
    # Reuse the existing LIVE feed for the quarter-hour job. A full scan also
    # checks entries older than the LIVE discovery horizon, independently of LIVE.
    candidates = list(feed.get("candidates", []))
    errors = []
    if full:
        from public_lessons import fetch
        for cid, owner in CHANNELS.values():
            try:
                entries = fetch(cid,checked)
            except (OSError, ValueError, ElementTree.ParseError) as exc:
                errors.append("YouTube 채널 피드")
                if getattr(exc, "code", None) in (403,429) or len(errors) >= 3:
                    break
                continue
            for e in entries:
                if "short" in e["forms"]:
                    continue
                row = youtube_row(e["id"],e["title"],owner,e["published"])
                if row:
                    row.update(publishedAt=e["publishedAt"], thumb=f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg")
                    if e["views"] is not None:
                        row.update(views=e["views"],metricsChecked=now())
                    candidates.append(row)
            time.sleep(1)
    else:
        errors.extend(e for e in feed.get("errors",[]) if e!="SOOP")
    found = {r["id"]:r for r in recorded_uploads(candidates, feed)}
    return found, sorted(set(errors))


def collect(mode, previous=None, live_feed=None, *, recent=None, replay_ids=None, public_only=False):
    live = mode in ("live", "recent")
    if mode == "recent" and (replay_ids is None or recent is None):
        raise ValueError("Missing replay candidates")
    previous = previous or {}
    rows = {} if live else {r["id"]:r for r in previous.get("items",[])}
    active_ids = {r["id"] for r in (live_feed or {}).get("items", []) if r["id"].startswith("yt:")}
    live_state = (live_feed or {}).get("youtubeState", {})
    awaiting_ids = set(live_state.get("awaitingEnd", {})) | set(live_state.get("upcomingChecks", {}))
    for vid in active_ids | {"yt:"+vid for vid in awaiting_ids}:
        rows.pop(vid, None)
    for row in rows.values():
        title = row.get("title","")
        if TEAM_LEAGUE.search(row["event"]+" "+title) and leagues(row["event"],title,row.get("source","")) == ["PBA 팀리그"]:
            row["leagues"] = ["PBA 팀리그"]
    errors = []
    def attempt(label, fn, *args):
        try:
            return fn(*args)
        except Exception as exc:
            errors.append(label)
            print(label, type(exc).__name__, flush=True)
            return None

    if live:
        for r in (() if mode == "recent" else attempt("SOOP", soop_live) or []):
            rows[r["id"]] = r
    else:
        games = attempt("SOOP", soop, "games/titles") or {}
        titles = [g for g in games.get("title_list",[]) if g.get("playlist_idx") and not EXCLUDE.search(g["title_ko"])]
        # The newest tournaments change every hour. Rotate older source playlists too.
        older = titles[8:]
        offset = int(datetime.now().timestamp()//3600)*4
        batch = titles[:8] + [older[(offset+i)%len(older)] for i in range(min(4,len(older)))]
        checked_playlists = dict(previous.get("soopPlaylists", {}))
        batch += [g for g in older if g not in batch and str(g["playlist_idx"]) not in checked_playlists]
        legacy = {r["event"] for r in rows.values() if r["id"].startswith("soop:") and
                  (not r.get("publishedAt") or not r.get("metricsChecked"))}
        batch += [g for g in older if g not in batch and canonical(g["title_ko"],g["match_min_datetime"][:10]) in legacy][:24]
        with ThreadPoolExecutor(max_workers=3) as pool:
            groups = pool.map(lambda g: attempt("SOOP 다시보기", soop_replays, g), batch)
            for game, group in zip(batch, groups):
                if group is not None:
                    checked_playlists[str(game["playlist_idx"])] = len(group)
                for r in group or []:
                    rows[r["id"]] = {**rows.get(r["id"], {}), **r}
    state = previous.get("youtubeState", {})
    if public_only:
        if mode != "archive":
            raise ValueError("Use keyless_live or public_replays for other modes")
        feed = live_feed or {}
        current, warnings = public_replays(feed, datetime.now(timezone.utc), full=True)
        for key, row in current.items():
            rows.setdefault(key, row)
        return dict(checked=now(), soopPlaylists=checked_playlists, youtubeState=state,
                    discovery="atom", errors=sorted(set(errors + warnings)),
                    items=sorted(rows.values(),key=lambda r:(r["date"],r["event"],r["id"]),reverse=True))
    if live:
        previous_live = {r["id"][3:] for r in previous.get("items", []) if r["id"].startswith("yt:")}
        # YouTube can clear the live flag before it supplies actualEndTime.
        # Recheck those IDs even if they disappear from channel discovery.
        state = {**state, "awaitingEnd":dict(state.get("awaitingEnd", {})), "endedStreams":list(state.get("endedStreams", []))}
        awaiting_end = state["awaitingEnd"]
        checked_day = datetime.now(timezone.utc).date()
        for vid, since in list(awaiting_end.items()):
            if (checked_day - datetime.fromisoformat(since).date()).days > 7:
                del awaiting_end[vid]
        for vid in previous_live:
            awaiting_end.setdefault(vid, checked_day.isoformat())
    channel_ids = {cid for cid, _ in CHANNELS.values()}
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        errors.append("YouTube API 키 미설정")
    else:
        request = with_checkpoint(key, state)
        ids = set(replay_ids) if mode == "recent" else match_ids(request, live, state, attempt)
        if live:
            now_seconds = int(time.time())
            upcoming = state["upcomingChecks"] = dict(state.get("upcomingChecks", {}))
            quiet = state["quietUntil"] = {vid: until for vid, until in state.get("quietUntil", {}).items()
                                           if vid in ids and until > now_seconds}
            ids.difference_update(quiet)
            ids.update(upcoming)
            ids.difference_update(vid for vid, due in upcoming.items() if due > now_seconds)
            ids.update(awaiting_end)
            ids.update(state.get("pendingLive", []))
        else:
            ids.update(r["id"][3:] for r in rows.values() if r["id"].startswith("yt:") and
                       (not r.get("publishedAt") or r.get("airedAt") and not r.get("endedAt")))
            # Backfill legacy cards once, and rotate older view counts on later hourly runs.
            oldest=sorted((r for r in rows.values() if r["id"].startswith("yt:")),
                          key=lambda r:(r.get("metricsChecked",""),r["id"]))
            ids.update(r["id"][3:] for r in oldest if not r.get("metricsChecked"))
            ids.update(r["id"][3:] for r in oldest[:250])
            if live_feed:
                ids.update(vid[3:] for vid in active_ids)
                ids.update(awaiting_ids)
                ids.update(k[3:] for k in live_feed.get("billiboard", {}).get("retired", {}) if k.startswith("yt:") and not rows.get(k, {}).get("endedAt"))
                ids.update(v for v in live_feed.get("youtubeState",{}).get("endedStreams",[])
                           if not rows.get("yt:"+v,{}).get("endedAt"))
            ids.update(state.get("pendingDetails", []))
        ids = sorted(ids)
        for i in range(0,len(ids),50):
            def details():
                if live:
                    # Reuse this status lookup, without additional YouTube requests.
                    parts = "snippet,liveStreamingDetails,status"
                    fields = "id,snippet(title,description,channelId,channelTitle,publishedAt,liveBroadcastContent,thumbnails),status/privacyStatus,liveStreamingDetails(scheduledStartTime,actualStartTime,actualEndTime)"
                    if recent is not None:
                        parts += ",contentDetails,statistics"
                        fields += ",contentDetails/duration,statistics/viewCount"
                    return request("videos", part=parts, id=",".join(ids[i:i+50]), fields=f"items({fields})")
                return request("videos",part="snippet,liveStreamingDetails,contentDetails,status,statistics",id=",".join(ids[i:i+50]))
            data = attempt("YouTube 방송 상태",details)
            if data is None:
                state["pendingLive" if live else "pendingDetails"] = ids[i:]
                break
            if live:
                # A successful lookup omits deleted or inaccessible IDs.
                watched = upcoming.keys() & set(ids[i:i+50])
                for v in watched:
                    upcoming.pop(v)
            for v in ids[i:i+50]:
                rows.pop("yt:"+v,None)
                if live and recent is not None:
                    recent["yt:"+v] = None  # Omitted/private, upcoming or still live unless verified below.
            for item in data.get("items",[]):
                s = item["snippet"]
                if item["status"].get("privacyStatus")!="public":
                    continue
                if s.get("channelId") not in channel_ids and "장애" not in s["title"]:
                    continue
                stream = item.get("liveStreamingDetails",{})
                if s.get("liveBroadcastContent") == "upcoming":
                    if live and not stream.get("actualEndTime"):
                        upcoming[item["id"]] = next_upcoming_check(stream, now_seconds)
                    continue
                is_live = s.get("liveBroadcastContent")=="live" and not stream.get("actualEndTime")
                if live and is_live:
                    awaiting_end.pop(item["id"], None)
                if live and item["id"] in watched and stream.get("actualStartTime") and not is_live:
                    awaiting_end.setdefault(item["id"], checked_day.isoformat())
                if live and stream.get("actualEndTime") and (item["id"] in awaiting_end or item["id"] in watched):
                    awaiting_end.pop(item["id"], None)
                    ended = state.setdefault("endedStreams",[])
                    if item["id"] not in ended:
                        ended.append(item["id"])
                        del ended[:-200]
                if live and not is_live and item["id"] not in awaiting_end:
                    quiet[item["id"]] = now_seconds + (3600 if stream.get("actualEndTime") else 120)
                known_stream = stream or item["id"] in awaiting_ids or ("yt:"+item["id"]) in active_ids
                if live and recent is not None:
                    known_stream = known_stream or item["id"] in awaiting_end or item["id"] in state.get("endedStreams", [])
                if is_live and not live:
                    continue
                if not is_live and ((live and recent is None) or (known_stream and not stream.get("actualEndTime"))):
                    continue
                stamp = stream.get("actualStartTime") or s["publishedAt"]
                day = datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(KST).date().isoformat()
                r = youtube_row(item["id"],s["title"],s["channelTitle"],day,s.get("description",""),bool(stream) or is_live)
                if r:
                    r["thumb"] = thumbnail_url(s)
                    if not is_live:
                        r["metricsChecked"]=now()
                        seconds=duration(item.get("contentDetails",{}).get("duration",""))
                        if seconds:
                            r["seconds"]=seconds
                        views=item.get("statistics",{}).get("viewCount")
                        if str(views).isdigit():
                            r["views"]=int(views)
                        r["publishedAt"] = s["publishedAt"]
                        if stream.get("actualStartTime"):
                            r["airedAt"] = stream["actualStartTime"]
                        if stream.get("actualEndTime"):
                            r["endedAt"] = stream["actualEndTime"]
                        if live:
                            if seconds and s.get("liveBroadcastContent") == "none":
                                recent[r["id"]] = r
                            continue
                    rows[r["id"]] = r
        else:
            state.pop("pendingLive" if live else "pendingDetails", None)
    return {**({} if live else {"soopPlaylists":checked_playlists}), "checked":now(),"youtubeState":state,"errors":sorted(set(errors)), "items":sorted(rows.values(),key=lambda r:(r["date"],r["event"],r["id"]),reverse=True)}
