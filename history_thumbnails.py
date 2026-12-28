"""Add technical tags found in thumbnail lettering to archived lessons."""
import json
import os
import re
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


def cue_diagram(image):
    """Look for a large white or yellow cue-tip diagram containing a red strike mark."""
    from PIL import ImageChops
    image = image.resize((240, 180))
    red, green, blue = image.split()
    white = ImageChops.darker(ImageChops.darker(red, green), blue).point(lambda n: 255 if n >= 160 else 0)
    contrast = ImageChops.subtract(red, ImageChops.lighter(green, blue))
    mark = contrast.point(lambda n: 255 if n >= 50 else 0)
    faint = contrast.point(lambda n: 255 if n >= 35 else 0)
    if not faint.getbbox():
        return False
    if marked_disc(white, mark, faint=faint):
        return True
    # Bridge the dark clock spokes inside white discs. On yellow discs
    # require a deeper red dot so the disc itself cannot count as a mark.
    from PIL import ImageFilter
    gold = ImageChops.subtract(ImageChops.darker(red, green), blue)
    yellow = gold.point(lambda n: 255 if n >= 100 else 0)
    dot = contrast.point(lambda n: 255 if n >= 145 else 0)
    if dot.getbbox() and yellow.getbbox() and marked_disc(yellow, dot, yellow=True):
        return True
    # A marked yellow ball beside a contact ball can have black tick
    # marks instead of a red dot. Require an actual line over the cloth.
    if yellow.getbbox():
        cloth = ImageChops.subtract(blue, red).point(lambda n: 255 if n >= 60 else 0)
        horizontal = ImageChops.darker(ImageChops.offset(cloth, 4, 0), ImageChops.offset(cloth, -4, 0))
        vertical = ImageChops.darker(ImageChops.offset(cloth, 0, 4), ImageChops.offset(cloth, 0, -4))
        path = ImageChops.darker(mark, ImageChops.lighter(horizontal, vertical)).crop((4,4,236,176))
        if path.tobytes().count(255) >= 45:
            face = gold.point(lambda n: 255 if n >= 85 else 0)
            if marked_disc(face, dot, yellow=True, companion=ImageChops.lighter(white, mark)):
                return True
    clock = white.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
    return marked_disc(clock, mark)


def marked_disc(mask, mark, yellow=False, companion=None, faint=None):
    pixels = bytearray(mask.tobytes())
    for start, value in enumerate(pixels):
        if not value:
            continue
        x0 = x1 = start % 240
        y0 = y1 = start // 240
        pixels[start] = 0
        stack, area = [start], 0
        while stack:
            pos = stack.pop()
            x, y = pos % 240, pos // 240
            area += 1
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
            for p in (pos-240, pos+240, pos-1, pos+1):
                if 0 <= p < len(pixels) and pixels[p] and abs(p % 240 - x) <= 1:
                    pixels[p] = 0
                    stack.append(p)
        w, h = x1-x0+1, y1-y0+1
        # A portrait crop may clip the side of a yellow inset.
        if not (14 <= w <= 52 and (.7 if yellow else .84) <= w/h <= 1.15 and .54 <= area/(w*h) <= .84):
            continue
        if companion is not None:
            # Check the middle half of the neighbouring disc, not the rail.
            for left in (x0-w, x0+w):
                center = companion.crop((left+w//4, y0+h//4, left+3*w//4, y0+3*h//4))
                if center.tobytes().count(255) >= center.width*center.height*.8:
                    return True
            continue
        # Faint rings can be adjacent to a red object ball. Trim its fringe
        # only on a solid face, and require clear space around the target.
        for ink, inset in ((mark, 0), (faint, 1)):
            if ink is None or (inset and area/(w*h) < .65):
                continue
            bounds = ink.crop((x0+inset, y0+inset, x1+1-inset, y1+1-inset)).getbbox()
            if bounds:
                a, b, c, d = (n+inset for n in bounds)
                if min(a, b, w-c, h-d) < 1+inset:
                    continue
                if 2 <= c-a <= w*.32 and 2 <= d-b <= h*.32 and ((a+c)/w-1)**2 + ((b+d)/h-1)**2 < .85:
                    return True
    return False


def strike_panel(image):
    """A separate tip/speed illustration below a landscape table in a vertical clip."""
    from PIL import ImageChops
    # Find the lower edge of the graphic against its dark background. A red
    # ball on the cloth alone, or two players on a horizontal feed, is insufficient.
    image = image.resize((160, 120))
    r, g, b = image.split()
    blue = ImageChops.subtract(b, r).point(lambda x: 255 if x >= 90 else 0)
    gold = ImageChops.subtract(r, b).point(lambda x: 255 if x >= 75 else 0)
    dot = ImageChops.subtract(r, ImageChops.lighter(g, b)).point(lambda x: 255 if x >= 65 else 0)
    dark = ImageChops.lighter(r, ImageChops.lighter(g, b)).point(lambda x: 255 if x < 25 else 0)

    def counts(mask):
        # A centered 9:16 clip within the 4:3 thumbnail spans ~66 columns.
        data = mask.crop((47, 0, 113, 120)).tobytes()
        return [data.count(255, y, y + 66) for y in range(0, len(data), 66)]

    cloth, warm, red, black = map(counts, (blue, gold, dot, dark))
    for y in range(53, 96):
        # Dark area below a blue strip with a warm object and a red mark.
        if sum(black[y:y+12]) < 430 or sum(cloth[y-9:y]) < 42:
            continue
        # A wooden rail can be red, but spans the frame. The tip marker
        # must share a scanline with the blue background of the inset.
        if sum(warm[y-9:y]) < 3 or not any(red[i] and cloth[i] >= 9 for i in range(y-9, y)):
            continue
        # The table above must be separated from the inset by a rail.
        if sum(n >= 42 for n in cloth[y-48:y-12]) >= 13 and min(cloth[y-22:y-6]) < 22:
            return True
    return False


def contact_illustration(image):
    """Large, overlapping white and red ball inset on the cloth."""
    from PIL import ImageChops
    if image.width < 360 or not 1.28 <= image.width / image.height <= 1.4:
        return False
    # Normalise to 480x360 and ignore the duplicated side panels.
    im = image.resize((480, 360)).crop((134, 20, 346, 340))
    r, g, b = im.split()
    white = ImageChops.darker(r, ImageChops.darker(g, b)).point(lambda x: 255 if x >= 160 else 0)
    red = ImageChops.subtract(r, ImageChops.lighter(g, b)).point(lambda x: 255 if x >= 60 else 0)
    blue = ImageChops.subtract(b, r).point(lambda x: 255 if x >= 60 else 0)
    # A broad contact edge between the two colours distinguishes a thickness
    # graphic from separated game balls or a tiny red mark on a cue diagram.
    mask = ImageChops.lighter(white, red)
    scan = mask.tobytes()
    for y in range(6, im.height-6, 3):
        line = scan[y*im.width:(y+1)*im.width]
        for run in re.finditer(b"\xff{21,59}", line):
            x0, x1 = run.span()
            if x0 < 4 or x1 > im.width-4:
                continue
            mid = (x0+x1)//2
            band = (x0, y-5, x1, y+6)
            if min(channel.crop(band).tobytes().count(255) for channel in (red,white)) < 48:
                continue
            # The graphic sits on blue cloth, not a red score banner.
            if min(blue.crop((x-2,y-5,x+2,y+6)).tobytes().count(255) for x in (x0-2,x1+2)) < 30:
                continue
            if mask.crop((mid-4,y-5,mid+4,y+6)).tobytes().count(255) >= 66:
                return True
    return False


def practice_line(image):
    """Alternating dark and white practice balls on blue cloth, e.g. a drill overlay."""
    # A row of dots in a scoreboard lacks the cloth above and below each ball.
    # Limit this fallback to otherwise ambiguous training titles.
    small = image.resize((480, 360)).crop((120, 30, 360, 330))
    pixels = small.load()
    for y in range(16, small.height-16, 2):
        for x in range(26, small.width-26, 2):
            if max(pixels[x, y]) > 42:
                continue
            if any(pixels[x, v][2]-pixels[x, v][0] < 85 for v in (y-9, y+9)):
                continue
            for step in (8, 9, 10, 11, 12):
                for rise in (0, -1, 1, -2, 2, -3, 3):
                    for i in (-1, 1, -2, 2):
                        a, b = x+i*step, y+i*rise
                        color = pixels[a, b]
                        if (min(color) < 190 if abs(i)==1 else max(color) > 50):
                            break
                        if any(pixels[a, v][2]-pixels[a, v][0] < 85 for v in (b-9, b+9)):
                            break
                    else:
                        return True
    return False


def teaching_diagram(raw, row=None):
    from io import BytesIO
    try:
        from PIL import Image
        with Image.open(BytesIO(raw)) as source:
            if source.width * source.height <= 2_000_000 and source.width >= 240:
                image = source.convert("RGB")
                if row is not None and strike_panel(image):
                    row["strikePanel"] = True
                if row is not None and "두께" in row.get("title", "") and contact_illustration(image):
                    row["contactIllustration"] = True
                if cue_diagram(image):
                    return True
                if row and re.search("training", row.get("title", ""), re.I):
                    return practice_line(image)
                return False
    except (ImportError, OSError, ValueError):
        pass  # Optional visual cue must not invalidate a successful OCR read.
    return False


def caption_strip(image):
    """Find a two-tone instruction line over a portrait table, not a scoreboard."""
    if image.width < 320 or not 1.28 <= image.width / image.height <= 1.4:
        return None
    # Work in hqdefault coordinates and bound the cost even for large images.
    strip = image.resize((480, 360)).crop((138, 16, 342, 96))
    pixels = strip.load()
    for y in range(5, strip.height - 8):
        left, right = [], []
        for x in range(strip.width):
            r, g, b = pixels[x, y]
            if x < 85 and r > 160 and g > 120 and r-b >= 48:
                left.append(x)
            elif x >= 85 and min(r, g, b) > 150:
                right.append(x)
        if len(left) < 8 or len(right) < 14 or right[-1] - left[0] < 126:
            continue
        if all(sum(max(pixels[x, v]) < 65 for x in range(strip.width)) >= 174 for v in (y - 5, y + 7)):
            return (138, y + 8, 342, y + 26)
    return None


def yellow_caption(image):
    """Extract saturated lettering above the table in a vertical clip."""
    from PIL import ImageChops, ImageOps, Image
    if image.width < 360 or not 1.28 <= image.width / image.height <= 1.4:
        return None
    box = image.resize((480, 360)).crop((139, 18, 341, 135))
    r, g, b = box.split()
    ink = ImageChops.darker(ImageChops.darker(r, g), ImageChops.subtract(r, b))
    mask = ink.point(lambda n: 255 if n >= 112 else 0)
    data = mask.tobytes()
    lines = [i for i in range(box.height) if data.count(255, i*box.width, (i+1)*box.width) >= 16]
    if not 16 <= len(lines) <= 44 or not 28 <= lines[-1]-lines[0] <= 55:
        return None
    if not any(4 <= b-a <= 24 for a, b in zip(lines, lines[1:])):
        return None
    crop = (0, max(lines[0]-4, 0), box.width, min(lines[-1]+5, box.height))
    band = ink.crop(crop)
    bounds = mask.crop(crop).getbbox()
    if bounds[2]-bounds[0] < 82:
        return None
    band = band.resize((4*band.width, 4*band.height), Image.Resampling.LANCZOS)
    # Undo the rightward slant of the common two-line overlay before OCR.
    band = band.transform(band.size, Image.Transform.AFFINE, (1, -.28, band.height*.14, 0, 1, 0), Image.Resampling.BILINEAR)
    return ImageOps.expand(ImageOps.invert(band), 18, 255)


def caption_retry_image(raw, row=None):
    """Enlarge small captions on portrait videos without another download."""
    from io import BytesIO
    try:
        from PIL import Image, ImageOps
        with Image.open(BytesIO(raw)) as source:
            w, h = source.size
            if 240 <= w <= 640 and 120 <= h <= 480:
                buf = BytesIO()
                rgb = source.convert("RGB")
                line = caption_strip(rgb)
                caption = None
                if not line and row is not None and re.search("[가-힣]", row.get("title", "")):
                    caption = yellow_caption(rgb)
                if line:
                    if row is not None:
                        row["instructionStrip"] = True
                    # Fine lettering is often only 7px high. Keep the original
                    # full-image OCR, but use the retry on the line in isolation.
                    band = source.convert("L").resize((480, 360)).crop(line)
                    band = ImageOps.invert(ImageOps.autocontrast(band))
                    frame = ImageOps.expand(band.resize((1020, 90), Image.Resampling.LANCZOS), 12, 255)
                elif caption is not None:
                    row["yellowCaption"] = True
                    frame = caption
                else:
                    frame = ImageOps.autocontrast(source.convert("L"))
                    frame = frame.resize((2*w, 2*h), Image.Resampling.LANCZOS)
                frame.save(buf, "PNG")
                return buf.getvalue()
    except (ImportError, AttributeError, OSError, ValueError):
        pass
    return raw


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
                retry_image = caption_retry_image(image, row)
                lang = "kor" if row.pop("yellowCaption", False) else "kor+eng"
                retry = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", "6"],
                                       input=retry_image, capture_output=True, timeout=10,
                                       env={"PATH":os.getenv("PATH", os.defpath), "OMP_THREAD_LIMIT": "1"})
                if not retry.returncode:
                    words += "\n" + retry.stdout.decode("utf8", "replace")
                    row["thumbnailRetried"] = True
            except (OSError, subprocess.TimeoutExpired):
                pass  # A valid first pass is still usable.
        if retry_text and retry_text(words) and teaching_diagram(image, row):
            row["cueDiagram"] = True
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
