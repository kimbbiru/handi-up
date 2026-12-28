"""Probe prospective publishers without enrolling every search hit."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import re
import time

import collect as c
import discovery as d
from lesson_history import INSTRUCTION, product_review
from youtube_history_api import ApiError

CHANNEL = re.compile(r"UC[\w-]{22}", re.ASCII)
PLAYLIST = re.compile(r"PL[\w-]{10,80}", re.ASCII)
CHANNEL_TERMS = ("당구 레슨", "3쿠션", "3 cushion billiards lessons", "당구 아카데미", "당구 강좌",
                 "bida 3 băng", "당구박사", "3쿠션 당구교실", "billar tres bandas", "당구연구소",
                 "당구TV", "スリークッション", "당구 시스템", "당구 배워보기", "billard trois bandes")
PLAYLIST_TERMS = ("3쿠션 당구 레슨", "3구 당구 시스템", "three cushion tutorial", "당구 초보 강좌",
                  "bida 3 băng hướng dẫn", "당구 실전 배치", "billar 3 bandas sistemas", "スリークッション レッスン")
SKILLS = ("뒤돌리기 앞돌리기 옆돌리기 비껴치기 제각돌리기 대회전 리버스 더블쿠션 세워치기 횡단샷 "
          "뱅크샷 원뱅크 투뱅크 쓰리뱅크 키스 회전 분리각 두께 당점 무회전 끌어치기 밀어치기 "
          "스트로크 바운딩 레일퍼스트 입사각 반사각 파이브앤하프 플러스투 하프시스템 튀줄 로드리게스 "
          "볼시스템 로다다 짧은각 긴각 난구 빈쿠션 걸어치기 빗겨치기").split()
LOCAL = [f"{prefix} {skill} {term}" for prefix, skill, term in
         product(("3쿠션", "당구", "3구"), SKILLS, ("방법", "레슨", "공략", "연습", "기본 원리"))]
GLOBAL = [f"{base} {topic}" for base, topics in (
    ("three cushion billiards", "lesson|systems|bank shot|spin|angles|diamond system|practice|tips"),
    ("bida 3 băng", "kỹ thuật|hướng dẫn|bài tập|bộ số|cách đánh|cơ bản"),
    ("billar tres bandas", "sistemas|técnica|lecciones|ejercicios|entrenamiento|efectos"),
    ("スリークッション", "練習|解説|レッスン|システム|基本"),
    ("billard trois bandes", "leçon|technique|exercice|système|entraînement"))
    for topic in topics.split("|")]

# Coprime stride visits every Korean phrase before repeating.
def video_queries(tick):
    return (LOCAL[(2*tick*137) % len(LOCAL)], LOCAL[((2*tick+1)*137) % len(LOCAL)],
            GLOBAL[(tick*7) % len(GLOBAL)])


def specialty(sn, count):
    title = sn["title"]
    if (count < 5 or not d.CONTEXT.search(sn["channelTitle"]+" "+title)
            or d.UNSUITABLE.search(title) or product_review(title) or c.EXCLUDED.search(title)):
        return False
    # Only accept independently supported technical instruction on established channels.
    tags = c.tags(title, c.TOPICS)
    return bool((tags or c.tags(title, c.SHOTS)) and
                (INSTRUCTION.search(title) or re.search(r"배치|두께|당점|회전량|각도|쿠션점|공략|기준점", title)))


class Scout:
    def __init__(self, state, names, now, report):
        self.state, self.names, self.report = state, names, report
        self.epoch = int(now.timestamp())
        self.day = now.date().isoformat()
        self.leads = state.setdefault("prospects", {})
        self.lists = state.setdefault("lessonPlaylists", {})
        self.decisions = state.setdefault("decisions", {})
        self.queued = {}
        self.proofs = {}
        self.sampled = set()
        self.pending = state.setdefault("reviewAgain", {})
        self.tick = state.get("scoutTick", 0)
        self.before = set(self.leads)
        self.direct = set()
        report.update(scannedChannels=0, playlistPages=0, foundLists=0, rechecked=0, fallbackPages=0,
                      specialist=0, formatChecks=0, terms=len(LOCAL)+len(GLOBAL), channelQueries=0,
                      playlistQueries=0, promoted=[], retryErrors=Counter())

    def track(self, cid, source, name="", priority=2):
        if cid in self.names or not CHANNEL.fullmatch(cid):
            return
        lead = self.leads.setdefault(cid, dict(source=source, first=self.day, priority=priority))
        if name:
            lead["name"] = name[:110]
        if priority < lead["priority"]:
            lead["priority"] = priority
            lead.pop("next", None)

    def reason(self, vid, source, reason):
        self.decisions.pop(vid, None)
        self.decisions[vid] = [self.day, source, reason]

    def queue(self, sn, vid, cid, source):
        self.reason(vid, source, "title")
        if (d.CONTEXT.search(sn["title"]+" "+sn["channelTitle"]) and
                not d.UNSUITABLE.search(sn["title"]) and not product_review(sn["title"])
                and not c.EXCLUDED.search(sn["title"])):
            self.queued[vid] = (sn, cid, source)
            self.pending.setdefault(vid, 0)

    def find(self, request):
        """Search YouTube resources directly. Keep unregistered leads across runs."""
        self.state["scoutTick"] = self.tick+1
        queries = [("channel", CHANNEL_TERMS[(3*self.tick+i) % len(CHANNEL_TERMS)]) for i in range(3)]
        queries.append(("playlist", PLAYLIST_TERMS[self.tick % len(PLAYLIST_TERMS)]))
        for kind, query in queries:
            if getattr(request, "budget", {}).get("search",0) >= d.DAILY_SEARCH:
                self.report["searchLimit"] = True
                break
            result = request("search", part="snippet", type=kind, maxResults=50, q=query, order="relevance")
            self.report["queries"].append([kind, query, "", len(result["items"])])
            self.report["searches"] += 1
            self.report[kind+"Queries"] += 1
            for item in result["items"]:
                sn = item.get("snippet", {})
                title = sn.get("title", "")
                key = item.get("id", {}).get(kind+"Id", "")
                if kind == "channel" and CHANNEL.fullmatch(key) and key not in self.names:
                    rank = 1 if re.search(r"당구|쿠션|billiard|3.?cushion|bida|billar|carom|billard|クッション",title,re.I) else 3
                    self.direct.add(key)
                    self.track(key, kind, title, rank)
                elif kind == "playlist" and PLAYLIST.fullmatch(key) and key not in self.lists:
                    self.lists[key] = dict(first=self.day)
                    self.report["foundLists"] += 1
        self.report["directCandidates"] = len(self.direct)

    def page(self, request, key, entry, consume, source, owner=None):
        try:
            data = request("playlistItems",part="contentDetails,status",maxResults=50,
                           playlistId=key,pageToken=entry.get("cursor"))
            ids = [x["contentDetails"]["videoId"] for x in data["items"]
                   if x.get("status",{}).get("privacyStatus") == "public"]
            consume(ids,owner,source)
        except ApiError as exc:
            if str(exc) not in {"invalidPageToken","playlistNotFound","playlistItemsNotAccessible",
                                "channelNotFound","forbidden","404","503","backendError"}:
                raise
            if str(exc) == "invalidPageToken":
                entry.pop("cursor",None)
        except (OSError, KeyError, ValueError, TypeError):
            pass
        else:
            entry.update(cursor=data.get("nextPageToken"), at=self.epoch, checked=self.day,
                         next=0 if data.get("nextPageToken") else self.epoch+14*86400)
            return True
        self.report["retryErrors"][source] += 1
        entry.update(at=self.epoch, next=self.epoch+86400)
        return False

    def probe(self, request, consume, room, count=60):
        ready = [(k,v) for k,v in self.leads.items() if k not in self.sampled and
                 k not in self.names and v.get("next",0)<=self.epoch]
        ready.sort(key=lambda pair:(pair[1]["priority"],pair[1].get("at",0)))
        # Reserve places for older leads, including foreign channel names.
        urgent = [pair for pair in ready if pair[1]["priority"] == 0]
        rest = [pair for pair in ready if pair[1]["priority"] != 0]
        oldest = sorted(rest,key=lambda p:p[1].get("at",0))[:count//5]
        reserved = {cid for cid,_ in oldest}
        ordered = urgent+oldest+[pair for pair in rest if pair[0] not in reserved]
        for cid,entry in ordered[:count]:
            if room()<4:
                break
            self.sampled.add(cid)
            if self.page(request,"UU"+cid[2:],entry,consume,"probe",cid):
                self.report["scannedChannels"] += 1

    def playlists(self, request, consume, room):
        ready = [(k,v) for k,v in self.lists.items() if v.get("next",0)<=self.epoch]
        for key,entry in sorted(ready,key=lambda pair:pair[1].get("at",0))[:20]:
            if room()<4:
                break
            if self.page(request,key,entry,consume,"playlist"):
                self.report["playlistPages"] += 1

    def fallback(self, request, consume, room, failed):
        for key in failed[:88]:
            if room()<4:
                break
            cid = key if CHANNEL.fullmatch(key) else None
            pid = "UU"+key[2:] if cid else key
            if self.page(request,pid,{},consume,"fallback",cid):
                self.report["fallbackPages"] += 1

    def revisit(self, reviewed, known, blocked, seen, consume, room):
        # Never overturn editorial holds. Re-evaluate pre-upgrade automated exclusions.
        old = [v for v in reviewed if v not in self.decisions and v not in known and v not in blocked]
        retry = [v for v,when in self.pending.items() if when <= self.epoch and v not in seen]
        wait = [v for v,(_,_,why) in self.decisions.items() if why in ("title","ocrMiss")
                and v not in self.pending and v not in known and v not in blocked]
        ids = list(dict.fromkeys(retry[:300]+old[:400]+wait[:100]))
        ids = [v for v in ids if v not in known and v not in blocked and v not in seen]
        for i in range(0,len(ids),50):
            if room()<3:
                break
            batch = ids[i:i+50]
            consume(batch,source="recheck")
            self.report["rechecked"] += len(batch)

    def thumbnails(self, consume, room, seen):
        # Bound OCR by both wall time and attempts. No OAuth data reaches workers.
        until = time.monotonic()+210
        def read(vid):
            stats = dict(ocrChecks=0, skips=Counter())
            proof = d.recover(self.queued[vid][0],vid,stats)
            return proof, stats
        ids = sorted(self.queued, key=lambda v:(self.queued[v][1] in self.names,
                     self.queued[v][2] not in ("recent","creators","probe","recheck")))
        ids = [v for v in ids if self.pending.get(v,0)<=self.epoch][:1000]
        with ThreadPoolExecutor(max_workers=3) as workers:
            for i in range(0,len(ids),12):
                if time.monotonic() >= until or room()<4:
                    break
                part = ids[i:i+12]
                for vid,(proof,stats) in zip(part,workers.map(read,part)):
                    self.report["ocrChecks"] += stats["ocrChecks"]
                    self.report["skips"].update(stats["skips"])
                    sn,cid,src = self.queued[vid]
                    if proof:
                        self.proofs[vid] = (cid,proof)
                        seen.discard(vid)
                    elif stats["skips"]["thumbnailUnavailable"]:
                        self.pending[vid] = self.epoch+86400
                        self.reason(vid,src,"ocrRetry")
                    else:
                        self.pending.pop(vid,None)
                        self.reason(vid,src,"ocrMiss")
        ready = list(self.proofs)
        for i in range(0,len(ready),50):
            if room()<3:
                break
            consume(ready[i:i+50],source="thumbnail")

    def finish(self, enrolled, known, blocked):
        for cid,name in enrolled.items():
            lead = self.leads.pop(cid,{})
            self.report["promoted"].append([cid,name,lead.get("source","video")])
            if lead.get("checked") and cid not in self.state["uploads"]:
                self.state["uploads"][cid] = dict(id="UU"+cid[2:],at=lead["at"],
                    cursor=lead.get("cursor"), done=not lead.get("cursor"),
                    next=0 if lead.get("cursor") else self.epoch+7*86400)
        self.report["newCandidates"] = len(set(self.leads)-self.before)+len(set(enrolled)-self.before)
        self.report["openCandidates"] = len(self.leads)
        for vid in list(self.pending):
            if vid in known or vid in blocked:
                del self.pending[vid]
        self.report["waitingOCR"] = len(self.pending)
        # Retain recent individual decisions without unbounded growth.
        self.state["decisions"] = dict(list(self.decisions.items())[-100000:])
