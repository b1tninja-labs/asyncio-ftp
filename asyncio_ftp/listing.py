"""MLST and MLSD facts (RFC 3659).

Every object in this module is a placeholder until the milestone named in ROADMAP.md lands. A
stub raises instead of returning a plausible empty value: a protocol library that silently
answers nothing is worse than one that refuses to answer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any

    Entry = Any  # placeholder: give it a real type in the milestone that needs it

__all__ = [
    "parse_mlsd_line",
]


def parse_mlsd_line(line: str) -> Entry:
    """Pending behaviour defined by RFC 3659.

    Not implemented yet. See the ``listing.parse_mlsd_line()`` row in ROADMAP.md; this
    stub raises on purpose so nothing downstream mistakes it for working code.
    """
    raise NotImplementedError("parse_mlsd_line() is not implemented: RFC 3659")
