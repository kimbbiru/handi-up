"""Refresh the public ranking tables and article previews used by the static site."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from itertools import count
import json
import argparse
from pathlib import Path
import re
import ssl
import subprocess
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from pardus_posters import PosterReader, public_image
import dangumap
from tournament_notices import add_title_handicap, refresh_notices, link_calendar_sources

ROOT = Path(__file__).resolve().parent
FILE = ROOT / "briefing-data.js"
PREFIX = "window.HANDI_BRIEFING = "
RANKS = {"PBA":"pba","LPBA":"pba?division=LPBA","KBF 남자":"kbf","KBF 여자":"kbf?division=WOMEN","UMB 남자":"world","UMB 여자":"ladies"}
PUBLISHERS = {
    "MK빌리어드뉴스": ("https://mkbn.mk.co.kr/", r"/news/[^/]+/\d+"),
    "빌리어즈": ("https://www.thebilliards.kr/", r"/news/articleView\.html\?idxno=\d+"),
    "큐스포츠": ("https://cuesports.kr/", r"/20\d{6}[^/?#]*/?"),
}

def read(url):
    req = Request(url, headers={"User-Agent":"Mozilla/5.0 (compatible; HandiUp/1.0)"})
    with urlopen(req, timeout=16) as response:
        raw = response.read(4_000_000)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp949", errors="replace")

def plain(s):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", s)).split())

class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.meta = {}
        self.links = []
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta[a.get("property") or a.get("name")] = a.get("content") or ""
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])

def ranking(key, route, now):
    url = "https://records.bqu.kr/rankings/" + route
    html = read(url)
    table = re.search(r"<tbody\b[^>]*>(.*?)</tbody>", html, re.S | re.I)
    rows = []
    if table:
        for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1], re.S | re.I):
            cells = [plain(v) for v in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S | re.I)]
            if len(cells)==3 and cells[0].isdigit() and cells[2].replace(",","").isdigit():
                rows.append(cells)
    edition = re.search(r"기준:\s*([0-9-]+)", html)
    if not edition or not rows or rows[0][0] != "1":
        raise ValueError("Ranking table unavailable: " + key)
    return dict(url=url, edition=edition[1], checked=now, rows=rows)

def topic(text):
    for label, pattern in [("인터뷰","인터뷰|일문일답"),("용품","당구대(?!회)|용품|신제품|브랜드|용구|큐 제작|후원 협약"),("프로당구","[LP]*PBA|프로당구|팀리그"),("국제대회","월드컵|세계선수권|UMB|세계3쿠션"),("국내·동호인","전국|동호인|협회장|연맹|체육회|도민체전|KBF|한국오픈")]:
        if re.search(pattern, text, re.I):
            return label
    return "당구 소식"

def articles(name, config, now, previous):
    base, pattern = config
    urls = []
    previews = {}
    diagnostics = []
    if name == "큐스포츠":
        try:
            endpoint = "wp-json/wp/v2/posts?per_page=12&_embed=wp:featuredmedia&_fields=link,title,excerpt,date,_links,_embedded"
            for post in json.loads(read(urljoin(base,endpoint))):
                url = post["link"]
                if urlsplit(url).scheme != "https" or urlsplit(url).netloc != urlsplit(base).netloc:
                    continue
                title = plain(post["title"]["rendered"])
                desc = plain(post["excerpt"]["rendered"])
                media = post.get("_embedded",{}).get("wp:featuredmedia",[])
                image = media[0].get("source_url","") if media else ""
                if title and desc and urlsplit(image).scheme in ("http","https"):
                    previews[url] = dict(title=title,url=url,summary=desc[:110],image=image,
                                         date=post["date"][:10],topic=topic(title))
                    urls.append(url)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            diagnostics.append(f"posts: {exc}")
    if name == "큐스포츠" and not urls:
        try:
            feed = ElementTree.fromstring(read(urljoin(base,"feed/")).lstrip("\ufeff \r\n\t"))
            for item in feed.findall("./channel/item"):
                url = item.findtext("link", "").strip()
                if urlsplit(url).scheme == "https" and urlsplit(url).netloc == urlsplit(base).netloc and url not in urls:
                    urls.append(url)
                    content = item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded","")
                    photo = re.search(r"""<img\b[^>]*?\ssrc=["']([^"']+)""",content,re.I)
                    title = plain(item.findtext("title",""))
                    summary = plain(item.findtext("description",""))
                    if photo and title and summary and urlsplit(photo[1]).scheme in ("http","https"):
                        try:
                            date = parsedate_to_datetime(item.findtext("pubDate","")).astimezone(timezone(timedelta(hours=9))).date().isoformat()
                        except (TypeError,ValueError,OverflowError):
                            date = ""
                        previews[url] = dict(title=title,url=url,summary=summary[:110],image=unescape(photo[1]),
                                             date=date,topic=topic(title))
        except (OSError, ElementTree.ParseError) as exc:
            diagnostics.append(f"RSS: {exc}")
    if not urls:
        markup = read(base)
        if name == "큐스포츠":
            for section in re.findall(r"<article\b[^>]*>.*?</article>",markup,re.I|re.S):
                links = Page(section).links
                if links:
                    url = urljoin(base,links[0])
                    if urlsplit(url).scheme == "https" and urlsplit(url).netloc == urlsplit(base).netloc and url not in urls:
                        urls.append(url)
        for href in Page(markup).links:
            url = urljoin(base, href).split("#")[0]
            if urlsplit(url).netloc==urlsplit(base).netloc and re.fullmatch(pattern, url[len(base)-1:]) and url not in urls:
                urls.append(url)
    def article(url):
        if url in previews:
            return previews[url]
        try:
            html = read(url)
            p = Page(html).meta
            title = plain(p.get("og:title",""))
            desc = plain(p.get("og:description") or p.get("description",""))
            photo = urljoin(url, p.get("og:image","")) if p.get("og:image") else ""
            if not title or not desc or urlsplit(photo).scheme not in ("http","https"):
                return None
            desc = desc[:110].strip()
            if len(desc)==110: desc = desc.rsplit(" ",1)[0]+"…"
            stamp = p.get("article:published_time") or p.get("datePublished") or p.get("pubdate") or ""
            if not stamp and name == "MK빌리어드뉴스":
                posted = re.search(r"기사입력\s*:\s*(\d{4}\.\d{2}\.\d{2})",html)
                if posted:
                    stamp = posted[1].replace(".", "-")
            return dict(title=title,url=url,summary=desc,image=photo,date=stamp[:10],topic=topic(title))
        except (ValueError,OSError):
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        result = [v for v in pool.map(article,urls[:12]) if v]
    if not result:
        raise ValueError(f"No article previews: {name} ({len(urls)} links; {'; '.join(diagnostics)})")
    by_url = {i["url"]:i for i in result}
    for row in previous.get("items",[]):
        by_url.setdefault(row["url"],row)
    return dict(checked=now,items=list(by_url.values())[:24])

def event(name,start,end,place,url,groups):
    return dict(name=name,start=start,end=end,place=place,url=url,groups=groups)

def tour(division):
    url = "https://app.pbatour.org/mob/contest_new/admin/pba_info_lst.asp?playerType="+division
    rows = []
    markup = re.sub(r'<!--.*?-->', '', read(url), flags=re.S)
    for href,block in re.findall(r'<a\s+href="([^"]+)"[^>]*>\s*<dl\b[^>]*>(.*?)</dl>',markup,re.S|re.I):
        name = re.search(r'<dd class="w_short strong">(.*?)<', block)
        dates = re.search(r'(\d{4}-\d{2}-\d{2})\s*~\s*(\d{4}-\d{2}-\d{2})',block)
        if name and dates:
            source = urljoin(url,href)
            venue = ""
            if re.fullmatch(r'/mob/contest_new/admin/contest_result_sur\.asp\?TourCode=\d+',href):
                try:
                    detail = read(source)
                    info = next((h for h in Page(detail).links if re.fullmatch(r'/mob/contest_new/admin/contest_info\.asp\?TourCode=\d+',h) and h.split("=",1)[1]==href.split("=",1)[1]),None)
                    if info:
                        source = urljoin(url,info)
                        match = re.search(r'<span>\s*장소\s*</span>\s*<p>(.*?)</p>',read(source),re.S)
                        venue = plain(match[1]) if match else ""
                except OSError:
                    pass
            row = event(plain(name[1]),dates[1],dates[2],venue,source,[division])
            row["entryPortal"] = "https://www.pbatour.org/ko/pba/apply/index"
            if href.split("=",1)[-1] in ("275","276"):
                row["entryUntil"] = "2026-11-20"
                row["entryDeadline"] = "2026-11-20T16:00:00+09:00"
            rows.append(row)
    return rows

def international():
    url = "https://www.umb-carom.org/calendar"
    rows = []
    year = None
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>',read(url),re.S|re.I):
        cells = [plain(v) for v in re.findall(r'<td\b[^>]*>(.*?)</td>',tr,re.S|re.I)]
        if len(cells)==1 and re.fullmatch(r'[A-Za-z]+ \d{4}',cells[0]):
            year = cells[0][-4:]
        if not year or len(cells)!=5 or "3-cushion" not in cells[1].lower(): continue
        if re.search(r'junior|youth|under.?(17|21|25)',cells[1],re.I): continue
        d = re.fullmatch(r'(\d+)\s*(\w+)?\s*[-–]\s*(\d+)\s+(\w+)',cells[0])
        if not d: continue
        start = datetime.strptime(f"{d[1]} {d[2] or d[4]} {year}","%d %b %Y").date()
        end = datetime.strptime(f"{d[3]} {d[4]} {year}","%d %b %Y").date()
        groups = ["UMB 여자"] if re.search("Ladies|Women",cells[1],re.I) else ["UMB 오픈"] if "World Cup" in cells[1] else ["UMB 남자"]
        row = event(cells[1],start.isoformat(),end.isoformat(),cells[2],url,groups)
        if start.isoformat()=="2026-12-06" and "HURGHADA" in cells[2].upper():
            row.update(place="이집트 후르가다 · Stella Gardens Resort & Spa",
                       url="https://www.umb-carom.org/events/308",
                       entryUrl="https://files.umb-carom.org/Uploads/-1723730479WC%20Hurghada%202026_%20General%20Information_fixed.pdf",
                       entryUntil="2026-11-16")
        rows.append(row)
    return rows

def region_name(place):
    token = place.split()[0] if place.strip() else ""
    provinces = {"충청북도":"충북","충청남도":"충남","전라북도":"전북","전라남도":"전남",
                 "전북특별자치도":"전북","경상북도":"경북","경상남도":"경남"}
    short = provinces.get(token, token[:2])
    if short in "서울 경기 부산 대구 인천 광주 대전 울산 세종 강원 충북 충남 전북 전남 경북 경남 제주".split():
        return short
    return "해외" if token in ("일본","중국","베트남","튀르키예","이집트","프랑스","독일","네덜란드","벨기에","미국") else ""

def club_terms(html):
    visible = plain(re.sub(r'<script\b[^>]*>.*?</script>', ' ', html, flags=re.S|re.I))
    terms = {}
    section = re.search(r'출전 자격 안내\s*(.*?)\s*(?:핸디 적용|대회 기타 구성)',visible)
    style = re.search(r'경기 구분\s*(.*?)\s*출전 자격 안내',visible)
    if section:
        text = section[1]
        caption = text.replace("출전 조건 ", "기본 ").replace("핸디 인증 있음","핸디 인증 필요")
        caption = re.sub(r'\s+(여성|팀 합산 핸디|핸디 인증)', r' · \1',caption)
        terms["eligibility"] = ((style[1]+" · ") if style else "") + re.sub(r'(\d)\s+점',r'\1점',caption)
        for label,key in (("출전 조건","individual"),("여성","women"),("팀 합산 핸디","team")):
            bounds = re.search(re.escape(label)+r'\s*((?:\d+\s*점\s*(?:이상|이하)\s*)+)(?=여성|팀 합산|핸디 인증|$)',text)
            if bounds:
                terms[key] = {("min" if kind=="이상" else "max"):int(n)
                              for n,kind in re.findall(r'(\d+)\s*점\s*(이상|이하)',bounds[1])}
    fee = re.search(r'참가비\s*(무료|[\d,]+\s*원)(?:\s*(1인당|인당|팀당))?',visible)
    if fee:
        terms["fee"] = re.sub(r'\s+','',fee[1])
        if fee[2]:
            terms["fee"] += " ("+fee[2]+")"
        elif style and style[1]=="개인":
            terms["fee"] += " (1인)"
        elif style and style[1] in ("팀전","복식/스카치") and terms["fee"] not in ("0원","무료"):
            terms["fee"] += " (1인·팀 기준 미표기)"
    return terms

def clubs():
    base = "https://xn--2e0b78huaa.com"
    links = [x for x in dict.fromkeys(Page(read(base+"/")).links) if re.fullmatch(r'/competitions/[a-zA-Z0-9]+/detail',x)]
    result = []
    for path in links[:12]:
        html = read(base+path)
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>',html,re.S):
            row = json.loads(block)
            if row.get("@type")!="SportsEvent" or not row.get("startDate"): continue
            def day(key):
                return datetime.fromisoformat(row[key].replace("Z","+00:00")).astimezone(timezone(timedelta(hours=9))).date().isoformat()
            place = row.get("location",{})
            item = event(row["name"].strip(),day("startDate"),day("endDate") if row.get("endDate") else day("startDate"),(place.get("address",{}).get("addressLocality","")+" "+place.get("name","")).strip(),base+path,["당구장·동호인"])
            item["region"] = region_name(place.get("address",{}).get("addressRegion",""))
            item.update(club_terms(html))
            apply_path = path.removesuffix("/detail")+"/apply"
            if apply_path in Page(html).links:
                item["entryUrl"] = base+apply_path
                action = re.search(r'<a\b[^>]*\bhref="'+re.escape(apply_path)+r'"[^>]*>(.*?)</a>',html,re.S)
                label = plain(action[1]) if action else ""
                if label in ("참가하기","참가 신청"):
                    item["entryState"] = "open"
                elif label == "대기 신청":
                    item["entryState"] = "waitlist"
            deadline = re.search(r'참가마감시간\s*(\d{4})년\s*(\d+)월\s*(\d+)일\s*(\d{1,2}):(\d{2})',plain(html))
            if deadline:
                cutoff = datetime(*map(int,deadline.groups()),tzinfo=timezone(timedelta(hours=9)))
                item.update(entryUntil=cutoff.date().isoformat(),entryDeadline=cutoff.isoformat(),deadlineSource=item["url"])
            result.append(item)
    return result

ENTRY_BOARD = "https://result.sports.or.kr/BI/INF101.do"

PARDUS_API = "https://apis.naver.com/cafe-web/cafe-boardlist-api/v1/cafes/24485008/menus/265/articles"
PARDUS_DATE = re.compile(
    r'(?<!\d)(?:(\d{4}|\d{2})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일'
    r'|\((\d{1,2})/(\d{1,2})\)\s*([월화수목금토일])요일'
)

def pardus_date(match,posted):
    year,month,day,slash_month,slash_day,weekday=match.groups()
    if weekday:
        month,day=slash_month,slash_day
    # A December post often announces January of the next year.
    choices=[2000+int(year) if len(year)==2 else int(year)] if year else range(posted.year-1,posted.year+2)
    valid=[]
    for y in choices:
        try:
            valid.append(datetime(y,int(month),int(day)).date())
        except ValueError:
            continue
    if valid:
        nearest = min(valid,key=lambda date:abs((date-posted).days))
        if not weekday or "월화수목금토일"[nearest.weekday()] == weekday:
            return nearest.isoformat()

POSTER_HOST_FIELDS = ("posterOrganizer", "posterOperator")

def apply_reviewed_editions(feed):
    """Attach checked schedules to their exact announcement IDs, including reposts."""
    editions = json.loads((ROOT / "reviewed-tournaments.json").read_text("utf-8"))
    for edition in editions:
        primary = edition["postId"]
        ids = {primary, *edition["reposts"]}
        article_numbers = {str(i) for i in ids}
        facts = edition["facts"]
        matches = [row for row in feed["items"] if row.get("postId") in ids]
        notices = [n for n in feed["notices"] if n["url"].rsplit("/", 1)[-1] in article_numbers]
        # A new date in a subsequent bulletin takes precedence over this review.
        if any(row["start"] != facts["start"] for row in matches):
            continue
        original = next((r for r in matches if r["postId"] == primary), {})
        url = f"https://cafe.naver.com/pardus/{primary}"
        row = {**facts, **original, "postId": primary, "url": url,
               "stableId": original.get("stableId") or edition.get("stableId") or f"notice-{primary}",
               "name": facts["name"], "place": facts["place"], "groups": ["당구장·동호인"],
               "audiences": ["동호인 참가"]}
        row["repostIds"] = sorted(set(edition["reposts"]) | set(original.get("repostIds", [])))
        if facts.get("cancelledBy"):
            row.update(cancelledBy=facts["cancelledBy"], entryState="closed", entryNote=facts["entryNote"])
        if facts.get("entryUntil") and not original.get("entryUntil"):
            row["_reviewCutoff"] = True
        row["_summary"] = "\n".join(n["_summary"] for n in matches + notices if n.get("_summary"))
        if not row["_summary"]:
            row.pop("_summary")
        if original.get("entryUntil") and original["entryUntil"] != facts.get("entryUntil"):
            if not original.get("deadlineSource"):
                row.pop("deadlineSource", None)
            row.pop("entryDeadline", None)
            if original.get("entryDeadline"):
                row["entryDeadline"] = original["entryDeadline"]
        feed["items"] = [r for r in feed["items"] if r not in matches] + [row]
        feed["notices"] = [n for n in feed["notices"] if n not in notices]
    return feed

PARDUS_NOTICES = PARDUS_API.split("/menus/")[0] + "/notices/menus/265"
PARDUS_WINDOW_DAYS = 90


def pardus_listing(url):
    rows = json.loads(read(url)).get("result", {}).get("articleList")
    if not isinstance(rows, list):
        raise ValueError("공고 목록 형식 변경")
    return rows


def board_subject(title):
    title = re.sub(r"010[- .]?\d{4}[- .]?\d{4}", "", plain(title)).strip()
    if re.search(r"포켓볼|스누커", title):
        return ""
    return title if re.search(r"대회|스카치|시합|갠빼이|개인전|단체전|챌린지|첼린지|\d+\s*(?:점\s*)?이하|[0-9]+강|대진표|잔여\s*(?:석|자리)|추가\s*접수", title) else ""


def pardus_board(today, previous, load=pardus_listing):
    zone = timezone(timedelta(hours=9))
    cutoff = (today - timedelta(days=PARDUS_WINDOW_DAYS - 1)).isoformat()
    posts, candidates = {}, {}
    ok = True
    known = {aid for row in previous.get("items", []) for aid in [row["postId"], *row.get("repostIds", [])]}
    def accept(item, pinned, page):
        aid = item.get("articleId")
        if not isinstance(aid, int) or item.get("menuId") != 265 or item.get("blindArticle") or not item.get("writeDateTimestamp"):
            return
        posted = datetime.fromtimestamp(item["writeDateTimestamp"]/1000, zone).date()
        if not pinned and posted.isoformat() < cutoff:
            return
        title = board_subject(item.get("subject", ""))
        if not title:
            return
        if aid in posts:
            return
        post = {"postId": aid, "name": title, "posted": posted.isoformat()}
        if pinned:
            post["pinned"] = True
        posts[aid] = post
        if re.search(r"대진표|대회\s*결과|회원\s*모집", title):
            return
        if pinned or page <= 2 or (aid not in known and any(
                (pardus_date(m, posted) or "") >= cutoff for m in PARDUS_DATE.finditer(title))):
            candidates[aid] = {**item, "subject": title}

    try:
        for row in load(PARDUS_NOTICES):
            accept(row.get("item", {}), True, 0)
    except (OSError, ValueError):
        ok = False
    last_oldest = None
    try:
        for page in count(1):
            listing = load(f"{PARDUS_API}?page={page}&pageSize=50&sortBy=LATEST&viewType=L")
            times = []
            for row in listing:
                if row.get("type") != "ARTICLE":
                    continue
                item = row.get("item", {})
                if item.get("writeDateTimestamp"):
                    times.append(item["writeDateTimestamp"])
                accept(item, False, page)
            if len(listing) < 50:
                break
            if not times or (last_oldest is not None and min(times) >= last_oldest):
                raise ValueError("게시판 페이지가 진행되지 않음")
            last_oldest = min(times)
            if datetime.fromtimestamp(last_oldest/1000, zone).date().isoformat() < cutoff:
                break
    except (OSError, ValueError):
        ok = False
    if not ok:
        for post in previous.get("boardPosts", []):
            if post.get("pinned") or post["posted"] >= cutoff:
                posts.setdefault(post["postId"], post)
    return sorted(posts.values(), key=lambda r: (bool(r.get("pinned")), r["postId"]), reverse=True), list(candidates.values()), ok


def reconcile_pardus_editions(feed, reviews=None):
    """Link explicitly verified notices to one dated edition, keeping older saved-event IDs."""
    if reviews is None:
        reviews = json.loads((ROOT / "pardus-edition-links.json").read_text(encoding="utf-8"))
    posts = {post["postId"]: post for post in feed.get("boardPosts", [])}
    notices = {row["postId"]: row for row in feed.get("notices", [])}
    rows = list(feed["items"])
    for review in reviews:
        primary = review["postId"]
        members = {primary, *review["related"]}
        candidates = [row for row in rows if members.intersection([row["postId"], *row.get("repostIds", [])])]
        if any(row["start"] != review["start"] for row in candidates):
            continue
        if not candidates and not (members & (posts.keys() | notices.keys())):
            continue
        candidates.sort(key=lambda row: row["postId"] != primary)
        row = dict(candidates[0]) if candidates else {}
        if candidates and row["postId"] not in members:
            primary = row["postId"]
        aliases = set()
        for candidate in candidates:
            for field, value in candidate.items():
                if not row.get(field) and value:
                    row[field] = value
            members.update([candidate["postId"], *candidate.get("repostIds", [])])
            aliases.update(candidate.get("pinAliases", []))
            if candidate.get("stableId"):
                aliases.add(candidate["stableId"])
        row.update({key: value for key, value in review.items() if key != "related"})
        row.setdefault("end", review["start"])
        row.setdefault("groups", [])
        row.setdefault("stableId", f"notice-{primary}")
        row.setdefault("posted", posts.get(primary, {}).get("posted", ""))
        row["postId"] = primary
        row["url"] = f"https://cafe.naver.com/pardus/{primary}"
        row["repostIds"] = sorted(members - {primary})
        if aliases - {row["stableId"]}:
            row["pinAliases"] = sorted(aliases - {row["stableId"]})
        if row.get("cancelledBy") or row.get("cancellationUrl"):
            row["entryState"] = "closed"
        rows = [existing for existing in rows if existing not in candidates]
        rows.append(row)
        for member in members:
            notices.pop(member, None)
    feed["items"] = sorted(rows, key=lambda r: (r["start"], r["postId"]))
    feed["notices"] = list(notices.values())
    return feed


def pardus(now,previous):
    today=datetime.fromisoformat(now).date()
    zone=timezone(timedelta(hours=9))
    dated={}
    notices={}
    seen_posts=set()
    posters=PosterReader()
    prior_images={r["posterUrl"]:r for r in previous.get("items",[]) if r.get("posterId") and r.get("posterUrl")}
    last_id=previous.get("latestPostId") or max((r["postId"] for r in previous.get("items",[])),default=0)
    board_posts, candidates, listing_ok = pardus_board(today, previous)
    for item in candidates:
        aid = item["articleId"]
        title = item["subject"]
        seen_posts.add(aid)
        url=f"https://cafe.naver.com/pardus/{aid}"
        posted=datetime.fromtimestamp(item["writeDateTimestamp"]/1000,zone).date()
        image=item.get("representImage")
        if not isinstance(image,str) or not public_image(image): image=""
        facts=posters.read(image,posted)
        cached_image=prior_images.get(image) if image and (image,posted.isoformat()) not in posters.urls else None
        if cached_image:
            facts={k:cached_image[k] for k in ("start","end","place","fee","region","entryUntil","entryDeadline","eligibility","entryFrom",*POSTER_HOST_FIELDS) if k in cached_image}
            if cached_image.get("deadlineSource") != image:
                facts.pop("entryUntil", None)
                facts.pop("entryDeadline", None)
            for group in ("individual","team","women"):
                for bound,score in cached_image.get(group,{}).items():facts[group+bound.title()]=score
        held=[];deadline=None
        for m in PARDUS_DATE.finditer(title):
            date=pardus_date(m,posted)
            if not date: continue
            before=title[max(0,m.start()-18):m.start()]
            after=title[m.end():m.end()+18]
            if re.search(r'대진표|추첨|발표|환불|입금',before) or re.match(r'\s*(?:까지\s*)?(?:대진표|추첨|발표|환불)',after):
                continue
            if re.search(r'(?:접수|신청)\s*(?:마감일?|기한)\s*[:：(~까지]*\s*$',before) or re.match(r'\s*(?:까지\s*(?:추가\s*)?(?:접수|신청)|(?:신청|접수)\s*마감)',after):
                deadline=date
            elif re.search(r'접수|신청',before) or re.match(r'\s*까지',after):
                continue
            else: held.append(date)
        token=re.sub(r'[\W_]+','',title).lower()
        conflict=bool(held and facts.get("start") and facts["start"] not in held)
        if conflict: facts={}
        if not held and facts.get("start"): held.append(facts["start"])
        if len(held)!=1 or (re.search(r'\d\s*일\s*[~～–-]\s*\d',title) and not facts.get("end")):
            notice=dict(name=title,url=url,posted=posted.isoformat(),_summary=plain(item.get("summary") or ""))
            if deadline:notice["entryUntil"]=deadline
            notice.update({k:facts[k] for k in POSTER_HOST_FIELDS if k in facts})
            if image: notice["posterUrl"]=image
            notices[aid]=notice
            continue
        day=held[0]
        venue=re.search(r'([가-힣A-Za-z0-9]+\s*(?:캐롬클럽|당구클럽|당구카페|빌리어드클럽|빌리어드|당구장))',title)
        cap=re.search(r'(\d+)\s*(?:점\s*(?:이하|K)|이하|언더)',title,re.I)
        signature=token
        anchor=venue or re.search(r'([A-Za-z]{2,}배|까리뇨|오대산|평창\s*김치배)',title)
        if anchor and cap:
            series=re.sub(r'\s+','',anchor[1]).lower()
            if "김치배" in token and ("오대산" in token or "평창" in token): series="평창오대산김치배"
            discipline=re.search(r'스카치|[2-4]인팀|[2-4]인\s*챌린지|갠빼이|단체전',title.replace("겐빼이","갠빼이"))
            signature="|".join((series,cap[1],discipline[0] if discipline else ""))
        key="pardus|"+day+"|"+signature
        row=event(title,day,facts.get("end",day),venue[1] if venue else "",url,[])
        row.update(stableId=key,postId=aid,posted=posted.isoformat(),_summary=plain(item.get("summary") or ""))
        area=re.search(r'(?<![가-힣])(서울|부산|인천|대구|대전|울산|세종|경기도|강원도|충북|충남|전북|전남|경북|경남|제주)(?:특별시|광역시|도)?(?=[\s)·]|$)',title)
        if area: row["region"]=region_name(area[1])
        city=re.search(r'(의정부|김포|하남|부천|용인|천안|동대문구|도봉구)',title)
        if city and "region" not in row:
            row["region"]={"천안":"충남","동대문구":"서울","도봉구":"서울"}.get(city[1],"경기")
        if deadline: row.update(entryUntil=deadline,deadlineSource=url)
        if re.search(r'마감\s*(?:되었|됐|완료)|(?:접수|신청)\s*마감\s*$',title): row["entryState"]="closed"
        elif re.search(r'잔여\s*(?:자리|석)?\s*[1-9]\d*\s*(?:자리|팀|명|석)|잔여석\s*있습니다|신청을\s*더\s*받겠습니다',title):
            row.update(entryState="open",entryUrl=url,
                       entryChecked=datetime.fromtimestamp(item["writeDateTimestamp"]/1000,zone).isoformat(timespec="seconds"))
        if re.search(r'대회\s*취소(?:\s*(?:안내|공지)|\s*$)',title):
            row.update(cancelledBy=aid, entryState="closed")
        if cap and re.search(r'개인전',title):
            row.update(individual={"max":int(cap[1])},eligibility="개인 핸디 "+cap[1]+"점 이하 · 세부 조건 원문 확인")
        fee=re.search(r'참가비\s*[:：]?\s*(팀당|1인당|인당)?\s*(\d[\d,]*)\s*(만원|만|원)',title)
        if fee:
            amount=int(fee[2].replace(",",""))*(10000 if fee[3].startswith("만") else 1)
            row["fee"]=f"{amount:,}원"+(" ("+fee[1]+")" if fee[1] else "")
        if image: row["posterUrl"]=image
        if conflict:row["posterNote"]="포스터와 게시글의 개최일이 달라 게시글 날짜로 표시"
        if facts:
            for field in ("place","fee","region","entryUntil",*POSTER_HOST_FIELDS):
                if facts.get(field) and not (field in ("fee","entryUntil") and row.get(field)):row[field]=facts[field]
            if facts.get("entryUntil") and not deadline:
                row["deadlineSource"] = image
            if facts.get("entryDeadline") and facts.get("entryUntil")==row.get("entryUntil"):
                row["entryDeadline"]=facts["entryDeadline"]
            if facts.get("entryFrom"):row["entryFrom"]=facts["entryFrom"]
            conditions=[]
            for group,label in (("individual","개인"),("women","여성"),("team","팀 합산")):
                bounds=dict(row.get(group,{}))
                for bound,word in (("min","이상"),("max","이하")):
                    score=facts.get(group+bound.title())
                    if score and bound not in bounds:bounds[bound]=score
                    if bound in bounds:conditions.append(f"{label} {bounds[bound]}점 {word}")
                if bounds:row[group]=bounds
            if facts.get("eligibility") or conditions:row["eligibility"]=facts.get("eligibility") or " · ".join(conditions)
            row["posterNote"]="이전에 확인한 공개 포스터" if cached_image else "공개 포스터 반영"
            row["posterId"]=cached_image["posterId"] if cached_image else posters.digests[image]
        dated[aid]=row
    for row in previous.get("items",[]):
        if row["postId"] not in seen_posts and (not listing_ok or row["end"] >= (today - timedelta(days=PARDUS_WINDOW_DAYS - 1)).isoformat()):
            dated[row["postId"]]=dict(row)
    feed=apply_reviewed_editions(dict(checked=now,items=list(dated.values()),notices=list(notices.values())))
    result=refresh_notices(feed,previous,posters)
    result["boardPosts"] = board_posts
    reconcile_pardus_editions(result)
    for row in result["items"]:
        add_title_handicap(row)
    result["latestPostId"]=max(seen_posts|{last_id}) if listing_ok else last_id
    reposts=sum(len(r.get("repostIds", [])) for r in result["items"])
    pending=sum(bool(r.get("deadlineCheck")) for r in result["items"]+result["notices"])
    print(f"Tournament notices: {len(result['items'])} dated events, {reposts} reposts, {pending} deadlines to recheck")
    if not listing_ok:
        result["checked"] = previous.get("checked")
        result["partial"] = True
        print("Notice list unavailable; rechecked known sources")
    posters.finish()
    return result


def read_entry_board(url=ENTRY_BOARD):
    try:
        return read(url)
    except URLError as exc:
        if not isinstance(exc.reason,ssl.SSLCertVerificationError):
            raise
        # The system HTTP client may have additional trusted CA certificates.
        try:
            response = subprocess.run(["curl","--fail","--silent","--show-error","--max-time","16",url],
                                      check=True,capture_output=True,timeout=20)
        except subprocess.SubprocessError as error:
            raise OSError("Official entry board unavailable") from error
        return response.stdout.decode("utf-8")

def attach_entry_division(row, html):
    field = re.search(r"<th\b[^>]*>\s*대회명\s*</th>\s*<td\b[^>]*>(.*?)</td>", html, re.I|re.S)
    if not field:
        return
    title = plain(field[1])
    match = re.fullmatch(r"(.*?)\s*\(([^()]+)\)\s*", title)
    if not match or "".join(match[1].split()) != "".join(row["name"].split()):
        return
    kinds = [k.strip() for k in re.split(r"[·,/]", match[2])]
    labels = {"전문체육":"선수 출전", "생활체육":"동호인 참가"}
    if all(k in labels for k in kinds):
        row.update(entryDivision=" · ".join(kinds), audiences=list(dict.fromkeys(labels[k] for k in kinds)))


def entry_calendar(now, previous):
    rows = entry_board(read_entry_board())
    if not rows:
        raise ValueError("No official entry dates")
    saved = {r["entryUrl"]:r for r in previous.get("items",[]) if r.get("entryUrl") and r.get("entryDivision")}
    partial = False
    for row in rows:
        url = row.get("entryUrl")
        old = saved.get(url)
        if not url or row["end"] < now[:10]:
            if old and old["name"] == row["name"] and old["start"] == row["start"]:
                row.update(entryDivision=old["entryDivision"], audiences=old["audiences"])
            continue
        try:
            attach_entry_division(row, read_entry_board(url))
        except (OSError,ValueError):
            partial = True
            if old and old["name"] == row["name"] and old["start"] == row["start"]:
                row.update(entryDivision=old["entryDivision"], audiences=old["audiences"])
    return dict(checked=now, items=rows, partial=partial)


def entry_board(html):
    rows = []
    zone = timezone(timedelta(hours=9))
    for tr in re.findall(r'<tr\b[^>]*>(.*?)</tr>',html,re.S|re.I):
        cells = [plain(cell) for cell in re.findall(r'<td\b[^>]*>(.*?)</td>',tr,re.S|re.I)]
        if len(cells)!=6 or re.search(r'포켓|스누커|잉글리시|10볼|9볼',cells[1]): continue
        dates = re.fullmatch(r'(\d{4}\.\d{2}\.\d{2})\s*~\s*(\d{4}\.\d{2}\.\d{2})',cells[3])
        period = re.fullmatch(r'(\d{2}\.\d{2}\.\d{2} \d{2}:\d{2})\s*~\s*(\d{2}\.\d{2} \d{2}:\d{2})',cells[4])
        if not dates or not period: continue
        opening = datetime.strptime(period[1],"%y.%m.%d %H:%M").replace(tzinfo=zone)
        cutoff = datetime.strptime(str(opening.year)+"."+period[2],"%Y.%m.%d %H:%M").replace(tzinfo=zone)
        if cutoff<opening: cutoff=cutoff.replace(year=cutoff.year+1)
        row = event(cells[1],dates[1].replace(".","-"),dates[2].replace(".","-"),cells[2],ENTRY_BOARD,["KBF 대회"])
        detail = re.search(r"""fnEventInfo\(\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*\)""", tr)
        if detail:
            row["entryUrl"] = f"https://result.sports.or.kr/BI/INF102.do?classCd={detail[1]}&toCd={detail[2]}"
        else:
            row["entryPortal"] = ENTRY_BOARD
        row.update(region=region_name(cells[2]),entryFrom=opening.isoformat(),entryUntil=cutoff.date().isoformat(),entryDeadline=cutoff.isoformat(),
                   entryState={"모집중":"open","모집완료":"closed","모집예정":"upcoming"}.get(cells[5],"unknown"))
        rows.append(row)
    return rows

GYEONGGI_NOTICE = "https://www.gbpa.or.kr/club/competition_view.php?bc_id=429&cb_id=cb_goyang"


GYEONGGI_BOARD = "https://www.gbpa.or.kr/gbpa/competition_list.php"


def gyeonggi_calendar(now, previous):
    saved = {}
    for row in previous.get("items", []):
        saved.setdefault(row["url"], []).append(row)
    notices = {GYEONGGI_NOTICE: ("", "")}
    board = read(GYEONGGI_BOARD)
    trs = re.findall(r"<tr\b[^>]*>(.*?)</tr>",board,re.I|re.S)
    found_board = False
    for tr in trs:
        link = re.search(r'<a\s+href="competition_view\.php\?bc_id=(\d+)(?:&amp;)?">(.*?)</a>',tr,re.I|re.S)
        if not link:
            continue
        found_board = True
        title = plain(link[2])
        if not re.search(r"3\s*(?:쿠션|C\b)",title,re.I) or link[1]=="429":
            continue
        url = urljoin(GYEONGGI_BOARD,"competition_view.php?bc_id="+link[1])
        cells = [plain(td) for td in re.findall(r"<td\b[^>]*>(.*?)</td>",tr,re.I|re.S)]
        status = cells[-1]
        period = re.fullmatch(r"(\d\d-\d\d-\d\d)\s*~\s*(\d\d-\d\d-\d\d)",cells[1]) if len(cells)>1 else None
        current = period and ("20"+period[2]) >= now[:10]
        if current or status in ("신청가능","접수중","접수예정","신청예정") or url in saved:
            notices[url] = (title,status)
    if not found_board:
        raise ValueError("Organizer event list unavailable")
    for url,old_rows in saved.items():
        if (url not in notices and any(r.get("end","") >= now[:10] for r in old_rows)
                and re.fullmatch(r"https://www\.gbpa\.or\.kr/gbpa/competition_view\.php\?bc_id=\d+",url)):
            notices[url] = ("","")
    partial = False
    for url,(title,status) in notices.items():
        try:
            saved[url] = gyeonggi_notice(read(url),url,title,status)
        except (ValueError,OSError,KeyError) as exc:
            print("Keeping previous organizer notice:",url,exc)
            for row in saved.get(url, []):
                if row.get("entryState") in ("open","waitlist"):
                    row["entryState"] = "unknown"
            partial = True
    return dict(checked=now,partial=partial,items=[r for rows in saved.values() for r in rows])


def gyeonggi_notice(html,url=GYEONGGI_NOTICE,listed_title="",listed_status=""):
    cells = {plain(k):plain(v) for k,v in re.findall(r"<th\b[^>]*>(.*?)</th>\s*<td\b[^>]*>(.*?)</td>", html, re.I|re.S)}
    start, end = [datetime.fromisoformat(s).date() for s in re.findall(r"\d{4}-\d{2}-\d{2}",cells["대회기간"])]
    if end < start or not cells["대회명"] or not cells["장소"]:
        raise ValueError("Incomplete organizer schedule")
    if listed_title and cells["대회명"] != listed_title:
        raise ValueError("Organizer title differs from listing")
    groups = ["KBF 지역","지역 협회"]
    row = event(cells["대회명"],start.isoformat(),end.isoformat(),cells["장소"],url,groups)
    row.update(rulesUrl=url,entryUrl=url)
    region = region_name(cells["장소"])
    if url == GYEONGGI_NOTICE or (cells["장소"].startswith("포천") and "포천시" in cells.get("주최","")):
        region = "경기"
    if region:
        row["region"] = region
    hours = re.findall(r"(\d{4}-\d{2}-\d{2})\s+(\d{1,2})\s*(?:시|:)\s*(?:(\d{1,2})\s*분?)?",cells["신청기간"])
    if len(hours) == 2:
        def local_time(parts):
            day, hour, minute = parts
            return datetime.fromisoformat(day).replace(tzinfo=timezone(timedelta(hours=9))) + timedelta(hours=int(hour),minutes=int(minute or 0))
        opening, cutoff = map(local_time,hours)
        if cutoff < opening:
            raise ValueError("Invalid registration period")
        row.update(entryFrom=opening.isoformat(),entryUntil=hours[1][0],entryDeadline=cutoff.isoformat())
    else:
        days = re.findall(r"\d{4}-\d{2}-\d{2}",cells["신청기간"])
        if len(days)==2:
            row["entryUntil"]=days[-1]
    if row.get("entryUntil"):
        row["deadlineSource"] = url
        status = re.sub(r"\s+","",cells.get("접수상태") or listed_status)
        row["entryState"] = {"접수중":"open","신청가능":"open","마감":"closed","접수마감":"closed",
                             "접수예정":"upcoming","신청예정":"upcoming"}.get(status,"unknown")

    # This entry form covers the professional division. The organizer lists
    # recreational Scotch matches and their separate cutoff in the same notice.
    body=plain(re.sub(r"<!--.*?-->|<script\b[^>]*>.*?</script>", "", html, flags=re.I|re.S))
    pro_rows = [plain(tr) for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>",html,re.I|re.S)]
    pro_rows = [tr for tr in pro_rows if re.search(r"캐롬\s*3쿠션.*등록선수",tr)]
    fees = [re.search(r"([\d,]+)\s*원",tr) for tr in pro_rows]
    if fees and all(fees) and len({m[1] for m in fees}) == 1:
        row["fee"] = "1인 " + fees[0][1] + "원"
    if url != GYEONGGI_NOTICE:
        divisions = [plain(tr) for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>",html,re.I|re.S) if "캐롬" in plain(tr)]
        if divisions and all("전문체육" in d and "등록선수, 학생선수" in d for d in divisions):
            row.update(audiences=["선수 출전"],eligibility="등록선수, 학생선수")
        return [row]
    program=re.search(r"생활체육선수부\s*3\s*쿠션\s*스카치(.*?)폐회식",body,re.S)
    if not program:
        return [row]
    dates=[datetime(int(y),int(m),int(d)).date() for y,m,d in re.findall(r"(20\d{2})\.\s*(\d{1,2})\.\s*(\d{1,2})",program[1])]
    if not dates:
        raise ValueError("Scotch schedule is present without readable dates")
    club=event(row["name"]+" (생활체육 스카치)",min(dates).isoformat(),max(dates).isoformat(),row["place"],url,groups)
    club.update(stableId=url+"#scotch",region=row["region"],rulesUrl=url,noticeUrl=url,audiences=["동호인 참가"])
    if re.search(r"네이버밴드\s*빌리존당구대회에서\s*참가신청\s*후\s*계좌입금",body):
        club["entryNote"]="네이버 밴드 ‘빌리존당구대회’에서 참가 신청 후 계좌 입금"
    deadline=re.search(r"동호인선수\s*마감\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일",body)
    if deadline:
        month,day=map(int,deadline.groups())
        year=min(dates).year-int(month>min(dates).month)
        club["entryUntil"]=datetime(year,month,day).date().isoformat()
        club["deadlineSource"]=url
    row["name"]+=" (전문선수부)"
    row["audiences"]=["선수 출전"]
    return [row,club]


def dangumap_calendar(now, previous):
    feed = dangumap.collect(now, previous)
    for row in feed["items"]:
        place = row.get("place", "")
        region = region_name(place.partition(" · ")[2]) or region_name(place)
        if region:
            row["region"] = region
    return feed


def calendar(key,now):
    if key in ("PBA","LPBA"):
        rows = tour(key)
    elif key=="UMB":
        rows = international()
    elif key=="KBF":
        rows = federation(now)
    elif key=="대한체육회":
        return entry_calendar(now,{})
    elif key=="경기도당구연맹":
        return gyeonggi_calendar(now,{})
    else:
        rows = clubs()
    if not rows: raise ValueError("No dated events: "+key)
    return dict(checked=now,items=rows)

def federation(now):
    year = int(now[:4])
    base = "https://kbfapp.cuesco.net"
    html = read(base+"/competitions/?selYear="+str(year))
    rows = {}
    for block in re.findall(r'<div class="preiod">(.*?)</li>',html,re.S):
        dateparts = re.search(r'class="month">([^<]+)</p>\s*<p>([^<]+)',block)
        target = re.search(r'href="/competitions/pList\?pIdx=(\d+)[^"]*"><p class="title">(.*?)</p>',block,re.S)
        place = re.search(r'class="place">([^<]+)',block)
        if not dateparts or not target: continue
        name = plain(target[2])
        if re.search(r'포켓|스누커|잉글리시|1쿠션',name) and "3쿠션" not in name: continue
        months, days = [re.findall(r'\d+',v) for v in dateparts.groups()]
        if not days or not months: continue
        try:
            start = datetime(year,int(months[0]),int(days[0])).date().isoformat()
            end = datetime(year,int(months[-1]),int(days[-1])).date().isoformat()
        except ValueError:
            continue
        if end < start: continue
        url = base+"/competitions/pList?pIdx="+target[1]
        if url in rows: continue
        groups = []
        audiences = []
        try:
            details = read(url)
        except OSError:
            details = ""
        divisions = re.findall(r'href="/competitions/info[^"]*"[^>]*>\s*\[([^\]]+)\]',details)
        for d in divisions:
            if re.search(r'포켓|스누커|잉글리시|1쿠션',d): continue
            if "생활체육" in d or "동호인" in d: audiences.append("동호인 참가")
            if "전문" not in d: continue
            audiences.append("선수 출전")
            for gender in ("남자","여자"):
                if gender[0] in d: groups.append("KBF "+gender)
        # The federation platform lists only the recreational draws for this mixed event.
        # The host's published entry notice also lists professional divisions.
        if target[1]=="6285":
            groups.extend(["KBF 남자","KBF 여자"])
            audiences.append("선수 출전")
        if re.search(r'시장배|도지사|군수배|(?:충남|경기|진도|서울).*연맹회장배',name):
            groups.extend(["KBF 지역","지역 협회"])
        if re.search(r'디비전|생활체육',name): audiences.append("동호인 참가")
        row = event(name,start,end,plain(place[1]) if place else "",url,list(dict.fromkeys(groups)) or ["KBF 대회"])
        row["audiences"] = sorted(set(audiences))
        if target[1]=="6285":
            row["entryUrl"] = "https://result.sports.or.kr/BI/INF101.do"
            row["entryUntil"] = "2026-11-30"
        rows[url] = row
    return list(rows.values())

def main(retry_failed=False):
    data = json.loads(FILE.read_text("utf-8")[len(PREFIX):].strip().removesuffix(";")) if FILE.exists() else {"ranks":{},"news":{}}
    now = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="minutes")
    tasks = [("ranks",k,ranking,(k,v,now)) for k,v in RANKS.items()]
    tasks += [("news",k,articles,(k,v,now,data["news"].get(k,{}))) for k,v in PUBLISHERS.items()]
    data.setdefault("calendar",{})
    tasks.append(("calendar","당구맵",dangumap_calendar,(now,data["calendar"].get("당구맵",{}))))
    tasks.append(("calendar","파두스",pardus,(now,data["calendar"].get("파두스",{}))))
    tasks.append(("calendar","대한체육회",entry_calendar,(now,data["calendar"].get("대한체육회",{}))))
    tasks.append(("calendar","경기도당구연맹",gyeonggi_calendar,(now,data["calendar"].get("경기도당구연맹",{}))))
    tasks += [("calendar",k,calendar,(k,now)) for k in ("PBA","LPBA","KBF","UMB","대대당구")]
    failed = data.setdefault("failedSources", {})
    if retry_failed:
        tasks = [task for task in tasks if task[1] in failed.get(task[0], [])]
    data["attemptedSources"] = {kind: [key for group,key,*_ in tasks if group == kind]
                                for kind in ("news","calendar","ranks")}
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [(kind,k,pool.submit(fn,*args)) for kind,k,fn,args in tasks]
        for kind,k,job in jobs:
            failures = failed.setdefault(kind, [])
            try:
                result = job.result()
                data[kind][k] = result
                print(k,len(result.get("rows", result.get("items", []))))
                if result.get("partial"):
                    if k not in failures: failures.append(k)
                elif k in failures:
                    failures.remove(k)
            except (ValueError,OSError,KeyError,TypeError,IndexError) as error:
                if k not in failures: failures.append(k)
                print("Keeping last data:",k,error)
    link_calendar_sources(data["calendar"])
    dangumap.link_editions(data["calendar"])
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(PREFIX+json.dumps(data,ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf-8")
    tmp.replace(FILE)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--retry-failed", action="store_true")
    main(parser.parse_args().retry_failed)
