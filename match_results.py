"""Build small per-competition result files from BQU's public event records."""
import json
from functools import lru_cache
from hashlib import sha256
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path("match-results")
API = "https://records.bqu.kr/api/"


def read_json(path):
    return json.loads(path.read_bytes())


def save(path, value):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    temp = path.with_suffix(".tmp")
    temp.write_bytes((data + "\n").encode())
    temp.replace(path)


def aliases(e):
    """Keep editions distinct. Only join known naming variants, never fuzzy-match players."""
    title = e["display_title"]
    year = e["year"]
    org = e["organization"]
    if org == "UMB":
        if e["id"] == "umb-event:308":
            yield "2026 후르가다 3쿠션 월드컵"
        if title.endswith(" 월드컵"):
            city = title.removesuffix(" 월드컵")
            city = {"포루토":"포르투", "포르토":"포르투", "보코타":"보고타",
                    "안트베르펜":"앤트워프", "샤름 엘 세이크":"샤름 엘 셰이크"}.get(city, city)
            yield f"{year} {city} 3쿠션 월드컵"
        if 2023 <= year <= 2026:
            if title == f"{year} 세계선수권대회":
                yield f"제{year-1948}회 3쿠션 세계 선수권 대회"
                yield f"제{year-1948}회 세계 3쿠션 선수권대회"
            if title == f"{year} 세계여자선수권대회":
                yield f"제{year-2012}회 여자부 3쿠션 세계 선수권 대회"
                yield f"제{year-2012}회 세계 여자 3쿠션 선수권대회"
            if title == f"{year} 세계주니어선수권대회":
                yield f"제{year-2009}회 세계 주니어 3쿠션 선수권대회"
                if year in (2024, 2025):
                    yield f"제{year-2009}회 U22 3쿠션 세계 선수권 대회"
            if title == f"{year} 세계팀선수권대회":
                yield f"제{year-1988}회 팀 3쿠션 세계 선수권 대회"
                yield f"제{year-1988}회 세계 3쿠션 팀 선수권대회"
    elif org == "KBF":
        base = title.split(" · ")[0]
        if str(year) not in base and not re.search(r"제\s*\d+회", base):
            return
        alt = re.sub(r"\s*"+str(year)+r"\s*", " ", base).strip()
        variants = {base, f"{year} {alt}", f"{year} 캐롬_{alt}"}
        if "2026 남원 전국당구선수권대회" in base:
            variants.add("2026 남원 전국당구선수권대회")
        for name in sorted(variants):
            yield name
            if e.get("doubles"):
                yield name + " 복식전"
            else:
                yield name + " 캐롬 3쿠션"
                if e["division"] in ("MEN", "WOMEN"):
                    gender = "남자" if e["division"] == "MEN" else "여자"
                    yield name + " 캐롬 3쿠션 " + gender
                    yield name + " " + gender
    elif org == "PBA":
        if "드림투어" in title:
            yield title
            return
        title = e["title"].replace("챔피언쉽", "챔피언십")
        if "챔피언십" not in title:
            return
        season = year if int(e["start_date"][5:7]) >= 5 else year - 1
        edition = f"{season%100:02}-{(season+1)%100:02}"
        core = re.sub(r"\[\d+차\]|(?:20)?\d\d-\d\d|20\d\d", "", title).strip()
        short = re.sub(r"국민의 행복쉼터|친환경 건축자재|지금 잘 사는 방법 zgm|제주특별자치도|한가위|웰뱅", "", core).strip()
        for name in sorted({core, short, core.replace("제주특별자치도","제주"), short.replace("베리테","베리떼"),
                            short.replace("올바른 생활카드 ", "")}):
            for label in (name, re.sub("L?PBA", "PBA·LPBA", name)):
                yield f"{label} {edition}"
                yield f"{year} {label}"
                yield f"{year} {label} -{(season+1)%100:02}"


def stage(e, m):
    code = m["round"]
    if code == "GROUP" or (e["organization"] == "UMB" and code in ("PPPQ","PPQ","PQ","Q")):
        return "리그", "조별 리그" if code == "GROUP" else code
    if code == "R32" and e["organization"] == "PBA" and "월드" in e["title"] and 2023 <= e["year"] <= 2026:
        return "리그", "32강 조별 리그"
    label = {"F":"결승", "SF":"준결승", "QF":"8강"}.get(code)
    if not label and re.fullmatch(r"R\d+", code or ""):
        label = code[1:] + "강"
    return ("토너먼트", label) if label else ("기타", code or "기록")


def compact(e, m):
    if m["event_id"] != e["id"]:
        raise ValueError("Wrong competition")
    sides = m["sides"]
    if m["status"] not in ("verified", "finished") or len(sides) != 2:
        return
    rows = []
    for s in sides:
        name = s.get("display_name") or s.get("name")
        inn, pts, avg = s.get("innings"), s.get("score"), s.get("average")
        if not name or not isinstance(pts, int) or pts < 0:
            return
        if not isinstance(inn, int) or inn <= 0:
            inn = avg = None
        if avg is None and inn:
            avg = pts / inn
        rows.append([name, inn, pts, int(avg * 1000 + 0.5) / 1000 if avg is not None else None])
    phase, label = stage(e, m)
    group = str(m.get("group") or "") if phase == "리그" else ""
    sets = m.get("sets_won") if m["format"] == "sets" else None
    result = [phase, label, group, sets, rows]
    if sets and e["organization"] == "PBA":
        a, b = sides
        frames = []
        for left, right in zip(a["sets"], b["sets"], strict=True):
            if left["number"] != right["number"] or left["phase"] != right["phase"]:
                raise ValueError("Mismatched set")
            stats = [[s["score"], s.get("innings"), s.get("average"), s.get("high_run")]
                     for s in (left, right)]
            frames.append([left["number"], left.get("target"), stats])
        if len(frames) != sum(sets) or any(s.get("phase") != "regulation" for s in a["sets"]):
            return
        ids = [s.get("player_id") for s in sides]
        key = None
        if all(ids) and ids[0] != ids[1]:
            key = sha256("|".join(sorted(ids)).encode()).hexdigest()[:20]
        result.append(dict(match=m["id"], number=m.get("number"), time=m.get("ended_at") or m.get("date"),
                           players=[[s.get("country"), s.get("high_run")] for s in sides],
                           pair=key, reverse=bool(key and ids[0] > ids[1]), frames=frames))
    return result


def file_id(e):
    key = e["id"].replace(":", "_")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
        raise ValueError("Invalid event id")
    return key


@lru_cache(maxsize=1)
def reviewed_replays():
    return read_json(Path(__file__).with_name("reviewed_replays.json"))


def attach_review(links, review, index, result, started_at=None):
    # Original match IDs survive reordering. Suppress a review if the draw changed.
    if not review:
        return
    stage_key, names, videos = review
    if stage_key != result[:3] or names != [p[0] for p in result[4]]:
        return
    for video, title in videos:
        if "@~" in video:
            # Clock offsets are valid only for the original recorded start.
            try:
                game = datetime.fromisoformat(started_at)
                if not game.tzinfo or int(game.timestamp()) != int(video.rsplit("+", 1)[1]):
                    continue
            except (TypeError, ValueError, IndexError):
                continue
        if video in links:
            raise ValueError("Duplicate reviewed video")
        links[video] = [index, title]


def store(e, rows):
    if not rows or len({m["id"] for m in rows}) != len(rows):
        raise ValueError("Incomplete or repeated page")
    matches, draw, entrants, player_names = [], [], {}, {}

    def identify(m):
        # A local entrant number survives spelling changes and keeps namesakes separate.
        # A missing identity must not imply advancement or a bye.
        ids = []
        for side in m["sides"]:
            key = side.get("team_id") or side.get("player_id")
            ids.append(entrants.setdefault(key, len(entrants) + 1) if key else None)
            if key and e["organization"] in ("PBA", "UMB"):
                display = side.get("display_name") or side.get("name")
                alternatives = {side.get("name"), *(side.get("aliases") or [])} - {display, None, ""}
                if alternatives:
                    player_names.setdefault(str(ids[-1]), set()).update(alternatives)
        return ids

    league = {}
    reviews = reviewed_replays().get(e["id"], {})
    links = {}
    for m in rows:
        result = compact(e, m)
        if not result:
            continue
        matches.append(result)
        attach_review(links, reviews.get(m["id"]), len(matches)-1, result, m.get("started_at"))
        if result[0] == "리그" and e["organization"] in ("PBA", "UMB"):
            league[len(matches)-1] = m
        if result[0] != "토너먼트":
            continue
        ids = identify(m)
        points = [s.get("match_points") for s in m["sides"]]
        scores = result[3] or [s[2] for s in result[4]]
        winner = None
        if None not in points and points[0] != points[1]:
            candidate = int(points[1] > points[0])
            if scores[candidate] >= scores[1-candidate]:
                winner = candidate
        draw.append(dict(index=len(matches)-1, match=m["id"], number=m.get("number"),
                         winner=winner, entrants=ids, high=[s.get("high_run") for s in m["sides"]]))
    if not matches:
        return
    path = ROOT / (file_id(e) + ".json")
    # A complete API page set can still omit entire rounds present in the official draw.
    if path.exists() and e["organization"] == "KBF":
        previous = read_json(path)
        if previous.get("kbfResult"):
            missing = {g["match"] for g in previous["draw"]} - {g["match"] for g in draw}
            if missing:
                print(f"Keeping official {e['id']} draw: source lacks {len(missing)} verified results")
                return
    # Allocate additional qualifiers after the draw so existing entrant IDs stay stable.
    league_ids = {i: identify(m) for i, m in league.items()}
    save(path, dict(id=e["id"], title=e["display_title"], start=e["start_date"],
                    division=e["division"], org=e["organization"], total=len(rows),
                    aliases=sorted(set(aliases(e))), matches=matches, draw=draw,
                    **({"reviewedReplays": links} if links else {}),
                    **({"leagueEntrants": league_ids} if league_ids else {}),
                    playerNames={k: sorted(v) for k, v in player_names.items()}))


def manifest():
    index = {}
    rivals = {}
    for file in sorted(ROOT.glob("*.json")):
        if file.stem in ("index", "rivals"):
            continue
        event = read_json(file)
        for name in event["aliases"]:
            index.setdefault(name, []).append(file.stem)
        # Provide an entry point even when the competition has no replay cards.
        if event["id"].startswith("kbf:club:"):
            title = event["title"].split(" · 생활체육 ", 1)[0]
            index.setdefault(f'KBF 생활체육 · {event["start"]} · {title}', []).append(file.stem)
        for match in event["matches"]:
            if len(match) < 6 or not match[5]["pair"]:
                continue
            info = match[5]
            wins = rivals.setdefault(info["pair"], [0, 0])
            a, b = match[3]
            if a != b:
                wins[int((a < b) != info["reverse"])] += 1
    save(ROOT / "rivals.json", rivals)
    save(ROOT / "index.json", index)


def get(path):
    with urlopen(API + path, timeout=10) as response:
        return json.load(response)


def refresh(since=None):
    ROOT.mkdir(exist_ok=True)
    cutoff = (since or date.today() - timedelta(days=14)).isoformat()
    events = get("events?organization=&compact=true")
    for e in events:
        if (not e.get("end_date") or e["end_date"] < cutoff or not e["match_count"]
                or not set(aliases(e))):
            continue
        rows = []
        for page in range(1, 11):
            time.sleep(0.5)
            batch = get("matches?" + urlencode(dict(event_id=e["id"], page=page, limit=100)))
            rows.extend(batch["items"])
            if len(rows) >= batch["total"]:
                break
        if len(rows) == batch["total"] and len(rows) >= e["match_count"]:
            store(e, rows)

def run(fast=False, at=None):
    from broadcasts import calendar, replay_window, KST
    import kbf_clubs
    now = (at or datetime.now(KST)).astimezone(KST)
    if fast and not replay_window(now):
        print("Outside tournament window")
        return
    # During the three-hour grace period include events ending yesterday.
    since = (now - timedelta(hours=3)).date() if fast else None
    try:
        kbf_clubs.refresh(calendar(), now, late=not fast)
        try:
            refresh(since)
        except (OSError, ValueError) as error:
            print(f"::warning::BQU refresh incomplete: {error}")
    finally:
        manifest()


if __name__ == "__main__":
    import sys
    run(fast="--active" in sys.argv)
