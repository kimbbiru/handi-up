"""Collect public YouTube metadata in batches. Store page cursors between Actions runs."""
import json
import re
from datetime import date, datetime, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import collect as c


class ApiError(Exception):
    pass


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
        raise ApiError(reason) from None


def duration(value):
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match:
        return 0
    hours, minutes, seconds = (int(v or 0) for v in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def run(key, state, library, base, rejected, lower, upper, relevant, queries, save):
    api = state.setdefault("official", {})
    pages = api.setdefault("pages", {})
    channels = api.setdefault("channels", {})
    for row in [*library.values(), *base.values()]:
        if row.get("channelId"):
            channels[row["channelId"]] = row["channel"]
    pending = state["pending"]
    unresolved = api.setdefault("awaitingFormat", {})
    known = set(library) | set(base)

    def candidate(vid, form):
        if c.ID.fullmatch(vid) and vid not in known and vid not in rejected:
            if form or vid not in unresolved:
                pending[vid] = form or pending.get(vid, "")

    def details():
        ids = list(pending)[:50]
        if not ids:
            return
        response = get(key, "videos", part="snippet,statistics,contentDetails,status", id=",".join(ids))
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
            library[vid] = row
            known.add(vid)
            unresolved.pop(vid, None)
        for vid in ids:
            pending.pop(vid, None)

    def page(task, endpoint, params, form):
        try:
            data = get(key, endpoint, pageToken=pages.get(task), maxResults=50, **params)
        except ApiError as exc:
            if str(exc) == "playlistNotFound":
                pages[task] = False
                return
            if str(exc) == "invalidPageToken":
                pages.pop(task, None)
                return
            raise
        for row in data.get("items", []):
            snippet = row["snippet"]
            vid = (snippet.get("resourceId") or row["id"]).get("videoId") if endpoint == "search" else snippet.get("resourceId", {}).get("videoId")
            owner = snippet.get("videoOwnerChannelTitle") or snippet.get("channelTitle", "")
            if vid and relevant(snippet["title"], owner):
                candidate(vid, form)
        pages[task] = data.get("nextPageToken", False)

    # Search and upload scans have distinct quota costs. Reserve time for both.
    try:
        searches = 0
        for year in range(lower.year, upper.year + 1):
            for query in queries:
                start = max(lower, date(year, 1, 1))
                end = min(upper, date(year, 12, 31)) + timedelta(days=1)
                task = f"search/{year}/{query}"
                if pages.get(task) is False or searches >= 6:
                    continue
                page(task, "search", dict(part="snippet", type="video", q=query, order="date",
                     publishedAfter=start.isoformat()+"T00:00:00+09:00", publishedBefore=end.isoformat()+"T00:00:00+09:00"), "")
                searches += 1
        save()
    except ApiError as exc:
        if str(exc) not in ("quotaExceeded", "dailyLimitExceeded"):
            save()
            raise
        print("Historical search quota reached, retaining search cursors.")
    try:
        for _ in range(500):
            if len(pending) >= 50:
                details()
            else:
                jobs = [(prefix+cid[2:], form) for prefix, form in (("UUSH","short"),("UULF","long"),("UU",""))
                        for cid in sorted(channels) if re.fullmatch(r"UC[\w-]{22}", cid) and pages.get(prefix+cid[2:]) is not False]
                if not jobs:
                    if pending:
                        details()
                    break
                playlist, form = jobs[0]
                page(playlist, "playlistItems", dict(part="snippet", playlistId=playlist), form)
            if _ % 20 == 0:
                save()
    except ApiError as exc:
        if str(exc) not in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"):
            raise
        print("Official API paused:", str(exc))
    finally:
        save()
        print("Official history:", len(library), "lessons;", len(channels), "channels;", len(unresolved), "awaiting format.")
