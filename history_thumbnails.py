"""Add technical tags found in thumbnail lettering to archived lessons."""
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.request import urlopen

import collect as c
from lesson_history import LIBRARY, PREFIX, atomic, packed


def inspect(row):
    try:
        with urlopen("https://i.ytimg.com/vi/" + row["id"] + "/hqdefault.jpg", timeout=8) as response:
            image = response.read(2_000_000)
        if not image.startswith(b"\xff\xd8"):
            return False
        proc = subprocess.run(["tesseract", "stdin", "stdout", "-l", "kor+eng", "--psm", "11"],
                              input=image, capture_output=True, timeout=15,
                              env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        if proc.returncode:
            return False
        c.use_ocr(row, proc.stdout.decode("utf8", "replace"))
        row["thumbnailReviewed"] = True
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    rows = json.loads(LIBRARY.read_text("utf8")[len(PREFIX):].strip().removesuffix(";"))
    todo = sorted((r for r in rows if not r.get("thumbnailReviewed")),
                  key=lambda r: r.get("thumbnailAttempt", ""))[:600]
    now = datetime.now(c.KST).isoformat(timespec="seconds")
    with ThreadPoolExecutor(max_workers=3) as pool:
        count = sum(pool.map(inspect, todo))
    for row in todo:
        row["thumbnailAttempt"] = now
    atomic(LIBRARY, PREFIX.encode() + packed(rows) + b";\n")
    print("Thumbnail text checked:", count, "/", len(todo))


if __name__ == "__main__":
    main()
