"""Reading the requirements specification.

The specification is a normal Markdown file, so it is readable on GitHub. Every
table row whose first cell is a requirement ID defines one requirement::

    ## Access decisions

    | ID         | Requirement                                  |
    |------------|----------------------------------------------|
    | REQ-ACC-01 | An authorized driver shall be granted access. |

The nearest ``## `` heading above a row is used as the requirement's area.
Everything else in the file (text, other tables) is ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: Format of a requirement ID: ``REQ-<AREA>-<two digits>``, e.g. ``REQ-CAN-03``.
REQUIREMENT_ID = re.compile(r"REQ-[A-Z]{2,5}-\d{2}")

# A table row that starts with something that looks like a requirement ID.
_ROW = re.compile(r"^\|\s*(REQ-[^|\s]*)\s*\|(.*)\|$")


class SpecError(Exception):
    """The requirements file is missing or not valid."""


@dataclass(frozen=True)
class Requirement:
    req_id: str
    title: str
    area: str


def parse_requirements(text: str) -> dict[str, Requirement]:
    """Parse the Markdown specification. Returns requirements in file order."""
    requirements: dict[str, Requirement] = {}
    area = ""
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if line.startswith("## "):
            area = line[3:].strip()
            continue
        match = _ROW.match(line)
        if match is None:
            continue
        req_id = match.group(1)
        title = match.group(2).split("|")[0].strip()
        if not REQUIREMENT_ID.fullmatch(req_id):
            raise SpecError(
                f"line {line_number}: invalid requirement ID {req_id!r} (expected e.g. REQ-ACC-01)"
            )
        if not title:
            raise SpecError(f"line {line_number}: {req_id} has no description")
        if req_id in requirements:
            raise SpecError(f"line {line_number}: duplicate requirement ID {req_id}")
        requirements[req_id] = Requirement(req_id=req_id, title=title, area=area)
    if not requirements:
        raise SpecError("no requirements found (expected table rows like '| REQ-ACC-01 | ... |')")
    return requirements


def load_requirements(path: Path) -> dict[str, Requirement]:
    """Read and parse the specification file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SpecError(f"cannot read requirements file {path}: {exc}") from exc
    try:
        return parse_requirements(text)
    except SpecError as exc:
        raise SpecError(f"{path.name}: {exc}") from exc
