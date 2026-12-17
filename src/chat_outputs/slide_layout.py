"""Size native PowerPoint text and paginate logical slides before rendering."""
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

from PIL import ImageFont


@lru_cache(maxsize=1)
def _font():
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, 100)
            except OSError:
                continue
    return None


@lru_cache(maxsize=2048)
def _advance(ch):
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.04
    font = _font()
    return max(.32, font.getlength(ch) / 100) if font and ch.isascii() else .95


def lines(text, width, size):
    """Conservative word wrapping in points, with per-character CJK breaks."""
    limit = width * 72 / size * .92
    used, count = 0, 1
    for word in re.findall(r"[A-Za-z0-9_]+|.", text, re.S):
        if word == "\n":
            count, used = count + 1, 0
            continue
        length = sum(map(_advance, word))
        if used and used + length > limit:
            count, used = count + 1, 0
        while length > limit:
            count, length = count + 1, length - limit
        used += length
    return count


def title_size(title, hero):
    # Prefer one line over an orphan word on a second line.
    for size in range(38 if hero else 30, 27 if hero else 23, -1):
        if lines(title, 6.3 if hero else 10.65, size) == 1:
            return size
    for size in range(38 if hero else 30, 16, -1):
        if lines(title, 6.0 if hero else 10.65, size) <= (6 if hero else 2):
            return size
    raise ValueError("Use a shorter heading and move details to the body")


def body_height(point, width, size):
    return lines(point, width - .58, size) * size * 1.32 / 72 + .21


def _paragraphs(points, width, size, height):
    for point in points:
        while body_height(point, width, size) > height:
            low, high = 1, len(point)
            while high - low > 1:
                mid = (low + high) // 2
                if body_height(point[:mid], width, size) <= height:
                    low = mid
                else:
                    high = mid
            breaks = list(re.finditer(r"[。！？；.!?]\s*|\s+", point[:low]))
            split = breaks[-1].end() if breaks and breaks[-1].end() > low // 2 else low
            yield point[:split]
            point = point[split:]
        yield point


def _pages(points, width, size, height):
    page, used = [], 0
    for point in _paragraphs(points, width, size, height):
        amount = body_height(point, width, size)
        if page and used + amount > height:
            yield page
            page, used = [], 0
        page.append(point)
        used += amount
    if page:
        yield page


def table_height(row):
    width = 11.7 / len(row) - .32
    return max(.53, .19 + max(lines(str(value or ""), width, 14) for value in row) * .265)


def _tables(rows):
    header, *body = rows
    page, used = [header], table_height(header)
    if used > 4.9:
        raise ValueError("Shorten table headers")
    for row in body:
        height = table_height(row)
        if used + height > 4.9:
            if len(page) > 1:
                yield page
            page, used = [header], table_height(header)
            if used + height > 4.9:
                raise ValueError("Move long table notes to a text slide")
        page.append(row)
        used += height
    yield page


def paginate(spec):
    if spec.layout in ("table", "chart"):
        for rows in (_tables(spec.rows) if spec.layout == "table" else [spec.rows]):
            yield spec.model_copy(update={"rows": rows, "bullets": [], "right": []})
        if not spec.bullets and not spec.right:
            return
        spec = spec.model_copy(update={"layout": "single", "rows": [], "series": []})
    hero = spec.layout in ("cover", "section")
    dual = bool(spec.right) and bool(spec.bullets) and not hero
    layout = "two_column" if dual else "single" if spec.layout == "two_column" else spec.layout
    left = spec.bullets if dual else spec.bullets + spec.right
    right = spec.right if dual else []
    height = 5.45 if hero else 3.1 if spec.metrics else 4.93
    width = 5.25 if hero else 5.55 if dual else 11.65
    for size in (18, 16, 14):
        if max(sum(body_height(t, width, size) for t in group) for group in (left, right)) <= height:
            break
    left_pages = list(_pages(left, width, size, height))
    right_pages = list(_pages(right, width, size, height))
    for i in range(max(1, len(left_pages), len(right_pages))):
        a = left_pages[i] if i < len(left_pages) else []
        b = right_pages[i] if i < len(right_pages) else []
        single = dual and not (a and b)
        yield spec.model_copy(update={"layout": "single" if single else layout, "bullets": a or b,
                                      "right": [] if single else b, "body_size": size})
