#!/usr/bin/env bash
set -euo pipefail
mkdir site
cp index.html lesson-tools.js channel-stats.js app.js soop-lessons.js archive.js history.js lessons.js collection-updates.js briefing.js briefing-data.js style.css app.webmanifest icon-192.png icon-512.png sw.js site/
cp -R thumbs site/
cp broadcasts.js social-data.js site/
gzip -dc broadcast-seed.json.gz > site/broadcast-archive.json
echo 'window.HANDI_SCHEDULED = true;' > site/runtime.js
# Give each UI asset a content-specific URL so installed apps fetch the matching layout.
python3 - <<'PY'
from hashlib import sha256
from pathlib import Path

site = Path("site")
index = (site / "index.html").read_text(encoding="utf8")
worker = (site / "sw.js").read_text(encoding="utf8")
for name in ("app.js", "lesson-tools.js", "style.css"):
    asset = site / name
    data = asset.read_bytes()
    stamped = f"{asset.stem}.{sha256(data).hexdigest()[:16]}{asset.suffix}"
    (site / stamped).write_bytes(data)
    assert f'"{name}"' in index and f'"{name}"' in worker
    index = index.replace(f'"{name}"', f'"{stamped}"')
    worker = worker.replace(f'"{name}"', f'"{stamped}"')
(site / "index.html").write_text(index, encoding="utf8")
(site / "sw.js").write_text(worker, encoding="utf8")
PY
