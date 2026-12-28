#!/usr/bin/env bash
set -euo pipefail
mkdir site
cp index.html privacy.html lesson-tools.js system-tags.js channel-stats.js app.js soop-lessons.js archive.js history.js lessons.js collection-updates.js briefing.js briefing-data.js style.css app.webmanifest icon-192.png icon-512.png sw.js site/
cp -R thumbs site/
cp -R match-results site/
cp broadcasts.js social-data.js site/
gzip -dc broadcast-seed.json.gz > site/broadcast-archive.json
echo 'window.HANDI_SCHEDULED = true;' > site/runtime.js
# Give each UI asset a content-specific URL so installed apps fetch the matching layout.
python3 - <<'PY'
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path

site = Path("site")
import gzip, json
from discovery import merge_replays
state = json.loads(gzip.decompress(Path("history-state.json.gz").read_bytes()))
rows = state.get("atom", {}).get("officialRead", {}).get("replays", {})
if rows:
    merge_replays(site / "match-results/extra/replays.json", rows)
del state
index = (site / "index.html").read_text(encoding="utf8")
worker = (site / "sw.js").read_text(encoding="utf8")
# Older installed pages can still request the separate ranking helpers by hash.
legacy = site / "lesson-tools.js"
(site / f"lesson-tools.{sha256(legacy.read_bytes()).hexdigest()[:16]}.js").write_bytes(legacy.read_bytes())
for name in ("app.js", "system-tags.js", "style.css", "broadcasts.js"):
    asset = site / name
    data = asset.read_bytes()
    stamped = f"{asset.stem}.{sha256(data).hexdigest()[:16]}{asset.suffix}"
    (site / stamped).write_bytes(data)
    assert f'"{name}"' in index and f'"{name}"' in worker
    index = index.replace(f'"{name}"', f'"{stamped}"')
    worker = worker.replace(f'"{name}"', f'"{stamped}"')
class ScriptCheck(HTMLParser):
    def handle_starttag(self, tag, attrs):
        src = dict(attrs).get("src")
        if tag == "script" and src and not (site / src).is_file():
            raise FileNotFoundError(f"Missing page script: {src}")

ScriptCheck().feed(index)
(site / "index.html").write_text(index, encoding="utf8")
(site / "sw.js").write_text(worker, encoding="utf8")
PY
