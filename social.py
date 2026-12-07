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
from xml.etree import ElementTree

OUTPUT = Path(__file__).with_name("social-data.js")
PREFIX = "window.HANDI_SOCIAL = "
DOMAINS = {"인스타그램": "instagram.com", "페이스북": "facebook.com",
           "X": "x.com", "스레드": "threads.com"}
KBF = "대한당구연맹"
# Public profiles cross-checked against their player name and billiards activity.
PLAYERS = {"gyk_billiards": "김가영", "borrradori__": "김보라", "s.pring_e": "김보미",
           "july.__.delight": "김예은", "shinjungju": "신정주", "jang_gayeon_1": "장가연",
           "lalra_.bin": "정수빈", "boyoom_": "정보윤"}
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


def player_rows(handle):
    name = PLAYERS[handle]
    html = read(f"https://www.instagram.com/{handle}/embed/").decode("utf-8")
    marker = re.search(r'"contextJSON"\s*:\s*"', html)
    if not marker:
        raise ValueError("public profile embed unavailable")
    payload, _ = json.JSONDecoder().raw_decode(html, marker.end() - 1)
    profile = json.loads(payload).get("context", {})
    if profile.get("username") != handle or name not in normalize("NFC", profile.get("full_name") or ""):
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
        yield with_image({"platform": "인스타그램", "player": name, "source": "@"+handle,
                          "title": title[:72]+("…" if len(title)>72 else "") if title else name+" 선수의 공개 게시물",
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


def main():
    previous = json.loads(OUTPUT.read_text(encoding="utf-8")[len(PREFIX):].strip().rstrip(";")) if OUTPUT.exists() else {}
    result = {"items": [], "feeds": {}}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for label in DOMAINS:
        items = {r["url"]: r for r in previous.get("items", []) if r["platform"] == label}
        sources = [(term, lambda term=term: list(index_rows(label, term))) for term in ("3쿠션", "프로당구")]
        if label == "인스타그램":
            sources.append((KBF, federation_rows))
            sources.extend((name, lambda handle=handle: list(player_rows(handle))) for handle,name in PLAYERS.items())
        failures = []
        for name, fetch in sources:
            try:
                for row in fetch():
                    items[row["url"]] = {**items.get(row["url"], {}), **row}
            except (OSError, ValueError, TypeError, KeyError, ElementTree.ParseError) as error:
                failures.append(name)
                print(f"{label} {name}: {type(error).__name__}", flush=True)
        feed = {"checked": now, "failures": failures}
        if len(failures) < len(sources):
            feed["lastSuccess"] = now
        else:
            feed["lastSuccess"] = previous.get("feeds", {}).get(label, {}).get("lastSuccess")
        result["feeds"][label] = feed
        titles = set()
        player_counts = {}
        for row in sorted(items.values(), key=lambda r: r["date"], reverse=True):
            player = row.get("player")
            if player and player_counts.get(player, 0) < 12:
                player_counts[player] = player_counts.get(player, 0) + 1
                result["items"].append(row)
            elif not player and len(titles) < 30 and row["title"] not in titles:
                titles.add(row["title"])
                result["items"].append(row)
        print(f"{label}: {len(titles)} general, {sum(player_counts.values())} player posts", flush=True)
    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(PREFIX + json.dumps(result, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    temp.replace(OUTPUT)


if __name__ == "__main__":
    main()
