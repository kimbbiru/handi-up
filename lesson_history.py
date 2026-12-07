"""Backfill public lesson links. Checkpoint discovery and verified metadata independently."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
import gzip
import json
import os
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import collect as c

STATE=c.ROOT/"history-state.json.gz"
LIBRARY=c.ROOT/"history.js"
PREFIX="window.HANDI_HISTORY = "
QUERIES=("당구 3쿠션 레슨","3쿠션 뒤돌리기 앞돌리기","3쿠션 당점 두께 시스템","3쿠션 쇼츠 레슨","three cushion billiards lesson",
         "당구 옆돌리기 제각돌리기","당구 뱅크샷 비껴치기","3쿠션 분리각 스트로크","3구 난구 풀이","3 cushion billiards systems",
         "billard trois bandes leçon","billar tres bandas sistemas","hướng dẫn bida 3 băng","スリークッション レッスン")
INSTRUCTION=re.compile(r"레슨|강좌|강의|팁|공식|시스템|당구교실|연습|훈련|배우|공략|이렇게|쳐보|쳐야|치는법|치면|공부|원리|계산|기준|알아|모르면|공략|해결|마스터|실수|기초|초보|비밀|노하우|패턴|방법|간단|설명|정리|기술|비결|루트|포인트|lesson|tutorial|training|drill|technique|system",re.I)
SPECIFIC=re.compile(r"3\s*쿠션|쓰리쿠션|3구|3\s*cushion|three[ -]?cushion|carambol[ae]|뒤돌|앞돌|옆돌|제각돌|비껴|빗겨|뱅크샷|대회전|리버스|파이브앤하프|더블쿠션|되돌리기",re.I)
LESSON_CHANNEL=re.compile(r"당구|3쿠션|3cushion|캐롬|carom|billiard|양빵|빌리어",re.I)

def relevant(title,channel):
    clean=re.sub(r"\s+","",title)
    if c.EXCLUDED.search(clean) or re.search(r"당구큐판매|중고큐|당구장매매|큐추천|포켓볼|[49]ball|straightpool|snooker",clean,re.I):return False
    if re.search(r"4구|사구",clean) and not re.search(r"3쿠션|쓰리쿠션",clean):return False
    if re.search(r"trois.?bandes|tres.?bandas|bida.?3.?băng|スリークッション",title,re.I):
        return bool(re.search(r"leçon|système|entraînement|cours|sistema|lecci[oó]n|ejercicio|técnica|hướng dẫn|kỹ thuật|bài tập|レッスン|練習|解説",title,re.I))
    shot=c.tags(title,c.SHOTS)
    context=SPECIFIC.search(clean) or (LESSON_CHANNEL.search(channel) and (shot or c.tags(title,c.TOPICS)))
    return bool(c.plausible(title,channel) or context and (INSTRUCTION.search(title) or shot and LESSON_CHANNEL.search(channel)))

def atomic(path,blob):
    tmp=path.with_suffix(".writing")
    tmp.write_bytes(blob);os.replace(tmp,path)

def packed(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode("utf8")

def request(url,payload=None):
    if c.cooldown.is_set():raise RuntimeError("Source cooldown")
    headers={"User-Agent":"Mozilla/5.0","Accept-Language":"ko-KR,ko;q=0.9,en;q=0.6","Accept-Encoding":"gzip"}
    if payload is not None:headers["Content-Type"]="application/json"
    try:
        with urlopen(Request(url,data=packed(payload) if payload is not None else None,headers=headers),timeout=20) as r:
            blob=r.read()
            return (gzip.decompress(blob) if r.headers.get("Content-Encoding")=="gzip" else blob).decode("utf8")
    except HTTPError as e:
        if e.code==429:
            from email.utils import parsedate_to_datetime
            raw=e.headers.get("Retry-After","")
            try:until=datetime.now(c.KST)+timedelta(seconds=int(raw))
            except ValueError:
                try:until=parsedate_to_datetime(raw).astimezone(c.KST)
                except (ValueError,TypeError):until=datetime.now(c.KST)+timedelta(hours=1)
            c.retry_at=until.isoformat();c.cooldown.set()
        raise

def items(tree,channel):
    for obj in c.walk(tree):
        if "lockupViewModel" in obj:
            r=obj["lockupViewModel"];meta=r.get("metadata",{}).get("lockupMetadataViewModel",{})
            key=r.get("contentId","");title=meta.get("title",{}).get("content","")
        elif "shortsLockupViewModel" in obj:
            r=obj["shortsLockupViewModel"];key=next((x["reelWatchEndpoint"].get("videoId","") for x in c.walk(r) if "reelWatchEndpoint" in x),"")
            title=r.get("overlayMetadata",{}).get("primaryText",{}).get("content","") or r.get("accessibilityText","").split(", 조회수")[0]
        elif "videoRenderer" in obj:
            r=obj["videoRenderer"];key=r.get("videoId","");title="".join(x.get("text","") for x in r.get("title",{}).get("runs",[]))
        else:continue
        if c.ID.fullmatch(key) and title and relevant(title,channel):yield key

def enumerate_scope(url,tab,channel):
    html=request(url);initial=c.data_var(html,"ytInitialData");tree=initial.get("contents")
    if tree is None:raise ValueError("Public list unavailable")
    api="search"
    if tab:
        tabs=[o["tabRenderer"] for o in c.walk(tree) if "tabRenderer" in o]
        target=next((t for t in tabs if t.get("selected")),None)
        if not target:raise ValueError("Channel tabs unavailable")
        if not target.get("endpoint",{}).get("commandMetadata",{}).get("webCommandMetadata",{}).get("url","").rstrip("/").endswith("/"+tab):
            if not any(t.get("title","").lower() in (("shorts","쇼츠") if tab=="shorts" else ("동영상","videos")) for t in tabs):return
            raise ValueError("Requested tab unavailable")
        tree=target.get("content",{});api="browse"
    pattern=re.search(r'"INNERTUBE_CONTEXT"\s*:\s*',html)
    client=json.JSONDecoder().raw_decode(html[pattern.end():])[0]["client"] if pattern else None
    seen=set()
    while True:
        yield list(dict.fromkeys(items(tree,channel)))
        endpoints=[o["continuationItemRenderer"].get("continuationEndpoint",{}) for o in c.walk(tree) if "continuationItemRenderer"in o]
        token=next((e["continuationCommand"]["token"] for e in reversed(endpoints) if e.get("continuationCommand",{}).get("token")),None)
        if not token:return
        if token in seen or not client:raise ValueError("Incomplete pagination")
        seen.add(token)
        response=json.loads(request("https://www.youtube.com/youtubei/v1/"+api+"?prettyPrint=false",{"context":{"client":client},"continuation":token}))
        actions=response.get("onResponseReceivedActions") or response.get("onResponseReceivedCommands") or []
        sections=[o["appendContinuationItemsAction"]["continuationItems"] for o in c.walk(actions) if "appendContinuationItemsAction"in o]
        if not sections:raise ValueError("No continuation page")
        tree=sections

def verify(key,form,lower,upper):
    html=request("https://www.youtube.com/watch?"+urlencode({"v":key,"hl":"ko"}))
    p=c.data_var(html,"ytInitialPlayerResponse");d=p.get("videoDetails",{})
    micro=p.get("microformat",{}).get("playerMicroformatRenderer",{})
    if d.get("videoId")!=key or not micro.get("publishDate"):
        status=p.get("playabilityStatus",{}).get("status")
        if status in ("ERROR","UNPLAYABLE"):return None
        raise ValueError("No public metadata: "+str(status))
    title=d["title"];channel=d["author"];stamp=micro["publishDate"]
    day=datetime.fromisoformat(stamp).astimezone(c.KST).date() if "T" in stamp else date.fromisoformat(stamp)
    if not lower<=day<=upper or not relevant(title,channel) or d.get("isLiveContent"):return None
    stats=c.public_stats(p,key)
    if not stats.get("seconds"):raise ValueError("Length unavailable")
    if form not in ("short","long"):
        form="long"
        if stats["seconds"]<=180:
            path=c.urllib.parse.urlparse(c.fetch("https://www.youtube.com/shorts/"+key,redirect_only=True))
            if path.path=="/shorts/"+key:form="short"
            elif path.path!="/watch" or c.urllib.parse.parse_qs(path.query).get("v")!=[key]:raise ValueError("Format unavailable")
    shots=c.tags(title,c.SHOTS);topics=c.tags(title,c.TOPICS)
    if not shots and not topics:topics=["종합 레슨"]
    return dict(id=key,title=title,channel=channel,channelId=d["channelId"],format=form,published=day.isoformat(),
                shots=shots,topics=topics,caption="",tagReview="title",remoteThumb=True,**stats)

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--scopes",type=int,default=4);cli.add_argument("--videos",type=int,default=120)
    cli.add_argument("--workers",type=int,default=3)
    cli.add_argument("--metrics-only",action="store_true")
    args=cli.parse_args();upper=datetime.now(c.KST).date()
    lower=upper.replace(year=upper.year-10,day=min(upper.day,28) if upper.month==2 else upper.day)
    state=json.loads(gzip.decompress(STATE.read_bytes())) if STATE.exists() else {"scopes":{},"pending":{},"rejected":[]}
    known=c.load_snapshot();base={r["id"]:r for r in known["lessons"]}
    library={r["id"]:r for r in json.loads(LIBRARY.read_text("utf8")[len(PREFIX):].strip().removesuffix(";"))} if LIBRARY.exists() else {}
    pending=state["pending"];rejected=set(state["rejected"]);scopes=state["scopes"]
    now=datetime.now(c.KST);retry=max(filter(None,[known.get("retryAt"),state.get("retryAt")]),default="")
    ignore=set(base)|set(library)|rejected
    for key in known.get("pending",{}):
        if key not in ignore:pending.setdefault(key,"")
    channels={r["channelId"]:r["channel"] for r in [*base.values(),*library.values()] if r.get("channelId")}
    jobs=[]
    for cid,channel in sorted(channels.items(),key=lambda x:(not INSTRUCTION.search(x[1]),x[1])):
        for tab in ("shorts","videos"):
            jobs.append((cid+"/"+tab,"https://www.youtube.com/channel/"+cid+"/"+tab+"?hl=ko",tab,channel))
    for year in range(lower.year,upper.year+1):
        for query in QUERIES:
            end=min(upper,date(year,12,31));start=max(lower,date(year,1,1))
            q=f"{query} after:{start-timedelta(days=1)} before:{end+timedelta(days=1)}"
            jobs.append((str(year)+"/"+query,"https://www.youtube.com/results?"+urlencode({"search_query":q,"hl":"ko"}),"",""))
    def save():
        state["rejected"]=sorted(rejected);state["retryAt"]=c.retry_at or state.get("retryAt","")
        # Persist accepted records before marking candidates resolved.
        atomic(LIBRARY,(PREFIX.encode()+packed(sorted(library.values(),key=lambda r:(r["published"],r["id"]),reverse=True))+b";\n"))
        atomic(STATE,gzip.compress(packed(state),mtime=0))
    if args.metrics_only:
        if os.environ.get("YOUTUBE_API_KEY"):
            from youtube_history_api import ApiError, LIMITS, refresh_metrics, with_checkpoint
            request_api = with_checkpoint(os.environ["YOUTUBE_API_KEY"], state.setdefault("official", {}))
            try:
                refresh_metrics(request_api,library,base,upper)
            except ApiError as exc:
                if str(exc) not in LIMITS:
                    raise
            save()
            if known.get("lessons"):
                atomic(c.OUTPUT,c.PREFIX.encode()+packed(known)+b";\n")
        return
    if os.environ.get("YOUTUBE_API_KEY"):
        from youtube_history_api import run
        for key in list(pending):
            if key in ignore:pending.pop(key)
        run(os.environ["YOUTUBE_API_KEY"],state,library,base,rejected,lower,upper,relevant,QUERIES,save)
        if known.get("lessons"):
            atomic(c.OUTPUT,c.PREFIX.encode()+packed(known)+b";\n")
        return
    if retry and datetime.fromisoformat(retry)>now:print("Source requests paused through",retry);return
    todo=[j for j in jobs if j[0] not in scopes][:args.scopes]
    for name,url,tab,channel in todo:
        if c.cooldown.is_set():break
        found=0
        try:
            for page in enumerate_scope(url,tab,channel):
                for key in page:
                    if key not in ignore and (key not in pending or not pending[key]):
                        pending[key]={"shorts":"short","videos":"long"}.get(tab,"")
                found+=len(page)
            scopes[name]=upper.isoformat()
        except (OSError,RuntimeError,ValueError,KeyError) as exc:print("Incomplete list",name,str(exc)[:120],flush=True)
        save();print("Discovery",name,found,"pending",len(pending),flush=True)
    batch=[key for key in pending if key not in ignore][:args.videos]
    added=0;failed=0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for offset in range(0,len(batch),50):
            if c.cooldown.is_set():break
            work={pool.submit(verify,k,pending[k],lower,upper):k for k in batch[offset:offset+50]}
            for job in as_completed(work):
                key=work[job]
                try:row=job.result()
                except (ValueError,OSError,KeyError,RuntimeError) as exc:
                    if failed<3:print("Pending",key,str(exc)[:120],flush=True)
                    failed+=1;pending[key]=pending.pop(key);continue
                if row:library[key]=row;added+=1
                else:rejected.add(key)
                pending.pop(key,None)
            save();print("Verified",offset+len(work),"added",added,"retry",failed,"remaining",len(pending),flush=True)
            if failed>=50 and not added:break
    for k in list(pending):
        if k in base or k in library or k in rejected:pending.pop(k,None)
    save()
    print("Historical library",len(library),"pending",len(pending),"completed scopes",len(scopes),"/",len(jobs),flush=True)

if __name__=="__main__":main()
