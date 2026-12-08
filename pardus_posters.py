"""Read public Naver board images. Cache only tournament facts for an image digest."""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

CACHE = Path(__file__).with_name("pardus-poster-cache.json")
VERSION = 4
MAX_BYTES = 12_000_000
DATE = re.compile(r'(?<!\d)(?:(\d{2}|\d{4})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일|(?<!\d)(20\d{2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{1,2})(?!\d)')
HELD = r'(?:대회|경기|개최)\s*(?:일시|일자|날짜|일정|기간|일)|^(?:일시|일정)'
CLOSE = r'(?:참가)?(?:신청|접수)\s*(?:기간|기한|마감(?:일|시간)?)|(?:신청|접수).{0,12}까지|^(?:참가)?(?:신청|접수)[:：].*(?:까지|[~～])'
MONEY = r'(팀당|1인당|인당|개인당)?\s*(\d{1,3}(?:,\d{3})+|\d{1,7})\s*(만원|원)'

def public_image(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname in {"cafeptthumb-phinf.pstatic.net","cafefiles.pstatic.net"} and not p.username and p.port in (None,443)

def calendar_date(match, posted):
    year, month, day = match.groups()[:3] if match[2] else match.groups()[3:]
    years = [int(year) if len(year)==4 else 2000+int(year)] if year else range(posted.year-1,posted.year+2)
    valid = []
    for y in years:
        try:
            value = date(y,int(month),int(day))
        except ValueError:
            continue
        if posted-timedelta(days=60) <= value <= posted+timedelta(days=330):
            valid.append(value)
    return min(valid,key=lambda value:abs((value-posted).days)).isoformat() if valid else None

def extract(text,posted):
    lines = [re.sub(r'\s+',' ',s).strip(' \t|★◆#@:') for s in unicodedata.normalize("NFKC",text).splitlines() if s.strip()]
    candidates = {}
    def add(key,value):
        if value is not None: candidates.setdefault(key,set()).add(value)
    for n,line in enumerate(lines):
        compact = line.replace(" ","")
        prev = lines[n-1].replace(" ","") if n else ""
        # A label on its own can introduce the following line, not a different column several lines away.
        context = (prev+" " if re.fullmatch(r'(?:대회일시|개최일|일시|참가접수마감일|접수마감|신청마감|참가비|대회장소|장소|주최|주관)[:：]?',prev) else "") + line
        label = context.replace(" ","")
        # Retain organization names only when an explicit host/operator label precedes them.
        for match in re.finditer(r'(주최|주관)[:：·|/-]*([가-힣]{2,20}?(?:체육회|당구연맹|당구협회|캐롬연합회|당구시니어회))',label):
            add("posterOrganizer" if match[1]=="주최" else "posterOperator", match[2])
        dates = list(DATE.finditer(context))
        if dates and not re.search(r'대진표|추첨|입금|개회식|시상|공지일|발표',label):
            closing = re.search(CLOSE,label)
            held = re.search(HELD,label) or re.search(r'(?:\([월화수목금토일](?:요일)?\)|[월화수목금토일]요일).{0,12}(?:오전|오후|저녁|[AP]M|\d시|\d{1,2}:\d{2})',context,re.I)
            has_end = re.search(r'마감|기한|까지|[~～]',label)
            if closing and has_end and not re.search(r'취소|환불|팀원변경',label) and (len(dates)==1 or re.search(r'[~～]',context)):
                cutoff=calendar_date(dates[-1],posted)
                add("entryUntil",cutoff)
                clock=re.search(r'(오전|오후)?\s*(\d{1,2})(?::(\d{2})|시(?:\s*(\d{1,2})분)?)\s*(?:까지|마감|$)',context[dates[-1].end():])
                if clock and cutoff:
                    h=int(clock[2]);m=int(clock[3] or clock[4] or 0)
                    if clock[1] and 1<=h<=12:h=h%12+(12 if clock[1]=="오후" else 0)
                    if h==24 and m==0:
                        midnight=date.fromisoformat(cutoff)+timedelta(days=1)
                        add("entryDeadline",f"{midnight}T00:00:00+09:00")
                    elif h<24 and m<60:add("entryDeadline",f"{cutoff}T{h:02}:{m:02}:00+09:00")
            elif held and not re.search(r'마감|신청|접수|까지',label):
                start=calendar_date(dates[0],posted)
                if len(dates)==1 and start:
                    tail=context[dates[0].end():]
                    end=re.search(r'^\s*(?:\([월화수목금토일]\))?\s*[~～-]\s*(\d{1,2})(?:일|\s*\([월화수목금토일]\))',tail)
                    if end:
                        try: last=date.fromisoformat(start).replace(day=int(end[1])).isoformat()
                        except ValueError:continue
                        if last<start:continue
                        add("end",last)
                    add("start",start)
                elif len(dates)==2 and re.search(r'[~～]',context[dates[0].end():dates[1].start()]):
                    end=calendar_date(dates[1],posted)
                    if start and end and start<=end:add("start",start);add("end",end)
        fee = re.search(r'참\s*가\s*비\s*[:：]?\s*'+MONEY,context)
        if fee and not re.search(r'(?:학생|여성|할인|구분|/|\d+\s*원).*\d+\s*(?:만)?원',context[fee.start():]):
            amount=int(fee[2].replace(",",""))*(10000 if fee[3]=="만원" else 1)
            add("fee",f"{amount:,}원"+(f" ({fee[1]})" if fee[1] else ""))
        venue = re.search(r'(?:대\s*회\s*)?장\s*소\s*[:：]?\s*([가-힣A-Za-z0-9][가-힣A-Za-z0-9 ·-]{1,35}?(?:당구장|당구클럽|캐롬클럽|빌리어드클럽|당구카페))',context)
        if venue: add("place",venue[1].strip())
        if re.search(r'참가자격|참가대상|출전자격|개인핸디|개인최저핸디|합산핸디|팀합산',label):
            for prefix,match in (("team",r'(?:팀합산(?:핸디)?|합산핸디)'),("individual",r'(?:개인(?:최저)?핸디|참가자격|출전자격)')):
                for m in re.finditer(match+r'[:：]?(\d{1,3})점(이상|이하)',label):
                    if 1<=int(m[1])<=150:add(prefix+("Min" if m[2]=="이상" else "Max"),int(m[1]))
    return {k:next(iter(v)) for k,v in candidates.items() if len(v)==1}

def recognize(blob):
    from PIL import Image,ImageOps
    with Image.open(io.BytesIO(blob)) as image:
        if image.width*image.height>22_000_000 or image.format not in {"JPEG","PNG","WEBP","GIF"}: return []
        gray=ImageOps.grayscale(ImageOps.exif_transpose(image))
        scale=min(2,2400/max(gray.size))
        gray=ImageOps.autocontrast(gray.resize((max(1,round(gray.width*scale)),max(1,round(gray.height*scale)))))
    results=[]
    if shutil.which("tesseract"):
        png=io.BytesIO();gray.save(png,"PNG")
        for mode in ("6","11"):
            completed=subprocess.run(["tesseract","stdin","stdout","-l","kor+eng","--psm",mode],
                                     input=png.getvalue(),capture_output=True,timeout=45,check=True)
            results.append(completed.stdout.decode("utf8","replace"))
    else:
        from tesserocr import PyTessBaseAPI
        with PyTessBaseAPI(path=os.environ["TESSDATA_PREFIX"],lang="kor+eng") as api:
            for mode in (6,11):
                api.SetPageSegMode(mode);api.SetImage(gray);results.append(api.GetUTF8Text())
    return results

class PosterReader:
    def __init__(self):
        self.cache=json.loads(CACHE.read_text("utf8")) if CACHE.exists() else {}
        self.urls={}
        self.digests={}
        self.failures=0

    def read(self,url,posted):
        if not url or not public_image(url):return {}
        memo=(url,posted.isoformat())
        if memo in self.urls:return self.urls[memo]
        try:
            with urlopen(Request(url,headers={"User-Agent":"HandiUp/1.0"}),timeout=12) as r:
                if not public_image(r.geturl()):return {}
                blob=r.read(MAX_BYTES+1)
            if len(blob)>MAX_BYTES:return {}
            digest=hashlib.sha256(blob).hexdigest()
            self.digests[url]=digest
            # Yearless dates depend on the publication year, including reposts.
            key=digest+"|"+posted.isoformat()
            cached=self.cache.get(digest) or self.cache.get(key,{})
            if cached.get("reviewed") or cached.get("version")==VERSION:
                result=cached["facts"]
            else:
                readings=[extract(s,posted) for s in recognize(blob)]
                result={k:v for k,v in readings[0].items() if len(readings)==2 and readings[1].get(k)==v} if readings else {}
                self.cache[key]={"version":VERSION,"facts":result}
            self.urls[memo]=result
            return result
        except (OSError,ValueError,RuntimeError,ImportError,KeyError,subprocess.SubprocessError):
            self.failures+=1
            return {}

    def finish(self):
        cutoff=(date.today()-timedelta(days=120)).isoformat()
        self.cache={k:v for k,v in self.cache.items() if v.get("reviewed") or k.rsplit("|",1)[-1]>=cutoff}
        tmp=CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cache,ensure_ascii=False,sort_keys=True,indent=1)+"\n","utf8")
        tmp.replace(CACHE)
        print(f"Public poster images checked: {len(self.urls)}, OCR or download failures: {self.failures}")
