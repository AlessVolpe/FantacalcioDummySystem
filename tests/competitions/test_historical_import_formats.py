# SPDX-License-Identifier: AGPL-3.0-only

"""Synthetic import fixtures. Never commit real league exports or identifiers."""

import json
from dataclasses import asdict
from datetime import date
from io import BytesIO
from random import Random
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from fantacalciodummysystem.competitions.imports.candidate import (
    ImportParseError,
    ImportStatus,
    exact_tenths,
)
from fantacalciodummysystem.competitions.imports.json_format import parse_fds_json
from fantacalciodummysystem.competitions.imports.multipart import parse_multipart
from fantacalciodummysystem.competitions.imports.xlsx_calendar import (
    parse_calendar_xlsx,
)


def workbook_bytes(teams: int = 10, rounds: int = 35, finalized: int = 8) -> bytes:
    book = Workbook()
    sheet = book.active
    assert isinstance(sheet, Worksheet)
    sheet.title = "Calendario"
    sheet.merge_cells("A1:K1")
    sheet["A1"] = "Calendario 2026/2027"
    sheet.merge_cells("A2:K2")
    sheet["A2"] = "https://leghe.fantacalcio.it/synthetic-fixture"
    sheet["A2"].hyperlink = "https://leghe.fantacalcio.it/synthetic-fixture"
    n = teams // 2
    for ordinal in range(1, rounds + 1):
        header = 4 + ((ordinal - 1) // 2) * (n + 1)
        column = 1 if ordinal % 2 else 7
        sheet.merge_cells(
            start_row=header, start_column=column, end_row=header, end_column=column + 1
        )
        sheet.merge_cells(
            start_row=header,
            start_column=column + 2,
            end_row=header,
            end_column=column + 4,
        )
        sheet.cell(header, column, f"{ordinal}ª Giornata lega")
        sheet.cell(header, column + 2, f"{ordinal + 38 - rounds}ª Giornata serie a")
        for index in range(n):
            row = header + 1 + index
            home, away = f"Synthetic {index + 1}", f"Synthetic {index + n + 1}"
            if ordinal % 2 == 0:
                home, away = away, home
            is_final = ordinal <= finalized
            sheet.cell(row, column, home)
            sheet.cell(row, column + 1, 66.5 if is_final else 0)
            sheet.cell(row, column + 2, 70 if is_final else 0)
            sheet.cell(row, column + 3, away)
            sheet.cell(row, column + 4, "1-2" if is_final else "-")
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def json_document(raw: bytes) -> dict[str, Any]:
    candidate = parse_calendar_xlsx(raw)
    result = asdict(candidate)
    for key in ("format", "source_sha256", "rules", "sporting_policy"):
        del result[key]
    result["format_version"] = 1
    return result


def encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def replace_member(raw: bytes, member: str, replacement: bytes) -> bytes:
    stream = BytesIO()
    with (
        ZipFile(BytesIO(raw)) as original,
        ZipFile(stream, "w", ZIP_DEFLATED) as result,
    ):
        for name in original.namelist():
            result.writestr(
                name, replacement if name == member else original.read(name)
            )
    return stream.getvalue()


@pytest.mark.parametrize(
    "teams,rounds,played", [(2, 1, 1), (10, 35, 8), (10, 35, 10), (20, 38, 20)]
)
def test_calendar_and_json_equivalence(teams: int, rounds: int, played: int) -> None:
    raw = workbook_bytes(teams, rounds, played)
    parsed = parse_calendar_xlsx(raw)
    canonical = parse_fds_json(encode(json_document(raw)))
    assert len(parsed.teams) == teams and len(parsed.rounds) == rounds
    assert len(parsed.scores) == teams * rounds
    assert len(parsed.reported_results) == played * teams // 2
    assert (
        sum(row.status == ImportStatus.FINAL for row in parsed.scores) == played * teams
    )
    assert (
        canonical.teams,
        canonical.rounds,
        canonical.scores,
        canonical.reported_results,
    ) == (parsed.teams, parsed.rounds, parsed.scores, parsed.reported_results)
    assert "synthetic-fixture" not in repr(parsed)


def test_permutations_preserve_candidate_content() -> None:
    value = json_document(workbook_bytes(10, 35, 10))
    expected = parse_fds_json(encode(value))
    rng = Random(23)
    for _ in range(30):
        for key in ("teams", "rounds", "scores", "reported_results"):
            # asdict retains tuples; materialize arrays before permutation.
            entries = list(value[key])
            rng.shuffle(entries)
            value[key] = entries
        for row in value["rounds"]:
            pairs = list(row["fixtures"])
            rng.shuffle(pairs)
            row["fixtures"] = pairs
        result = parse_fds_json(encode(value))
        assert (
            result.teams,
            result.rounds,
            result.scores,
            result.reported_results,
        ) == (
            expected.teams,
            expected.rounds,
            expected.scores,
            expected.reported_results,
        )


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("0", 0),
        ("66.100", 661),
        ("6.65e1", 665),
        ("429496729.5", 4294967295),
        ("0e9999", 0),
    ],
)
def test_exact_tenths(raw: str, expected: int) -> None:
    assert exact_tenths(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "66.100000000000001",
        "66.01",
        "-1",
        "NaN",
        "Inf",
        "1e9999",
        "429496729.6",
        "true",
        "9" * 129,
    ],
)
def test_invalid_exact_tenths(raw: str) -> None:
    with pytest.raises(ImportParseError):
        exact_tenths(raw)


@pytest.mark.parametrize(
    "coordinate,value",
    [
        ("A4", "Wrong header"),
        ("B5", "=1+1"),
        ("B5", True),
        ("B5", date(2026, 1, 1)),
        ("B5", None),
        ("E5", "-"),
        ("F5", "Unexpected"),
        ("L5", "Unexpected"),
        ("A5", "Synthetic 2"),
    ],
)
def test_reject_invalid_workbook_cells(coordinate: str, value: Any) -> None:
    book = load_workbook(BytesIO(workbook_bytes()))
    sheet = book["Calendario"]
    assert isinstance(sheet, Worksheet)
    sheet[coordinate] = value
    stream = BytesIO()
    book.save(stream)
    book.close()
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(stream.getvalue())


def test_zero_final_result_not_pending() -> None:
    book = load_workbook(BytesIO(workbook_bytes(2, 1, 0)))
    sheet = book["Calendario"]
    assert isinstance(sheet, Worksheet)
    sheet["E5"] = "0-0"
    stream = BytesIO()
    book.save(stream)
    book.close()
    parsed = parse_calendar_xlsx(stream.getvalue())
    assert all(
        row.points_tenths == 0 and row.status == ImportStatus.FINAL
        for row in parsed.scores
    )


@pytest.mark.parametrize(
    "mutation", ["formula", "precision", "external_entity", "depth", "dimension"]
)
def test_reject_xml_mutations(mutation: str) -> None:
    raw = workbook_bytes()
    member = "xl/worksheets/sheet1.xml"
    with ZipFile(BytesIO(raw)) as archive:
        xml = archive.read(member)
    if mutation == "precision":
        xml = xml.replace(b"<v>66.5</v>", b"<v>66.500000000000001</v>", 1)
    elif mutation == "formula":
        xml = xml.replace(b"<v>66.5</v>", b"<f>1+1</f><v>66.5</v>", 1)
    elif mutation == "external_entity":
        xml = b'<!DOCTYPE worksheet [<!ENTITY x SYSTEM "file:///not-accessed">]>' + xml
    elif mutation == "depth":
        xml = xml.replace(b"</worksheet>", b"<x>" * 40 + b"</x>" * 40 + b"</worksheet>")
    else:
        xml = xml.replace(b'ref="A1:K111"', b'ref="A1:K999"')
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(replace_member(raw, member, xml))


@pytest.mark.parametrize(
    "name",
    [
        "../escape.xml",
        "xl/vbaProject.bin",
        "xl/externalLinks/externalLink1.xml",
        "xl/worksheets/sheet2.xml",
    ],
)
def test_reject_unsupported_package_member(name: str) -> None:
    stream = BytesIO(workbook_bytes())
    with ZipFile(stream, "a", ZIP_DEFLATED) as archive:
        archive.writestr(name, b"<x/>")
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(stream.getvalue())


def test_reject_zip_expansion() -> None:
    raw = workbook_bytes()
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(
            replace_member(raw, "xl/styles.xml", b"x" * (4 * 1024 * 1024 + 1))
        )


def test_reject_corrupt_deflate_stream() -> None:
    raw = bytearray(workbook_bytes(2, 1, 1))
    with ZipFile(BytesIO(raw)) as archive:
        entry = archive.getinfo("xl/worksheets/sheet1.xml")
        assert entry.compress_type == ZIP_DEFLATED
        header = entry.header_offset
    # Locate compressed data using the local ZIP header's length fields.
    name_size = int.from_bytes(raw[header + 26 : header + 28], "little")
    extra_size = int.from_bytes(raw[header + 28 : header + 30], "little")
    start = header + 30 + name_size + extra_size
    # DEFLATE block type 3 is reserved and must be rejected.
    raw[start] = (raw[start] & ~0b111) | 0b111
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(bytes(raw))


def test_reject_unknown_xml_encoding() -> None:
    raw = workbook_bytes(2, 1, 1)
    invalid = b'<?xml version="1.0" encoding="invalid-fds-encoding"?><worksheet/>'
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(replace_member(raw, "xl/worksheets/sheet1.xml", invalid))


def test_reject_duplicate_zip_member() -> None:
    stream = BytesIO(workbook_bytes())
    with ZipFile(stream, "a", ZIP_DEFLATED) as archive, pytest.warns(UserWarning):
        archive.writestr("xl/styles.xml", b"<x/>")
    with pytest.raises(ImportParseError):
        parse_calendar_xlsx(stream.getvalue())


@pytest.mark.parametrize(
    "field,value",
    [
        ("format_version", True),
        ("season_start_year", 2003),
        ("teams", []),
        ("rounds", []),
        ("scores", []),
        ("rules", None),
        ("sporting_policy", None),
        ("unexpected", 1),
    ],
)
def test_reject_invalid_json_root(field: str, value: object) -> None:
    payload = json_document(workbook_bytes())
    payload[field] = value
    with pytest.raises(ImportParseError):
        parse_fds_json(encode(payload))


@pytest.mark.parametrize(
    "raw",
    [b'{"format_version":1,"format_version":1}', b'{"x":NaN}', b'{"x":1.0}', b"\xff"],
)
def test_reject_ambiguous_json(raw: bytes) -> None:
    with pytest.raises(ImportParseError):
        parse_fds_json(raw)


def test_multipart_preserves_raw_metadata_and_workbook_bytes() -> None:
    raw = workbook_bytes(2, 1, 1)
    metadata = b'{"format":"fantacalcio-calendar-xlsx-v1"}'
    body = (
        b'--synthetic\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n'
        + metadata
        + b'\r\n--synthetic\r\nContent-Disposition: form-data; name="file"; filename="data.xlsx"\r\n\r\n'
        + raw
        + b"\r\n--synthetic--\r\n"
    )
    assert parse_multipart("multipart/form-data; boundary=synthetic", body) == (
        raw,
        metadata,
    )
    with pytest.raises(ImportParseError):
        parse_multipart(
            "multipart/form-data; boundary=synthetic",
            body.replace(b'name="metadata"', b'name="file"'),
        )
    with pytest.raises(ImportParseError):
        parse_multipart("multipart/form-data; boundary=wrong", body)


@pytest.mark.parametrize(
    "content_type",
    [
        "multipart/form-data; boundary=synthetic; boundary=other",
        "multipart/form-data; boundary=synthetic; boundary=synthetic",
        "multipart/form-data; boundary=synthetic; invalid",
    ],
)
def test_reject_ambiguous_multipart_content_type(content_type: str) -> None:
    body = (
        b'--synthetic\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n'
        b'{}\r\n--synthetic\r\nContent-Disposition: form-data; name="file"; '
        b'filename="synthetic.json"\r\n\r\n{}\r\n--synthetic--\r\n'
    )
    with pytest.raises(ImportParseError):
        parse_multipart(content_type, body)


def test_shared_strings_provider_layout() -> None:
    from xml.etree import ElementTree as ET

    from fantacalciodummysystem.competitions.imports.xlsx_package import (
        CT,
        MAIN,
        OFFICE_REL,
        REL,
    )

    raw = workbook_bytes(10, 35, 10)
    with ZipFile(BytesIO(raw)) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    sheet = ET.fromstring(members["xl/worksheets/sheet1.xml"])
    strings = ET.Element(MAIN + "sst")
    for cell in sheet.iter(MAIN + "c"):
        inline = cell.find(MAIN + "is")
        if inline is not None:
            index = len(strings)
            item = ET.SubElement(strings, MAIN + "si")
            for child in list(inline):
                item.append(child)
            cell.remove(inline)
            cell.set("t", "s")
            ET.SubElement(cell, MAIN + "v").text = str(index)
    members["xl/sharedStrings.xml"] = ET.tostring(strings)
    members["xl/worksheets/sheet1.xml"] = ET.tostring(sheet)
    manifest = ET.fromstring(members["[Content_Types].xml"])
    ET.SubElement(
        manifest,
        CT + "Override",
        PartName="/xl/sharedStrings.xml",
        ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml",
    )
    members["[Content_Types].xml"] = ET.tostring(manifest)
    relationships = ET.fromstring(members["xl/_rels/workbook.xml.rels"])
    ET.SubElement(
        relationships,
        REL + "Relationship",
        Id="rIdSyntheticStrings",
        Type=OFFICE_REL + "sharedStrings",
        Target="sharedStrings.xml",
    )
    members["xl/_rels/workbook.xml.rels"] = ET.tostring(relationships)
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, value in members.items():
            archive.writestr(name, value)
    before, after = parse_calendar_xlsx(raw), parse_calendar_xlsx(output.getvalue())
    assert (before.teams, before.rounds, before.scores, before.reported_results) == (
        after.teams,
        after.rounds,
        after.scores,
        after.reported_results,
    )


def test_identity_mapping_requires_explicit_one_to_one_confirmation() -> None:
    from uuid import UUID

    from fantacalciodummysystem.competitions.imports.mapping import (
        ExistingTeam,
        resolve_mapping,
        suggestions,
    )

    candidate = parse_calendar_xlsx(workbook_bytes(2, 1, 1))
    a, b = UUID(int=1), UUID(int=2)
    roster = (ExistingTeam(a, "Synthetic 1"), ExistingTeam(b, "Synthetic 2"))
    assert suggestions(candidate, roster)[0]["exact_matches"] == [str(a)]
    mapped = resolve_mapping(
        candidate, {"Synthetic 1": a, "Synthetic 2": b}, roster, allow_create=False
    )
    assert {row.team_id for row in mapped} == {a, b}
    with pytest.raises(ImportParseError):
        resolve_mapping(
            candidate, {"Synthetic 1": a, "Synthetic 2": a}, roster, allow_create=False
        )
    with pytest.raises(ImportParseError):
        resolve_mapping(
            candidate,
            {"Synthetic 1": a, "Synthetic 2": None},
            roster,
            allow_create=True,
        )
    created = resolve_mapping(
        candidate, {"Synthetic 1": None, "Synthetic 2": None}, (), allow_create=True
    )
    assert len({row.team_id for row in created}) == 2 and all(
        row.create for row in created
    )


@pytest.mark.parametrize("part", ["/_rels/.rels", "/xl/_rels/workbook.xml.rels"])
def test_reject_manifest_override_without_content_type(part: str) -> None:
    from xml.etree import ElementTree as ET

    from fantacalciodummysystem.competitions.imports.candidate import ParseDeadline
    from fantacalciodummysystem.competitions.imports.xlsx_package import CT, preflight

    raw = workbook_bytes(2, 1, 1)
    member = "[Content_Types].xml"
    with ZipFile(BytesIO(raw)) as archive:
        manifest = ET.fromstring(archive.read(member))
    ET.SubElement(manifest, CT + "Override", {"PartName": part})
    with pytest.raises(ImportParseError):
        preflight(
            replace_member(raw, member, ET.tostring(manifest)), ParseDeadline.start()
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "duplicate_disposition",
        "duplicate_name",
        "transfer_encoding",
        "metadata_filename",
        "metadata_charset",
        "metadata_type",
        "missing_file_filename",
        "empty_metadata",
        "extra_member",
        "missing_terminator",
    ],
)
def test_multipart_rejects_ambiguous_parts(mutation: str) -> None:
    metadata = b'Content-Disposition: form-data; name="metadata"'
    file = b'Content-Disposition: form-data; name="file"; filename="data.json"'
    body = (
        b"--synthetic\r\n"
        + metadata
        + b"\r\n\r\n{}\r\n--synthetic\r\n"
        + file
        + b"\r\n\r\n{}\r\n--synthetic--\r\n"
    )
    replacements = {
        "duplicate_disposition": (metadata, metadata + b"\r\n" + metadata),
        "duplicate_name": (metadata, metadata + b'; name="file"'),
        "transfer_encoding": (
            file,
            file + b"\r\nContent-Transfer-Encoding: base64",
        ),
        "metadata_filename": (metadata, metadata + b'; filename="metadata.json"'),
        "metadata_charset": (
            metadata,
            metadata + b"\r\nContent-Type: text/plain; charset=latin-1",
        ),
        "metadata_type": (metadata, metadata + b"\r\nContent-Type: application/xml"),
        "missing_file_filename": (
            file,
            b'Content-Disposition: form-data; name="file"',
        ),
        "empty_metadata": (
            b"\r\n\r\n{}\r\n--synthetic\r\n",
            b"\r\n\r\n\r\n--synthetic\r\n",
        ),
        "extra_member": (
            b"--synthetic--\r\n",
            b"--synthetic\r\n" + file + b"\r\n\r\n{}\r\n--synthetic--\r\n",
        ),
        "missing_terminator": (b"--synthetic--\r\n", b""),
    }
    old, new = replacements[mutation]
    assert old in body
    with pytest.raises(ImportParseError):
        parse_multipart(
            "multipart/form-data; boundary=synthetic", body.replace(old, new, 1)
        )


def _custom_configuration() -> dict[str, object]:
    return {
        "goal_thresholds_tenths": [660, 710, 750, 790, 830, 870, 910, 950],
        "post_eighth_step_tenths": 50,
        "limit_victory_enabled": False,
        "limit_victory_max_gap_tenths": 15,
        "limit_victory_include_subthreshold": True,
        "limit_draw_enabled": False,
        "limit_draw_min_gap_tenths": 10,
        "limit_draw_include_subthreshold": True,
        "home_advantage_enabled": True,
        "home_advantage_tenths": 20,
        "home_advantage_exclude_final_cycle": True,
    }


def test_custom_import_rules_preserve_disabled_values_and_policy_order() -> None:
    document = json_document(workbook_bytes(2, 1, 1))
    document["rules"] = {"mode": "custom", "configuration": _custom_configuration()}
    document["sporting_policy"] = {
        "mode": "custom",
        "configuration": {
            "win_points": 2,
            "draw_points": 1,
            "loss_points": 0,
            "ranking_criteria": ["championship_points", "head_to_head", "goals_for"],
        },
    }
    result = parse_fds_json(encode(document))
    assert result.rules is not None and result.rules.preset is None
    assert result.rules.goal_thresholds_tenths[1] == 710
    assert not result.rules.limit_victory_enabled
    assert result.rules.limit_victory_max_gap_tenths == 15
    assert result.rules.home_advantage_tenths == 20
    assert result.sporting_policy is not None
    assert result.sporting_policy.win_points == 2
    assert result.sporting_policy.ranking_criteria == (
        "championship_points",
        "head_to_head",
        "goals_for",
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("goal_thresholds_tenths", [660, 660, 750, 790, 830, 870, 910, 950]),
        ("goal_thresholds_tenths", [650, 710, 750, 790, 830, 870, 910, 950]),
        ("post_eighth_step_tenths", 0),
        ("home_advantage_tenths", 0),
        ("home_advantage_enabled", 1),
        ("limit_victory_max_gap_tenths", -1),
    ],
)
def test_invalid_custom_import_rules(field: str, value: object) -> None:
    document = json_document(workbook_bytes(2, 1, 1))
    document["rules"] = {
        "mode": "custom",
        "configuration": {**_custom_configuration(), field: value},
    }
    with pytest.raises(ImportParseError):
        parse_fds_json(encode(document))


@pytest.mark.parametrize(
    "criteria",
    [
        ["head_to_head"],
        ["championship_points", "championship_points"],
        ["championship_points", "unknown"],
        [],
    ],
)
def test_invalid_custom_import_policy(criteria: list[str]) -> None:
    document = json_document(workbook_bytes(2, 1, 1))
    document["sporting_policy"] = {
        "mode": "custom",
        "configuration": {
            "win_points": 3,
            "draw_points": 1,
            "loss_points": 0,
            "ranking_criteria": criteria,
        },
    }
    with pytest.raises(ImportParseError):
        parse_fds_json(encode(document))


@pytest.mark.parametrize(
    "mutation,diagnostic",
    [
        ("duplicate_relationship", "Invalid package relationship"),
        ("external_workbook_target", "Unsupported workbook relationship"),
        ("traversal_target", "Invalid internal relationship target"),
        ("missing_styles", "Missing worksheet or styles relationship"),
        ("hidden_sheet", "Expected one visible Calendario worksheet"),
        ("defined_name", "Defined names are unsupported"),
        ("external_reference", "External workbooks are unsupported"),
        ("foreign_hyperlink", "Unsupported league hyperlink"),
        ("duplicate_hyperlink", "Expected only the league hyperlink"),
        ("hyperlink_placement", "Invalid league hyperlink placement"),
        ("unexpected_section", "Unsupported worksheet section"),
        ("duplicate_merge", "Invalid or excessive merged ranges"),
        ("missing_dimensions", "Missing worksheet dimensions"),
        ("missing_sheet_data", "Missing worksheet data"),
    ],
)
def test_reject_unsupported_package_relationships_and_structure(
    mutation: str, diagnostic: str
) -> None:
    from copy import deepcopy
    from xml.etree import ElementTree as ET

    from fantacalciodummysystem.competitions.imports.xlsx_package import (
        MAIN,
        OFFICE_REL,
        SHEET,
        SHEET_RELS,
    )

    raw = workbook_bytes(2, 1, 1)
    if mutation in {
        "duplicate_relationship",
        "external_workbook_target",
        "traversal_target",
        "missing_styles",
    }:
        member = "xl/_rels/workbook.xml.rels"
    elif mutation in {"hidden_sheet", "defined_name", "external_reference"}:
        member = "xl/workbook.xml"
    elif mutation in {"foreign_hyperlink", "duplicate_hyperlink"}:
        member = SHEET_RELS
    else:
        member = SHEET
    with ZipFile(BytesIO(raw)) as archive:
        root = ET.fromstring(archive.read(member))
    if mutation == "duplicate_relationship":
        root.append(deepcopy(root[0]))
    elif mutation == "external_workbook_target":
        root[0].set("TargetMode", "External")
    elif mutation == "traversal_target":
        root[0].set("Target", "../sheet1.xml")
    elif mutation == "missing_styles":
        styles = next(
            node for node in root if node.get("Type") == OFFICE_REL + "styles"
        )
        root.remove(styles)
    elif mutation == "hidden_sheet":
        sheet = root.find(MAIN + "sheets/" + MAIN + "sheet")
        assert sheet is not None
        sheet.set("state", "hidden")
    elif mutation == "defined_name":
        names = root.find(MAIN + "definedNames")
        if names is None:
            names = ET.SubElement(root, MAIN + "definedNames")
        ET.SubElement(names, MAIN + "definedName", {"name": "Synthetic"}).text = "A1"
    elif mutation == "external_reference":
        ET.SubElement(root, MAIN + "externalReferences")
    elif mutation == "foreign_hyperlink":
        root[0].set("Target", "https://example.invalid/synthetic")
    elif mutation == "duplicate_hyperlink":
        duplicate = deepcopy(root[0])
        duplicate.set("Id", "rIdSyntheticExtra")
        root.append(duplicate)
    elif mutation == "hyperlink_placement":
        link = root.find(MAIN + "hyperlinks/" + MAIN + "hyperlink")
        assert link is not None
        link.set("ref", "A3")
    elif mutation == "unexpected_section":
        ET.SubElement(root, MAIN + "drawing")
    elif mutation == "duplicate_merge":
        merges = root.find(MAIN + "mergeCells")
        assert merges is not None
        merges.append(deepcopy(merges[0]))
    elif mutation == "missing_dimensions":
        dimensions = root.find(MAIN + "dimension")
        assert dimensions is not None
        root.remove(dimensions)
    else:
        data = root.find(MAIN + "sheetData")
        assert data is not None
        root.remove(data)
    with pytest.raises(ImportParseError, match=diagnostic):
        parse_calendar_xlsx(replace_member(raw, member, ET.tostring(root)))


@pytest.mark.parametrize("mutation", ["duplicate", "reversed", "pending"])
def test_reported_results_must_match_final_directed_observations(mutation: str) -> None:
    document = json_document(workbook_bytes(2, 2, 1))
    result = document["reported_results"][0]
    if mutation == "duplicate":
        document["reported_results"] = [result, dict(result)]
    elif mutation == "reversed":
        result["home_id"], result["away_id"] = result["away_id"], result["home_id"]
    else:
        document["scores"][0].update(status="PENDING", points_tenths=0)
    with pytest.raises(ImportParseError, match="reported result|Reported result"):
        parse_fds_json(encode(document))
