"""the control reply grammar, single and multi-line (RFC 959).

A reply is a three digit code and text. RFC 959 section 4.2 gives the multi-line form: the
first line is the code, a hyphen and text; the last line is the same code, a space and
optional text; every line between is ignored for framing, whatever it begins with. The framing
rules are applied here and nowhere else, so a transport only has to hand over lines.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

__all__ = [
    "Reply",
    "ReplyError",
    "decode_line",
    "encode_line",
    "parse_reply",
    "read_reply",
    "reader_buffered",
]

# A single control line longer than this is refused rather than buffered without bound.
MAX_LINE = 65536
# A multi-line reply with more lines than this is refused for the same reason.
MAX_LINES = 10000


class ReplyError(ValueError):
    """The bytes received are not a well formed control reply."""


@dataclass(frozen=True, slots=True)
class Reply:
    """One complete reply: its code and the text of each line, code and separator removed.

    Lines between the first and last are kept exactly as received, because a feature or
    listing line is defined by its leading space (RFC 2389, RFC 3659).
    """

    code: int
    lines: tuple[str, ...]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def multiline(self) -> bool:
        return len(self.lines) > 1

    @property
    def first_digit(self) -> int:
        return self.code // 100

    @property
    def preliminary(self) -> bool:
        return self.first_digit == 1

    @property
    def completion(self) -> bool:
        return self.first_digit == 2

    @property
    def intermediate(self) -> bool:
        return self.first_digit == 3

    @property
    def transient(self) -> bool:
        return self.first_digit == 4

    @property
    def permanent(self) -> bool:
        return self.first_digit == 5

    @property
    def positive(self) -> bool:
        return self.first_digit in (1, 2, 3)


def decode_line(raw: bytes) -> str:
    """Decode one line as UTF-8, keeping every invalid octet as a lone surrogate.

    RFC 3659 section 7 requires 8-bit clean control connections and recommends UTF-8. An octet
    that is not valid UTF-8 becomes ``U+DC80..U+DCFF`` (``surrogateescape``), so a name read
    from a listing is sent back byte for byte by ``encode_line``.
    """
    return raw.decode("utf-8", errors="surrogateescape")


def encode_line(text: str) -> bytes:
    """The inverse of ``decode_line``: UTF-8, with escaped octets restored."""
    return text.encode("utf-8", errors="surrogateescape")


def reader_buffered(reader: asyncio.StreamReader) -> int:
    """How many received bytes the reader holds that nobody has consumed yet.

    A TLS upgrade must find this at zero: bytes buffered in clear text before the handshake
    would otherwise be read afterwards as if they had been protected.
    """
    return len(reader._buffer)  # type: ignore[attr-defined]


def _strip_eol(raw: bytes) -> bytes:
    if raw.endswith(b"\r\n"):
        return raw[:-2]
    if raw.endswith((b"\n", b"\r")):
        return raw[:-1]
    return raw


def _code_of(line: bytes) -> tuple[int, bytes]:
    """Return (code, separator) from a line's first four bytes, or raise ReplyError."""
    if len(line) < 3 or not line[:3].isdigit() or not line[:3].isascii():
        raise ReplyError(f"reply line does not begin with a three digit code: {line[:40]!r}")
    code = int(line[:3])
    if not 100 <= code <= 599:
        raise ReplyError(f"reply code {code} has a first digit outside 1 to 5 (RFC 959)")
    separator = line[3:4]
    if separator not in (b"", b" ", b"-"):
        raise ReplyError(f"reply code is followed by {separator!r}, not a space or hyphen")
    return code, separator


def parse_reply(lines: list[bytes]) -> Reply:
    """Parse the lines of exactly one complete reply, per RFC 959 section 4.2.

    ``lines`` holds every line of the reply, with or without its end of line. A single line
    reply is ``123 text``. A multi-line reply opens with ``123-`` and is closed by the first
    later line that begins with ``123`` and a space; the lines between are not interpreted.
    Raises ``ReplyError`` for an empty list, a bad code, a reply that is not closed, or lines
    left over after the closing line, because a parser that tolerated those would hide a
    desynchronised control connection.
    """
    if not lines:
        raise ReplyError("no reply lines")
    stripped = [_strip_eol(line) for line in lines]
    code, separator = _code_of(stripped[0])
    first = stripped[0]
    if separator in (b"", b" "):
        if len(stripped) != 1:
            raise ReplyError("lines follow a single line reply")
        return Reply(code, (decode_line(first[4:]),))
    closing = first[:3] + b" "
    texts = [decode_line(first[4:])]
    for index, line in enumerate(stripped[1:], start=1):
        if line[:4] == closing or line == first[:3]:
            if index != len(stripped) - 1:
                raise ReplyError("lines follow the closing line of a multi-line reply")
            texts.append(decode_line(line[4:]))
            return Reply(code, tuple(texts))
        texts.append(decode_line(line))
    raise ReplyError(f"multi-line reply {code} is not closed by a line beginning {closing!r}")


async def read_reply(reader: asyncio.StreamReader) -> Reply:
    """Read one complete reply from a stream, applying the multi-line framing of RFC 959.

    Raises ``ConnectionError`` if the peer closes before the reply is complete and
    ``ReplyError`` if a line is malformed or unbounded.
    """
    collected: list[bytes] = []
    closing: bytes | None = None
    while True:
        try:
            line = await reader.readuntil(b"\n")
        except asyncio.IncompleteReadError as error:
            raise ConnectionError("control connection closed in the middle of a reply") from error
        except asyncio.LimitOverrunError as error:
            raise ReplyError("control reply line exceeds the stream limit") from error
        if len(line) > MAX_LINE:
            raise ReplyError("control reply line is too long")
        collected.append(line)
        if len(collected) > MAX_LINES:
            raise ReplyError("multi-line reply has too many lines")
        body = _strip_eol(line)
        if len(collected) == 1:
            _, separator = _code_of(body)
            if separator != b"-":
                return parse_reply(collected)
            closing = body[:3] + b" "
        elif closing is not None and (body[:4] == closing or body == closing[:3]):
            return parse_reply(collected)
