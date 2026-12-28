"""Collect public SOOP carom lessons from all pages of each lesson search."""
import json
import re
import time
from datetime import datetime
from html import unescape
from urllib.parse import urlencode, urlsplit

import broadcasts
import collect as c
from lesson_history import atomic, relevant, packed
from lesson_quality import reason

QUERIES = ("당구 레슨", "당구 강좌", "3쿠션 레슨", "3구 레슨", "당구 시스템", "당구 기초", "당구 난구",
           "뒤돌리기", "앞돌리기", "옆돌리기", "제각돌리기", "비껴치기", "당구 당점", "당구 두께", "파이브앤하프",
           "당구레슨", "당구 강의", "당구 스트로크", "당구 빗겨치기", "당구 3쿠션", "당구 옆돌리기",
           "당구 기본기", "당구 초구", "당구 끌어치기", "3쿠션 연습", "당구교실", "당구 세워치기",
           "당구 브릿지", "당구 강습", "당구 뱅크샷", "당구 원포인트", "당구 포지션", "당구 난구풀이",
           "캐롬 레슨", "당구 시스템 강좌")
PREFIX = "window.HANDI_SOOP_LESSONS = "
FILE = c.ROOT / "soop-lessons.js"
TITLE_TERMS = ("레슨","강좌","강의","기초","치는","시스템","풀이","두께","당점","앞돌","뒤돌","옆돌",
               "제각돌","비껴치","파이브앤하프","스트로크","분리각","당구교실","강습","뱅크샷")
TEACH = re.compile("|".join(r"치는\s*법" if term=="치는" else re.escape(term) for term in TITLE_TERMS))
OTHER = re.compile(r"포켓볼|스누커|4구|사구|[49]볼|10볼|포켓당구|당구게임|당구왕게임|레슨\s*(문의|모집)")


def lesson(x, lower, upper):
    vid = str(x.get("title_no", ""))
    if not vid.isdecimal() or x.get("auth") != "OPEN_ALL" or x.get("grade") not in ("0", 0):
        return
    title = unescape(x.get("title") or "").strip()
    channel = unescape(x.get("user_nick") or "").strip()
    day = (x.get("reg_date") or "")[:10]
    if not lower <= day <= upper or not channel or OTHER.search(title) or not TEACH.search(title):
        return
    if x.get("vod_category_name") != "당구" and not re.search(r"당구|3쿠션|쓰리쿠션", title):
        return
    if not relevant(title, channel) and not re.search(r"당구.{0,6}(레슨|강습|강좌|기초)|(레슨|강습).{0,6}당구", title):
        return
    kind = x.get("file_type")
    if kind not in ("CATCH", "NORMAL", "REVIEW", "CLIP", "HIGHLIGHT"):
        return
    row = dict(id="soop:"+vid, title=title, channel=channel, published=day,
               format="short" if kind=="CATCH" else "long", caption="", remoteThumb=True,
               shots=c.tags(title,c.SHOTS), topics=c.tags(title,c.TOPICS))
    owner = x.get("user_id")
    if isinstance(owner, str) and re.fullmatch(r"[A-Za-z0-9_]+", owner):
        row["stationId"] = owner
    thumb = urlsplit(x.get("thumbnail_path") or x.get("mobile_thumbnail_path") or "")
    if thumb.hostname and thumb.hostname.endswith((".sooplive.com",".sooplive.co.kr",".afreecatv.com")):
        row["thumbnailUrl"] = thumb._replace(scheme="https").geturl()
    if str(x.get("vod_duration")).isdigit():
        row["seconds"] = int(x["vod_duration"]) // 1000
    if str(x.get("view_cnt")).isdigit():
        row["views"] = int(x["view_cnt"])
    if reason(row):
        return None
    return row


def search_result(query,page):
    params = urlencode(dict(m="vodSearch", v="3.0", szKeyword=query, nPageNo=page, nListCnt=100, szOrder="reg_date"))
    url = "https://sch.sooplive.com/api.php?" + params
    for attempt in range(3):
        try:
            result = json.loads(broadcasts.read(url))
            if result.get("RESULT") != 1 or not isinstance(result.get("DATA"),list):
                raise ValueError("unexpected search response")
            return result
        except (OSError, ValueError, broadcasts.subprocess.SubprocessError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def pages(query):
    page = 1
    seen = set()
    while True:
        result = search_result(query,page)
        rows = result["DATA"]
        ids = {str(x["title_no"]) for x in rows}
        if rows and not ids - seen:
            raise ValueError("repeated result page")
        seen.update(ids)
        yield rows
        if not result["HAS_MORE_LIST"]:
            return
        if not rows:
            raise ValueError("empty page with more results")
        page += 1
        time.sleep(.2)


def main():
    upper = datetime.now(c.KST).date()
    lower = upper.replace(year=upper.year-10, day=28 if (upper.month, upper.day)==(2,29) else upper.day)
    existing = json.loads(FILE.read_text("utf8").split("=",1)[1].strip().removesuffix(";")) if FILE.exists() else []
    records = {x["id"]:x for x in existing}
    errors = []
    import_sources = set()
    from concurrent.futures import ThreadPoolExecutor

    def collect_search(term, owner=None):
        found = {}
        channels = set()
        count = 0
        error = None
        try:
            for batch in pages(term):
                count += len(batch)
                for x in batch:
                    if owner and x.get("user_id") != owner:
                        continue
                    item = lesson(x, lower.isoformat(), upper.isoformat())
                    if item:
                        found[item["id"]] = item
                        if x.get("user_id"):
                            channels.add(x["user_id"])
        except (OSError, ValueError, KeyError, broadcasts.subprocess.SubprocessError) as exc:
            error = type(exc).__name__ + ": " + str(exc)[:130]
        print(term, count, len(found), error or "OK", flush=True)
        return term, found, channels, error

    # SOOP search can return other authors for a channel ID. Check ownership on every result.
    from soop_station import scan_lessons
    state_file = c.ROOT / "soop-lesson-stations.json"
    states = json.loads(state_file.read_text("utf8")) if state_file.exists() else {}
    def station(owner):
        found = {}
        def consume(x):
            item = lesson(x, lower.isoformat(), upper.isoformat())
            if item:
                found[item["id"]] = item
        try:
            scan_lessons(owner, states[owner], consume, lower.isoformat(), terms=TITLE_TERMS)
            return owner,found,None
        except (OSError,ValueError,KeyError,broadcasts.subprocess.SubprocessError) as exc:
            return owner,found,type(exc).__name__
    with ThreadPoolExecutor(max_workers=3) as pool:
        for term, found, channels, error in pool.map(collect_search, QUERIES):
            records.update(found)
            import_sources.update(channels)
            if error:
                errors.append(term)
        for term, found, _, error in pool.map(lambda owner: collect_search(owner, owner), sorted(import_sources)):
            records.update(found)
            if error:
                errors.append(term)
        for owner in import_sources:
            states.setdefault(owner,{})
        for owner,found,error in pool.map(station, sorted(states)):
            records.update(found)
            if error:
                errors.append(owner)
    # Preserve verified ownership when a later search omits the station ID.
    for prior in existing:
        if prior.get("stationId"):
            records[prior["id"]].setdefault("stationId", prior["stationId"])
    atomic(state_file, packed(states))
    atomic(FILE, PREFIX.encode() + packed(sorted(records.values(),key=lambda x:x["id"])) + b";\n")
    if errors:
        raise SystemExit("Unfinished searches: " + ", ".join(errors))


if __name__ == "__main__":
    main()
