"""Collect public YouTube lesson metadata. Run from any directory using Python 3.11+."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "archive.js"
PREFIX = "window.HANDI_ARCHIVE = "
KST = timezone(timedelta(hours=9))
ID = re.compile(r"[\w-]{11}", re.ASCII)
SHOTS = {
    "뒤돌리기": r"뒤돌|뒤돌려|우라(?:마와시)?", "앞돌리기": r"앞돌|오마시",
    "옆돌리기": r"옆돌|제각돌|하코마시", "빗겨치기": r"빗겨|비껴",
    "세워치기": r"세워치", "걸어치기": r"걸어치", "뱅크샷": r"뱅크|뱅킹샷|뱅쿠",
    "횡단샷": r"횡단", "더블레일": r"더블레일", "더블쿠션": r"더블쿠션",
    "되돌리기": r"되돌리기", "리버스": r"리버스|역회전", "비껴돌리기": r"비껴돌",
}
TOPICS = {
    "두께": r"두께|얇게|두껍|두텁|절반두께", "당점": r"당점|[0-9한두세]팁",
    "키스 피하기": r"키스", "회전": r"무회전|역회전|회전량|회전력|(?<!대)회전",
    "스트로크": r"스트로크|스트록|스트록크", "격자시스템": r"격자", "시스템": r"시스템|시스탬|파이브앤하프",
    "초구": r"초구|첫구", "기본기": r"기초|기본|입문|초보", "대회전": r"대회전",
    "짧은각": r"짧은각|짧게", "긴각": r"긴각|길게", "속도": r"속도|스피드|힘조절",
    "끌어치기": r"끌어치|끌어치는|끌어치기", "밀어치기": r"밀어치|밀어치는",
    "자세": r"자세|브리지|브릿지|그립", "분리각": r"분리각", "포지션": r"포지션|포지셔닝",
    "쿠션에 붙은 공": r"쿠션에붙|쿠션붙", "볼시스템": r"볼시스템", "40시스템": r"40시스템",
    "연습법": r"연습|훈련", "보정": r"보정", "난구": r"난구", "공략법": r"공략|배치풀이",
}
EXCLUDED = re.compile(r"하이라이트|highlights?|결승전|준결승|[0-9]+강전|예선전|풀경기|풀영상중계|라이브중계|실시간중계|경기영상|대회영상|득점모음|베스트샷|하이런모음|vs\.?|포켓볼|스누커|모아치기|4구전용|사구전용",re.I)
TEACH = re.compile(r"레슨|강좌|강의|강습|공략|연습|훈련|원리|방법|기준|계산|요령|비법|기초|기본|패턴|시스템|치는법|피하는법|당구교실|당구팁|초보|타법|하는법|치려면|치세요|당구박사|실전팁|배우|꿀팁|해결|비결|팁수|피하기|피하는")
QUERIES = ("3쿠션 당구 레슨 앞돌리기 뒤돌리기", "3쿠션 당구 강좌 두께 당점 옆돌리기", "3쿠션 당구 시스템 뱅크샷 레슨", "3쿠션 당구 레슨 쇼츠")
cooldown = threading.Event()
retry_at = None

def fetch(url,redirect_only=False):
    global retry_at
    if cooldown.is_set(): raise RuntimeError("Source rate limit; retry on a later run")
    req = urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Accept-Language":"ko-KR,ko;q=0.9,en;q=0.6"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req,timeout=20) as response:
                return response.geturl() if redirect_only else response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                from email.utils import parsedate_to_datetime
                raw = exc.headers.get("Retry-After","")
                try: retry_at = (datetime.now(KST)+timedelta(seconds=int(raw))).isoformat()
                except ValueError:
                    try: retry_at = parsedate_to_datetime(raw).astimezone(KST).isoformat()
                    except (ValueError,TypeError): retry_at = (datetime.now(KST)+timedelta(hours=1)).isoformat()
                cooldown.set()
            raise
        except OSError:
            if attempt: raise
            time.sleep(1.5)

def data_var(html,name):
    match = re.search(r"(?:var\s+)?"+name+r"\s*=\s*",html)
    if not match: raise ValueError("Missing public page metadata: "+name)
    return json.JSONDecoder().raw_decode(html[match.end():])[0]

def walk(data):
    if isinstance(data,dict):
        yield data
        for value in data.values(): yield from walk(value)
    elif isinstance(data,list):
        for value in data: yield from walk(value)

def search(query,start,end):
    q = query+" after:"+(start-timedelta(days=1)).isoformat()+" before:"+(end+timedelta(days=1)).isoformat()
    args = urllib.parse.urlencode({"search_query":q,"hl":"ko","gl":"KR"})
    data = data_var(fetch("https://www.youtube.com/results?"+args).decode(),"ytInitialData")
    if "contents" not in data: raise ValueError("Search results unavailable")
    found = {}
    for obj in walk(data.get("contents")):
        if "videoRenderer" in obj:
            row = obj["videoRenderer"]
            title = "".join(r["text"] for r in row.get("title",{}).get("runs",[]))
            if row.get("videoId") and not EXCLUDED.search(title.replace(" ","")): found[row["videoId"]] = True
        elif "shortsLockupViewModel" in obj:
            for sub in walk(obj["shortsLockupViewModel"]):
                if "reelWatchEndpoint" in sub:
                    key = sub["reelWatchEndpoint"].get("videoId")
                    if key: found[key] = True
    return list(found)

def channel_feed(channel,start,end):
    xml = ET.fromstring(fetch("https://www.youtube.com/feeds/videos.xml?channel_id="+channel))
    if not xml.tag.endswith("}feed"): raise ValueError("Invalid channel feed")
    result = []
    for entry in xml.findall("{http://www.w3.org/2005/Atom}entry"):
        stamp = entry.findtext("{http://www.w3.org/2005/Atom}published")
        key = entry.findtext("{http://www.youtube.com/xml/schemas/2015}videoId")
        if key and stamp and start <= datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(KST).date() <= end:
            result.append(key)
    return result

def tags(text, rules):
    compact = re.sub(r"\s+","",text)
    return [label for label,pattern in rules.items() if re.search(pattern,compact,re.I)]

def plausible(title,channel):
    clean = re.sub(r"\s+","",title).lower()
    # A channel signature mentioning both games does not establish the lesson's subject.
    clean = re.sub(r"[|/]당구강좌4구&3쿠션.*$","",clean)
    if EXCLUDED.search(clean) or re.search(r"4구|사구",clean) and not re.search(r"3쿠션|쓰리쿠션",clean): return False
    specific = tags(clean,SHOTS)
    context = specific or re.search(r"3쿠션|쓰리쿠션|3구|대대|three.?cushion",clean,re.I)
    if not context and "3쿠션" in channel and tags(clean,TOPICS): context = True
    return bool(context and (TEACH.search(clean) or (specific and tags(clean,TOPICS))))

def public_stats(player, key):
    details = player.get("videoDetails", {})
    if details.get("videoId") != key:
        return {}
    result = {}
    for source, field in (("viewCount", "views"), ("lengthSeconds", "seconds")):
        value = str(details.get(source, ""))
        if re.fullmatch(r"[0-9]+", value) and (field == "views" or int(value) > 0):
            result[field] = int(value)
    return result

def refresh_stats(records, limit):
    if not records or cooldown.is_set():
        return
    checked = datetime.now(KST).isoformat(timespec="seconds")
    candidates = sorted(records.values(), key=lambda item: (item.get("statsAttempt", ""), item["id"]))[:limit]
    def read(item):
        key = item["id"]
        html = fetch("https://www.youtube.com/watch?v="+key+"&hl=ko").decode()
        return public_stats(data_var(html, "ytInitialPlayerResponse"), key)
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {pool.submit(read, item): item for item in candidates}
        for job in as_completed(tasks):
            item = tasks[job]
            if not cooldown.is_set():
                item["statsAttempt"] = checked
            try:
                stats = job.result()
            except (ValueError, OSError, RuntimeError):
                continue
            item.update(stats)
            if "views" in stats:
                item["viewsChecked"] = checked

def inspect_video(key,start,end,baseline):
    if not ID.fullmatch(key): return None
    html = fetch("https://www.youtube.com/watch?v="+key+"&hl=ko").decode()
    p = data_var(html,"ytInitialPlayerResponse")
    d = p.get("videoDetails",{})
    micro = p.get("microformat",{}).get("playerMicroformatRenderer",{})
    if p.get("playabilityStatus",{}).get("status") not in ("OK","LIVE_STREAM_OFFLINE"):
        if p.get("playabilityStatus",{}).get("status") in ("UNPLAYABLE","ERROR"): return None
        raise ValueError("Cannot verify video "+key)
    if d.get("videoId") != key or not micro.get("publishDate"): raise ValueError("Missing date/ID")
    stamp = micro["publishDate"]
    posted = datetime.fromisoformat(stamp).astimezone(KST).date() if "T" in stamp else date.fromisoformat(stamp)
    if not start <= posted <= end: return None
    title,channel = d["title"],d["author"]
    if not baseline and not plausible(title,channel): return None
    seconds = int(d.get("lengthSeconds") or 0)
    if not seconds: return None
    form = "long"
    if baseline: form = baseline["format"]
    elif seconds <= 180:
        path = urllib.parse.urlparse(fetch("https://www.youtube.com/shorts/"+key,redirect_only=True))
        if path.path == "/shorts/"+key: form = "short"
        elif path.path != "/watch" or urllib.parse.parse_qs(path.query).get("v") != [key]: raise ValueError("Unknown format")
    shots,topics = tags(title,SHOTS),tags(title,TOPICS)
    if not shots and not topics: topics = ["종합 레슨"]
    return dict(id=key,title=title,channel=channel,channelId=d["channelId"],format=form,
                published=posted.isoformat(),shots=shots,topics=topics,caption="",**public_stats(p,key))

def enrich(item,base):
    key = item["id"]
    if base:
        item["tagReview"] = "manual"
        for field in ("shots","topics","caption"): item[field] = base[field]
        return
    folder = ROOT/"thumbs"
    folder.mkdir(exist_ok=True)
    target = folder/(key+".jpg")
    if not target.exists():
        blob = fetch("https://i.ytimg.com/vi/"+key+"/hqdefault.jpg")
        if not blob.startswith(b"\xff\xd8"): raise ValueError("Invalid thumbnail")
        target.write_bytes(blob)
    if shutil.which("tesseract"):
        result = subprocess.run(["tesseract",str(target),"stdout","-l","kor+eng","--psm","11"],capture_output=True,timeout=25)
        if not result.returncode:
            # Only record matched billiards terms. Arbitrary OCR text is too noisy to show as a caption.
            words = result.stdout.decode("utf-8","replace")
            use_ocr(item,words)

def use_ocr(item,words):
    item["tagReview"] = "ocr" if words.strip() else "title"
    for field,rules in (("shots",SHOTS),("topics",TOPICS)):
        item[field] = list(dict.fromkeys(item[field]+tags(words,rules)))
    if len(item["topics"])>1 and "종합 레슨" in item["topics"]: item["topics"].remove("종합 레슨")

def windows_ocr(records):
    keys = [k for k,r in records.items() if not r.get("tagReview") and (ROOT/"thumbs"/(k+".jpg")).is_file()]
    if os.name != "nt" or not keys: return
    try:
        result = subprocess.run(["node",str(ROOT/"thumbnail-text.cjs")],input="\n".join(keys).encode(),
                                capture_output=True,timeout=max(90,len(keys)*4))
        for line in result.stdout.decode("utf-8-sig","replace").splitlines():
            row = json.loads(line)
            use_ocr(records[row["id"]],row["text"])
        print("Thumbnail OCR",sum(bool(records[k].get("tagReview")) for k in keys),"/",len(keys),flush=True)
    except (ValueError,OSError,subprocess.TimeoutExpired) as exc:
        print("Thumbnail OCR unavailable:",str(exc)[:100],flush=True)

def load_snapshot():
    if not OUTPUT.exists(): return {"lessons":[]}
    return json.loads(OUTPUT.read_text(encoding="utf-8").removeprefix(PREFIX).rstrip().removesuffix(";"))

def collect(history,asof):
    snapshot = load_snapshot()
    previous = {i["id"]:i for i in snapshot["lessons"]}
    base = json.loads((ROOT/"lessons.js").read_text(encoding="utf-8-sig").split("=",1)[1].strip().removesuffix(";"))
    seed = {i["id"]:i for i in base}
    oldest = date(2016,12,7)
    last = snapshot.get("lastSuccess")
    watermark = snapshot.get("discoveredThrough") or last or snapshot.get("checked")
    start = oldest if history else max(oldest,date.fromisoformat(watermark[:10])-timedelta(days=2) if watermark else asof-timedelta(days=7))
    spans = []
    cursor = start
    while cursor <= asof:
        stop = min(asof,date(cursor.year,12,31)) if history else min(asof,cursor+timedelta(days=6))
        spans.append((cursor,stop));cursor = stop+timedelta(days=1)
    if snapshot.get("retryAt") and datetime.fromisoformat(snapshot["retryAt"]) > datetime.now(KST):
        print("Waiting for upstream Retry-After",snapshot["retryAt"]); return 2
    pending = snapshot.get("pending",{})
    candidates = set(seed)-previous.keys()
    errors = []
    channels = sorted({i["channelId"] for i in previous.values() if i.get("channelId")})
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = {pool.submit(search,q,a,b):q+" "+str(a) for a,b in spans for q in QUERIES}
        if not history:
            tasks.update({pool.submit(channel_feed,c,start,asof):c for c in channels})
        for job in as_completed(tasks):
            try: candidates.update(job.result())
            except Exception as exc: errors.append(tasks[job]+" "+str(exc)[:90])
    print("Candidates",len(candidates),"source errors",len(errors),flush=True)
    discovered_through = watermark if errors else asof.isoformat()
    candidates -= previous.keys()
    recent = sorted(candidates)
    backlog = sorted(pending.keys()-candidates-previous.keys())
    # Keep time for historical verification on every run while prioritizing new uploads.
    batch = recent+backlog if history else recent[:48]+backlog[:24]
    for key in recent: pending.setdefault(key,start.isoformat())
    records = dict(previous)
    new = []
    def verify(key):
        lower = date.fromisoformat(pending[key]) if key in pending else start
        row = inspect_video(key,oldest if key in seed else lower,asof,seed.get(key))
        if row: enrich(row,seed.get(key))
        return row
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {pool.submit(verify,k):k for k in batch}
        for idx,job in enumerate(as_completed(tasks),1):
            try:
                item = job.result()
                if item:
                    records[item["id"]] = item
                    if item["id"] not in seed: new.append(item["id"])
                pending.pop(tasks[job],None)
            except Exception as exc:
                errors.append(tasks[job]+" "+str(exc)[:90])
                pending.setdefault(tasks[job],start.isoformat())
            if idx%100==0: print("Verified",idx,"/",len(tasks),"accepted",len(records),flush=True)
    for key in seed.keys() & records.keys(): records[key]["tagReview"]="manual"
    windows_ocr(records)
    refresh_stats(records, 50)
    now = datetime.now(KST).isoformat(timespec="seconds")
    out = {"checked":now,"lastSuccess":last if errors else now,"added":len(new),"mode":"history" if history else "recent",
           "errors":errors,"pending":pending,"retryAt":retry_at,"discoveredThrough":discovered_through,
           "lessons":sorted(records.values(),key=lambda i:(i["published"],i["id"]),reverse=True)}
    with tempfile.NamedTemporaryFile("w",dir=ROOT,encoding="utf-8",delete=False) as tmp:
        tmp.write(PREFIX+json.dumps(out,ensure_ascii=False,separators=(",",":"))+";\n")
    os.replace(tmp.name,OUTPUT)
    print("Total",len(records),"new",len(new),"errors",len(errors),flush=True)
    if errors: print("\n".join(errors[:12]))
    return 2 if errors else 0

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--history",action="store_true")
    cli.add_argument("--as-of",type=date.fromisoformat,default=datetime.now(KST).date())
    args = cli.parse_args()
    sys.exit(collect(args.history,args.as_of))
