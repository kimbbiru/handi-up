"""Add technical tags found in thumbnail lettering to archived lessons."""
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.request import urlopen

import collect as c
from lesson_history import LIBRARY, PREFIX, atomic, packed


def review_url(row):
    if row.get("thumbnailUrl"):
        return row["thumbnailUrl"]
    if row.get("remoteThumb") and c.ID.fullmatch(row["id"]):
        return "https://i.ytimg.com/vi/" + row["id"] + "/hqdefault.jpg"
    return ""


def second_pass(row):
    # Older runs marked a successful OCR call complete even when it read no letters.
    return row.get("thumbnailReviewed") and row.get("tagReview") == "title" and not row.get("thumbnailRetried")


def needs_evidence(row):
    return (row.get("thumbnailReviewed") and row.get("tagReview") == "ocr"
            and not row.get("thumbnailEvidence") and not row.get("thumbnailEvidenceChecked")
            and bool(row.get("shots") or set(row.get("topics", [])) - {"종합 레슨"}))


def inspect(row, on_text=None, retry_text=None):
    try:
        with urlopen(review_url(row), timeout=8) as response:
            image = response.read(2_000_001)
        webp = image.startswith(b"RIFF") and image[8:12] == b"WEBP"
        if len(image) > 2_000_000 or not (webp or image.startswith((b"\xff\xd8", b"\x89PNG\r\n\x1a\n"))):
            return False
        proc = subprocess.run(["tesseract", "stdin", "stdout", "-l", "kor+eng", "--psm", "6" if second_pass(row) else "11"],
                              input=image, capture_output=True, timeout=15,
                              env={"PATH":os.getenv("PATH", os.defpath), "OMP_THREAD_LIMIT": "1"})
        if proc.returncode:
            return False
        if second_pass(row):
            row["thumbnailRetried"] = True
        words = proc.stdout.decode("utf8", "replace")
        # Reuse the validated image. Try block text for isolated shot labels
        # when sparse-text OCR missed a teaching caption.
        if retry_text and not second_pass(row) and retry_text(words):
            try:
                retry = subprocess.run(["tesseract", "stdin", "stdout", "-l", "kor+eng", "--psm", "6"],
                                       input=image, capture_output=True, timeout=10,
                                       env={"PATH":os.getenv("PATH", os.defpath), "OMP_THREAD_LIMIT": "1"})
                if not retry.returncode:
                    words += "\n" + retry.stdout.decode("utf8", "replace")
                    row["thumbnailRetried"] = True
            except (OSError, subprocess.TimeoutExpired):
                pass  # A valid first pass is still usable.
        if on_text is not None:
            on_text(words)
        # A later empty read must preserve an earlier OCR classification.
        found = []
        if words.strip() or row.get("tagReview") != "ocr":
            found = c.use_ocr(row, words)
        row["thumbnailEvidenceChecked"] = True
        if found:
            row["thumbnailEvidence"] = {"tags":found, "url":review_url(row)}
        row["thumbnailReviewed"] = True
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    rows = json.loads(LIBRARY.read_text("utf8")[len(PREFIX):].strip().removesuffix(";"))
    candidates = [r for r in rows if r.get("tagReview") != "manual" and review_url(r)]
    def priority(row):
        return row.get("thumbnailAttempt", ""), bool(row.get("shots") or set(row.get("topics", [])) - {"종합 레슨"})
    retries = sorted((r for r in candidates if second_pass(r)), key=priority)
    fresh = sorted((r for r in candidates if not r.get("thumbnailReviewed")), key=priority)
    legacy = sorted((r for r in candidates if needs_evidence(r)), key=priority)
    todo = retries[:100] + legacy[:90]
    todo += fresh[:600 - len(todo)]
    todo += retries[100:100 + 600 - len(todo)]
    todo += legacy[90:90 + 600 - len(todo)]
    now = datetime.now(c.KST).isoformat(timespec="seconds")
    with ThreadPoolExecutor(max_workers=3) as pool:
        count = sum(pool.map(inspect, todo))
    for row in todo:
        row["thumbnailAttempt"] = now
    atomic(LIBRARY, PREFIX.encode() + packed(rows) + b";\n")
    print("Thumbnail text checked:", count, "/", len(todo))


if __name__ == "__main__":
    main()
