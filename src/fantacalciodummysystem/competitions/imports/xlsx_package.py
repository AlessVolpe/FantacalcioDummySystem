# SPDX-License-Identifier: AGPL-3.0-only

"""Strictly bounded OOXML preflight for the single supported calendar layout."""

import re
import zlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element, ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from .candidate import (
    MAX_CELLS,
    MAX_EXPANDED_BYTES,
    MAX_MEMBER_BYTES,
    MAX_MEMBERS,
    MAX_MERGES,
    MAX_RATIO,
    MAX_ROWS,
    MAX_STRINGS,
    MAX_TEXT_BYTES,
    MAX_XLSX_BYTES,
    ImportParseError,
    ParseDeadline,
    checked_text,
)

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
SHEET = "xl/worksheets/sheet1.xml"
SHEET_RELS = "xl/worksheets/_rels/sheet1.xml.rels"
ALLOWED = frozenset(
    {
        "[Content_Types].xml",
        "_rels/.rels",
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        SHEET,
        SHEET_RELS,
        "xl/sharedStrings.xml",
        "xl/styles.xml",
        "xl/theme/theme1.xml",
        "docProps/core.xml",
        "docProps/app.xml",
    }
)
REQUIRED = frozenset(
    {
        "[Content_Types].xml",
        "_rels/.rels",
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        SHEET,
        SHEET_RELS,
        "xl/styles.xml",
    }
)
CELL = re.compile(r"([A-K])([1-9][0-9]{0,2})\Z")


@dataclass(frozen=True, slots=True)
class PackageInfo:
    numeric_cells: dict[str, str]
    populated_cells: frozenset[str]
    merges: frozenset[str]
    last_row: int
    hyperlink: str


def _position(reference: str) -> tuple[int, int]:
    match = CELL.fullmatch(reference)
    if match is None or int(match[2]) > MAX_ROWS:
        raise ImportParseError("Worksheet coordinate outside supported bounds")
    return int(match[2]), ord(match[1]) - ord("A") + 1


def _range(reference: str) -> tuple[int, int, int, int]:
    parts = reference.split(":")
    if len(parts) != 2:
        raise ImportParseError("Invalid worksheet range")
    first, left = _position(parts[0])
    last, right = _position(parts[1])
    if first > last or left > right:
        raise ImportParseError("Invalid worksheet range")
    return first, left, last, right


def _load_xml(raw: bytes, deadline: ParseDeadline) -> dict[str, Element]:
    if not 1 <= len(raw) <= MAX_XLSX_BYTES:
        raise ImportParseError("XLSX compressed byte limit exceeded")
    documents: dict[str, Element] = {}
    expanded = 0
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if not 1 <= len(entries) <= MAX_MEMBERS:
                raise ImportParseError("ZIP member limit exceeded")
            names = {entry.filename for entry in entries}
            if len(names) != len(entries) or not REQUIRED <= names <= ALLOWED:
                raise ImportParseError("Unsupported or duplicate ZIP members")
            for entry in entries:
                deadline.check()
                if (
                    entry.flag_bits & 1
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or entry.file_size > MAX_MEMBER_BYTES
                    or entry.file_size > MAX_RATIO * max(entry.compress_size, 1)
                    or entry.is_dir()
                ):
                    raise ImportParseError("Unsupported ZIP member or expansion limit")
                content = bytearray()
                with archive.open(entry) as stream:
                    while chunk := stream.read(65536):
                        deadline.check()
                        content.extend(chunk)
                        expanded += len(chunk)
                        if (
                            len(content) > MAX_MEMBER_BYTES
                            or expanded > MAX_EXPANDED_BYTES
                            or len(content) > MAX_RATIO * max(entry.compress_size, 1)
                        ):
                            raise ImportParseError("ZIP expansion limit exceeded")
                if len(content) != entry.file_size:
                    raise ImportParseError("ZIP member length mismatch")
                try:
                    documents[entry.filename] = SafeET.fromstring(
                        bytes(content),
                        forbid_dtd=True,
                        forbid_entities=True,
                        forbid_external=True,
                    )
                except LookupError as exc:
                    raise ImportParseError("Invalid XML encoding") from exc
                # Bound structural complexity before handing any XML to openpyxl.
                count = 0
                stack: list[tuple[Element, int]] = [(documents[entry.filename], 0)]
                while stack:
                    node, depth = stack.pop()
                    count += 1
                    if depth > 32 or count > 32768 or len(node.attrib) > 32:
                        raise ImportParseError("XML structural limit exceeded")
                    for value in node.attrib.values():
                        if len(value.encode("utf-8")) > MAX_TEXT_BYTES:
                            raise ImportParseError("XML attribute length exceeded")
                    if node.text and len(node.text.encode("utf-8")) > MAX_TEXT_BYTES:
                        raise ImportParseError("XML text length exceeded")
                    stack.extend((child, depth + 1) for child in node)
                    if count % 256 == 0:
                        deadline.check()
                deadline.check()
    except (
        BadZipFile,
        zlib.error,
        OSError,
        RuntimeError,
        ParseError,
        DefusedXmlException,
        ValueError,
    ) as exc:
        raise ImportParseError("Invalid XLSX package") from exc
    return documents


def _relationships(root: Element) -> dict[str, tuple[str, str, str]]:
    if root.tag != REL + "Relationships":
        raise ImportParseError("Invalid package relationships")
    result: dict[str, tuple[str, str, str]] = {}
    for child in root:
        identity = child.get("Id", "")
        if child.tag != REL + "Relationship" or not identity or identity in result:
            raise ImportParseError("Invalid package relationship")
        result[identity] = (
            child.get("Type", ""),
            child.get("Target", ""),
            child.get("TargetMode", "Internal"),
        )
    return result


def _internal_target(target: str, parent: str) -> str:
    if (
        "\\" in target
        or "%" in target
        or "?" in target
        or "#" in target
        or ":" in target
    ):
        raise ImportParseError("Invalid internal relationship target")
    path = PurePosixPath(target)
    if ".." in path.parts or "." in target.split("/"):
        raise ImportParseError("Invalid internal relationship target")
    return (
        target.lstrip("/")
        if target.startswith("/")
        else str(PurePosixPath(parent) / path)
    )


def _check_manifest(documents: dict[str, Element]) -> None:
    root = documents["[Content_Types].xml"]
    if root.tag != CT + "Types":
        raise ImportParseError("Invalid XLSX content types")
    allowed_types = {
        "xl/workbook.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
        SHEET: "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
        "xl/styles.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml",
        "xl/sharedStrings.xml": "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml",
        "xl/theme/theme1.xml": "application/vnd.openxmlformats-officedocument.theme+xml",
        "docProps/core.xml": "application/vnd.openxmlformats-package.core-properties+xml",
        "docProps/app.xml": "application/vnd.openxmlformats-officedocument.extended-properties+xml",
    }
    overrides: set[str] = set()
    defaults: set[str] = set()
    for child in root:
        if child.tag == CT + "Override":
            part = child.get("PartName", "")
            name = part.removeprefix("/")
            if (
                not part.startswith("/")
                or name in overrides
                or name not in documents
                or name not in allowed_types
                or allowed_types[name] != child.get("ContentType")
            ):
                raise ImportParseError("Unsupported XLSX content type")
            overrides.add(name)
        elif child.tag == CT + "Default":
            extension = child.get("Extension", "")
            expected = {
                "xml": "application/xml",
                "rels": "application/vnd.openxmlformats-package.relationships+xml",
            }
            if (
                extension in defaults
                or extension not in expected
                or child.get("ContentType") != expected[extension]
            ):
                raise ImportParseError("Unsupported XLSX default content type")
            defaults.add(extension)
        else:
            raise ImportParseError("Invalid XLSX content type entry")
    if not {"xl/workbook.xml", SHEET, "xl/styles.xml"} <= overrides:
        raise ImportParseError("Missing required XLSX content types")


def _check_links(documents: dict[str, Element]) -> tuple[str, str]:
    root_links = _relationships(documents["_rels/.rels"])
    root_allowed = {
        OFFICE_REL + "officeDocument": "xl/workbook.xml",
        OFFICE_REL + "extended-properties": "docProps/app.xml",
        "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties": "docProps/core.xml",
    }
    seen: set[str] = set()
    for kind, target, mode in root_links.values():
        resolved = _internal_target(target, "")
        if (
            mode != "Internal"
            or kind in seen
            or root_allowed.get(kind) != resolved
            or resolved not in documents
        ):
            raise ImportParseError("Unsupported package relationship")
        seen.add(kind)
    if OFFICE_REL + "officeDocument" not in seen:
        raise ImportParseError("Missing workbook relationship")
    links = _relationships(documents["xl/_rels/workbook.xml.rels"])
    allowed = {
        OFFICE_REL + "worksheet": SHEET,
        OFFICE_REL + "styles": "xl/styles.xml",
        OFFICE_REL + "sharedStrings": "xl/sharedStrings.xml",
        OFFICE_REL + "theme": "xl/theme/theme1.xml",
    }
    seen.clear()
    sheet_id = ""
    for identity, (kind, target, mode) in links.items():
        resolved = _internal_target(target, "xl")
        if (
            mode != "Internal"
            or kind in seen
            or allowed.get(kind) != resolved
            or resolved not in documents
        ):
            raise ImportParseError("Unsupported workbook relationship")
        seen.add(kind)
        if kind == OFFICE_REL + "worksheet":
            sheet_id = identity
    if not sheet_id or OFFICE_REL + "styles" not in seen:
        raise ImportParseError("Missing worksheet or styles relationship")
    workbook = documents["xl/workbook.xml"]
    sheets = workbook.findall(MAIN + "sheets/" + MAIN + "sheet")
    if (
        workbook.tag != MAIN + "workbook"
        or len(sheets) != 1
        or sheets[0].get("name") != "Calendario"
        or sheets[0].get("state", "visible") != "visible"
        or sheets[0].get("{" + OFFICE_REL.rstrip("/") + "}id") != sheet_id
    ):
        raise ImportParseError("Expected one visible Calendario worksheet")
    if workbook.find(MAIN + "definedNames") is not None and len(
        workbook.findall(MAIN + "definedNames/" + MAIN + "definedName")
    ):
        raise ImportParseError("Defined names are unsupported")
    if workbook.find(MAIN + "externalReferences") is not None:
        raise ImportParseError("External workbooks are unsupported")
    sheet_links = _relationships(documents[SHEET_RELS])
    if len(sheet_links) != 1:
        raise ImportParseError("Expected only the league hyperlink")
    identity, (kind, target, mode) = next(iter(sheet_links.items()))
    checked_text(target, limit=MAX_TEXT_BYTES)
    try:
        url = urlsplit(target)
    except ValueError as exc:
        raise ImportParseError("Invalid league hyperlink") from exc
    if (
        kind != OFFICE_REL + "hyperlink"
        or mode != "External"
        or url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username
        or url.password
        or not (
            url.hostname == "fantacalcio.it"
            or url.hostname.endswith(".fantacalcio.it")
            or url.hostname == "fantagazzetta.com"
            or url.hostname.endswith(".fantagazzetta.com")
        )
    ):
        raise ImportParseError("Unsupported league hyperlink")
    return identity, target


def preflight(raw: bytes, deadline: ParseDeadline) -> PackageInfo:
    documents = _load_xml(raw, deadline)
    _check_manifest(documents)
    link_id, target = _check_links(documents)
    strings = documents.get("xl/sharedStrings.xml")
    if strings is not None:
        entries = strings.findall(MAIN + "si")
        if len(entries) > MAX_STRINGS or len(entries) != len(strings):
            raise ImportParseError("Shared string limit exceeded")
        for entry in entries:
            text = "".join(node.text or "" for node in entry.iter(MAIN + "t"))
            if text:
                checked_text(text, limit=MAX_TEXT_BYTES)
    sheet = documents[SHEET]
    if sheet.tag != MAIN + "worksheet":
        raise ImportParseError("Invalid worksheet XML")
    allowed_sections = {
        "sheetPr",
        "dimension",
        "sheetViews",
        "sheetFormatPr",
        "cols",
        "sheetData",
        "mergeCells",
        "hyperlinks",
        "headerFooter",
        "pageMargins",
        "pageSetup",
        "printOptions",
    }
    tags = [node.tag for node in sheet]
    if any(
        tag not in {MAIN + section for section in allowed_sections} for tag in tags
    ) or len(set(tags)) != len(tags):
        raise ImportParseError("Unsupported worksheet section")
    links = sheet.findall(MAIN + "hyperlinks/" + MAIN + "hyperlink")
    if (
        len(links) != 1
        or links[0].get("ref") != "A2"
        or links[0].get("{" + OFFICE_REL.rstrip("/") + "}id") != link_id
    ):
        raise ImportParseError("Invalid league hyperlink placement")
    merges: set[str] = set()
    occupied: set[tuple[int, int]] = set()
    for node in sheet.findall(MAIN + "mergeCells/" + MAIN + "mergeCell"):
        reference = node.get("ref", "")
        first, left, last, right = _range(reference)
        coordinates = {
            (r, c) for r in range(first, last + 1) for c in range(left, right + 1)
        }
        if reference in merges or coordinates & occupied or len(merges) >= MAX_MERGES:
            raise ImportParseError("Invalid or excessive merged ranges")
        occupied.update(coordinates)
        merges.add(reference)
    dimensions = sheet.findall(MAIN + "dimension")
    if len(dimensions) != 1:
        raise ImportParseError("Missing worksheet dimensions")
    first, left, last, right = _range(dimensions[0].get("ref", ""))
    if (first, left, right) != (1, 1, 11):
        raise ImportParseError("Invalid worksheet dimensions")
    numeric: dict[str, str] = {}
    populated: set[str] = set()
    seen_cells: set[str] = set()
    previous_row = 0
    data = sheet.find(MAIN + "sheetData")
    if data is None:
        raise ImportParseError("Missing worksheet data")
    for row in data:
        deadline.check()
        index = row.get("r", "")
        if (
            row.tag != MAIN + "row"
            or re.fullmatch(r"[1-9][0-9]{0,2}", index) is None
            or not previous_row < int(index) <= last
        ):
            raise ImportParseError("Invalid worksheet row")
        previous_row = int(index)
        previous_column = 0
        for cell in row:
            coordinate = cell.get("r", "")
            r, c = _position(coordinate)
            if (
                cell.tag != MAIN + "c"
                or r != previous_row
                or c <= previous_column
                or coordinate in seen_cells
                or len(seen_cells) >= MAX_CELLS
            ):
                raise ImportParseError("Invalid or excessive worksheet cells")
            previous_column = c
            seen_cells.add(coordinate)
            kind = cell.get("t", "n")
            if kind not in {"n", "s", "inlineStr"} or any(
                child.tag not in {MAIN + "v", MAIN + "is"} for child in cell
            ):
                raise ImportParseError("Unsupported cell type or formula")
            values = cell.findall(MAIN + "v")
            inline = cell.findall(MAIN + "is")
            if (
                len(values) + len(inline) > 1
                or (inline and kind != "inlineStr")
                or (values and kind == "inlineStr")
            ):
                raise ImportParseError("Invalid worksheet cell representation")
            if values and values[0].text is not None:
                text = values[0].text
                checked_text(text, limit=MAX_TEXT_BYTES)
                populated.add(coordinate)
                if kind == "n":
                    numeric[coordinate] = text
                elif (
                    re.fullmatch(r"[0-9]{1,4}", text) is None
                    or int(text) >= MAX_STRINGS
                ):
                    raise ImportParseError("Invalid shared string index")
            if inline:
                text = "".join(node.text or "" for node in inline[0].iter(MAIN + "t"))
                if text:
                    checked_text(text, limit=MAX_TEXT_BYTES)
                    populated.add(coordinate)
    deadline.check()
    return PackageInfo(numeric, frozenset(populated), frozenset(merges), last, target)
