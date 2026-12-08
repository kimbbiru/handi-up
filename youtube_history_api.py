"""Collect public YouTube metadata in batches. Store page cursors between Actions runs."""
import json
import os
import re
import time
from calendar import monthrange
from datetime import date, datetime, timedelta, time as civil_time
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo
from urllib.error import HTTPError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

import collect as c
from search_budget import HISTORY_RUN_LIMIT, SearchLedger, SearchWait


LIMITS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded", "429"}
SEARCH_WAITS = LIMITS | {"searchBusy", "searchBudget", "searchLedger"}


class ApiError(Exception):
    def __init__(self, reason, retry_after=None):
        super().__init__(reason)
        self.retry_after = retry_after


def resume_time(reason, header, attempts, now):
    if header:
        try:
            return now + timedelta(seconds=max(1, int(header)))
        except ValueError:
            try:
                return max(now, parsedate_to_datetime(header).astimezone(c.KST))
            except (ValueError, TypeError, OverflowError):
                pass
    if reason in {"quotaExceeded", "dailyLimitExceeded"}:
        pacific = ZoneInfo("America/Los_Angeles")
        tomorrow = now.astimezone(pacific).date() + timedelta(days=1)
        return datetime.combine(tomorrow, civil_time.min, pacific).astimezone(c.KST)
    return now + timedelta(minutes=min(360, 15 * 2 ** min(5, attempts - 1)))


def with_checkpoint(key, api):
    pauses = api.setdefault("cooldowns", {})
    ledger = SearchLedger() if os.environ.get("SHARED_YOUTUBE_SEARCH") == "1" else None

    def request(endpoint, *, historical=False, **params):
        group = "search" if endpoint == "search" else "data"
        now = datetime.now(c.KST)
        wait = pauses.get(group)
        if wait and now < datetime.fromisoformat(wait["until"]) and not (
                group == "search" and wait["reason"] == "searchBudget" and not historical):
            raise ApiError(wait["reason"])
        try:
            if group == "search" and ledger:
                def delay(exc, attempts):
                    if isinstance(exc, ApiError) and str(exc) in LIMITS:
                        return resume_time(str(exc),exc.retry_after,attempts,datetime.now(c.KST))
                result = ledger.call(lambda: get(key,endpoint,**params), historical, wait, delay)
            else:
                result = get(key, endpoint, **params)
        except SearchWait as exc:
            pauses[group] = dict(reason=str(exc), since=now.isoformat(), until=exc.until)
            raise ApiError(str(exc)) from exc
        except ApiError as exc:
            reason = str(exc)
            if reason in LIMITS:
                tries = wait.get("attempts",0) + 1 if wait else 1
                until = resume_time(reason, exc.retry_after, tries, now)
                pauses[group] = dict(reason=reason, since=now.isoformat(), until=until.isoformat(), attempts=tries)
            raise
        pauses.pop(group, None)
        return result

    return request


def get(key, endpoint, **params):
    query = urlencode({k: v for k, v in params.items() if v})
    url = "https://www.googleapis.com/youtube/v3/" + endpoint + "?" + query
    try:
        with urlopen(Request(url, headers={"X-Goog-Api-Key": key}), timeout=25) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            reason = json.load(exc)["error"]["errors"][0]["reason"]
        except (KeyError, IndexError, ValueError):
            reason = str(exc.code)
        if exc.code == 429 and reason not in LIMITS:
            reason = "429"
        raise ApiError(reason, exc.headers.get("Retry-After")) from None


def duration(value):
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match:
        return 0
    hours, minutes, seconds = (int(v or 0) for v in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def thumbnail_url(snippet):
    images = snippet.get("thumbnails", {})
    for size in ("high", "medium", "standard", "default"):
        url = images.get(size, {}).get("url", "")
        parsed = urlparse(url)
        if parsed.scheme == "https" and (parsed.hostname or "").endswith(".ytimg.com"):
            return url
    return ""


def refresh_metrics(request, library, base, upper):
    stale = (upper - timedelta(days=27)).isoformat()
    rows = dict(library)
    rows.update(base)
    candidates = [r for r in rows.values() if str(r.get("viewsChecked", ""))[:10] < stale]
    candidates.sort(key=lambda r: (r.get("apiStatsAttempt", ""), r.get("viewsChecked", ""), r["id"]))
    candidates = candidates[:4000]
    for i in range(0, len(candidates), 50):
        batch = {r["id"]: r for r in candidates[i:i + 50]}
        data = request("videos", part="snippet,statistics,contentDetails", id=",".join(batch))
        for item in data.get("items", []):
            row = batch[item["id"]]
            image = thumbnail_url(item.get("snippet", {}))
            if image:
                row["thumbnailUrl"] = image
            views = item.get("statistics", {}).get("viewCount")
            seconds = duration(item.get("contentDetails", {}).get("duration", ""))
            if views is not None:
                row.update(views=int(views), viewsChecked=upper.isoformat())
            if seconds:
                row["seconds"] = seconds
        for row in batch.values():
            row["apiStatsAttempt"] = upper.isoformat()


def run(key, state, library, base, rejected, lower, upper, relevant, queries, save, *, discover_recent=True):
    api = state.setdefault("official", {})
    request = with_checkpoint(key, api)
    pages = api.setdefault("pages", {})
    page_counts = api.setdefault("pageCounts", {})
    channels = api.setdefault("channels", {})
    for row in [*library.values(), *base.values()]:
        if row.get("channelId"):
            channels[row["channelId"]] = row["channel"]
    pending = state["pending"]
    unresolved = api.setdefault("awaitingFormat", {})
    dense = api.setdefault("denseSearch", {})
    known = set(library) | set(base)

    def candidate(vid, form):
        if c.ID.fullmatch(vid) and vid not in known and vid not in rejected:
            if form or vid not in unresolved:
                pending[vid] = form or pending.get(vid, "")

    def details():
        ids = list(pending)[:50]
        if not ids:
            return
        response = request("videos", part="snippet,statistics,contentDetails,status", id=",".join(ids))
        for item in response.get("items", []):
            vid, snippet = item["id"], item["snippet"]
            day = datetime.fromisoformat(snippet["publishedAt"].replace("Z", "+00:00")).astimezone(c.KST).date()
            title, channel = snippet["title"], snippet["channelTitle"]
            if (item["status"]["privacyStatus"] != "public" or not lower <= day <= upper
                or snippet.get("liveBroadcastContent", "none") != "none" or not relevant(title, channel)):
                rejected.add(vid)
                continue
            channels[snippet["channelId"]] = channel
            seconds = duration(item["contentDetails"]["duration"])
            form = pending[vid] or ("long" if seconds > 180 else "")
            if not form or not seconds:
                unresolved[vid] = snippet["channelId"]
                continue
            shots, topics = c.tags(title, c.SHOTS), c.tags(title, c.TOPICS)
            row = dict(id=vid, title=title, channel=channel, channelId=snippet["channelId"],
                       published=day.isoformat(), format=form, seconds=seconds, topics=topics or ([] if shots else ["종합 레슨"]),
                       shots=shots, tagReview="title", caption="", remoteThumb=True)
            if "viewCount" in item.get("statistics", {}):
                row.update(views=int(item["statistics"]["viewCount"]), viewsChecked=upper.isoformat())
            image = thumbnail_url(snippet)
            if image:
                row["thumbnailUrl"] = image
            library[vid] = row
            known.add(vid)
            unresolved.pop(vid, None)
        for vid in ids:
            pending.pop(vid, None)

    def page(task, endpoint, params, form):
        try:
            data = request(endpoint, pageToken=pages.get(task), maxResults=50, **params)
        except ApiError as exc:
            if str(exc) == "playlistNotFound":
                pages[task] = False
                return
            if str(exc) == "invalidPageToken":
                pages.pop(task, None)
                return
            raise
        if endpoint == "search" and data.get("pageInfo", {}).get("totalResults", 0) >= 450:
            dense[task] = True
        for row in data.get("items", []):
            snippet = row["snippet"]
            ref = row["id"] if endpoint == "search" else snippet.get("resourceId", {})
            vid = ref.get("videoId")
            owner = snippet.get("videoOwnerChannelTitle") or snippet.get("channelTitle", "")
            if vid and relevant(snippet["title"], owner):
                candidate(vid, form)
        pages[task] = data.get("nextPageToken", False)

    # Only the first page is needed for a regular recent-upload check. Keep its
    # cursor separate from historical pagination, even when the scan is unfinished.
    refresh = api.setdefault("recentChecks", {})
    checked_at = datetime.now(c.KST)
    cutoff = (checked_at - timedelta(hours=5)).isoformat()
    def recent_uploads():
        for cid in sorted(channels, key=lambda cid: refresh.get(cid, "")):
            if refresh.get(cid, "") >= cutoff:
                continue
            for prefix, form in (("UUSH", "short"), ("UULF", "long"), ("UU", "")):
                playlist = prefix + cid[2:]
                try:
                    data = request("playlistItems", part="snippet", playlistId=playlist, maxResults=50)
                except ApiError as exc:
                    if str(exc) != "playlistNotFound":
                        raise
                    continue
                for item in data.get("items", []):
                    snippet = item["snippet"]
                    vid = snippet.get("resourceId", {}).get("videoId", "")
                    if vid and relevant(snippet["title"], channels[cid]):
                        candidate(vid, form)
            refresh[cid] = checked_at.isoformat()

    def search_jobs():
        for query in queries:
            for year in range(lower.year, upper.year + 1):
                task = f"search/{year}/{query}"
                yield task, query, max(lower, date(year, 1, 1)), min(upper, date(year, 12, 31))
        for query in queries:
            for year in range(lower.year, upper.year + 1):
                task = f"search/{year}/{query}"
                if task in dense:
                    for month in range(1, 13):
                        start = max(lower, date(year, month, 1))
                        end = min(upper, date(year, month, monthrange(year, month)[1]))
                        if start <= end:
                            yield f"{task}/{month:02d}", query, start, end

    def search_page(job):
        task, query, start, end = job
        page(task, "search", dict(historical=True, part="snippet", type="video", q=query, order="date",
             publishedAfter=start.isoformat()+"T00:00:00+09:00",
             publishedBefore=(end+timedelta(days=1)).isoformat()+"T00:00:00+09:00"), "")

    try:
        recent_uploads()
        while pending:
            details()
    except ApiError as exc:
        if str(exc) not in LIMITS:
            raise
        print("Recent upload check paused:", str(exc))
    finally:
        save()
    search_quota = True
    searches = 0
    try:
        if discover_recent:
            recent = api.setdefault("recentSearch", {})
            for query in ("3쿠션 레슨", "당구 3쿠션 강좌"):
                progress = recent.setdefault(query, {})
                if progress.get("checked", "") >= cutoff and "end" not in progress:
                    continue
                start = progress.setdefault("start", progress.get("checked") or (checked_at - timedelta(days=3)).isoformat())
                stop = progress.setdefault("end", checked_at.isoformat())
                # Reuse the same time window with its page token after a quota pause.
                task = "recent/" + query
                for _ in range(2):
                    page(task, "search", dict(part="snippet", type="video", q=query, order="date",
                         publishedAfter=(datetime.fromisoformat(start)-timedelta(hours=1)).isoformat(timespec="seconds"),
                         publishedBefore=datetime.fromisoformat(stop).isoformat(timespec="seconds")), "")
                    if pages.get(task) is False:
                        progress.update(checked=stop)
                        progress.pop("end")
                        progress.pop("start")
                        pages.pop(task)
                        break
        for job in search_jobs():
            if pages.get(job[0]) is not False:
                search_page(job)
                searches += 1
                if searches >= HISTORY_RUN_LIMIT:
                    break
    except ApiError as exc:
        if str(exc) not in SEARCH_WAITS:
            raise
        search_quota = False
        print("Search paused, retaining search cursors:", str(exc))
    finally:
        save()
    try:
        refresh_metrics(request, library, base, upper)
        deadline = time.monotonic() + 3600
        iterations = 0
        while time.monotonic() < deadline:
            iterations += 1
            if len(pending) >= 50:
                details()
            else:
                jobs = [(prefix+cid[2:], form) for cid in sorted(channels) if re.fullmatch(r"UC[\w-]{22}", cid)
                        for prefix, form in (("UULF","long"),("UUSH","short"),("UU","")) if pages.get(prefix+cid[2:]) is not False]
                if not jobs:
                    if pending:
                        details()
                    discovery = next((job for job in search_jobs() if pages.get(job[0]) is not False), None)
                    if not search_quota or not discovery or searches >= HISTORY_RUN_LIMIT:
                        break
                    search_page(discovery)
                    searches += 1
                    continue
                playlist, form = min(jobs, key=lambda job: (not job[1], page_counts.get(job[0], 0)))
                page(playlist, "playlistItems", dict(part="snippet", playlistId=playlist), form)
                page_counts[playlist] = page_counts.get(playlist, 0) + 1
            if iterations % 100 == 0:
                save()
                print("Upload scan", iterations, "pages/batches;", len(library), "lessons", flush=True)
    except ApiError as exc:
        if str(exc) not in SEARCH_WAITS:
            raise
        print("Official API paused:", str(exc))
    finally:
        save()
        print("Official history:", len(library), "lessons;", len(channels), "channels;", len(unresolved), "awaiting format.")
