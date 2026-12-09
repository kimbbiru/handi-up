#!/usr/bin/env bash
set -euo pipefail
mkdir site
cp index.html lesson-tools.js channel-stats.js app.js soop-lessons.js archive.js history.js lessons.js collection-updates.js briefing.js briefing-data.js style.css app.webmanifest icon-192.png icon-512.png sw.js site/
cp -R thumbs site/
cp broadcasts.js social-data.js site/
gzip -dc broadcast-seed.json.gz > site/broadcast-archive.json
echo 'window.HANDI_SCHEDULED = true;' > site/runtime.js
if [[ -n "${YOUTUBE_OAUTH_CLIENT_ID:-}" ]]; then
  python3 -c 'import os,json; print("window.HANDI_YOUTUBE_CLIENT_ID = " + json.dumps(os.environ["YOUTUBE_OAUTH_CLIENT_ID"]) + ";")' >> site/runtime.js
fi
