"""Record public catalogue additions and decide whether a checkpoint is due."""
import argparse
import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
UTC = timezone.utc
REPORT = ROOT / "collection-updates.js"
PREFIX = "window.HANDI_UPDATES = "


def js_value(raw):
    return json.loads(raw.split("=", 1)[1].strip().removesuffix(";"))


def catalogue():
    result = {}
    for filename in ("lessons.js", "history.js", "archive.js"):
        data = js_value((ROOT / filename).read_text("utf-8-sig"))
        rows = data["lessons"] if filename == "archive.js" else data
        result.update((row["id"], row["format"]) for row in rows)
    return result


def window_start(stamp):
    utc = stamp.astimezone(UTC) - timedelta(minutes=17)
    start = utc.replace(hour=utc.hour // 6 * 6, minute=17, second=0, microsecond=0)
    return start.astimezone(KST).isoformat(timespec="minutes")


def load_report():
    return js_value(REPORT.read_text("utf8")) if REPORT.exists() else {"windows": [], "pauses": []}


def load_state():
    return json.loads(gzip.decompress((ROOT / "history-state.json.gz").read_bytes()))


def pauses(state, now):
    waits = [{"scope": scope, "until": info["until"], "reason": info["reason"]}
             for scope, info in state.get("official", {}).get("cooldowns", {}).items()]
    # The HTML fallback has its own source-imposed cooldown.
    html_retry = state.get("retryAt")
    if html_retry and datetime.fromisoformat(html_retry) > now:
        waits.append({"scope": "html", "until": html_retry, "reason": "429"})
    return sorted(waits, key=lambda w: datetime.fromisoformat(w["until"]))


def choose_mode(event, state, report, now):
    if event == "workflow_dispatch":
        return "regular"
    retry_due = any(datetime.fromisoformat(p["until"]) <= now
                    for p in state.get("official", {}).get("cooldowns", {}).values())
    html_retry = state.get("retryAt")
    if html_retry and datetime.fromisoformat(html_retry) <= now:
        retry_due |= any(p["scope"] == "html" for p in report.get("pauses", []))
    if event == "schedule" and report.get("lastRegularWindow") != window_start(now):
        return "regular"
    if retry_due:
        return "resume"
    return "publish" if event == "push" else "skip"


def add_window(report, start, before, after, checked, status):
    windows = {w["start"]: w for w in report["windows"]}
    row = windows.setdefault(start, {"start": start, "short": 0, "long": 0})
    if row.get("status") == "initial" or status == "initial":
        row["initial"] = True
    for vid in after.keys() - before:
        row[after[vid]] += 1
    row.update(checked=checked, status=status)
    report["windows"] = [windows[key] for key in sorted(windows, reverse=True)[:120]]


def save(report):
    text = PREFIX + json.dumps(report, ensure_ascii=False, separators=(",", ":")) + ";\n"
    temp = REPORT.with_suffix(".tmp")
    temp.write_text(text, encoding="utf8")
    temp.replace(REPORT)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["gate", "begin", "finish"])
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--event", default="")
    parser.add_argument("--mode", default="")
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    now = datetime.now(KST)
    report = load_report()
    if args.action == "gate":
        print(choose_mode(args.event, load_state(), report, now))
    elif args.action == "begin":
        args.snapshot.write_text(json.dumps({"start": window_start(now), "ids": list(catalogue())}), "utf8")
    else:
        baseline = json.loads(args.snapshot.read_text("utf8"))
        report["pauses"] = pauses(load_state(), now)
        if args.mode != "publish":
            status = "partial" if args.partial else ("limited" if report["pauses"] else "checked")
            add_window(report, baseline["start"], set(baseline["ids"]), catalogue(), now.isoformat(timespec="minutes"), status)
            if args.mode == "regular":
                report["lastRegularWindow"] = baseline["start"]
        save(report)


if __name__ == "__main__":
    main()
