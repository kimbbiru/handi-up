"""Collect public YouTube lesson metadata. Run from any directory using Python 3.11+."""
import json
from datetime import timedelta, timezone
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "archive.js"
PREFIX = "window.HANDI_ARCHIVE = "
KST = timezone(timedelta(hours=9))
ID = re.compile(r"[\w-]{11}", re.ASCII)
SHOTS = {
    "뒤돌리기": r"뒤돌|뒤로돌리|우라(?:마와시)?", "앞돌리기": r"앞돌|앞으로돌리|오마시",
    "옆돌리기": r"옆돌|제각돌|하코마시", "빗겨치기": r"빗겨|비껴",
    "세워치기": r"세워치", "걸어치기": r"걸어치", "뱅크샷": r"뱅크|뱅킹샷|뱅쿠|빈쿠션|(?:원|투|쓰리|스리|포|[1-4])뱅(?!킹)",
    "횡단샷": r"횡단", "더블레일": r"더블레일", "더블쿠션": r"더블쿠션",
    "되돌리기": r"되돌리기", "리버스": r"리버스|역회전", "비껴돌리기": r"비껴돌",
}
# The browser uses this same spelling list for search and filter labels.
SYSTEM_TAGS = json.loads((ROOT / "system-tags.js").read_text(encoding="utf8")
                         .removeprefix("window.HANDI_SYSTEM_TAGS = ").strip().removesuffix(";"))
SYSTEM_NAMES = {
    re.sub(r"\s+", "", name).casefold(): label
    for label, variants in SYSTEM_TAGS.items() for name in (label, *variants)
}
# Match complete names first so 파이브앤하프 시스템 does not also imply 하프 시스템.
SYSTEM_PATTERN = re.compile("|".join(
    (r"(?<![\d×])" if name[0].isdigit() else "") + re.escape(name)
    for name in sorted(SYSTEM_NAMES, key=len, reverse=True)
))
TOPICS = {
    "두께": r"두께|얇게|얇은|두껍|두꺼운|두텁|두터운|절반두께", "당점": r"(?:상단|중단|하단)(?:무회전|회전|[0-4](?:팁|tip))|당점|[0-9한두세]팁|(?:반|원|투|쓰리|무)팁|팁수",
    "키스 피하기": r"키스", "무회전": r"노잉글리[시쉬]|무시네루|무회전", "회전": r"노잉글리[시쉬]|무시네루|무회전|역회전|회전량|회전력|(?<!대)회전",
    "스트로크": r"스트로크|스트록|스트록크",
    "시스템": r"시스템|시스탬|(?:bankshot|cushion|billiards)systems?",
    "초구": r"초구|첫구", "기본기": r"기초|기본|입문|초보", "대회전": r"대회전",
    "짧은각": r"짧은각|짧게", "긴각": r"긴각|길게", "속도": r"속도|스피드|힘조절",
    "끌어치기": r"끌어치|끌어치는|끌어치기", "밀어치기": r"밀어치|밀어치는",
    "자세": r"자세|브리지|브릿지|그립", "분리각": r"분리각", "포지션": r"포지션|포지셔닝",
    "쿠션에 붙은 공": r"쿠션에붙|쿠션붙",
    "연습법": r"연습|훈련", "보정": r"보정", "난구": r"난구", "공략법": r"공략|배치풀이",
}
EXCLUDED = re.compile(r"하이라이트|highlights?|결승전|준결승|[0-9]+강전|예선전|풀경기|풀영상중계|라이브중계|실시간중계|경기영상|대회영상|득점모음|베스트샷|하이런모음|vs\.?|포켓볼|스누커|모아치기|4구전용|사구전용",re.I)
TEACH = re.compile(r"레슨|강좌|강의|강습|공략|연습|훈련|원리|방법|기준|계산|요령|비법|기초|기본|패턴|시스템|치는법|피하는법|당구교실|당구팁|초보|타법|하는법|치려면|치세요|당구박사|실전팁|배우|꿀팁|해결|비결|팁수|피하기|피하는")
def walk(data):
    if isinstance(data,dict):
        yield data
        for value in data.values(): yield from walk(value)
    elif isinstance(data,list):
        for value in data: yield from walk(value)

def system_tags(text):
    compact = re.sub(r"\s+", "", text).casefold().replace("시스탬", "시스템")
    return list(dict.fromkeys(SYSTEM_NAMES[m[0]] for m in SYSTEM_PATTERN.finditer(compact)))


def tags(text, rules):
    compact = re.sub(r"\s+","",text)
    found = [label for label,pattern in rules.items() if re.search(pattern,compact,re.I)]
    if rules is TOPICS:
        systems = system_tags(compact)
        if systems and "시스템" not in found:
            found.append("시스템")
        found.extend(systems)
    return found

def plausible(title,channel):
    clean = re.sub(r"\s+","",title).lower()
    # A channel signature mentioning both games does not establish the lesson's subject.
    clean = re.sub(r"[|/]당구강좌4구&3쿠션.*$","",clean)
    if EXCLUDED.search(clean) or re.search(r"4구|사구",clean) and not re.search(r"3쿠션|쓰리쿠션",clean): return False
    specific = tags(clean,SHOTS)
    context = specific or re.search(r"3쿠션|쓰리쿠션|3구|대대|three.?cushion",clean,re.I)
    if not context and "3쿠션" in channel and tags(clean,TOPICS): context = True
    return bool(context and (TEACH.search(clean) or (specific and tags(clean,TOPICS))))

def supplement_title_shots(item):
    if item.get("tagReview") == "manual":
        return
    shots = tags(item["title"], SHOTS)
    if shots:
        item["shots"] = list(dict.fromkeys([*item.get("shots", []), *shots]))
    topics = list(dict.fromkeys([*item.get("topics", []), *tags(item["title"], TOPICS)]))
    if item.get("shots") or any(topic != "종합 레슨" for topic in topics):
        topics = [topic for topic in topics if topic != "종합 레슨"]
    item["topics"] = topics


def use_ocr(item,words):
    item["tagReview"] = "ocr" if words.strip() else "title"
    evidence = []
    for field,rules in (("shots",SHOTS),("topics",TOPICS)):
        found = tags(words, rules)
        if field == "topics":
            # A cropped thumbnail may only show the end of a compound name.
            for short, longer in (
                ("하프 시스템", ("파이브앤하프 시스템",)),
                ("플러스 시스템", ("맥시멈 플러스 시스템", "3팁 플러스 시스템")),
                ("15 시스템", ("3팁 15 시스템",)),
                ("대칭 시스템", ("30대칭 시스템",)),
            ):
                if short in found and short not in item[field] and any(t in item[field] for t in longer):
                    found.remove(short)
        evidence.extend(found)
        item[field] = list(dict.fromkeys(item[field]+found))
    if len(item["topics"])>1 and "종합 레슨" in item["topics"]: item["topics"].remove("종합 레슨")
    return evidence

def load_snapshot():
    if not OUTPUT.exists(): return {"lessons":[]}
    return json.loads(OUTPUT.read_text(encoding="utf-8").removeprefix(PREFIX).rstrip().removesuffix(";"))

if __name__ == "__main__":
    from lesson_history import main
    main()
