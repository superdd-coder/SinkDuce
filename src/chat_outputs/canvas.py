"""Position editable elements in the slide body, leaving title and notes clear."""
from io import BytesIO
import math
from typing import Literal

from PIL import Image, ImageOps
from pptx.util import Inches
from pydantic import BaseModel, Field, model_validator

from src.chat_outputs.slide_layout import lines
from src.reports.models import MAX_ASSETS, MAX_ASSET_BYTES, MAX_TOTAL_ASSETS


class Series(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    values: list[float] = Field(min_length=1, max_length=16)


class Block(BaseModel):
    kind: Literal["text", "panel", "image", "chart"]
    box: tuple[float, float, float, float]
    text: str = Field(default="", max_length=1200)
    size: int = Field(default=18, ge=11, le=64)
    bold: bool = False
    color: str | None = Field(default=None, pattern=r"^#?[0-9a-fA-F]{6}$")
    evidence_id: str | None = None
    categories: list[str] = Field(default_factory=list, max_length=16)
    series: list[Series] = Field(default_factory=list, max_length=4)
    chart: Literal["bar", "line"] = "bar"

    @model_validator(mode="after")
    def check(self):
        x, y, w, h = self.box
        if not (0 <= x < x + w <= 100.001 and 0 <= y < y + h <= 100.001 and min(w, h) >= .2):
            raise ValueError("Use [left, top, width, height] inside the 0–100 body area")
        if self.kind == "image" and not self.evidence_id:
            raise ValueError("An image requires an image evidence ID")
        if self.kind == "text" and not self.text.strip():
            raise ValueError("Supply text for each text block")
        if self.kind == "chart" and (
            w < 30 or h < 35 or not self.categories or not self.series or
            any(len(s.values) != len(self.categories) or not all(map(math.isfinite, s.values)) for s in self.series)
        ):
            raise ValueError("Charts need a 30 by 35 area or larger and one value per category")
        return self

    def inches(self):
        x, y, w, h = self.box
        return .76 + .1182 * x, 1.65 + .0493 * y, .1182 * w, .0493 * h

    def font_size(self):
        _, _, width, height = self.inches()
        for size in range(self.size, 10, -1):
            if lines(self.text, width, size) * size * 1.32 <= height * 72:
                return size
        raise ValueError("Increase the text box height or shorten its text")


def validate_blocks(blocks):
    if not any(b.kind != "panel" for b in blocks):
        raise ValueError("Include visible text, images or charts")
    for i, block in enumerate(blocks, 1):
        if block.kind == "panel":
            continue
        x, y, w, h = block.box
        for j, other in enumerate(blocks[:i - 1], 1):
            a, b, c, d = other.box
            if other.kind != "panel" and min(x+w, a+c) > max(x, a)+.01 and min(y+h, b+d) > max(y, b)+.01:
                raise ValueError(f"Blocks {j} and {i} overlap. Move them apart or use a panel for the background")
        if block.kind == "text":
            try:
                block.font_size()
            except ValueError as exc:
                raise ValueError(f"Block {i}: {exc}") from None


class Pictures:
    """Resolve only evidence chosen from the current conversation; strip metadata."""
    def __init__(self, resolve):
        self.resolve = resolve
        self.cache = {}
        self.total = 0

    def add(self, slide, block):
        ref = block.evidence_id
        if ref not in self.cache:
            raw = self.resolve(ref) if self.resolve else None
            if not raw or len(raw) > MAX_ASSET_BYTES or len(self.cache) >= MAX_ASSETS:
                raise ValueError("Choose an available image from the conversation within the image limits")
            try:
                with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "GIF", "WEBP"]) as image:
                    if image.width * image.height > 40_000_000:
                        raise ValueError("Choose a smaller image")
                    image.thumbnail((2000, 2000))
                    raster = ImageOps.exif_transpose(image).convert("RGBA" if "A" in image.getbands() else "RGB")
                    raster.info.clear()
                    buf = BytesIO()
                    raster.save(buf, format="PNG")
            except (OSError, Image.DecompressionBombError):
                raise ValueError("Choose a readable source image") from None
            self.total += buf.tell()
            if self.total > MAX_TOTAL_ASSETS or buf.tell() > MAX_ASSET_BYTES:
                raise ValueError("Reduce the total image size")
            self.cache[ref] = buf.getvalue(), raster.width, raster.height
        data, iw, ih = self.cache[ref]
        x, y, w, h = block.inches()
        scale = min(w / iw, h / ih)
        width, height = iw * scale, ih * scale
        slide.shapes.add_picture(BytesIO(data), Inches(x+(w-width)/2), Inches(y+(h-height)/2),
                                 Inches(width), Inches(height))
