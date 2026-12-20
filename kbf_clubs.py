"""KBF Cuesco club divisions. Only follow competitions linked from the calendar."""
from collections import defaultdict, Counter
from datetime import datetime, timedelta, timezone
from html import unescape
import re
import time
from urllib.parse import urlencode
from urllib.request import urlopen

import match_results as mr

BASE = "https://kbfapp.cuesco.net/competitions/"
KST = timezone(timedelta(hours=9))
GAME = re.compile(r"gameDetail\('(\d+)','(\d+)'\)")
SIDE = re.compile(r'<em>([^<]*)</em>\s*<p>([^<]*)</p>\s*<p>\s*<span>([^<]*)</span>\s*<span>([^<]*)</span>')
STEP = re.compile(r'<em>([^<]*)</em>\s*<p>([^<]*)</p>\s*<span class="result">([^<]*)</span>')


def fetch(path, **data):
    time.sleep(0.35)
    with urlopen(BASE + path, urlencode(data).encode() if data else None, timeout=12) as response:
        return response.read().decode("utf-8")


def clean(text):
    return " ".join(unescape(text).split())


def name(text):
    return re.sub(r"\((?:-|\d+)\)$", "", clean(text)).strip()


def divisions(gx):
    listing = unescape(fetch("pList?pIdx=" + gx))
    sections = re.findall(r'info\?gx=' + gx + r'&sx=(\d+)[^"]*"[^>]*>\s*\[([^\]]+)\]', listing)
    for sx, title in dict(sections).items():
        if not re.search("생활체육|동호인|동호회", title):
            continue
        path = f"result?gx={gx}&sx={sx}"
        for mx, raw in re.findall(r'<option\s+value="(\d+)"[^>]*>([^<]*)</option>', fetch(path)):
            label = clean(raw)
            if re.search(r"3\s*쿠션", label):
                yield mx, label.split("]")[-1].strip(), BASE + path + "&mx=" + mx


def detail_matches(game):
    key, seq, _, winner, players, _, high = game
    html = fetch("ajax_gameData", gSeq=key, gmdtSeq=seq)
    sides = re.findall(r'<li class="([^"]*)">\s*<em>([^<]+)</em>(.*?)</li>', html, re.S)
    if len(sides) != 2:
        return False
    for i, (flag, who, body) in enumerate(sides):
        record = dict(re.findall(r'<strong>(RUN|INN|HR)</strong>(\d+)', body))
        if (name(who) != players[i][0] or ("winner" in flag) != (winner == i)
                or [record.get(k) for k in ("RUN", "INN", "HR")] !=
                list(map(str, [players[i][2], players[i][1], high[i]]))):
            return False
    return True


def parse(html):
    candidates = defaultdict(list)
    for block in html.split('<li class="game_list')[1:]:
        key = GAME.search(block)
        if not key:
            continue
        rows = candidates[key[1]]
        win = re.search('win_player0([12])', block.split(">")[0])
        size = re.search(r'<p>\s*(\d+)강\s*</p>', block)
        sides = SIDE.findall(block)
        if not win or not size or len(sides) != 2:
            continue
        players, clubs, high = [], [], []
        for player, club, avg, score in sides:
            match = re.fullmatch(r'(\d+)/(\d+)\((\d+)\)', clean(score))
            if not match or not name(player) or not re.fullmatch(r'\d+(?:\.\d+)?', clean(avg)):
                break
            points, innings, run = map(int, match.groups())
            if not innings or abs(points/innings - float(avg)) > .0011:
                break
            players.append([name(player), innings, points, float(avg)])
            clubs.append(clean(club))
            high.append(run)
        if len(players) == 2:
            game = (key[1], key[2], int(size[1]), int(win[1])-1, players, clubs, high)
            if game not in rows:
                rows.append(game)
    games = {}
    for key, rows in candidates.items():
        # Handicap matches can finish with the winner behind on raw points.
        # Confirm these against the individual score sheet before publishing.
        if len(rows) > 1 or (rows and lower_score_win(rows[0][4], rows[0][3])):
            rows = [r for r in rows if detail_matches(r)]
        if len(rows) == 1:
            games[key] = rows[0]
    return games, len(candidates)


def lower_score_win(players, winner):
    return players[winner][2] < players[1-winner][2]


def label(size):
    return {2: "결승", 4: "준결승"}.get(size, f"{size}강")


def add_draw(event, key, size, winner, players, ids, high):
    event["draw"].append(dict(match=key, index=len(event["matches"]), number=None,
                              winner=winner, entrants=ids, high=high, kbf=True))
    if lower_score_win(players, winner):
        event["draw"][-1]["scoreSheetVerified"] = True
    event["matches"].append(["토너먼트", label(size), "", None, players])


def team_results(event, mx, games):
    # Side order can change between rubbers. The round sheet supplies the actual team
    # for each player, whereas the result list may only show the parent club.
    for size in sorted({g[2] for g in games.values()}):
        page = fetch("stepSearchAjax2", mstIdx=mx, matchStep=f"{size}/0", l_fg=1, teamFg="Y", player=0)
        ties = defaultdict(dict)
        for block in page.split('<div class="game_table')[1:]:
            num = re.search(r'class="num">(\d+)', block)
            key = GAME.search(block)
            win = re.search('win_player0([12])', block.split(">")[0])
            sides = STEP.findall(block)
            if not num or not key or not win or len(sides) != 2 or key[1] not in games:
                continue
            game = games[key[1]]
            if (game[2] != size or game[3] != int(win[1])-1 or
                    [name(p) for p, _, _ in sides] != [p[0] for p in game[4]]):
                continue
            # In a doubles rubber the team name may occupy the player field.
            teams = [name(p) if clean(c) == "-" else clean(c) for p, c, _ in sides]
            if not all(teams) or teams[0] == teams[1]:
                continue
            number = int(num[1])
            # Goseong used odd numbers only after R64. Within a knockout
            # round the same two teams must play exactly three rubbers.
            tie = ties[tuple(sorted(teams))]
            entry = (teams, game)
            tie[number] = entry if tie.get(number, entry) == entry else None
        for tie in ties.values():
            tie_id = None
            # Only derive team wins for a confirmed three-rubber fixture. Never
            # infer the winner from raw points in handicap or tied games.
            if len(tie) == 3 and all(tie.values()):
                teams = next(iter(tie.values()))[0]
                if (all(set(pair) == set(teams) for pair, _ in tie.values())
                        and len({g[0] for _, g in tie.values()}) == 3):
                    wins = Counter(pair[g[3]] for pair, g in tie.values())
                    players = [[t, None, wins[t], None] for t in teams]
                    tie_id = "team-" + min(g[0] for _, g in tie.values())
                    add_draw(event, tie_id, size,
                             int(wins[teams[1]] > wins[teams[0]]), players, teams, [None, None])
            for number, item in sorted(tie.items()):
                if not item:
                    continue
                teams, game = item
                if not any(p[2] for p in game[4]):
                    continue
                players = [[p if p == t else f"{p} · {t}", *stats]
                           for (p, *stats), t in zip(game[4], teams)]
                event["rubbers"][str(len(event["matches"]))] = dict(match=game[0], winner=game[3], tie=tie_id)
                event["matches"].append(["세부 경기", label(size), f"경기 {number}", None, players])
    event["total"] += len(event["draw"])


def attach_replays(event):
    # The list can be reordered on refresh. Bind each review to the KBF game
    # number and verify the round and both names before writing the new index.
    reviews = mr.reviewed_replays().get(event["id"], {})
    links = {}
    for game in event["draw"]:
        i = game["index"]
        mr.attach_review(links, reviews.get(game["match"]), i, event["matches"][i])
    for index, game in event.get("rubbers", {}).items():
        i = int(index)
        mr.attach_review(links, reviews.get(game["match"]), i, event["matches"][i])
    if links:
        event["reviewedReplays"] = links


def collect(tour, mx, part, url, candidates=None):
    games, total = parse(fetch("resultAjax", mstIdx=mx, teamFg=""))
    team = "단체" in part
    division = "TEAM" if team else "WOMEN" if "여자" in part else "MEN" if "남자" in part else "OPEN"
    title = tour["name"] + " · 생활체육 " + part
    aliases = set(mr.aliases(dict(display_title=title, year=int(tour["start"][:4]),
                                  organization="KBF", division=division)))
    aliases.add(tour["name"])
    event = dict(id="kbf:club:"+mx, title=title, start=tour["start"], org="KBF", division=division,
                 aliases=sorted(aliases), kbfResult=url, total=total, matches=[], draw=[], playerNames={})
    if team:
        event["rubbers"] = {}
        team_results(event, mx, games)
    else:
        ids = {}
        for key, _, size, winner, players, clubs, high in games.values():
            if not any(p[2] for p in players):
                continue
            entrants = [ids.setdefault((p[0], club), len(ids)+1) for p, club in zip(players, clubs)]
            add_draw(event, key, size, winner, players, entrants, high)
    if not event["matches"]:
        return
    path = mr.ROOT / (mr.file_id(event) + ".json")
    old = {}
    if path.exists():
        old = mr.read_json(path)
        def keys(e):
            return {r["match"] for r in [*e["draw"], *e.get("rubbers", {}).values()]}
        if old["start"] != event["start"] or keys(old) - keys(event):
            print("Keeping previously verified results", mx)
            return
        if old.get("soopReviewedThrough"):
            event["soopReviewedThrough"] = old["soopReviewedThrough"]
    if event["total"] > len(event["matches"]):
        event["note"] = "양측 0점 또는 기록 미확인 경기 제외"
    attach_replays(event)
    if candidates or old.get("clubReplays"):
        import club_replays
        club_replays.attach(event, old, candidates or {})
    mr.save(path, event)
    print(title, len(event["matches"]), "/", event["total"])


def refresh(calendar, now, late=False):
    seen = set()
    for tour in calendar.get("KBF", {}).get("items", []):
        source = re.fullmatch(re.escape(BASE) + r'pList\?pIdx=(\d+)', tour.get("url") or "")
        if not source or tour.get("cancelledBy") or tour.get("cancellationUrl"):
            continue
        start = datetime.fromisoformat(tour["start"]).replace(tzinfo=KST)
        end = datetime.fromisoformat(tour.get("end") or tour["start"]).replace(tzinfo=KST)
        stop = end + timedelta(days=15 if late else 1, hours=3)
        if not start <= now < stop or source[1] in seen:
            continue
        seen.add(source[1])
        try:
            candidates = None
            for mx, part, url in divisions(source[1]):
                # Only the regular catch-up job searches for late recordings.
                # Share one pass across all divisions, never the 15-minute loop.
                if late and candidates is None:
                    import club_replays
                    candidates = club_replays.discover(tour, now)
                try:
                    collect(tour, mx, part, url, candidates)
                except (OSError, ValueError) as error:
                    print(f"::warning::KBF {mx} kept prior results: {error}")
        except (OSError, ValueError) as error:
            print(f"::warning::KBF {source[1]} division list unavailable: {error}")
