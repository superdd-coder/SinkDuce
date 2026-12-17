"""Validate file types supported by the analysis delivery tool."""
import csv
from io import BytesIO, StringIO
from pathlib import PurePosixPath
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from PIL import Image

from openpyxl.formula import Tokenizer

from src.chat_outputs.office import formula_hint, is_supported_formula

_OFFICE = {
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
    ".docx": "word/document.xml",
}
_NUMERIC = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")
_ACTIVE_PARTS = {"activex", "embeddings", "externallinks", "customui", "vbaproject.bin"}


class MissingFormulaLinks(ValueError):
    """A safe workbook still needs editable calculations before delivery."""


_CHART_PART = re.compile(
    r"(?:\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core)\.xml|"
    r"xl/(?:_rels/workbook\.xml\.rels|workbook\.xml|sharedStrings\.xml|styles\.xml|theme/theme1\.xml|worksheets/sheet1\.xml))"
)


def _validate_office(data, main, *, require_formula_links=False, chart_data=False):
    has_formula_link = False
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            names = set(archive.namelist())
            if (len(entries) > 1500 or len(entries) != len(names) or any(info.flag_bits & 1 for info in entries)
                    or sum(info.file_size for info in entries) > 150 * 1024**2
                    or main not in names or "[Content_Types].xml" not in names):
                raise ValueError("Office output is incomplete or exceeds format limits")
            chart_books, linked = set(), set()
            if chart_data and (sum(info.file_size for info in entries) > 4 * 1024**2
                               or any(not _CHART_PART.fullmatch(name) for name in names)):
                raise ValueError("Use a simple embedded chart data sheet")
            for name in archive.namelist():
                if main == "ppt/presentation.xml" and re.fullmatch(r"ppt/embeddings/Microsoft_Excel_Sheet[0-9]+\.xlsx", name):
                    if len(chart_books) >= 32 or archive.getinfo(name).file_size > 1024**2:
                        raise ValueError("Chart data exceeds the presentation limit")
                    _validate_office(archive.read(name), "xl/workbook.xml", chart_data=True)
                    chart_books.add(name)
                    continue
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or any(part.casefold() in _ACTIVE_PARTS for part in path.parts):
                    raise ValueError("Office file contains unsupported active content")
                worksheet = main == "xl/workbook.xml" and name.startswith("xl/worksheets/") and name.endswith(".xml")
                if name.endswith(".rels") or worksheet:
                    if archive.getinfo(name).file_size > 15 * 1024**2:
                        raise ValueError("Office XML exceeds the validation limit")
                    with archive.open(name) as stream:
                        xml = stream.read(15 * 1024**2 + 1)
                    if len(xml) > 15 * 1024**2 or b"\x00" in xml or b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                        raise ValueError("Office XML is not safe to publish")
                    root = ElementTree.fromstring(xml)
                    if not worksheet and any(
                        relation.attrib.get("TargetMode", "").lower() == "external" for relation in root
                    ):
                        raise ValueError("Office file references an external target")
                    if main == "ppt/presentation.xml" and re.fullmatch(r"ppt/charts/_rels/chart[0-9]+\.xml\.rels", name):
                        for relation in root:
                            target = relation.get("Target", "")
                            if (relation.get("Type", "").endswith("/package") and target.startswith("../embeddings/")
                                    and name.replace("/_rels/", "/").removesuffix(".rels") in names):
                                linked.add("ppt/" + target[3:])
                    if worksheet:
                        for cell in root.findall(".//{*}c"):
                            node = cell.find("{*}f")
                            if node is None:
                                continue
                            if chart_data:
                                raise ValueError("Use values in embedded chart data")
                            formula = "=" + (node.text or "")
                            if not is_supported_formula(formula):
                                address = cell.get("r", "")
                                location = f", cell {address}" if re.fullmatch(r"[A-Z]{1,3}[0-9]{1,7}", address) else ""
                                raise ValueError(f"Unsupported Excel formula in {path.stem}{location}. {formula_hint(formula)}")
                            if require_formula_links and not has_formula_link:
                                has_formula_link = any(
                                    token.type == "OPERAND" and token.subtype == "RANGE"
                                    for token in Tokenizer(formula).items
                                )
            if chart_books != linked:
                raise ValueError("Only internal chart data workbooks can be embedded in presentations")
    except (BadZipFile, ElementTree.ParseError, RuntimeError, OSError) as exc:
        raise ValueError("Invalid Office file") from exc
    if require_formula_links and not has_formula_link:
        raise MissingFormulaLinks(
            'A financial model must include linked formulas that reference editable inputs. '
            'In Office drafts, rows are literal data. Revise the affected sheet with a separate '
            'formulas map such as {"C2":"=A2*B2"} and numeric inputs in A2 and B2.'
        )


def validate_delivery(filename, data, *, require_formula_links=False):
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix in _OFFICE:
        _validate_office(data, _OFFICE[suffix], require_formula_links=require_formula_links and suffix == ".xlsx")
    elif suffix == ".pdf":
        import pdfplumber
        if not data.startswith(b"%PDF-"):
            raise ValueError("Invalid PDF file")
        try:
            with pdfplumber.open(BytesIO(data)) as pdf:
                if not pdf.pages:
                    raise ValueError("Empty PDF")
        except Exception as exc:
            raise ValueError("Invalid PDF file") from exc
    elif suffix in {".png", ".jpg", ".jpeg"}:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
            expected = "PNG" if suffix == ".png" else "JPEG"
            if image.format != expected or image.width * image.height > 25_000_000:
                raise ValueError("Image format or dimensions are unsupported")
            image.verify()
    elif suffix in {".csv", ".tsv"}:
        text = data.decode("utf-8-sig")
        output = StringIO(newline="")
        separator = "," if suffix == ".csv" else "\t"
        writer = csv.writer(output, delimiter=separator)
        for row in csv.reader(StringIO(text), delimiter=separator):
            writer.writerow([
                "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) and
                not _NUMERIC.fullmatch(value.strip()) else value for value in row
            ])
        data = output.getvalue().encode("utf-8-sig")
    elif suffix in {".txt", ".json", ".md"}:
        data.decode("utf-8")
    else:
        raise ValueError("Publish a supported spreadsheet, image, text file or Office document")
    return data
