"""One-off read-only verification of the manual collection queue."""
import base64
import gzip
import json
import os
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import broadcasts as b
import collect as c
import lesson_history as lh
import youtube_history_api as yt


def main():
    pending = set(c.load_snapshot()["pending"])
    replay_ids = set(json.loads(Path("manual-replay-ids.json").read_text()))
    ids = sorted(pending | replay_ids)
    assert all(c.ID.fullmatch(vid) for vid in ids)
    rows, replays, decisions = [], [], {}
    checked = datetime.now(c.KST)
    start, end = date(2016, 12, 10), date(2026, 12, 10)
    calls = Counter()
    def request(endpoint, **params):
        if endpoint not in ("videos", "playlistItems"):
            raise ValueError("Unexpected API")
        calls[endpoint] += 1
        return yt.get(os.environ["YOUTUBE_API_KEY"], endpoint, **params)
    def collect(item):
        vid, s = item["id"], item["snippet"]
        if item["status"].get("privacyStatus") != "public":
            return "unavailable"
        if s.get("liveBroadcastContent", "none") != "none":
            return "live-or-upcoming"
        published = s["publishedAt"]
        day = datetime.fromisoformat(published.replace("Z", "+00:00")).astimezone(c.KST).date()
        sec = yt.duration(item["contentDetails"]["duration"])
        if not start <= day <= end or not sec:
            return "outside-window-or-no-duration"
        title, channel, cid = s["title"], s["channelTitle"], s["channelId"]
        if vid in replay_ids:
            stream = item.get("liveStreamingDetails", {})
            if cid not in {ch for ch, _ in b.CHANNELS.values()} or stream and not stream.get("actualEndTime"):
                return "unconfirmed-replay"
            r = b.youtube_row(vid, title, channel, day.isoformat(), s.get("description", ""), bool(stream))
            if not r:
                return "unconfirmed-event"
            r.update(publishedAt=published, seconds=sec, metricsChecked=checked.isoformat(), thumb=yt.thumbnail_url(s))
            if stream.get("actualStartTime"):
                r["airedAt"] = stream["actualStartTime"]
                r["endedAt"] = stream["actualEndTime"]
            replays.append(r)
        else:
            if not lh.relevant(title, channel):
                return "outside-lesson-scope"
            form = yt.lesson_format("", sec, day) or yt.playlist_form(request, vid, cid)
            if not form:
                return "format-unconfirmed"
            shots, topics = c.tags(title, c.SHOTS), c.tags(title, c.TOPICS)
            r = dict(id=vid, title=title, channel=channel, channelId=cid, published=day.isoformat(),
                     format=form, seconds=sec, shots=shots, topics=topics or ([] if shots else ["종합 레슨"]),
                     tagReview="title", caption="", remoteThumb=True)
            if image := yt.thumbnail_url(s):
                r["thumbnailUrl"] = image
            rows.append(r)
        views = item.get("statistics", {}).get("viewCount", "")
        if str(views).isdigit():
            r["views"] = int(views)
            if vid in pending:
                r["viewsChecked"] = checked.date().isoformat()
        return "verified"
    try:
        for i in range(0, len(ids), 50):
            batch = ids[i:i+50]
            result = request("videos", id=",".join(batch), part="snippet,contentDetails,status,statistics,liveStreamingDetails")
            returned = {item["id"] for item in result["items"]}
            for vid in set(batch) - returned:
                decisions[vid] = "unavailable"
            for item in result["items"]:
                decisions[item["id"]] = collect(item)
    except yt.ApiError as exc:
        print("Official API paused:", str(exc))
    report = dict(checked=checked.isoformat(), expected=len(ids), decisions=decisions, lessons=rows, replays=replays)
    data = json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode()
    Path("manual-verification.json").write_bytes(data)
    print("API requests", dict(calls), "processed", len(decisions), "of", len(ids), dict(Counter(decisions.values())))
    # Public metadata only. Chunked log mirrors the artifact for clients without artifact file support.
    encoded = base64.b64encode(gzip.compress(data, mtime=0)).decode()
    for i in range(0,len(encoded),2000):
        print("PUBLIC_BATCH", i, encoded[i:i+2000])
    if len(decisions) != len(ids):
        raise SystemExit("Unprocessed IDs retained in the original queue")


if __name__ == "__main__":
    main()

