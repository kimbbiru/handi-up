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
        if group == "search" and historical:
            budget = pauses.get("historySearch")
            if budget:
                if now < datetime.fromisoformat(budget["until"]):
                    raise ApiError(budget["reason"])
                pauses.pop("historySearch")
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
            key_scope = "historySearch" if exc.history_only else group
            pauses[key_scope] = dict(reason=str(exc), since=now.isoformat(), until=exc.until)
            raise ApiError(str(exc)) from exc
        except ApiError as exc:
            reason = str(exc)
            if reason in LIMITS:
                tries = wait.get("attempts",0) + 1 if wait else 1
                until = resume_time(reason, exc.retry_after, tries, now)
                pauses[group] = dict(reason=reason, since=now.isoformat(), until=until.isoformat(), attempts=tries)
            raise
        # A successful recent search during a legacy budget wait proves recent capacity only.
        if group == "search" and not historical and wait and wait["reason"] == "searchBudget" and now < datetime.fromisoformat(wait["until"]):
            pauses.setdefault("historySearch", wait)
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


def recent_playlist_pages(request, playlist, checkpoint, checked_at, previous_check=None, *, history=None):
    """Walk from the newest upload to the previous head, with bounded catch-up."""
    anchor = set(checkpoint.get("head", []))
    scan = checkpoint.setdefault("scan", {"started": checked_at.isoformat()})
    previous = checkpoint.get("checked") or previous_check
    cutoff = datetime.fromisoformat(previous) - timedelta(days=1) if previous else None
    for _ in range(3):
        try:
            data = request("playlistItems", part="snippet,contentDetails", playlistId=playlist,
                           pageToken=scan.get("token"), maxResults=50)
        except ApiError as exc:
            if str(exc) == "invalidPageToken" and scan.get("token"):
                checkpoint.pop("scan")
                return
            raise
        items = data.get("items", [])
        ids = [item.get("snippet", {}).get("resourceId", {}).get("videoId") for item in items]
        if "head" not in scan:
            scan["head"] = [vid for vid in ids if vid]
        yield items
        token = data.get("nextPageToken")
        if history is not None and "token" not in history and not scan.get("token"):
            history.update(token=token, done=not token)
        # The date fallback also covers deleted anchors and pre-upgrade state.
        dates = [item.get("contentDetails", {}).get("videoPublishedAt") for item in items]
        past = cutoff and dates and all(d and datetime.fromisoformat(d.replace("Z", "+00:00")) < cutoff for d in dates)
        if not token or anchor.intersection(ids) or past or (not previous and not anchor):
            checkpoint.update(head=scan["head"], checked=scan["started"])
            checkpoint.pop("scan")
            return
        scan["token"] = token


def curated_candidates(request, channels, discovery, relevant, candidate, now):
    """Find original uploaders in public playlists without spending search calls."""
    sources = discovery.setdefault("sources", {})
    lists = discovery.setdefault("lists", {})
    for cid in channels:
        sources.setdefault(cid, {})
    def due(entries, limit):
        return sorted((k for k in entries if entries[k].get("after", "") <= now.isoformat()),
                      key=lambda k: (entries[k].get("checked", ""), k))[:limit]

    def scan(checkpoint, endpoint, params, consume):
        try:
            data = request(endpoint, part="snippet", maxResults=50, pageToken=checkpoint.get("token"), **params)
        except ApiError as exc:
            if str(exc) == "invalidPageToken" and checkpoint.get("token"):
                data = request(endpoint, part="snippet", maxResults=50, **params)
            elif str(exc) in {"playlistNotFound", "channelNotFound", "playlistItemsNotAccessible"}:
                data = {}
            else:
                raise
        for item in data.get("items", []):
            consume(item)
        token = data.get("nextPageToken")
        checkpoint.update(token=token, checked=now.isoformat(),
                          after=(now if token else now + timedelta(days=7)).isoformat())

    for cid in due(sources, 8):
        def remember(item):
            title = item["snippet"]["title"]
            lesson_list = ("당구" in title and re.search(r"강좌|레슨|강습", title)
                           and not re.search(r"4구|포켓|스누커|대회|하이라이트", title))
            if relevant(title, channels[cid]) or lesson_list:
                lists.setdefault(item["id"], {})
        scan(sources[cid], "playlists", {"channelId": cid}, remember)
    for pid in due(lists, 16):
        def consider(item):
            snippet = item["snippet"]
            owner = snippet.get("videoOwnerChannelTitle", "")
            vid = snippet.get("resourceId", {}).get("videoId")
            if vid and relevant(snippet["title"], owner):
                candidate(vid, "")
        scan(lists[pid], "playlistItems", {"playlistId": pid}, consider)


def next_playlist(jobs, counts):
    # Give untouched playlists a turn even if a popular channel has years of Shorts.
    return min(jobs, key=lambda job: (counts.get(job[0], 0), not job[1], job[0]))


def historical_search_jobs(lower, upper, queries, dense):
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
                        month_key = f"{task}/{month:02d}"
                        yield month_key, query, start, end
                        if month_key in dense:
                            day = start
                            while day <= end:
                                yield f"{month_key}/{day.day:02d}", query, day, day
                                day += timedelta(days=1)


def next_unstarted_year(jobs, pages):
    annual = [j for j in jobs if j[0].count("/") == 2]
    by_query, by_year = {}, {}
    for task, query, start, _ in annual:
        if task in pages:
            by_query[query] = by_query.get(query, 0) + 1
            by_year[start.year] = by_year.get(start.year, 0) + 1
    # When both have equal coverage, the generator's original order breaks the tie.
    return min((j for j in annual if j[0] not in pages),
               key=lambda j: (by_query.get(j[1], 0), by_year.get(j[2].year, 0)), default=None)


def resume_queue(jobs, pages, touched):
    pending = [job for job in jobs if pages.get(job[0])]
    return sorted(pending, key=lambda job: touched.get(job[0], ""))


def priority_resumes(queue, pages, checkpoints):
    """A requested cursor has been served once its stored page changes."""
    by_key = {job[0]: job for job in queue}
    return [by_key[key] for key, token in checkpoints.items()
            if token and key in by_key and pages.get(key) == token]


def playlist_form(request, vid, channel):
    matches = []
    for prefix, form in (("UUSH","short"), ("UULF","long")):
        pid = prefix + channel[2:]
        try:
            data = request("playlistItems", part="snippet", playlistId=pid, videoId=vid, maxResults=1)
        except ApiError as exc:
            if str(exc) in {"playlistNotFound","playlistItemsNotAccessible","playlistOperationUnsupported",
                            "operationNotSupported","invalidCriteria","videoNotFound"}:
                continue
            raise
        for item in data.get("items", []):
            snippet = item.get("snippet", {})
            if snippet.get("playlistId") == pid and snippet.get("resourceId",{}).get("videoId") == vid:
                matches.append(form)
                break
    return matches[0] if len(matches) == 1 else ""


def lesson_format(verified, seconds, published):
    # Before three-minute Shorts, clips longer than a minute were standard videos.
    if verified:
        return verified
    if seconds > 180 or (seconds > 60 and published < date(2024,10,15)):
        return "long"
    return ""


def refresh_metrics(request, library, base, upper):
    stale = (upper - timedelta(days=27)).isoformat()
    rows = dict(library)
    rows.update(base)
    retry_before = (upper - timedelta(days=1)).isoformat()
    def incomplete(row):
        return row.get("views") is None or not row.get("seconds")
    candidates = [r for r in rows.values()
                  if r.get("apiStatsAttempt", "")[:10] <= retry_before
                  and (incomplete(r) or str(r.get("viewsChecked", ""))[:10] < stale)]
    candidates.sort(key=lambda r: (not incomplete(r), r.get("apiStatsAttempt", ""), r.get("viewsChecked", ""), r["id"]))
    candidates = candidates[:4000]
    for i in range(0, len(candidates), 50):
        batch = {r["id"]: r for r in candidates[i:i + 50]}
        data = request("videos", part="snippet,statistics,contentDetails", id=",".join(batch))
        returned = {item["id"] for item in data.get("items", [])}
        confirmed_views = set()
        for item in data.get("items", []):
            row = batch[item["id"]]
            row.pop("metricsStatus", None)
            image = thumbnail_url(item.get("snippet", {}))
            if image:
                row["thumbnailUrl"] = image
            views = item.get("statistics", {}).get("viewCount")
            seconds = duration(item.get("contentDetails", {}).get("duration", ""))
            if views is not None:
                row.update(views=int(views), viewsChecked=upper.isoformat())
                confirmed_views.add(row["id"])
            if seconds:
                row["seconds"] = seconds
        for row in batch.values():
            row["apiStatsAttempt"] = upper.isoformat()
            if row.get("views") is not None and row["id"] not in confirmed_views:
                row["viewsStatus"] = "previous"
            else:
                row.pop("viewsStatus", None)
            if incomplete(row):
                row["metricsStatus"] = "missingFields" if row["id"] in returned else "noResult"
            # The app merges overlapping entries. Keep both persisted copies consistent.
            if row["id"] in base and row["id"] in library:
                other = library[row["id"]]
                for field in ("views","seconds","viewsChecked","apiStatsAttempt","metricsStatus","viewsStatus"):
                    if field in row:
                        other[field] = row[field]
                    elif field in ("metricsStatus","viewsStatus"):
                        other.pop(field, None)


def run(key, state, library, base, rejected, lower, upper, relevant, queries, save, *, discover_recent=True):
    api = state.setdefault("official", {})
    request = with_checkpoint(key, api)
    pages = api.setdefault("pages", {})
    page_counts = api.setdefault("pageCounts", {})
    touched = api.setdefault("historyPageReadAt", {})
    missing_playlists = api.setdefault("missingPlaylists", {})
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

    format_checks = api.setdefault("formatChecks", {})
    retry_date = (upper - timedelta(days=7)).isoformat()
    for vid in list(unresolved):
        if vid in known or vid in rejected:
            unresolved.pop(vid)
            format_checks.pop(vid, None)
    retry_ids = {vid for vid in sorted(unresolved, key=lambda vid:format_checks.get(vid,""))[:50]
                 if format_checks.get(vid,"") <= retry_date}
    for vid in sorted(retry_ids):
        pending.setdefault(vid, "")
    membership_checks = api.setdefault("membershipChecks", {})
    for vid in membership_checks.keys() - unresolved.keys():
        membership_checks.pop(vid)
    reviewed_again = set()
    resolved_again = set()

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
            form = lesson_format(pending[vid], seconds, day)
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
        retried = retry_ids.intersection(ids)
        if retried:
            reviewed_again.update(retried)
            resolved_again.update(retried.intersection(known))
            api["lastFormatReview"] = dict(checked=upper.isoformat(), examined=len(reviewed_again), resolved=len(resolved_again))
        for vid in ids:
            if vid in rejected:
                unresolved.pop(vid, None)
            if vid in unresolved:
                format_checks[vid] = upper.isoformat()
            else:
                format_checks.pop(vid, None)
            pending.pop(vid, None)

    def page(task, endpoint, params, form):
        try:
            data = request(endpoint, pageToken=pages.get(task), maxResults=50, **params)
        except ApiError as exc:
            if str(exc) == "playlistNotFound":
                missing_playlists[task] = True
                pages[task] = False
                return
            if str(exc) == "invalidPageToken":
                pages.pop(task, None)
                touched.pop(task, None)
                return
            raise
        if task.startswith("search/") and task.count("/") < 4 and data.get("pageInfo", {}).get("totalResults", 0) >= 450:
            dense[task] = True
        for row in data.get("items", []):
            snippet = row["snippet"]
            ref = row["id"] if endpoint == "search" else snippet.get("resourceId", {})
            vid = ref.get("videoId")
            owner = snippet.get("videoOwnerChannelTitle") or snippet.get("channelTitle", "")
            if vid and relevant(snippet["title"], owner):
                candidate(vid, form)
        previous = pages.get(task)
        pages[task] = data.get("nextPageToken", False)
        if task.startswith("search/") and previous != pages[task]:
            progress = api.setdefault("historicalProgress", {})
            progress["pagesRead"] = progress.get("pagesRead", 0) + 1
            year, query = task.split("/")[1:3]
            info = dict(year=year, query=query, checked=datetime.now(c.KST).isoformat(timespec="seconds"),
                        finished=pages[task] is False)
            if task.count("/") == 4:
                info["day"] = "-".join((year, *task.split("/")[3:]))
                progress["lastDaily"] = info
            if pages[task]:
                touched[task] = info["checked"]
            else:
                touched.pop(task, None)
            progress["lastRead"] = info
            if previous:
                progress["lastResume"] = info
        return True

    refresh = api.setdefault("recentChecks", {})
    playlists = api.setdefault("recentPlaylists", {})
    checked_at = datetime.now(c.KST)
    cutoff = (checked_at - timedelta(hours=5)).isoformat()
    def recent_uploads():
        for cid in sorted(channels, key=lambda cid: refresh.get(cid, "")):
            if refresh.get(cid, "") >= cutoff:
                continue
            complete = True
            for prefix, form in (("UUSH", "short"), ("UULF", "long"), ("UU", "")):
                playlist = prefix + cid[2:]
                checkpoint = playlists.setdefault(playlist, {})
                if checkpoint.get("checked", "") >= cutoff and "scan" not in checkpoint:
                    continue
                try:
                    for items in recent_playlist_pages(request, playlist, checkpoint, checked_at, refresh.get(cid)):
                        if missing_playlists.pop(playlist, False) and pages.get(playlist) is False:
                            pages.pop(playlist)
                        for item in items:
                            snippet = item["snippet"]
                            vid = snippet.get("resourceId", {}).get("videoId", "")
                            if vid and relevant(snippet["title"], channels[cid]):
                                candidate(vid, form)
                    if checkpoint.get("checked", "") < cutoff or "scan" in checkpoint:
                        complete = False
                except ApiError as exc:
                    if str(exc) != "playlistNotFound":
                        raise
                    if pages.get(playlist) is False:
                        missing_playlists[playlist] = True
                    checkpoint.clear()
            if complete:
                refresh[cid] = checked_at.isoformat()

    def search_page(job):
        task, query, start, end = job
        windows = api.setdefault("searchWindows", {})
        after, before = windows.setdefault(task, [start.isoformat(), (end + timedelta(days=1)).isoformat()])
        page(task, "search", dict(historical=True, part="snippet", type="video", q=query, order="date",
             publishedAfter=after+"T00:00:00+09:00", publishedBefore=before+"T00:00:00+09:00"), "")
        if pages.get(task) is False:
            windows.pop(task, None)

    try:
        eligible = sorted((vid for vid,cid in unresolved.items() if c.ID.fullmatch(vid)
                           and re.fullmatch(r"UC[\w-]{22}",cid) and not pending.get(vid)
                           and membership_checks.get(vid,"") <= retry_date),
                          key=lambda vid:(membership_checks.get(vid,""),vid))
        matched = 0
        for index, vid in enumerate(eligible[:12],1):
            form = playlist_form(request,vid,unresolved[vid])
            if form:
                pending[vid] = form
                matched += 1
            membership_checks[vid] = upper.isoformat()
            api["lastMembershipCheck"] = dict(checked=upper.isoformat(),examined=index,matched=matched)
        recent_uploads()
        if discover_recent:
            curated_candidates(request, channels, api.setdefault("curatedDiscovery", {}), relevant, candidate, checked_at)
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
        queue = resume_queue(historical_search_jobs(lower, upper, queries, dense), pages, touched)
        checkpoints = api.get("prioritySearchCursors", {})
        ordered = priority_resumes(queue, pages, checkpoints) or queue[:1]
        resume = None
        for resume in ordered[:HISTORY_RUN_LIMIT]:
            try:
                search_page(resume)
                searches += 1
            except ApiError as exc:
                if str(exc) != "searchBudget":
                    raise
                break
        if checkpoints:
            remaining = {key: token for key, token in checkpoints.items() if pages.get(key) == token}
            if remaining:
                api["prioritySearchCursors"] = remaining
            else:
                api.pop("prioritySearchCursors", None)
        # Reserve one history slot for an overcrowded month without delaying recent searches on a local budget limit.
        if searches < HISTORY_RUN_LIMIT and not (resume and resume[0].count("/") == 4):
            daily = next((job for job in historical_search_jobs(lower, upper, queries, dense)
                          if job[0].count("/") == 4 and pages.get(job[0]) is not False), None)
            if daily:
                try:
                    search_page(daily)
                    searches += 1
                except ApiError as exc:
                    if str(exc) != "searchBudget":
                        raise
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
        # A relevance-ordered page can reveal creators missed by date-ordered searches.
        if discover_recent and queries and searches < HISTORY_RUN_LIMIT:
            discovery = api.setdefault("creatorSearch", {})
            eligible = [q for q in queries if discovery.get(q, {}).get("after", "") <= checked_at.isoformat()]
            if eligible:
                query = min(eligible, key=lambda q: discovery.get(q, {}).get("checked", ""))
                task = "creators/" + query
                if pages.get(task) is False:
                    pages.pop(task)
                page(task, "search", dict(historical=True, part="snippet", type="video", q=query, order="relevance",
                     publishedAfter=lower.isoformat()+"T00:00:00+09:00"), "")
                searches += 1
                after = checked_at + (timedelta(days=28) if pages.get(task) is False else timedelta(hours=5))
                discovery[query] = {"checked": checked_at.isoformat(), "after": after.isoformat()}
        jobs = list(historical_search_jobs(lower, upper, queries, dense))
        if searches < HISTORY_RUN_LIMIT:
            unopened = next_unstarted_year(jobs, pages)
            if unopened:
                search_page(unopened)
                searches += 1
        for job in jobs:
            if searches >= HISTORY_RUN_LIMIT:
                break
            if pages.get(job[0]) is not False:
                search_page(job)
                searches += 1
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
        scanned = dict(uploads=0, short=0, long=0)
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
                    discovery = next((job for job in historical_search_jobs(lower, upper, queries, dense) if pages.get(job[0]) is not False), None)
                    if not search_quota or not discovery or searches >= HISTORY_RUN_LIMIT:
                        break
                    search_page(discovery)
                    searches += 1
                    continue
                playlist, form = next_playlist(jobs, page_counts)
                if page(playlist, "playlistItems", dict(part="snippet", playlistId=playlist), form):
                    scanned[form or "uploads"] += 1
                    api["lastPlaylistScan"] = dict(checked=checked_at.isoformat(), **scanned)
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
