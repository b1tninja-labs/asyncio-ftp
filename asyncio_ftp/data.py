"""passive data connections: PASV and EPSV (RFC 959, RFC 2428).

Every object in this module is a placeholder until the milestone named in ROADMAP.md lands. A
stub raises instead of returning a plausible empty value: a protocol library that silently
answers nothing is worse than one that refuses to answer.
"""

from __future__ import annotations

__all__ = [
    "parse_epsv",
]


def parse_epsv(text: str) -> int:
    """Pending behaviour defined by RFC 2428.

    Not implemented yet. See the ``data.parse_epsv()`` row in ROADMAP.md; this stub
    raises on purpose so nothing downstream mistakes it for working code.
    """
    raise NotImplementedError("parse_epsv() is not implemented: RFC 2428")
