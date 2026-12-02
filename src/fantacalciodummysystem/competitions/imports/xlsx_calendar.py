# SPDX-License-Identifier: AGPL-3.0-only

"""Interpret the documented paired-round Fantacalcio workbook, not arbitrary Excel."""

import re
from collections.abc import Iterable
from io import BytesIO
from typing import cast

from openpyxl import load_workbook
from openpyxl.cell.read_only import EmptyCell, ReadOnlyCell
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from .candidate import (
    MAX_COLUMNS,
    MAX_TEAMS,
    ImportCandidate,
    ImportFormat,
    ImportParseError,
    ImportStatus,
    ParseDeadline,
    ReportedResult,
    SourceFixture,
    SourceRound,
    SourceScore,
    SourceTeam,
    checked_text,
    digest,
    exact_tenths,
    integer,
    validate_candidate,
)
from .xlsx_package import preflight


def parse_calendar_xlsx(raw: bytes) -> ImportCandidate:
    deadline = ParseDeadline.start()
    info = preflight(raw, deadline)
    cells: dict[str, object] = {}
    try:
        workbook = load_workbook(
            BytesIO(raw), read_only=True, data_only=False, keep_links=False
        )
        try:
            sheet = workbook["Calendario"]
            if not isinstance(sheet, ReadOnlyWorksheet):
                raise ImportParseError("Expected a read-only calendar worksheet")
            # The stubs describe regular worksheet cells, even in read-only mode.
            read_only_rows = cast(
                Iterable[tuple[ReadOnlyCell | EmptyCell, ...]],
                sheet.iter_rows(
                    min_row=1, max_row=info.last_row, min_col=1, max_col=MAX_COLUMNS
                ),
            )
            for row in read_only_rows:
                deadline.check()
                for cell in row:
                    if isinstance(cell, ReadOnlyCell) and cell.value is not None:
                        if cell.data_type not in {"s", "n"} or cell.is_date:
                            raise ImportParseError("Unsupported worksheet cell value")
                        cells[cell.coordinate] = cell.value
        finally:
            workbook.close()
    except (
        InvalidFileException,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        OverflowError,
        AttributeError,
        RecursionError,
        ZeroDivisionError,
    ) as exc:
        raise ImportParseError("Invalid workbook contents") from exc
    if set(cells) != info.populated_cells:
        raise ImportParseError("Worksheet XML and workbook interpretation disagree")
    title = cells.pop("A1", None)
    if (
        not isinstance(title, str)
        or (match := re.fullmatch(r"Calendario ([0-9]{4})/([0-9]{4})", title)) is None
        or int(match[2]) != int(match[1]) + 1
    ):
        raise ImportParseError("Invalid season title")
    year = int(match[1])
    if cells.pop("A2", None) != info.hyperlink:
        raise ImportParseError("League hyperlink display does not match target")
    # The private URL is deliberately discarded; it never enters the candidate.
    merges = {"A1:K1", "A2:K2"}
    rounds: list[SourceRound] = []
    scores: list[SourceScore] = []
    results: list[ReportedResult] = []
    names: set[str] = set()
    header = 4
    while header <= info.last_row:
        deadline.check()
        halves: list[tuple[int, int, str]] = []
        for start in ("A", "G"):
            cols = "ABCDE" if start == "A" else "GHIJK"
            league = cells.pop(f"{cols[0]}{header}", None)
            mapped = cells.pop(f"{cols[2]}{header}", None)
            if league is None and mapped is None and start == "G":
                continue
            if not isinstance(league, str) or not isinstance(mapped, str):
                raise ImportParseError("Missing round header")
            lmatch = re.fullmatch(r"([1-9][0-9]?)ª Giornata lega", league)
            mmatch = re.fullmatch(r"([1-9][0-9]?)ª Giornata serie a", mapped)
            if lmatch is None or mmatch is None:
                raise ImportParseError("Invalid round header")
            halves.append((int(lmatch[1]), int(mmatch[1]), cols))
            merges.update(
                (
                    f"{cols[0]}{header}:{cols[1]}{header}",
                    f"{cols[2]}{header}:{cols[4]}{header}",
                )
            )
        # Merged headers unambiguously delimit the following fixture rows.
        next_headers = [
            r
            for r in range(header + 1, info.last_row + 1)
            if f"A{r}:B{r}" in info.merges
        ]
        following = next_headers[0] if next_headers else info.last_row + 1
        count = following - header - 1
        if not 1 <= count <= MAX_TEAMS // 2 or (
            len(halves) == 1 and following <= info.last_row
        ):
            raise ImportParseError("Invalid paired-round block length")
        for ordinal, day, cols in halves:
            if ordinal != len(rounds) + 1:
                raise ImportParseError("Round headers are out of sequence")
            fixtures: list[SourceFixture] = []
            for row_index in range(header + 1, following):
                home = checked_text(cells.pop(f"{cols[0]}{row_index}", None), limit=255)
                away = checked_text(cells.pop(f"{cols[3]}{row_index}", None), limit=255)
                points: list[int] = []
                for column in (cols[1], cols[2]):
                    coordinate = f"{column}{row_index}"
                    value = cells.pop(coordinate, None)
                    lexical = info.numeric_cells.get(coordinate)
                    if (
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or lexical is None
                    ):
                        raise ImportParseError("Expected an exact numeric score cell")
                    points.append(exact_tenths(lexical))
                result = cells.pop(f"{cols[4]}{row_index}", None)
                if result == "-":
                    status = ImportStatus.PENDING
                elif isinstance(result, str) and (
                    goals := re.fullmatch(r"([0-9]{1,10})-([0-9]{1,10})", result)
                ):
                    status = ImportStatus.FINAL
                    results.append(
                        ReportedResult(
                            day,
                            home,
                            away,
                            integer(int(goals[1])),
                            integer(int(goals[2])),
                        )
                    )
                else:
                    raise ImportParseError("Invalid reported result")
                names.update((home, away))
                fixtures.append(SourceFixture(home, away))
                scores.extend(
                    (
                        SourceScore(home, day, points[0], status),
                        SourceScore(away, day, points[1], status),
                    )
                )
            rounds.append(SourceRound(ordinal, day, tuple(fixtures)))
        header = following
    if cells or merges != info.merges:
        raise ImportParseError("Unexpected populated cells or merged ranges")
    deadline.check()
    return validate_candidate(
        ImportCandidate(
            ImportFormat.XLSX,
            digest(raw),
            year,
            tuple(SourceTeam(name, name.strip()) for name in sorted(names)),
            tuple(rounds),
            tuple(scores),
            tuple(results),
        )
    )
