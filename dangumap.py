"""Collect dated tournaments listed by Dangumap, including its past-event archive."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit, urljoin

from tournament_notices import MAP, Bulletin, add_title_handicap, download, facts_in_text, same_edition


def event_path(url):
    parsed = urlsplit(url)
    path = unquote(parsed.path).rstrip("/") + "/"
    if parsed.scheme == "https" and parsed.hostname in {"www.dangumap.com", "dangumap.com"} and re.fullmatch(r"/대회/\d{8}-[^/]+/", path):
        return path
    return ""


def read_html(url):
    blob, _, charset = download(url)
    return blob.decode(charset)


def visible(fragment):
    return " ".join(Bulletin(fragment, MAP).text.split())


def detail(html, url):
    title = re.search(r"<h1\b[^>]*>(.*?)</h1>", html, re.S | re.I)
    fields = {visible(k): visible(v) for k, v in re.findall(r"<tr\b[^>]*>\s*<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", html, re.S | re.I)}
    day = re.search(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", fields.get("일시", ""))
    if not title or not day or not visible(title[1]):
        raise ValueError("Missing tournament name or date")
    start = date(*map(int, day.groups()))
    row = dict(name=visible(title[1]), start=start.isoformat(), end=start.isoformat(), url=url,
               rulesUrl=url, place=fields.get("장소", ""), groups=["당구장·동호인"])
    if fields.get("참가비"):
        row["fee"] = fields["참가비"]
    # Keep nearby events, registration widgets and navigation out of the evidence.
    body = re.split(r"<h2[^>]*>\s*(?:주최 구장|[^<]*다른 대회|대회 일정을)", html[title.end():], maxsplit=1)[0]
    sections = {visible(name): [visible(item) for item in re.findall(r"<li\b[^>]*>(.*?)</li>", content, re.S)]
                for name, content in re.findall(r"<h2\b[^>]*>(경기 방식|참가 접수)</h2>\s*<ul\b[^>]*>(.*?)</ul>", body, re.S)}
    rules = []
    for part in sections.get("경기 방식", []):
        if rules and rules[-1].count("(") > rules[-1].count(")"):
            rules[-1] += ", " + part
        else:
            rules.append(part)
    for line in [fields["일시"], *rules]:
        line = re.sub(r"^(\d{1,2})/(\d{1,2})(?=\s*(?:\([월화수목금토일]\))?\s*[~～])", r"\1월 \2일", line)
        line = re.sub(r"([~～])\s*(\d{1,2})\s*(?=\([월화수목금토일]\))", r"\1\2일", line)
        span = re.match(r"(?:\d{4}년\s*)?(\d{1,2})월\s*(\d{1,2})일\s*(?:\([월화수목금토일]\))?\s*([~～·])\s*(?:(\d{1,2})월\s*)?(\d{1,2})일", line)
        if span and (int(span[1]), int(span[2])) == (start.month, start.day):
            month = int(span[4] or start.month)
            end = date(start.year + (month < start.month), month, int(span[5]))
            if end >= start and (span[3] != "·" or end == start + timedelta(days=1)):
                row["end"] = end.isoformat()
    add_title_handicap(row)
    terms = [fields[key] for key in ("참가 자격", "참가자격", "참가 대상") if fields.get(key)]
    for line in rules:
        if re.search(r"참가\s*자격|출전\s*자격|순수\s*(?:동호인|생활체육선수)|전국\s*동호인|동일\s*연령대|(?:회원|가입|핸디\s*인증)\s*필수|(?:참가|출전)\s*(?:가능|불가|제한)|(?:학생|연맹|프로|등록|PBA)\s*선수\s*제외|(?:합산|개인|클럽|3쿠션)\s*핸디.{0,12}\d+\s*점", line):
            if not re.search(r"입금|전화|01[016789][ -]?\d{3,4}", line):
                terms.append(line)
    if terms:
        row["eligibility"] = " · ".join(dict.fromkeys(terms))
    if re.search(r"동호인|순수\s*생활체육", row.get("eligibility", "")):
        row["audiences"] = ["동호인 참가"]
    entries = sections.get("참가 접수", [])
    entries += ["신청 마감 " + fields[key] for key in ("신청 마감", "신청마감", "접수 마감") if fields.get(key)]
    cutoff = facts_in_text("참가 접수\n" + "\n".join(entries), start)
    if cutoff.get("entryUntil") and cutoff["entryUntil"] <= row["end"]:
        row.update(entryUntil=cutoff["entryUntil"], deadlineSource=url)
        if cutoff.get("entryDeadline"):
            row["entryDeadline"] = cutoff["entryDeadline"]
    if any(re.search(r"문자.{0,4}(?:신청|접수)|(?:신청|접수).{0,4}문자", line) for line in entries):
        row["smsEntryGuide"] = url
    page = Bulletin(body, url)
    for href, label in page.links:
        if not href.startswith("https://"):
            continue
        if re.search("포스터", label) and re.search(r"\.(?:jpe?g|png|webp)$", urlsplit(href).path, re.I):
            row["posterUrl"] = href
        elif re.search("주최.*공고|공고 원문|원문 보기", label):
            row["originalNoticeUrl"] = href
        elif re.search("공식 요강|대회 요강", label):
            row["rulesUrl"] = href
    for tag in re.findall(r"<img\b[^>]+>", body, re.I):
        if re.search(r"""alt=["'][^"']*포스터""", tag):
            sources = Bulletin(tag, url).images
            if sources and sources[0].startswith("https://"):
                row.setdefault("posterUrl", sources[0])
    for script in re.findall(r'<script\b[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            event = json.loads(script)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("@type") == "SportsEvent":
            if event.get("eventStatus", "").endswith("/EventCancelled"):
                row["cancellationUrl"] = url
            if event.get("endDate") and event.get("startDate", "")[:10] == row["start"]:
                end = date.fromisoformat(event["endDate"][:10])
                if end >= date.fromisoformat(row["end"]):
                    row["end"] = end.isoformat()
    return row


def apply_reviews(feed, reviews=None):
    """Attach source-checked terms only to the exact dated edition."""
    if reviews is None:
        reviews = json.loads(Path(__file__).with_name("reviewed-dangumap.json").read_text("utf8"))
    for row in feed["items"]:
        review = reviews.get(event_path(row["url"]))
        if not review or row["start"] != review["start"]:
            continue
        fields = {key: value for key, value in review.items() if key != "start"}
        if "entryUntil" in fields and row.get("entryUntil") != fields["entryUntil"]:
            row.pop("entryDeadline", None)
        if "posterUrl" in fields:
            fields["posterNote"] = "주최 측 공고에서 확인"
        row.update(fields)
        row["reviewedFields"] = sorted(fields)
    return feed


def collect(now, previous, fetch=read_html):
    urls = sorted({urljoin(MAP, path) for href, _ in Bulletin(fetch(MAP), MAP).links if (path := event_path(href))})
    if not urls:
        raise ValueError("당구맵 대회 목록을 확인할 수 없습니다")
    prior = {row["url"]: row for row in previous.get("items", [])}
    today = now[:10]
    def load(url):
        old = prior.get(url)
        if old and old["end"] < today and previous.get("archiveCheckedDay") == today:
            return old, True
        try:
            return detail(fetch(url), url), True
        except (ValueError, OSError):
            return old, False
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(load, urls))
    complete = all(ok for _, ok in results)
    feed = {"items": [row for row, _ in results if row], "checked": now if complete else previous.get("checked")}
    if complete:
        feed["archiveCheckedDay"] = today
    else:
        feed["partial"] = True
    return apply_reviews(feed)


def link_editions(calendar):
    others = [r for source, feed in calendar.items() if source != "당구맵" for r in feed.get("items", [])]
    for row in calendar.get("당구맵", {}).get("items", []):
        row.pop("matchedUrls", None)
        dated = [r for r in others if r["start"] == row["start"]]
        direct = [r for r in dated if any(event_path(r.get(k, "")) == event_path(row["url"])
                  for k in ("rulesUrl", "deadlineSource", "smsEntryGuide"))]
        notice = row.get("originalNoticeUrl")
        by_notice = [r for r in dated if notice and (notice in (r.get("url"), r.get("rulesUrl")) or
                     notice in {f"https://cafe.naver.com/pardus/{pid}" for pid in r.get("repostIds", [])})]
        reviewed = [r for r in dated if r.get("mapUrl") == row["url"]]
        matches = reviewed or direct or by_notice or [r for r in dated if same_edition(row, r)]
        if len(matches) == 1:
            row["matchedUrls"] = [matches[0]["url"]]
