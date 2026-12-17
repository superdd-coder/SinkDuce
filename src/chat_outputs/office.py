"""Render editable Office files from bounded data supplied by chat tools."""
from io import BytesIO
import math
import re
import sys
import unicodedata
from typing import Literal

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.formula.tokenizer import Tokenizer, TokenizerError
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils.cell import coordinate_to_tuple, get_column_letter, range_boundaries
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.chat_outputs.canvas import Block, Pictures, Series, validate_blocks
from src.chat_outputs.slide_layout import body_height, lines, paginate, table_height, title_size

Cell = str | int | float | bool | None
_CELL = r"[A-Z]{1,2}[1-9][0-9]{0,4}"
_A1 = r"\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}"
_SHEET = r"(?:'(?:(?![\[\]|!])[^'\r\n]|'')+'|[\w.]+)"
_INTERNAL_RANGE = re.compile(rf"(?:{_SHEET}!)?{_A1}(?::{_A1})?", re.I)
_FORMULA_FUNCTIONS = frozenset({
    "POWER", "SQRT", "EXP", "LN", "LOG", "MOD", "INT", "SIGN", "PRODUCT", "MEDIAN",
    "COUNTIF", "COUNTIFS", "COUNTA", "AVERAGEIF", "AVERAGEIFS", "SUBTOTAL", "ISNUMBER",
    "ISERROR", "NA", "INDEX", "MATCH", "VLOOKUP", "HLOOKUP", "CHOOSE", "TEXT", "CONCATENATE",
    "EDATE", "EOMONTH", "DAY", "TODAY", "YEARFRAC", "DAYS360", "RATE", "NPER", "IPMT", "PPMT",
    "SLN", "DDB", "DB", "SYD", "CUMIPMT", "CUMPRINC", "SUM", "SUMIF", "SUMIFS", "SUMPRODUCT", "AVERAGE", "MIN", "MAX", "COUNT",
    "IF", "IFERROR", "AND", "OR", "NOT", "ABS", "ROUND", "ROUNDUP", "ROUNDDOWN",
    "NPV", "IRR", "XNPV", "XIRR", "PV", "FV", "PMT", "MIRR", "DATE", "YEAR", "MONTH",
})
_FORMULA_TOKENS = {
    ("OPERAND", "NUMBER"), ("OPERAND", "TEXT"), ("OPERAND", "LOGICAL"),
    ("PAREN", "OPEN"), ("PAREN", "CLOSE"), ("FUNC", "CLOSE"),
    ("SEP", "ARG"), ("WHITE-SPACE", ""),
}
_FORMULA_OPERATORS = frozenset({"+", "-", "*", "/", "^", "&", "%", "=", ">", "<", ">=", "<=", "<>"})


def is_supported_formula(formula: str) -> bool:
    if not formula.startswith("=") or not 1 < len(formula) <= 600 or re.search(r"[\x00-\x1f]", formula):
        return False
    try:
        tokens = Tokenizer(formula).items
    except (TokenizerError, IndexError):
        return False
    if not tokens or not any(token.type in {"OPERAND", "FUNC"} for token in tokens):
        return False
    stack = []
    previous = None
    for token in tokens:
        if token.type == "WHITE-SPACE":
            continue
        if token.subtype == "OPEN":
            stack.append(token.type)
        elif token.subtype == "CLOSE":
            if not stack or stack.pop() != token.type:
                return False
        elif token.type == "SEP" and (not stack or stack[-1] != "FUNC"):
            return False
        if previous and previous.type == token.type == "OPERAND":
            return False
        previous = token
        kind = (token.type, token.subtype)
        if kind in _FORMULA_TOKENS:
            continue
        if kind == ("OPERAND", "RANGE") and _INTERNAL_RANGE.fullmatch(token.value):
            continue
        if kind == ("FUNC", "OPEN") and token.value[:-1].upper() in _FORMULA_FUNCTIONS:
            continue
        if token.type.startswith("OPERATOR-") and token.value in _FORMULA_OPERATORS:
            continue
        return False
    return not stack and previous.type not in {"OPERATOR-INFIX", "OPERATOR-PREFIX", "SEP"}


def formula_hint(formula):
    if len(formula) <= 600:
        try:
            for token in Tokenizer(formula).items:
                if token.type == "FUNC" and token.subtype == "OPEN":
                    name = token.value[:-1].upper()
                    if name not in _FORMULA_FUNCTIONS and re.fullmatch(r"[A-Z_][A-Z0-9_.]{0,39}", name):
                        return f"Unsupported function {name}. Rewrite using supported functions: " + ", ".join(sorted(_FORMULA_FUNCTIONS))
        except (TokenizerError, IndexError):
            pass
    return "Check parentheses, comma separators and internal A1 references. Quote sheet names containing spaces."


def _cell_values(rows):
    for row in rows:
        for cell in row:
            if isinstance(cell, float) and not math.isfinite(cell):
                raise ValueError("Numeric values must be finite")
            if isinstance(cell, str) and (len(cell) > 4000 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", cell)):
                raise ValueError("Cell contains unsupported characters or too much text")
    return rows


class Metric(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    value: str | int | float


class Slide(BaseModel):
    metrics: list[Metric] = Field(default_factory=list, max_length=4)
    blocks: list[Block] = Field(default_factory=list, max_length=24)
    layout: Literal["canvas", "cover", "section", "single", "two_column", "table", "chart", "summary"] = "single"
    title: str = Field(min_length=1, max_length=180)
    bullets: list[str] = Field(default_factory=list, max_length=40)
    right: list[str] = Field(default_factory=list, max_length=40)
    rows: list[list[Cell]] = Field(default_factory=list, max_length=100)
    categories: list[str] = Field(default_factory=list, max_length=16)
    series: list[Series] = Field(default_factory=list, max_length=4)
    chart: Literal["bar", "line"] = "bar"
    citations: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def validate_layout(self):
        if self.layout == "canvas" or self.blocks:
            if self.metrics or self.bullets or self.right or self.rows or self.series:
                raise ValueError("Put all canvas content in blocks")
            self.layout = "canvas"
            validate_blocks(self.blocks)
            self.citations = list(dict.fromkeys(self.citations + [b.evidence_id for b in self.blocks if b.kind == "image"]))
            return self
        if any(len(line) > 2000 for line in self.bullets + self.right):
            raise ValueError("Limit each slide paragraph to 2000 characters")
        if self.rows and self.layout not in ("table", "chart"):
            self.layout = "table"
        if self.series and self.layout != "table":
            self.layout = "chart"
        if any(isinstance(m.value, float) and not math.isfinite(m.value) or len(str(m.value)) > 60 for m in self.metrics):
            raise ValueError("Use short, finite metric values")
        if self.metrics and self.layout in ("chart", "table", "cover", "section"):
            raise ValueError("Use metrics with summary, single or two_column")
        if self.series and self.rows:
            raise ValueError("Use separate chart and table slides")
        if self.layout == "table":
            if not self.rows or not 1 <= len(self.rows[0]) <= 6:
                raise ValueError("Slide tables require between one and six columns")
            if any(len(row) != len(self.rows[0]) for row in self.rows):
                raise ValueError("Slide table rows must have equal widths")
            _cell_values(self.rows)
        if self.layout == "chart" and (
            not self.categories or not self.series or any(_width(label) > 26 for label in self.categories)
            or any(len(series.values) != len(self.categories) or not all(map(math.isfinite, series.values))
                   for series in self.series)
        ):
            raise ValueError("Chart labels and values must be finite, aligned and short enough to fit")
        return self


def _width(value):
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in value)


def _slide_font(font):
    font.name = "Arial"
    properties = font._element
    east_asian = properties.find(qn("a:ea"))
    if east_asian is None:
        east_asian = OxmlElement("a:ea")
        properties.append(east_asian)
    east_asian.set("typeface", "Hiragino Sans GB" if sys.platform == "darwin" else "Noto Sans CJK SC")


def _textbox(slide, x, y, width, height, text, *, size, color, bold=False, center=False):
    frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height)).text_frame
    frame.word_wrap = True
    frame.auto_size = None
    frame.margin_top = frame.margin_bottom = frame.margin_left = frame.margin_right = 0
    if center:
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = frame.paragraphs[0]
    paragraph.text = text
    _slide_font(paragraph.font)
    paragraph.font.size = Pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = RGBColor.from_string(color)
    paragraph.line_spacing = Pt(size * 1.28)
    paragraph.space_after = Pt(0)


def _band(slide, x, y, width, height, color):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(color)
    shape.line.fill.background()
    # Remove theme effects on thin rules, including LibreOffice's drop shadow.
    style = shape._element.find(qn("p:style"))
    if style is not None:
        shape._element.remove(style)


def _points(slide, x, y, width, height, points, size, *, dark=False):
    heights = [body_height(text, width, size) for text in points]
    gap = min(.46, max(0, height - sum(heights)) / max(1, len(points) - 1))
    if dark:
        y += max(0, height - sum(heights) - gap * (len(points) - 1)) * .5
    for i, (text, h) in enumerate(zip(points, heights), 1):
        _band(slide, x, y, width, .012, "49756F" if dark else "C3D4CF")
        _textbox(slide, x, y + .13, .48, .35, f"{i:02}", size=11, bold=True,
                 color="8FE1C1" if dark else "137564")
        _textbox(slide, x + .55, y + .09, width - .55, h - .06, text,
                 size=size, color="FFFFFF" if dark else "142F30")
        y += h + gap


def _metrics(slide, metrics, index):
    width = 11.82 / len(metrics)
    _band(slide, .76, 1.68, 11.82, 1.46, "123D39")
    for i, metric in enumerate(metrics):
        x = .76 + width * i
        if i:
            _band(slide, x, 1.91, .014, 1, "48716B")
        value = str(metric.value)
        size = next((s for s in range(32, 15, -1) if lines(value, width - .52, s) <= 1), None)
        if size is None or lines(metric.label, width - .52, 12) > 2:
            raise ValueError(f"Slide {index}: shorten metric {i+1} or move its explanation into the body")
        _textbox(slide, x + .25, 1.78, width - .5, .69, value, size=size, color="A9EAD0", bold=True, center=True)
        _textbox(slide, x + .25, 2.49, width - .5, .55, metric.label, size=12, color="FFFFFF")


def _validated(model, raw, index):
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        issue = exc.errors(include_url=False, include_input=False)[0]
        field = ".".join(map(str, issue["loc"]))
        raise ValueError(f"{model.__name__} {index} {field}: {issue['msg']}") from None


def _pages(raw_slides):
    pages = []
    for index, raw in enumerate(raw_slides, 1):
        spec = _validated(Slide, raw, index)
        try:
            for page in paginate(spec):
                if len(pages) >= 64:
                    raise ValueError("Condense the presentation to 64 rendered pages")
                pages.append((index, page, title_size(page.title, page.layout in ("cover", "section"))))
        except ValueError as exc:
            raise ValueError(f"Slide {index}: {exc}") from None
    return pages


def _citation_label(value, ref, number):
    label = " ".join(value.split())
    if not label or ref == label or re.search(r"__file__|\be_[0-9a-f]{12,}", label):
        return f"[{number}]"
    return f"[{number}] {label}"


def _chart(slide, spec, x, y, width, height):
    data = CategoryChartData()
    data.categories = spec.categories
    for series in spec.series:
        data.add_series(series.name, series.values)
    chart = slide.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS if spec.chart == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED,
                                   Inches(x), Inches(y), Inches(width), Inches(height), data).chart
    chart.has_title = False
    chart.value_axis.major_gridlines.format.line.color.rgb = RGBColor.from_string("D8E4E1")
    chart.value_axis.major_gridlines.format.line.width = Pt(.6)
    for axis in (chart.category_axis, chart.value_axis):
        axis.tick_labels.font.size = Pt(13)
        axis.tick_labels.font.color.rgb = RGBColor.from_string("3C5552")
        axis.format.line.fill.background()
    chart.has_legend = len(spec.series) > 1
    values = [value for series in spec.series for value in series.values]
    if spec.chart == "bar":
        if min(values) >= 0:
            chart.value_axis.minimum_scale = 0
        elif max(values) <= 0:
            chart.value_axis.maximum_scale = 0
    for series, color in zip(chart.series, ("1A5E3D", "357F80", "B58343", "586A80")):
        if spec.chart == "line":
            series.format.line.color.rgb = RGBColor.from_string(color)
        else:
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = RGBColor.from_string(color)
    _slide_font(chart.category_axis.tick_labels.font)
    _slide_font(chart.value_axis.tick_labels.font)
    if chart.has_legend:
        _slide_font(chart.legend.font)


def render_presentation(title: str, raw_slides: list[dict], *, sources: dict[str, str] | None = None,
                        slide_indices: list[int] | None = None, resolve_image=None) -> bytes:
    if not 1 <= len(raw_slides) <= 32:
        raise ValueError("A presentation must have between one and 32 slides")
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    deck.core_properties.title = title
    sources = sources or {}
    references = {}
    pictures = Pictures(resolve_image)
    for number, (index, spec, size) in enumerate(_pages(raw_slides), 1):
        if slide_indices is not None:
            slide_indices.append(index)
        if any(reference not in sources for reference in spec.citations):
            raise ValueError(f"Slide {index}: use only evidence IDs from this turn for citations")
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.background.fill.solid()
        hero = spec.layout in ("cover", "section")
        slide.background.fill.fore_color.rgb = RGBColor.from_string("103C39" if hero else "FCFCF9")
        if hero:
            _band(slide, .73, .83, .92, .075, "9AE1C1")
            _textbox(slide, .7, 1, 6.35 if spec.bullets else 11.7, 5.35,
                     spec.title, size=size, color="FFFFFF", bold=True, center=True)
            _points(slide, 7.35, .96, 5.25, 5.45, spec.bullets, spec.body_size, dark=True)
        else:
            _band(slide, .77, .35, .72, .055, "148171")
            _textbox(slide, .74, .43, 11.85, 1.12, spec.title, size=size, color="123B37", bold=True, center=True)
        if spec.metrics:
            _metrics(slide, spec.metrics, index)
        top, height = (3.48, 3.1) if spec.metrics else (1.65, 4.93)
        if spec.layout == "table":
            table = slide.shapes.add_table(len(spec.rows), len(spec.rows[0]), Inches(0.78), Inches(1.65),
                                           Inches(11.7), Inches(min(4.96, len(spec.rows) * 0.58))).table
            for i, row in enumerate(spec.rows):
                table.rows[i].height = Inches(table_height(row))
                for j, value in enumerate(row):
                    cell = table.cell(i, j)
                    cell.text = "" if value is None else str(value)
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    cell.margin_left = cell.margin_right = Inches(0.16)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string("183F35" if i == 0 else "FFFFFF" if i % 2 else "E9F1ED")
                    for paragraph in cell.text_frame.paragraphs:
                        _slide_font(paragraph.font)
                        paragraph.font.size = Pt(14)
                        paragraph.font.bold = i == 0
                        paragraph.font.color.rgb = RGBColor.from_string("FFFFFF" if i == 0 else "182B24")
                        if isinstance(value, (int, float)) and not isinstance(value, bool):
                            paragraph.alignment = PP_ALIGN.RIGHT
        elif spec.layout == "chart":
            _chart(slide, spec, .78, 1.61, 11.7, 4.95)
        elif spec.layout == "canvas":
            for block in sorted(spec.blocks, key=lambda b: b.kind != "panel"):
                if block.kind == "panel":
                    _band(slide, *block.inches(), (block.color or "E4F1EF").lstrip("#"))
                elif block.kind == "text":
                    _textbox(slide, *block.inches(), block.text, size=block.font_size(),
                             color=(block.color or "123B37").lstrip("#"), bold=block.bold)
                elif block.kind == "chart":
                    _chart(slide, block, *block.inches())
                else:
                    pictures.add(slide, block)
        elif spec.layout == "two_column":
            _band(slide, 6.66, top, .012, height, "C3D4CF")
            for x, points in ((.78, spec.bullets), (7, spec.right)):
                _points(slide, x, top, 5.55, height, points, spec.body_size)
        elif not hero and spec.bullets:
            _points(slide, .78, top, 11.65, height, spec.bullets, spec.body_size)
        foot_color = "B1D5CF" if hero else "536B68"
        _band(slide, .76, 6.82, 11.84, .012, "49756F" if hero else "C3D4CF")
        if spec.citations:
            labels = []
            notes = []
            for ref in spec.citations:
                n = references.setdefault(ref, len(references) + 1)
                labels.append(_citation_label(sources[ref], ref, n))
                notes.append(f"[{n}] {sources[ref]} ({ref})")
            footer = "   ·   ".join(labels)
            if _width(footer) > 118:
                footer = "   ".join(label.split()[0] for label in labels)
            _textbox(slide, .76, 6.96, 11, .38, footer, size=9, color=foot_color)
            slide.notes_slide.notes_text_frame.text = "\n".join(notes)
        _textbox(slide, 12.18, 6.95, .48, .36, f"{number:02}", size=10, color=foot_color)
    output = BytesIO()
    deck.save(output)
    return output.getvalue()


class SheetChart(BaseModel):
    type: Literal["bar", "line"] = "bar"
    title: str = Field(min_length=1, max_length=80)
    value_column: int | None = Field(default=None, ge=1, le=40)
    value_columns: list[int] = Field(default_factory=list, max_length=4)
    position: Literal["right", "below"] = "right"
    category_column: int = Field(default=1, ge=1, le=40)


_NUMBER_FORMATS = {
    "integer": '#,##0;(#,##0);"-"',
    "decimal": '#,##0.00;(#,##0.00);"-"',
    "percent": "0.0%",
    "multiple": '0.0"x"',
    "date": "yyyy-mm-dd",
}

class Sheet(BaseModel):
    name: str = Field(min_length=1, max_length=31, pattern=r"^[^\[\]:*?/\\]+$")
    rows: list[list[Cell]] = Field(min_length=1, max_length=2000)
    formulas: dict[str, str] = Field(default_factory=dict, max_length=2000)
    role: Literal["inputs", "calculation", "summary", "sources"] | None = None
    number_formats: dict[str, Literal["integer", "decimal", "percent", "multiple", "date"]] = Field(
        default_factory=dict, max_length=4000,
    )
    total_rows: list[int] = Field(default_factory=list, max_length=80)
    chart: SheetChart | None = None

    @field_validator("rows")
    @classmethod
    def validate_rows(cls, rows):
        if any(len(row) > 40 for row in rows) or not rows[0]:
            raise ValueError("A sheet requires headers and at most 40 columns")
        return _cell_values(rows)


def _apply_formats(sheet, formats):
    # Clip style hints to existing data. Bound work even for overlapping ranges.
    budget = 200_000
    for key, fmt in formats.items():
        key = key.strip().upper()
        if not re.fullmatch(r"\$?[A-Z]{1,2}(?:\$?[1-9][0-9]{0,6})?(?::\$?[A-Z]{1,2}(?:\$?[1-9][0-9]{0,6})?)?", key):
            raise ValueError("Use B2, B2:C10 or B:B as number_formats keys")
        try:
            left, top, right, bottom = range_boundaries(key)
        except ValueError:
            raise ValueError("Use B2, B2:C10 or B:B as number_formats keys") from None
        top, bottom = max(2, top or 2), min(sheet.max_row, bottom or sheet.max_row)
        right = min(right, sheet.max_column)
        if top > bottom or left > right:
            continue
        budget -= (bottom - top + 1) * (right - left + 1)
        if budget < 0:
            raise ValueError("Combine overlapping number format ranges")
        for row in sheet.iter_rows(min_row=top, max_row=bottom, min_col=left, max_col=right):
            for cell in row:
                cell.number_format = _NUMBER_FORMATS[fmt]


def _style_sheet(sheet, role, totals):
    summary = role == "summary"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_setup.orientation = "landscape" if sheet.max_column > 5 else "portrait"
    sheet.print_title_rows = "1:1"
    sheet.oddHeader.left.text = "&A"
    sheet.oddFooter.right.text = "&P / &N"
    sheet.sheet_view.zoomScale = 90 if sheet.max_column > 9 else 100
    widths = {}
    numeric_columns = set()
    for i, column in enumerate(sheet.iter_cols(), 1):
        if any(c.data_type in {"n", "f"} and c.value is not None for c in column[1:]):
            numeric_columns.add(i)
        longest = max((_width(line) for c in column if c.data_type == "s"
                       for line in str(c.value).splitlines()), default=0)
        minimum = 30 if i == 1 else 19 if summary else 16
        widths[i] = max(minimum, min(48, math.ceil(longest * 1.13) + 5))
        sheet.column_dimensions[get_column_letter(i)].width = widths[i]
    for index, row in enumerate(sheet.iter_rows(), 1):
        header = index == 1
        total = index in totals
        section = (not header and not total and len(row) > 1 and row[0].data_type == "s"
                   and row[0].value and all(c.value is None for c in row[1:]))
        height = 35 if header else 29 if total or section or summary else 23
        for cell in row:
            numeric = cell.data_type in {"n", "f"} and cell.value is not None
            driver = role == "inputs" and not header and numeric and cell.data_type != "f"
            if cell.number_format == "General" and numeric:
                cell.number_format = _NUMBER_FORMATS["integer" if isinstance(cell.value, int) else "decimal"]
            highlight = summary and numeric and not header
            size = 13 if highlight or (header and summary) else 11
            cjk = cell.data_type == "s" and cell.value and not cell.value.isascii()
            face = ("Hiragino Sans GB" if sys.platform == "darwin" else "Noto Sans CJK SC") if cjk else "Aptos"
            cell.font = Font(name=face, size=size, bold=bool(header or total or section or highlight),
                             color="FFFFFF" if header else "1D4ED8" if driver else "106657" if highlight else "173635")
            align_right = numeric or (header and cell.column in numeric_columns)
            cell.alignment = Alignment(vertical="center", horizontal="right" if align_right else "left",
                                       indent=1, wrap_text=cell.data_type == "s")
            color = ("113D39" if header else "CDE8DF" if total else "DFEAE8" if section else
                     "EDF4FF" if driver else "F1F7F5" if index % 2 == 0 else "FFFFFF")
            cell.fill = PatternFill("solid", fgColor=color)
            if total:
                cell.border = Border(top=Side(style="thin", color="589783"))
            if cell.data_type == "s" and cell.value:
                capacity = max(5, (widths[cell.column] - 4) * 9 / size)
                wrapped = sum(max(1, math.ceil(_width(line) / capacity)) for line in cell.value.splitlines())
                height = max(height, min(405, wrapped * size * 1.45 + 9))
        sheet.row_dimensions[index].height = height


def render_workbook(raw_sheets: list[dict]) -> bytes:
    if not 1 <= len(raw_sheets) <= 12:
        raise ValueError("A workbook must have between one and 12 sheets")
    specs = [_validated(Sheet, raw, i) for i, raw in enumerate(raw_sheets, 1)]
    if len({spec.name.casefold() for spec in specs}) != len(specs):
        raise ValueError("Sheet names must be distinct")
    if sum(sum(map(len, spec.rows)) + len(spec.formulas) for spec in specs) > 40_000:
        raise ValueError("Workbook exceeds the cell limit")
    book = Workbook()
    book.remove(book.active)
    for spec in specs:
        sheet = book.create_sheet(spec.name)
        sheet.sheet_view.showGridLines = False
        role = spec.role or ("inputs" if spec.name.casefold() in {"inputs", "assumptions", "假设", "输入"} else None)
        sheet.sheet_properties.tabColor = {"inputs": "2563EB", "summary": "1A5E3D", "sources": "65748B"}.get(role, "53685B")
        for row_number, row in enumerate(spec.rows, 1):
            for col, value in enumerate(row, 1):
                cell = sheet.cell(row_number, col, value)
                if isinstance(value, str):
                    cell.data_type = "s"
        for address, formula in spec.formulas.items():
            address = address.strip().upper()
            if re.fullmatch(_A1, address):
                address = address.replace("$", "")
            if not re.fullmatch(_CELL, address):
                raise ValueError(f"Sheet {book.index(sheet)+1}: use one A1 address per formula key")
            formula = formula.strip().removesuffix(",").rstrip()
            if not formula.startswith("="):
                formula = "=" + formula
            if not is_supported_formula(formula):
                raise ValueError(f"Unsupported workbook formula in sheet {book.index(sheet) + 1}, cell {address}. {formula_hint(formula)}")
            row, col = coordinate_to_tuple(address)
            if row > 2050 or col > 40:
                raise ValueError("Formula cell is outside the workbook limits")
            sheet.cell(row, col, formula)
        _apply_formats(sheet, spec.number_formats)
        totals = {row for row in spec.total_rows if 2 <= row <= sheet.max_row}
        sheet.freeze_panes = "B2" if sheet.max_column > 1 else "A2"
        _style_sheet(sheet, role, totals)
        if spec.chart:
            chart = LineChart() if spec.chart.type == "line" else BarChart()
            chart.title = spec.chart.title
            columns = spec.chart.value_columns or ([spec.chart.value_column] if spec.chart.value_column else [])
            category = spec.chart.category_column
            last_data_row = sheet.max_row
            while last_data_row in totals:
                last_data_row -= 1
            if (last_data_row < 2 or not columns or min(columns) < 1 or category in columns
                    or len(set(columns)) != len(columns) or max(category, *columns) > len(spec.rows[0])):
                raise ValueError(f"Sheet {book.index(sheet)+1}: choose distinct category and value columns with headers")
            if len(columns) == 1:
                chart.legend = None
            chart.width, chart.height = 16, 9
            chart.y_axis.majorGridlines.spPr = GraphicalProperties()
            chart.y_axis.majorGridlines.spPr.line.solidFill = "DAE6E3"
            chart.y_axis.majorGridlines.spPr.line.width = 8000
            chart.graphical_properties = GraphicalProperties()
            chart.graphical_properties.line.noFill = True
            for column, color in zip(columns, ("127465", "3D69A8", "CF812C", "884B80")):
                chart.add_data(Reference(sheet, min_col=column, min_row=1, max_row=last_data_row), titles_from_data=True)
                style = chart.series[-1].graphicalProperties
                if spec.chart.type == "line":
                    style.line.solidFill = color
                    style.line.width = 30000
                else:
                    style.solidFill = color
                    style.line.noFill = True
            chart.set_categories(Reference(sheet, min_col=category, min_row=2, max_row=last_data_row))
            if spec.chart.position == "below":
                # Keep the plot aligned with its data when columns are resized.
                anchor = TwoCellAnchor(
                    _from=AnchorMarker(col=0, row=sheet.max_row + 1),
                    to=AnchorMarker(col=min(8, sheet.max_column), row=sheet.max_row + 19),
                )
                if sheet.max_column >= 4:
                    sheet.page_setup.orientation = "landscape"
            else:
                anchor = f"{get_column_letter(sheet.max_column + 2)}2"
            sheet.add_chart(chart, anchor)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def presentation_preview(data: bytes, specs: list[dict]) -> bytes | None:
    """Validate text and slide count against the local renderer when available."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from subprocess import TimeoutExpired
    from src.chat_attachments.rendering import office_binary, office_pdf
    from src.meeting.exports import conversion_slot, ExportBusy

    if not office_binary():
        return None
    try:
        with conversion_slot(), TemporaryDirectory(prefix="sinkduce-slides-") as directory:
            source = Path(directory) / "slides.pptx"
            source.write_bytes(data)
            try:
                preview = office_pdf(source)
            except (OSError, TimeoutExpired, ValueError):
                return None
            if preview is None or preview.stat().st_size > 10 * 1024**2:
                return None
            import pdfplumber

            with pdfplumber.open(preview) as pdf:
                pages = _pages(specs)
                if len(pdf.pages) != len(pages):
                    raise ValueError("Some slides did not render. Simplify the failing layouts.")
                for i, (page, (_, spec, _)) in enumerate(zip(pdf.pages, pages), 1):
                    title = re.sub(r"\s+", "", spec.title)
                    visible = re.sub(r"\s+", "", page.extract_text() or "")
                    if title not in visible:
                        # Some LibreOffice subset fonts have ambiguous glyph
                        # names; PDFium reads their Unicode mapping directly.
                        import pypdfium2
                        from src.parsers.pdf import _PDFIUM_RENDER_LOCK

                        with _PDFIUM_RENDER_LOCK, pypdfium2.PdfDocument(preview) as rendered:
                            mapping = rendered[i - 1].get_textpage().get_text_bounded()
                        visible = re.sub(r"\s+", "", mapping)
                    if title not in visible:
                        if not title.isascii():
                            return None  # Let the native presentation viewer use its own fonts.
                        raise ValueError(f"Slide {i} heading was clipped or could not be rendered. Shorten it and retry.")
                    if any(c["x0"] < -1 or c["top"] < -1 or c["x1"] > page.width + 1 or
                           c["bottom"] > page.height + 1 for c in page.chars):
                        raise ValueError(f"Slide {i} has content outside the page. Shorten it or split it.")
            return preview.read_bytes()
    except ExportBusy:
        return None
