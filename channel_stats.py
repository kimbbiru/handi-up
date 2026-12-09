"""Collect public subscriber counts by channel ID, retaining the last successful file on error."""
import gzip
import json
import os
from datetime import datetime

from collection_updates import KST, ROOT
from lesson_history import atomic, packed
from youtube_history_api import get


def collect():
    today = datetime.now(KST).date().isoformat()
    with gzip.open(ROOT / "history-state.json.gz", "rt", encoding="utf8") as source:
        names = json.load(source)["official"]["channels"]
    names = {**json.loads((ROOT / "lesson-sources.json").read_text("utf8")), **names}
    target = ROOT / "channel-stats.js"
    current = json.loads(target.read_text("utf8").split("=", 1)[1].strip().removesuffix(";"))
    ids = sorted(cid for cid in names if current.get(cid, {}).get("checked") != today)
    for start in range(0, len(ids), 50):
        batch = ids[start:start + 50]
        result = get(os.environ["YOUTUBE_API_KEY"], "channels", id=",".join(batch),
                     part="statistics", fields="items(id,statistics(subscriberCount,hiddenSubscriberCount))")
        by_id = {row["id"]: row["statistics"] for row in result["items"]}
        for cid in batch:
            stats = by_id.get(cid, {})
            item = {"name": names[cid], "checked": today}
            if stats.get("hiddenSubscriberCount"):
                item["hidden"] = True
            elif "subscriberCount" in stats:
                item["count"] = int(stats["subscriberCount"])
            current[cid] = item
        atomic(target, b"window.HANDI_CHANNEL_STATS = " + packed(current) + b";\n")


if __name__ == "__main__":
    collect()
