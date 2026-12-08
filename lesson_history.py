"""Backfill public lesson links. Checkpoint discovery and verified metadata independently."""
import argparse
from datetime import datetime
import gzip
import json
import os
import re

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

# Purchase testimonials can mention "연습기" and "레슨시스템" without teaching a shot.
def product_review(title):
    text = re.sub(r"\s+", "", title).casefold()
    product = re.search(r"연습기|연습장비|당구용품|당구큐|레슨시스템|billiardstrainer|큐대", text)
    testimonial = re.search(r"(?:고객|구매자|사용자)인터뷰|(?:고객)?(?:사용|구매|구입)후기|(?:구입|구매)이유", text)
    return bool(product and testimonial)


def is_team_league_clip(title, channel):
    if channel.strip().casefold() != "pba tv":
        return False
    edition = re.search(r"\[[^\]]*PBA\s*팀리그[^\]]*\]", title, re.I)
    if not edition:
        return False
    description = title[:edition.start()] + title[edition.end():]
    teaching = re.search(r"레슨|강좌|강의|연습|원리|방법|분석|해설|배워|배우|치는\s*법", description)
    score = re.search(r"득점|\d+\s*세트|세트\s*포인트|승리|역전|승부|연속타", description)
    return bool(score and not teaching)


def relevant(title,channel):
    if is_team_league_clip(title,channel):
        return False
    clean=re.sub(r"\s+","",title)
    if product_review(title) or c.EXCLUDED.search(clean) or re.search(r"당구큐판매|중고큐|당구장매매|큐추천|포켓볼|[49]ball|straightpool|snooker",clean,re.I):return False
    if re.search(r"4구|사구",clean) and not re.search(r"3쿠션|쓰리쿠션",clean):return False
    if re.search(r"trois.?bandes|(?:tres|3)\s*bandas|bida.?3.?băng|スリークッション",title,re.I):
        return bool(re.search(r"leçon|système|entraînement|cours|sistema|lecci[oó]n|ejercicio|técnica|patr[oó]n|tutorial|hướng dẫn|kỹ thuật|bài tập|レッスン|練習|解説",title,re.I))
    shot=c.tags(title,c.SHOTS)
    context=SPECIFIC.search(clean) or (LESSON_CHANNEL.search(channel) and (shot or c.tags(title,c.TOPICS)))
    return bool(c.plausible(title,channel) or context and (INSTRUCTION.search(title) or shot and LESSON_CHANNEL.search(channel)))

def atomic(path,blob):
    tmp=path.with_suffix(".writing")
    tmp.write_bytes(blob);os.replace(tmp,path)

def packed(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":")).encode("utf8")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--metrics-only", action="store_true")
    args = parser.parse_args()
    key = os.getenv("YOUTUBE_API_KEY")
    if not key:
        parser.exit(2, "YOUTUBE_API_KEY is missing. Collection was skipped.\n")
    from youtube_history_api import ApiError, LIMITS, refresh_metrics, run, with_checkpoint
    upper = datetime.now(c.KST).date()
    try:
        lower = upper.replace(year=upper.year - 10)
    except ValueError:
        lower = upper.replace(year=upper.year - 10, day=28)
    state = json.loads(gzip.decompress(STATE.read_bytes())) if STATE.exists() else {"pending": {}, "rejected": []}
    known = c.load_snapshot()
    base = {r["id"]: r for r in known["lessons"]}
    library = {r["id"]: r for r in json.loads(LIBRARY.read_text("utf8")[len(PREFIX):].strip().removesuffix(";"))} if LIBRARY.exists() else {}
    rejected = set(state["rejected"])
    for records in (base,library):
        for vid in [vid for vid,row in records.items() if product_review(row["title"])]:
            records.pop(vid)
            rejected.add(vid)
        for vid,item in list(records.items()):
            if item.get("tagReview") != "manual" and is_team_league_clip(item["title"],item["channel"]):
                # Keep original metadata for review, outside the public lesson catalogue.
                state.setdefault("teamLeagueClips",{})[vid] = records.pop(vid)
                rejected.add(vid)
            else:
                c.supplement_title_shots(item)
    known["lessons"]=list(base.values())
    pending = state["pending"]
    for vid in known.pop("pending", {}):
        pending.setdefault(vid, "")
    for vid in list(pending):
        if vid in base or vid in library or vid in rejected:
            pending.pop(vid)
    def save():
        state["rejected"] = sorted(rejected)
        atomic(LIBRARY, PREFIX.encode() + packed(sorted(library.values(), key=lambda r:(r["published"],r["id"]), reverse=True)) + b";\n")
        atomic(STATE, gzip.compress(packed(state), mtime=0))
        if c.OUTPUT.exists() or known["lessons"]:
            atomic(c.OUTPUT, c.PREFIX.encode() + packed(known) + b";\n")
    if args.metrics_only:
        request = with_checkpoint(key, state.setdefault("official", {}))
        try:
            refresh_metrics(request, library, base, upper)
        except ApiError as exc:
            if str(exc) not in LIMITS:
                raise
        finally:
            save()
    else:
        channels = state.setdefault("official", {}).setdefault("channels", {})
        sources = json.loads((c.ROOT / "lesson-sources.json").read_text(encoding="utf8"))
        for cid, name in sources.items():
            channels.setdefault(cid, name)
        run(key, state, library, base, rejected, lower, upper, relevant, QUERIES, save)

if __name__ == "__main__":
    main()
