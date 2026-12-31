"""Papers a person has compared with the extracted model, open to everyone from the home page.

One JSON file per paper in app/library/, written by scripts/add_library.py and committed to git. The files are
part of the app, so their "quote found in the PDF" results can be trusted: the script made them from the PDF itself.
The PDF is not stored. Nothing is added through the website.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from .schemas import ModelSpec

LIBRARY_DIR = Path(__file__).resolve().parent / "library"


class LibraryPin(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    params: dict[str, float] = Field(default_factory=dict)
    initial: dict[str, float] = Field(default_factory=dict)
    tEnd: float = Field(gt=0)


class LibraryPaper(BaseModel):
    spec: ModelSpec
    original: Optional[ModelSpec] = Field(default=None, description="As extracted, if a person changed the model afterwards")
    pins: list[LibraryPin] = Field(default_factory=list, max_length=20)
    url: str = Field(description="Where the paper can be read")
    paper_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    checked_by: str = Field(min_length=1, max_length=80)
    checked_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: str = Field(default="", max_length=600, description="What the reader should know, e.g. why a check fails")
    model: Optional[str] = Field(default=None, description="The Claude model that read the paper")
    passed: int = Field(ge=0)
    total: int = Field(ge=0)

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        if not re.match(r"https?://[^\s\"'<>]+$", v):
            raise ValueError("must start with http:// or https://")
        return v


class LibraryInfo(BaseModel):
    id: str
    title: str
    byline: str
    kind: str
    extractable: bool
    passed: int
    total: int
    checked_by: str
    note: str


def load_library(folder: Path = LIBRARY_DIR) -> dict[str, LibraryPaper]:
    out = {}
    for path in sorted(folder.glob("*.json")):
        try:
            out[path.stem] = LibraryPaper.model_validate(json.loads(path.read_text()))
        except ValueError as exc:  # one damaged file must not stop the site from starting
            print(f"library: skipped {path.name}: {exc}")
    return out


def info(id_: str, p: LibraryPaper) -> LibraryInfo:
    s = p.spec.paper
    who = ""
    if s and s.authors:
        who = s.authors[0] if len(s.authors) == 1 else f"{s.authors[0]} and {s.authors[1]}" if len(s.authors) == 2 else f"{s.authors[0]} et al."
    byline = " \u00b7 ".join(x for x in (who, str(s.year) if s and s.year else "") if x)
    return LibraryInfo(
        id=id_, title=(s.title if s and s.title else p.spec.title), byline=byline, kind=p.spec.kind, extractable=p.spec.extractable,
        passed=p.passed, total=p.total, checked_by=p.checked_by, note=p.note,
    )
