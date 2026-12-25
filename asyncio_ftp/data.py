"""passive data connections: PASV and EPSV (RFC 959, RFC 2428).

``parse_pasv`` reads the 227 reply of RFC 959 and ``parse_epsv`` reads the 229 reply of
RFC 2428 section 3. Opening the connection is a separate step so the parsers stay pure.
"""

from __future__ import annotations

import asyncio
import re
import ssl
from dataclasses import dataclass

from .reply import reader_buffered

__all__ = [
    "DataError",
    "PassiveAddress",
    "open_data_connection",
    "parse_epsv",
    "parse_pasv",
    "start_data_tls",
]


class DataError(ValueError):
    """A passive-mode reply could not be interpreted."""


@dataclass(frozen=True, slots=True)
class PassiveAddress:
    """The host and port a 227 reply named."""

    host: str
    port: int


# RFC 959 gives "227 Entering Passive Mode (h1,h2,h3,h4,p1,p2)", but its own worked example
# in section 5 prints the six numbers without parentheses, so both are read. Each number is
# 0 to 255: errata 3039 corrects the grammar, which said 1 to 255 and so could not name 127.0.0.1.
_PASV = re.compile(
    r"(?<![\d,])(\d{1,3}),(\d{1,3}),(\d{1,3}),(\d{1,3}),(\d{1,3}),(\d{1,3})(?![\d,])"
)


def parse_pasv(text: str) -> PassiveAddress:
    """Parse the text of a 227 reply into a host and port (RFC 959).

    The port is ``p1 * 256 + p2``. A number above 255 or a port of zero raises ``DataError``.
    """
    # The last six-number group wins, so a banner containing digits cannot be mistaken for it.
    found = list(_PASV.finditer(text))
    if not found:
        raise DataError(f"no h1,h2,h3,h4,p1,p2 in PASV reply: {text[:80]!r}")
    numbers = [int(group) for group in found[-1].groups()]
    if any(n > 255 for n in numbers):
        raise DataError(f"PASV number out of range 0-255: {numbers}")
    port = numbers[4] * 256 + numbers[5]
    if port == 0:
        raise DataError("PASV reply names port 0")
    return PassiveAddress(".".join(str(n) for n in numbers[:4]), port)


def parse_epsv(text: str) -> int:
    """Parse the text of a 229 reply into a TCP port number (RFC 2428 section 3).

    The text between the parentheses is ``<d><d><d><tcp-port><d>``: the first two fields blank
    and the third the port, with ``<d>`` any ASCII character from 33 to 126 (section 2). The
    host is not in the reply; the data connection goes to the control connection's address.
    Raises ``DataError`` on anything else.
    """
    start = text.rfind("(")
    end = text.rfind(")")
    if start < 0 or end < start:
        raise DataError(f"no parenthesised extended address in EPSV reply: {text[:80]!r}")
    inner = text[start + 1 : end]
    if len(inner) < 5:
        raise DataError(f"EPSV address is too short: {inner!r}")
    delimiter = inner[0]
    if not 33 <= ord(delimiter) <= 126:
        raise DataError(f"EPSV delimiter {delimiter!r} is outside ASCII 33-126")
    fields = inner.split(delimiter)
    if len(fields) != 5 or fields[0] != "" or fields[1] != "" or fields[2] != "" or fields[4] != "":
        raise DataError(f"EPSV address is not <d><d><d><port><d>: {inner!r}")
    digits = fields[3]
    if not (digits.isascii() and digits.isdigit()):
        raise DataError(f"EPSV port is not a decimal number: {digits!r}")
    port = int(digits)
    if not 1 <= port <= 65535:
        raise DataError(f"EPSV port {port} is out of range")
    return port


async def open_data_connection(
    host: str, port: int, *, timeout: float = 30.0
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Connect to a passive data port in clear text.

    TLS, when the data channel is protected, starts later with ``start_data_tls``: RFC 4217
    section 12.7 has the client connect, send the transfer command, read the 150 reply, and only
    then negotiate. A server that has not yet seen the command is not listening for a handshake.
    """
    async with asyncio.timeout(timeout):
        return await asyncio.open_connection(host, port)


async def start_data_tls(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    context: ssl.SSLContext,
    server_hostname: str,
    *,
    timeout: float = 30.0,
) -> None:
    """Negotiate TLS on an open data connection, after the 150 reply (RFC 4217 section 12.7).

    Raises ``DataError`` if clear text is buffered before the handshake. There is no check
    afterwards: the server may send protected data at once, and with TLS 1.2 the first record can
    be decrypted before this returns. Bytes that arrive mid-handshake go to the TLS layer.
    """
    if reader_buffered(reader):
        raise DataError("data arrived before the TLS handshake on the data connection")
    async with asyncio.timeout(timeout):
        await writer.start_tls(context, server_hostname=server_hostname)
