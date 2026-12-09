"""Read public tournament bulletins and reconcile individual editions on every refresh."""
import ipaddress
import json
import re
import socket
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pardus_posters import DATE, calendar_date, extract, public_image, recognize

MAP = "https://www.dangumap.com/대회/"
TOUR = "https://tour.cuesco.co.kr/"
MAX_SIZE = 12_000_000
AGENT = "Mozilla/5.0 (compatible; HandiUp/1.0)"


def public_url(url):
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError("Expected a public HTTPS document")
    addresses = socket.getaddrinfo(p.hostname, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(addr[4][0]).is_global for addr in addresses):
        raise ValueError("Expected a public host")
    return quote(url, safe=":/?#[]@!$&'()*+,;=%~")


class PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public_url(newurl))


def download(url):
    req = Request(public_url(url), headers={"User-Agent": AGENT})
    with build_opener(PublicRedirect()).open(req, timeout=10) as response:
        data = response.read(MAX_SIZE + 1)
        if len(data) > MAX_SIZE:
            raise ValueError("Document too large")
        return data, response.headers.get_content_type(), response.headers.get_content_charset() or "utf-8"


def document(url):
    try:
        return download(url)
    except (OSError, ValueError):
        return b"", "", "utf-8"


class Bulletin(HTMLParser):
    def __init__(self, html, base):
        super().__init__()
        self.base, self.parts, self.links, self.images = base, [], [], []
        self.skip = 0
        self.anchor = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script", "nav", "footer"):
            self.skip += 1
        if self.skip:
            return
        if tag in ("br", "p", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")
        if tag == "a" and attrs.get("href"):
            self.anchor = (urljoin(self.base, attrs["href"]), [])
        if tag == "img" and attrs.get("src"):
            self.images.append(urljoin(self.base, attrs["src"]))

    def handle_endtag(self, tag):
        if tag in ("style", "script", "nav", "footer"):
            self.skip = max(0, self.skip - 1)
        if self.skip:
            return
        if tag == "a" and self.anchor:
            url, words = self.anchor
            self.links.append((url, "".join(words).strip()))
            self.anchor = None
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)
            if self.anchor:
                self.anchor[1].append(data)

    @property
    def text(self):
        return "\n".join(" ".join(line.split()) for line in "".join(self.parts).splitlines() if line.strip())


def facts_in_text(text, posted):
    # On event directories the sidebar and nearby tournaments describe other editions.
    text = re.split(r"(?m)^.*(?:의 다른 대회|가까운 곳의 다른 대회|문자로 신청|주최 구장)\s*$", text, 1)[0]
    lines = []
    in_entries = False
    for line in text.splitlines():
        line = line.strip()
        if re.fullmatch(r"(?:참가|참여)\s*(?:접수|신청)(?:\s*안내)?", line):
            in_entries = True
        elif re.search(r"경기 방식|대회 개요|경기 일정|환불 규정|시상 내역", line):
            in_entries = False
        if (in_entries and DATE.search(line) and re.search(r"까지|마감", line)
                and not re.search(r"대진|추첨|변경|환불|입금|발표|취소|연습", line)):
            line = "접수 마감 " + line
        lines.append(line)
    return extract("\n".join(lines), posted)


def packed(value):
    return re.sub(r"[^가-힣a-z0-9]", "", value.lower().replace("3쿠션", "3c"))


def signature(text):
    return [set(re.findall(pattern, text.lower().replace(" ", ""))) for pattern in (
        r"제(\d+)회", r"(\d+)(?:점이하|점이상|점언더)", r"(\d+)강",
        r"(개인전|스카치|단단단|갠빼이|챌린지)", r"(\d+)점제",
        r"(남자부|여자부|일반부|학생부)", r"(\d{4})년?", r"(\d+)[~～](\d+)점",
        r"(오전|오후|야간)", r"(\d+)회차", r"(lpba|(?<!l)pba)")]


def title_match(a, b):
    left, right = packed(a), packed(b)
    if not left or not right:
        return False
    sa, sb = signature(a), signature(b)
    if any(x and y and x != y for x, y in zip(sa, sb)):
        return False
    if left == right and len(left) >= 8:
        return True
    # Require a distinctive common venue/series, plus two independent competition details.
    words = re.findall(r"[가-힣a-zA-Z]{2,}", a.lower()) + re.findall(r"[가-힣a-zA-Z]{2,}", b.lower())
    generic = {"개인전","당구대회","스카치","당구클럽","캐롬클럽","야간대회","스카치대회","당구클럽배",
               "단단단","동호인","챌린지","전국대회","개인전대회","스카치더블","빌리어드","참가신청","큐스코파크"}
    host = any(len(w) >= 3 and w not in generic and w in left and w in right
               and not re.fullmatch(r"[이하점야간개인전대회스카치참가신청]+", w) for w in words)
    return host and sum(bool(x & y) for x, y in zip(sa, sb)) >= 2


def article_id(row):
    return int(row.get("postId") or row["url"].rstrip("/").rsplit("/", 1)[-1])


def specific_url(url):
    path = unquote(urlsplit(url).path).strip("/")
    return bool(path and (re.search(r"\d", path) or re.search(r"(?:^|&)(?:id|ix|idx|articleId|bc_id)=\d+", urlsplit(url).query, re.I)))


def rules_link(url):
    return url.startswith("https://") and bool(urlsplit(url).path.strip("/"))


def shared_url(a, b):
    url = a.get("rulesUrl")
    return url and specific_url(url) and unquote(url).rstrip("/") == unquote(b.get("rulesUrl", "")).rstrip("/")


def same_edition(a, b):
    if a.get("start") and b.get("start") and a["start"] != b["start"]:
        return False
    if a.get("region") and b.get("region") and a["region"] != b["region"]:
        return False
    if any(x and y and x != y for x, y in zip(signature(a["name"]), signature(b["name"]))):
        return False
    if shared_url(a, b):
        return True
    if not a.get("start") or not b.get("start"):
        # An explicitly numbered edition can match a nearby, undated repost.
        # Unnumbered recurring club nights need a date or the same rules page.
        edition = signature(a["name"])[0] & signature(b["name"])[0]
        left, right = a.get("posted") or a.get("start"), b.get("posted") or b.get("start")
        return bool(edition and left and right and
                    abs((date.fromisoformat(left)-date.fromisoformat(right)).days) <= 90 and title_match(a["name"], b["name"]))
    if a.get("posterId") and a["posterId"] == b.get("posterId") and a.get("posterDated") and b.get("posterDated"):
        return True
    key = a.get("stableId", "")
    if key == b.get("stableId") and re.fullmatch(r"pardus\|[\d-]+\|[^|]{3,}\|\d+\|[^|]*", key):
        return True
    return title_match(a["name"], b["name"])


def evidence_dates(parts):
    """Accept a day only when the available sources in this tier agree."""
    out = {}
    for key in ("start", "end", "entryUntil", "entryDeadline"):
        values = {part[key] for part in parts if part.get(key)}
        if len(values) == 1:
            out[key] = values.pop()
    if "entryUntil" not in out:
        out.pop("entryDeadline", None)
    return out


class CuescoApplication(HTMLParser):
    def __init__(self, url):
        super().__init__()
        self.url = url
        self.in_heading = self.in_form = self.in_submit = False
        self.heading, self.button = [], []
        self.can_submit = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "h1":
            self.in_heading = True
        elif tag == "form":
            self.in_form = (attrs.get("method", "").lower() == "post"
                            and urljoin(self.url, attrs.get("action", "")) == self.url)
        elif tag == "button":
            self.in_submit = self.in_form and attrs.get("type", "submit") == "submit" and "disabled" not in attrs
            self.button = []

    def handle_data(self, text):
        if self.in_heading:
            self.heading.append(text)
        if self.in_submit:
            self.button.append(text)

    def handle_endtag(self, tag):
        if tag == "h1":
            self.in_heading = False
        elif tag == "button":
            if self.in_submit and packed("".join(self.button)) == "참가신청하기":
                self.can_submit = True
            self.in_submit = False
        elif tag == "form":
            self.in_form = self.in_submit = False

    def state(self, name):
        heading = packed("".join(self.heading))
        for label, state in (("접수중", "open"), ("접수마감", "closed"), ("접수종료", "closed"), ("접수예정", "upcoming")):
            if heading == packed(name + label) and (state != "open" or self.can_submit):
                return state
        return "unknown"


def refresh_cuesco_entries(rows, checked, fetch=document):
    for row in rows:
        url = row.get("entryUrl", "")
        if row["end"] < checked[:10] or not re.fullmatch(r"https://tour[.]cuesco[.]co[.]kr/c/[0-9]+/join", url):
            continue
        if row.get("rulesUrl", "").rstrip("/") != url.rsplit("/", 1)[0]:
            continue
        body, kind, codec = fetch(url)
        page = CuescoApplication(url)
        if kind == "text/html":
            page.feed(body.decode(codec, "replace"))
            page.close()
        row["entryState"] = page.state(row["name"])
        if row["entryState"] != "unknown":
            row["entryChecked"] = checked


class Sources:
    def __init__(self):
        self.fetch = lru_cache(maxsize=48)(document)
        self.index = []
        for url in (TOUR, MAP):
            blob, _, codec = self.fetch(url)
            page = Bulletin(blob.decode(codec, "replace"), url)
            for link, label in page.links:
                path = unquote(urlsplit(link).path)
                if url == MAP:
                    m = re.fullmatch(r"/대회/(\d{4})(\d{2})(\d{2})-[^/]+/?", path)
                    if m:
                        self.index.append((label.replace("자세히 보기", "").strip(" →"), "-".join(m.groups()), link))
                elif re.fullmatch(r"/c/\d+/?", path):
                    self.index.append((label, "", link))

    def discover(self, row, posted):
        matches = {}
        for name, day, link in self.index:
            if row.get("start") and day and day != row["start"]:
                continue
            if day and not row.get("start") and not 0 <= (date.fromisoformat(day)-posted).days <= 90:
                continue
            if title_match(row["name"], name) or (link.startswith(TOUR) and len(packed(row["name"])) >= 10 and packed(row["name"]) in packed(name)):
                matches[link] = day
        organizers = [link for link in matches if link.startswith(TOUR)]
        if len(organizers) == 1:
            return organizers[0]
        return next(iter(matches)) if len(matches) == 1 else ""

    def article(self, aid):
        url = f"https://article.cafe.naver.com/gw/v4/cafes/24485008/articles/{aid}"
        blob, _, _ = self.fetch(url)
        try:
            item = json.loads(blob)["result"]["article"]
            return Bulletin(item["contentHtml"], f"https://cafe.naver.com/pardus/{aid}")
        except (ValueError, KeyError, TypeError):
            return Bulletin("", url)

    def attachment(self, url, posted):
        blob, kind, _ = self.fetch(url)
        try:
            if kind == "application/pdf" or blob.startswith(b"%PDF"):
                result = subprocess.run(["pdftotext", "-f", "1", "-l", "6", "-layout", "-", "-"],
                                        input=blob, capture_output=True, timeout=20, check=True)
                text = result.stdout.decode("utf8", "replace")
                if len(text.strip()) >= 30:
                    return facts_in_text(text, posted)
                with tempfile.TemporaryDirectory() as directory:
                    prefix = str(Path(directory) / "page")
                    subprocess.run(["pdftoppm", "-f", "1", "-l", "3", "-scale-to", "1800",
                                    "-png", "-", prefix], input=blob, capture_output=True, timeout=30, check=True)
                    pages = [self.image_facts(p.read_bytes(), posted) for p in sorted(Path(directory).glob("page-*.png"))]
                    return evidence_dates(pages)
            if kind.startswith("image/"):
                return self.image_facts(blob, posted)
        except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError):
            pass
        return {}

    @staticmethod
    def image_facts(blob, posted):
        readings = [facts_in_text(t, posted) for t in recognize(blob)]
        if len(readings) == 2:
            return {k:v for k,v in readings[0].items() if readings[1].get(k) == v}
        return {}

    def rules(self, url, posted):
        blob, kind, codec = self.fetch(url)
        if not blob:
            return {}
        if kind.startswith("image/") or kind == "application/pdf":
            return self.attachment(url, posted)
        page = Bulletin(blob.decode(codec, "replace"), url)
        fields = [(url, facts_in_text(page.text, posted))]
        # Read a linked rulebook and its poster when the organizer publishes the terms as attachments.
        attachments = [u for u, _ in page.links if urlsplit(u).path.lower().endswith(".pdf")]
        images = [u for u in page.images if re.search(r"\.(?:jpe?g|png|webp)$", urlsplit(u).path, re.I)
                  and not re.search(r"(?:logo|symbol|icon|avatar|banner)", urlsplit(u).path, re.I)]
        if not fields[0][1].get("entryUntil"):
            for asset in list(dict.fromkeys(attachments + images))[:4]:
                values = self.attachment(asset, posted)
                fields.append((asset, values))
                if values.get("entryUntil") and values.get("start"):
                    break
        terms = evidence_dates([facts for _, facts in fields])
        if re.search(r"문자\s*접수",page.text) and any(urlsplit(link).scheme in {"sms","smsto"} and "문자" in label for link,label in page.links):
            terms["smsEntryGuide"] = url
        if terms.get("entryUntil"):
            for source, facts in fields:
                if facts.get("entryUntil") == terms["entryUntil"] and (not terms.get("entryDeadline") or facts.get("entryDeadline") == terms["entryDeadline"]):
                    terms["deadlineSource"] = source
                    break
        return terms


def refresh_notices(feed, previous, posters, sources=None):
    sources = sources or Sources()
    today = date.fromisoformat(feed["checked"][:10])
    rows = feed["items"] + feed["notices"]
    old_by_id = {}
    for old in previous.get("items", []) + previous.get("notices", []):
        for aid in [article_id(old), *old.get("repostIds", [])]:
            old_by_id[aid] = old
    ids = {aid for row in rows for aid in (article_id(row), *row.get("repostIds", []))}
    for old in previous.get("notices", []):
        if article_id(old) not in ids:
            rows.append(dict(old))
    active = [r for r in rows if not r.get("end") or r["end"] >= today.isoformat()]
    all_ids = {aid for row in active for aid in [article_id(row), *row.get("repostIds", []),
                *old_by_id.get(article_id(row), {}).get("repostIds", [])]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        articles = dict(zip(sorted(all_ids), pool.map(sources.article, sorted(all_ids))))

    for row in rows:
        aid = article_id(row)
        old = old_by_id.get(aid, {})
        row["postId"] = aid
        summary = row.pop("_summary", "")
        if old and (not row.get("start") or not old.get("start") or row["start"] == old["start"]):
            if old.get("deadlineSource") and (not row.get("entryUntil") or row.get("_reviewCutoff")):
                row["entryUntil"] = old["entryUntil"]
                row.pop("entryDeadline", None)
            for key in ("stableId", "repostIds", "pinAliases", "rulesUrl", "posted", "entryUntil", "entryDeadline",
                        "start", "end", "place", "posterUrl", "deadlineSource"):
                if old.get(key) and not row.get(key):
                    if key not in ("entryDeadline","deadlineSource") or row.get("entryUntil") == old.get("entryUntil"):
                        row[key] = old[key]
        row.pop("_reviewCutoff", None)
        if aid not in articles:
            continue
        posted = date.fromisoformat(row.get("posted") or row.get("start") or today.isoformat())
        pages = [articles[i] for i in [aid, *row.get("repostIds", [])] if i in articles]
        evidence_sources = [(row["url"],facts_in_text(summary,posted))] if summary else []
        for post_id in dict.fromkeys([aid, *row.get("repostIds", [])]):
            page = articles.get(post_id)
            if page and page.text:
                evidence_sources.append((f"https://cafe.naver.com/pardus/{post_id}",facts_in_text(page.text,posted)))
        poster_urls = [row.get("posterUrl", "")] + [img for p in pages for img in p.images]
        for url in list(dict.fromkeys(u for u in poster_urls if u and public_image(u)))[:4]:
            values = posters.read(url, posted)
            if values:
                evidence_sources.append((url,values))
                if values.get("start") and posters.digests.get(url):
                    row.update(posterId=posters.digests[url], posterDated=True, posterUrl=url)
        official = [url for page in pages for url, label in page.links
                    if rules_link(url)
                    and re.search(r"요강|공식.*(?:공지|일정)|대회\s*안내", label)]
        for text in [summary, *(p.text for p in pages)]:
            official.extend(link.rstrip(").,") for link in re.findall(
                r"(?:대회\s*요강|공식\s*공지)\s*[:：]?\s*(https://[^\s<>]+)", text)
                if rules_link(link))
        rules_url = next(iter(official), "") or row.get("rulesUrl") or sources.discover(row, posted)
        rules = sources.rules(rules_url, posted) if rules_url else {}
        if not rules and not row.get("entryUntil") and rules_url:
            alternative = sources.discover(row, posted)
            if alternative and alternative != rules_url:
                fallback = sources.rules(alternative, posted)
                if fallback:
                    rules_url, rules = alternative, fallback
        if rules_url:
            row["rulesUrl"] = rules_url
        if rules:
            evidence_sources.insert(0,(rules.get("deadlineSource") or rules_url,rules))
        evidence = [facts for _,facts in evidence_sources]
        dates = {part["start"] for part in evidence if part.get("start")}
        if row.get("start"):
            dates.add(row["start"])
        terms = evidence_dates(evidence)
        if rules.get("entryUntil") and urlsplit(rules_url).hostname not in {"dangumap.com", "www.dangumap.com"}:
            terms.pop("entryDeadline", None)
            terms.update({k:rules[k] for k in ("entryUntil", "entryDeadline") if rules.get(k)})
        if len(dates) <= 1:
            if rules.get("smsEntryGuide"):
                row["smsEntryGuide"] = rules["smsEntryGuide"]
            if terms.get("start") and not row.get("start"):
                row["start"] = terms["start"]
            if row.get("start"):
                row["end"] = max(row["start"], terms.get("end", row.get("end",row["start"])))
            cutoff = terms.get("entryUntil")
            if cutoff and (not row.get("end") or cutoff <= row["end"]):
                if row.get("entryUntil") != cutoff:
                    row.pop("entryDeadline", None)
                row["entryUntil"] = cutoff
                if terms.get("entryDeadline"):
                    row["entryDeadline"] = terms["entryDeadline"]
                # Prefer evidence for the exact time when the calendar displays a time.
                candidates = [(url,facts) for url,facts in evidence_sources if facts.get("entryUntil")==cutoff]
                exact = next((url for url,facts in candidates if facts.get("entryDeadline")==row.get("entryDeadline")),None)
                row["deadlineSource"] = exact or candidates[0][0]
        if not row.get("entryUntil"):
            row["deadlineCheck"] = feed["checked"]
        else:
            row.pop("deadlineCheck", None)
    result = merge_editions(feed["checked"], rows, old_by_id)
    refresh_cuesco_entries(result["items"], feed["checked"])
    return result


def add_title_handicap(row):
    if row.get("eligibility") or any(row.get(k) for k in ("individual", "team", "women")):
        return
    title = row.get("name", "")
    limits = set(re.findall(r"(?<![\d.])(\d{1,3})\s*점\s*(이하|이상)", title))
    if len(limits) != 1 or re.search(r"\d\s*점?\s*[~～–-]\s*\d|득점|하이런|애버리지|상금\s*\d+\s*점", title):
        return
    score, direction = limits.pop()
    # Only a named handicap basis is safe to use for an automatic eligibility match.
    prefix = r"(?:팀\s*합산|합산(?:\s*핸디)?)"
    suffix = re.escape(score) + r"\s*점\s*" + direction
    if re.search(prefix + r"\s*[:：]?\s*" + suffix, title):
        group, label = "team", "팀 합산 핸디"
    elif re.search(r"개인(?:\s*핸디|전)\s*[:：]?\s*" + suffix, title) or re.search(suffix+r"\s*개인전",title):
        group, label = "individual", "개인 핸디"
    else:
        row["eligibility"] = "공고 제목 기준 " + score + "점 " + direction + " · 개인·팀 적용 기준은 요강 확인"
        return
    row[group] = {"max" if direction == "이하" else "min": int(score)}
    row["eligibility"] = label + " " + score + "점 " + direction


def merge_editions(checked, rows, old_by_id):
    merged = []
    # Prefer an existing bookmarked identity; on a first run start with dated records.
    ordered = sorted(rows, key=lambda r: (article_id(r) != old_by_id.get(article_id(r), {}).get("postId"),
                                          not bool(r.get("start")), -article_id(r)))
    for source in ordered:
        row = dict(source)
        row["postId"] = aid = article_id(row)
        matches = [e for e in merged if same_edition(row, e) or aid == e["postId"] or aid in e.get("repostIds", [])]
        if row.get("start"):
            exact = [e for e in merged if e.get("start") == row["start"] and e["name"] == row["name"]
                     and e.get("end") == row.get("end") and e.get("region") == row.get("region")
                     and e.get("place") == row.get("place")]
            if len(exact) == 1 and len(packed(row["name"])) >= 12:
                matches = exact
        if len(matches) != 1:
            merged.append(row)
            continue
        keep = matches[0]
        if row.get("cancelledBy"):
            keep.update(cancelledBy=row["cancelledBy"], entryState="closed")
        keep["repostIds"] = sorted(({aid, *row.get("repostIds", []), *keep.get("repostIds", [])}) - {keep["postId"]})
        aliases = set(keep.get("pinAliases", [])) | set(row.get("pinAliases", []))
        prior_pin = old_by_id.get(aid, {}).get("stableId")
        if prior_pin and prior_pin != keep.get("stableId"):
            aliases.add(prior_pin)
        if aliases:
            keep["pinAliases"] = sorted(aliases)
        for key in ("start", "end", "place", "region", "rulesUrl", "entryUntil", "entryDeadline",
                    "team", "individual", "women", "eligibility", "fee", "entryUrl", "deadlineSource", "smsEntryGuide",
                    "posterUrl", "posterId", "posterOrganizer", "posterOperator"):
            if key == "entryUrl" and keep.get("entryState") == "closed" and row.get("entryState") == "open":
                continue
            if row.get(key) and not keep.get(key):
                if key not in ("entryDeadline","deadlineSource") or keep.get("entryUntil") == row.get("entryUntil"):
                    keep[key] = row[key]
        if keep.get("entryUntil"):
            keep.pop("deadlineCheck", None)
    items, notices, pins = [], [], set()
    for row in merged:
        if not row.get("start"):
            notices.append(row)
            continue
        pin = row.get("stableId") or f"notice-{row['postId']}"
        row["stableId"] = pin if pin not in pins else f"notice-{row['postId']}"
        pins.add(row["stableId"])
        row.setdefault("end", row["start"])
        row.setdefault("groups", [])
        row.setdefault("place", "")
        items.append(row)
    return dict(checked=checked, items=items, notices=notices)


def link_calendar_sources(calendar):
    """Link a community announcement to one specific edition in the structured calendars."""
    official = [r for name, feed in calendar.items() if name not in {"파두스", "당구맵"} for r in feed.get("items", [])]
    for row in calendar.get("파두스", {}).get("items", []):
        row.pop("calendarMatch", None)
        matches = [other for other in official if row["start"] == other["start"]
                   and row["end"] == other["end"] and same_edition(row, other)]
        if len(matches) == 1:
            record = matches[0]
            row["calendarMatch"] = record["name"]
            if record.get("entryUntil"):
                row["entryUntil"] = record["entryUntil"]
                if record.get("entryDeadline"):
                    row["entryDeadline"] = record["entryDeadline"]
                else:
                    row.pop("entryDeadline", None)
                row["deadlineSource"] = record.get("deadlineSource") or record.get("entryUrl") or record["url"]
                row.pop("deadlineCheck", None)


