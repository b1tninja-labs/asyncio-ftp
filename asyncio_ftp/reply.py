"""the control reply grammar, single and multi-line (RFC 959).

Every object in this module is a placeholder until the milestone named in ROADMAP.md lands. A
stub raises instead of returning a plausible empty value: a protocol library that silently
answers nothing is worse than one that refuses to answer.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any

    Reply = Any  # placeholder: give it a real type in the milestone that needs it

__all__ = [
    "parse_reply",
]


def parse_reply(lines: list[bytes]) -> Reply:
    """Pending behaviour defined by RFC 959.

    Not implemented yet. See the ``reply.parse_reply()`` row in ROADMAP.md; this stub
    raises on purpose so nothing downstream mistakes it for working code.
    """
    raise NotImplementedError("parse_reply() is not implemented: RFC 959")
