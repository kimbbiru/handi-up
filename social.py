"""Collect public billiards social headlines for the static Pages site."""
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from unicodedata import normalize
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from xml.etree import ElementTree

OUTPUT = Path(__file__).with_name("social-data.js")
PREFIX = "window.HANDI_SOCIAL = "
DOMAINS = {"인스타그램": "instagram.com", "페이스북": "facebook.com",
           "X": "x.com", "스레드": "threads.com"}
KBF = "대한당구연맹"
ACCOUNTS = json.loads(Path(__file__).with_name("instagram-accounts.json").read_text("utf-8"))
TOPIC = re.compile(r"3\s*쿠션|쓰리쿠션|캐롬|프로당구|당구(?:선수|연맹|대회|월드컵|선수권)|LPBA|빌리어즈|빌리어드|\bcarom\b|three.cushion", re.I)
PROFILE = re.compile(r"\(@[^)]+\)\s*(?:[•·].*|on Threads|on Instagram)?$|^[@\w.]+$", re.I)


def read(url):
    request = Request(url, headers={"User-Agent": "HandiUp/1.0 (public billiards news)"})
    with urlopen(request, timeout=18) as response:
        return response.read(3_000_000)


def clean(text):
    return " ".join(re.sub(r"<[^>]*>", " ", unescape(text)).split())


def with_image(row, url):
    if isinstance(url, str) and url.startswith("https://"):
        row["image"] = unescape(url)
    return row


def account_rows(account):
    handle, name, role = account["handle"], account["name"], account["role"]
    html = read(f"https://www.instagram.com/{handle}/embed/").decode("utf-8")
    marker = re.search(r'"contextJSON"\s*:\s*"', html)
    if not marker:
        raise ValueError("public profile embed unavailable")
    payload, _ = json.JSONDecoder().raw_decode(html, marker.end() - 1)
    profile = json.loads(payload).get("context", {})
    same_owner = (str(profile.get("owner_id")) == account["id"] if account.get("id") else
                  normalize("NFC", profile.get("full_name") or "") == account["profileName"])
    if profile.get("username") != handle or not same_owner:
        raise ValueError("profile identity unavailable")
    if not isinstance(profile.get("graphql_media"), list):
        raise ValueError("public post list unavailable")
    for card in profile["graphql_media"]:
        media = card.get("shortcode_media") or {}
        owner = media.get("owner") or {}
        code = media.get("shortcode", "")
        stamp = media.get("taken_at_timestamp")
        if owner.get("username") != handle or owner.get("is_private") or not re.fullmatch(r"[\w-]+", code) or not isinstance(stamp, int):
            continue
        captions = (media.get("edge_media_to_caption") or {}).get("edges", [])
        title = " ".join(captions[0]["node"]["text"].split()) if captions else ""
        sizes = media.get("display_resources") or []
        preview = next((v.get("src") for v in sizes if 320 <= v.get("config_width", 0) <= 750), None)
        yield with_image({"platform": "인스타그램", role: name, "source": "@"+handle,
                          "title": title[:72]+("…" if len(title)>72 else "") if title else name+" · 공개 게시물",
                          "date": datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
                          "url": f"https://www.instagram.com/p/{code}/"}, preview or media.get("display_url"))


def index_rows(label, term):
    domain = DOMAINS[label]
    params = urlencode({"q": f"site:{domain} {term}", "hl": "ko", "gl": "KR", "ceid": "KR:ko"})
    root = ElementTree.fromstring(read("https://news.google.com/rss/search?" + params))
    if root.find("channel") is None:
        raise ValueError("missing RSS channel")
    for item in root.findall("./channel/item"):
        source = item.find("source")
        if source is None or (urlsplit(source.get("url", "")).hostname or "").removeprefix("www.") != domain:
            continue
        url = item.findtext("link", "")
        path = urlsplit(url)
        if path.scheme != "https" or path.hostname != "news.google.com" or not path.path.startswith("/rss/articles/"):
            continue
        title = re.sub(r"\s+-\s+(Instagram|Facebook|X|Threads)\s*$", "", clean(item.findtext("title", "")), flags=re.I)
        title = re.sub(r"https?://\S+|도움이 되었다면 기사를 공유.*", "", title).strip()
        if not TOPIC.search(title) or PROFILE.search(title) or len(title) < 10:
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate", "")).astimezone(timezone.utc).isoformat()
        except (ValueError, TypeError):
            continue
        preview = item.find("{http://search.yahoo.com/mrss/}thumbnail")
        if preview is None:
            preview = item.find("enclosure[@type='image/jpeg']")
        yield with_image({"platform": label, "title": title[:72] + ("…" if len(title) > 72 else ""),
                          "date": date, "url": url, "source": "Google 뉴스 색인"},
                         preview.get("url") if preview is not None else None)


def federation_rows():
    html = read("https://www.k-billiards.or.kr/").decode("utf-8")
    rows = []
    for slide in html.split('class="swiper-slide box_div"')[1:]:
        slide = slide.split("</a>", 1)[0]
        post = re.search(r'href="(https://www\.instagram\.com/(?:p|reel)/[\w-]+/)', slide)
        title = re.search(r'<h3 class="tit">(.*?)</h3>', slide, re.S)
        date = re.search(r'<p class="date">(\d{4}\.\d\d\.\d\d)</p>', slide)
        if post and title and date:
            image = re.search(r'<img\b[^>]*?\bsrc="([^"]+)"', slide)
            rows.append(with_image({"platform": "인스타그램", "title": clean(title[1])[:90], "source": KBF,
                                    "date": date[1].replace(".", "-"), "url": post[1]}, image[1] if image else None))
    if not rows:
        raise ValueError("no federation post cards")
    return rows


def merge_post(items, row):
    # A collaboration can appear on two public profiles under the same permalink.
    previous = items.get(row["url"], {})
    def priority(post):
        return (0 if post.get("player") else 1 if post.get("supplier") else 2, post.get("source", ""))
    if previous and priority(previous) < priority(row):
        return
    if previous.get("image") and not row.get("image"):
        row["image"] = previous["image"]
    for field in ("postUrl","previewChecked"):
        if previous.get(field) and not row.get(field):
            row[field]=previous[field]
    items[row["url"]] = row


def instagram_retry_at(header, now):
    from datetime import timedelta
    try:
        return (now + timedelta(seconds=max(1, int(header)))).isoformat()
    except (TypeError, ValueError, OverflowError):
        try:
            return max(now, parsedate_to_datetime(header)).isoformat()
        except (TypeError, ValueError, OverflowError, AttributeError):
            return (now + timedelta(hours=1)).isoformat()


def main():
    previous = json.loads(OUTPUT.read_text(encoding="utf-8")[len(PREFIX):].strip().rstrip(";")) if OUTPUT.exists() else {}
    result = {"items": [], "feeds": {}, "accounts": [
        {key: account[key] for key in ("handle", "name", "role")} for account in ACCOUNTS
    ]}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for label in DOMAINS:
        items = {r["url"]: r for r in previous.get("items", []) if r["platform"] == label}
        sources = [(term, lambda term=term: list(index_rows(label, term))) for term in ("3쿠션", "프로당구")]
        if label == "인스타그램":
            sources.append((KBF, federation_rows))
            shift = int(datetime.now(timezone.utc).timestamp() // 3600) % len(ACCOUNTS)
            for account in ACCOUNTS[shift:] + ACCOUNTS[:shift]:
                sources.append(("@"+account["handle"], lambda account=account: list(account_rows(account))))
        failures = []
        old = previous.get("feeds", {}).get(label, {})
        retry_at = old.get("retryAt","")
        reasons = {}
        for name, fetch in sources:
            if name.startswith("@") and retry_at and datetime.fromisoformat(retry_at) > datetime.now(timezone.utc):
                failures.append(name)
                reasons[name] = "호출 제한 대기"
                continue
            try:
                for row in fetch():
                    merge_post(items, row)
            except (OSError, ValueError, TypeError, KeyError, ElementTree.ParseError) as error:
                failures.append(name)
                if isinstance(error, HTTPError):
                    reasons[name] = f"HTTP {error.code}"
                    if name.startswith("@") and error.code == 429:
                        retry_at = instagram_retry_at(error.headers.get("Retry-After"), datetime.now(timezone.utc))
                elif isinstance(error, ValueError) and name.startswith("@"):
                    reasons[name] = "공개 프로필 또는 게시물 확인 불가"
                else:
                    reasons[name] = "출처 응답 확인 필요"
                print(f"{label} {name}: {reasons[name]}", flush=True)
        feed = {"checked": now, "failures": failures, "failureReasons": reasons}
        if retry_at and datetime.fromisoformat(retry_at) > datetime.now(timezone.utc):
            feed["retryAt"] = retry_at
        if len(failures) < len(sources):
            feed["lastSuccess"] = now
        else:
            feed["lastSuccess"] = previous.get("feeds", {}).get(label, {}).get("lastSuccess")
        result["feeds"][label] = feed
        titles = set()
        account_counts = {}
        for row in sorted(items.values(), key=lambda r: r["date"], reverse=True):
            account = row["source"] if row.get("player") or row.get("supplier") else None
            if account and account_counts.get(account, 0) < 12:
                account_counts[account] = account_counts.get(account, 0) + 1
                result["items"].append(row)
            elif not account and len(titles) < 30 and row["title"] not in titles:
                titles.add(row["title"])
                result["items"].append(row)
        print(f"{label}: {len(titles)} general, {sum(account_counts.values())} account posts", flush=True)
    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(PREFIX + json.dumps(result, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    temp.replace(OUTPUT)


if __name__ == "__main__":
    main()
