"""MLST and MLSD facts (RFC 3659).

``parse_mlsd_line`` reads one ``facts SP pathname`` line as defined by RFC 3659 section 7.2.
LIST output has no defined grammar and is returned by the client as raw text, never parsed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

__all__ = [
    "ListingError",
    "MlsdEntry",
    "parse_mlsd_line",
    "parse_time_val",
]


class ListingError(ValueError):
    """A listing line does not follow the grammar of RFC 3659 section 7.2."""


# time-val = 14DIGIT [ "." 1*DIGIT ]   (RFC 3659 section 2.3), always UTC.
_TIME_VAL = re.compile(r"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(?:\.(\d+))?")


def parse_time_val(value: str) -> datetime:
    """Parse ``YYYYMMDDHHMMSS[.sss]`` into an aware UTC datetime (RFC 3659 section 2.3).

    A leap second (``60``) has no datetime representation and is clamped to ``59``.
    Fractions beyond microseconds are truncated.
    """
    match = _TIME_VAL.fullmatch(value)
    if match is None:
        raise ListingError(f"not a time-val: {value!r}")
    year, month, day, hour, minute, second = (int(g) for g in match.groups()[:6])
    fraction = match.group(7) or ""
    microsecond = int(fraction[:6].ljust(6, "0")) if fraction else 0
    try:
        return datetime(year, month, day, hour, minute, min(second, 59), microsecond, tzinfo=UTC)
    except ValueError as error:
        raise ListingError(f"time-val out of range: {value!r}") from error


@dataclass(frozen=True, slots=True)
class MlsdEntry:
    """One listing entry: the pathname and its facts, with fact names lower-cased.

    Fact names are case-insensitive (RFC 3659 section 7.5), so they are stored folded. Values
    are kept as sent; typed accessors cover the standard facts.
    """

    name: str
    facts: dict[str, str] = field(default_factory=dict)

    @property
    def type(self) -> str | None:
        """The type fact, folded to lower case (``file``, ``dir``, ``cdir``, ``pdir``...)."""
        value = self.facts.get("type")
        return value.lower() if value is not None else None

    @property
    def size(self) -> int | None:
        value = self.facts.get("size")
        return int(value) if value is not None and value.isascii() and value.isdigit() else None

    @property
    def modify(self) -> datetime | None:
        value = self.facts.get("modify")
        return parse_time_val(value) if value is not None else None

    @property
    def create(self) -> datetime | None:
        value = self.facts.get("create")
        return parse_time_val(value) if value is not None else None

    @property
    def is_dir(self) -> bool:
        return self.type in ("dir", "cdir", "pdir")


def parse_mlsd_line(line: str) -> MlsdEntry:
    """Parse one MLSD data line, or one MLST entry line, into an ``MlsdEntry`` (RFC 3659).

    The grammar is ``[facts] SP pathname`` with ``facts = 1*( fact ";" )``. Exactly one space
    follows the facts; any later spaces belong to the pathname. A line with no facts begins
    with that space. An MLST entry line carries one extra leading space, which this parser
    does not strip: remove it first. A fact with no ``=`` or an empty name raises
    ``ListingError``, as does a line with no space at all. Duplicate fact names keep the last.
    """
    text = line[:-2] if line.endswith("\r\n") else line.rstrip("\r\n")
    space = text.find(" ")
    if space < 0:
        raise ListingError(f"no space between facts and pathname: {text[:80]!r}")
    fact_text, name = text[:space], text[space + 1 :]
    facts: dict[str, str] = {}
    if fact_text:
        if not fact_text.endswith(";"):
            raise ListingError(f"facts do not end in ';': {fact_text[:80]!r}")
        for fact in fact_text[:-1].split(";"):
            label, equals, value = fact.partition("=")
            if not equals or not label:
                raise ListingError(f"malformed fact {fact!r}")
            facts[label.lower()] = value
    return MlsdEntry(name, facts)
