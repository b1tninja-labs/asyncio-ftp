"""Tests named by the ROADMAP.md obligation rows for the three pure parsers."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from asyncio_ftp.data import DataError, parse_epsv, parse_pasv
from asyncio_ftp.listing import ListingError, parse_mlsd_line, parse_time_val
from asyncio_ftp.reply import ReplyError, encode_line, parse_reply, read_reply

# -- reply.parse_reply (RFC 959 section 4.2) ------------------------------------------------


def test_parse_reply():
    single = parse_reply([b"220 service ready\r\n"])
    assert (single.code, single.lines, single.multiline) == (220, ("service ready",), False)
    assert single.completion
    assert single.positive

    # The worked example of RFC 959: an intermediate line that itself begins with digits
    # must not end the reply; only the same code followed by a space does.
    multi = parse_reply(
        [
            b"123-First line\r\n",
            b"Second line\r\n",
            b"  234 A line beginning with numbers\r\n",
            b"123 The last line\r\n",
        ]
    )
    assert multi.code == 123
    assert multi.lines == (
        "First line",
        "Second line",
        "  234 A line beginning with numbers",
        "The last line",
    )
    assert multi.multiline
    assert multi.preliminary

    # A different code with a space does not close it, and an unterminated reply is refused.
    with pytest.raises(ReplyError):
        parse_reply([b"211-start\r\n", b"212 not the end\r\n"])
    # Lines left over after the closing line mean the stream is out of step.
    with pytest.raises(ReplyError):
        parse_reply([b"211-start\r\n", b"211 end\r\n", b"extra\r\n"])
    with pytest.raises(ReplyError):
        parse_reply([b"220 one\r\n", b"220 two\r\n"])


@pytest.mark.parametrize(
    "line",
    [
        b"",
        b"22",
        b"abc hello",
        b"620 first digit is 1 to 5",
        b"099 too low",
        b"220x text",
        b"\xd9\xa1\xd9\xa2\xd9\xa3 x",
    ],
)
def test_parse_reply_rejects_malformed_codes(line):
    with pytest.raises(ReplyError):
        parse_reply([line])


def test_parse_reply_empty_list():
    with pytest.raises(ReplyError):
        parse_reply([])


def test_parse_reply_classes_and_8bit_text():
    assert parse_reply([b"331 pw"]).intermediate
    assert parse_reply([b"421 bye"]).transient
    assert parse_reply([b"550 no"]).permanent
    # UTF-8 where valid; an invalid octet is kept as a lone surrogate, so none is lost.
    assert parse_reply(["250 caf\u00e9".encode()]).text == "250 caf\u00e9"[4:]
    escaped = parse_reply([b"250 caf\xe9"]).text
    assert escaped == "caf\udce9"
    assert encode_line(escaped) == b"caf\xe9"
    # A bare closing code with no text is tolerated.
    assert parse_reply([b"211-a", b"211"]).lines == ("a", "")


async def test_read_reply_from_stream():
    reader = asyncio.StreamReader()
    reader.feed_data(b"211-Extensions\r\n SIZE\r\n211 END\r\n230 next reply\r\n")
    first = await read_reply(reader)
    assert first.lines == ("Extensions", " SIZE", "END")
    assert (await read_reply(reader)).code == 230


async def test_read_reply_truncated_stream_is_a_connection_error():
    reader = asyncio.StreamReader()
    reader.feed_data(b"211-never closed\r\n")
    reader.feed_eof()
    with pytest.raises(ConnectionError):
        await read_reply(reader)


# -- data.parse_epsv (RFC 2428 section 3) and parse_pasv (RFC 959) ---------------------------


def test_parse_epsv():
    assert parse_epsv("Entering Extended Passive Mode (|||6446|)") == 6446
    # Any delimiter in ASCII 33-126 is allowed (RFC 2428 section 2).
    assert parse_epsv("ok (!!!2121!)") == 2121
    assert parse_epsv("ok (|||65535|)") == 65535
    for bad in [
        "no parentheses |||6446|",
        "(||1.2.3.4|6446|)",  # a network address is not allowed in the second field
        "(|1||6446|)",  # the first two fields MUST be blank
        "(|||6446)",  # missing trailing delimiter
        "(|||0|)",
        "(|||65536|)",
        "(|||port|)",
        "(|||-5|)",
        "(| ||6446|)",
        "(\x01\x01\x016446\x01)",  # delimiter outside 33-126
        "()",
    ]:
        with pytest.raises(DataError):
            parse_epsv(bad)


def test_parse_pasv():
    address = parse_pasv("Entering Passive Mode (192,168,0,7,19,137).")
    assert (address.host, address.port) == ("192.168.0.7", 19 * 256 + 137)
    # Errata 3039: zero is a valid number, so 127.0.0.1 is expressible.
    assert parse_pasv("227 Entering Passive Mode (127,0,0,1,0,21)").host == "127.0.0.1"
    # RFC 959's own worked example prints the numbers without parentheses.
    assert parse_pasv("Entering Passive Mode. 10,0,0,2,4,1").port == 1025
    for bad in ["(1,2,3,4,5)", "(256,0,0,1,0,21)", "(1,2,3,4,0,0)", "nothing here"]:
        with pytest.raises(DataError):
            parse_pasv(bad)


# -- listing.parse_mlsd_line (RFC 3659 section 7) ---------------------------------------------


def test_parse_mlsd_line():
    entry = parse_mlsd_line(
        "size=4161;lang=en-US;modify=19970214165800;create=19961001124534;"
        "type=file;x.myfact=foo,bar; report 1997.txt\r\n"
    )
    assert entry.name == "report 1997.txt"  # spaces after the first belong to the name
    assert entry.size == 4161
    assert entry.type == "file"
    assert entry.modify == datetime(1997, 2, 14, 16, 58, tzinfo=UTC)
    assert entry.create == datetime(1996, 10, 1, 12, 45, 34, tzinfo=UTC)
    assert entry.facts["x.myfact"] == "foo,bar"
    assert not entry.is_dir

    # Fact names are case-insensitive, and a directory has type=dir.
    folded = parse_mlsd_line("Type=DIR;Size=0; sub")
    assert folded.type == "dir"
    assert folded.is_dir
    assert parse_mlsd_line("type=cdir; .").is_dir
    assert parse_mlsd_line("type=pdir; ..").is_dir
    assert parse_mlsd_line("type=OS.unix=slink:/x; link").type == "os.unix=slink:/x"

    # No facts: the line starts with the single separating space.
    bare = parse_mlsd_line(" just-a-name")
    assert (bare.name, bare.facts) == ("just-a-name", {})
    assert bare.size is None
    assert bare.modify is None

    # Malformed lines are refused rather than half-parsed.
    for bad in ["nospace", "size=1 name", "size; name", "=1; name", "type=file;size=1 name"]:
        with pytest.raises(ListingError):
            parse_mlsd_line(bad)


def test_parse_time_val():
    assert parse_time_val("20210102030405") == datetime(2021, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert parse_time_val("20210102030405.25").microsecond == 250000
    assert parse_time_val("20210102030405.1234567").microsecond == 123456
    assert parse_time_val("20161231235960").second == 59  # leap second is clamped
    for bad in ["2021010203040", "20211302030405", "20210102030405.", "x" * 14]:
        with pytest.raises(ListingError):
            parse_time_val(bad)
