"""AUTH TLS, PBSZ and PROT (RFC 4217).

RFC 4217 section 8 negotiates TLS on the control connection with ``AUTH TLS``; section 9
requires ``PBSZ 0`` and then ``PROT`` before the data channel is protected. This module holds
the context and the command names; the sequencing lives in the client.
"""

from __future__ import annotations

import ssl

__all__ = [
    "AUTH_TLS",
    "PBSZ",
    "PROT_CLEAR",
    "PROT_PRIVATE",
    "default_context",
]

#: The mechanism name RFC 4217 section 17 requires the client to send.
AUTH_TLS = "AUTH TLS"
#: Protection buffer size 0: TLS is a streaming protection, nothing is encapsulated (section 9).
PBSZ = "PBSZ 0"
PROT_PRIVATE = "PROT P"
PROT_CLEAR = "PROT C"


def default_context() -> ssl.SSLContext:
    """A client context that verifies certificates and offers TLS 1.2 or newer only.

    RFC 8996 updates RFC 4217: TLS 1.0 and 1.1 are not offered.
    """
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context
