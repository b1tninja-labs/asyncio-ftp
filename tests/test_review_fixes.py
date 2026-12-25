"""Regression tests for the faults an independent review found in the first client.

Each test names the fault in its docstring. They run against the local scripted server, plus a
few one-off servers where the fault needs a reply the scripted one does not give.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
import time
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest

from asyncio_ftp import Client, PermanentError
from asyncio_ftp.cli import main, printable
from asyncio_ftp.data import DataError, start_data_tls
from asyncio_ftp.reply import ReplyError
from tests.fakeserver import FakeFTP, running
from tests.test_tls import client_context, server_context


@contextlib.asynccontextmanager
async def one_off(handler: Callable[[str, str, asyncio.StreamWriter], Awaitable[None]]):
    """A server that answers 220, then calls ``handler(verb, arg, writer)`` for each command."""

    async def session(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"220 hi\r\n")
        try:
            while line := await reader.readline():
                verb, _, arg = line.decode().rstrip("\r\n").partition(" ")
                await handler(verb, arg, writer)
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(session, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()


async def slow_size(verb: str, arg: str, writer: asyncio.StreamWriter) -> None:
    if verb == "SIZE" and arg == "slow":
        await asyncio.sleep(0.6)
        writer.write(b"213 111\r\n")
    elif verb == "SIZE":
        writer.write(b"213 999\r\n")
    else:
        writer.write(b"200 ok\r\n")


# -- 1: the data TLS handshake follows the 150 reply -----------------------------------------


async def test_data_tls_handshake_follows_the_150_reply():
    """RFC 4217 section 12.7: connect, send the command, read 150, then negotiate."""
    server = FakeFTP(tls=server_context(), require_prot_p=True, files={"f": b"x" * 100})
    async with (
        running(server),
        Client("127.0.0.1", server.port, tls=client_context(), timeout=3.0) as client,
    ):
        await client.login("alice", "secret")
        await client.list_lines()
        async with client.retrieve("f") as download:
            assert await download.read() == b"x" * 100
        await client.store("g", b"up")
    assert server.events == ["data tls after 150"] * 3
    assert server.stored["g"] == b"up"


async def test_protected_download_works_when_server_sends_at_once_under_tls12():
    """TLS 1.2 can decrypt the first record before the handshake returns; that is not injection."""
    server_ctx = server_context()
    server_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    client_ctx = client_context()
    client_ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    server = FakeFTP(tls=server_ctx, require_prot_p=True, files={"f": b"x" * 100})
    async with (
        running(server),
        Client("127.0.0.1", server.port, tls=client_ctx, timeout=3.0) as client,
    ):
        await client.login("alice", "secret")
        for _ in range(20):
            async with client.retrieve("f") as download:
                assert await download.read() == b"x" * 100


# -- 2: clear text behind the 234 reply -------------------------------------------------------


async def test_clear_text_after_the_auth_reply_is_refused():
    """Bytes buffered behind 234 must not be read later as protected replies."""
    server = FakeFTP(tls=server_context(), inject_after_auth=b"200 INJECTED\r\n")
    async with running(server):
        client = Client("127.0.0.1", server.port, tls=client_context(), timeout=3.0)
        with pytest.raises((ReplyError, ssl.SSLError)):
            await client.connect()
        assert client._control is None
    assert "PBSZ 0" not in server.log


# -- 3: a failed read poisons the connection --------------------------------------------------


async def test_timeout_drops_the_connection_instead_of_answering_with_a_stale_reply():
    """After a timeout the next reply read would be the late one; it must not be used."""
    async with one_off(slow_size) as port:
        client = Client("127.0.0.1", port, timeout=0.2)
        await client.connect()
        with pytest.raises(TimeoutError):
            await client.size("slow")
        with pytest.raises(RuntimeError, match="dropped"):
            await client.size("other")
        await client.close()


async def test_cancellation_drops_the_connection():
    async with one_off(slow_size) as port:
        client = Client("127.0.0.1", port, timeout=5.0)
        await client.connect()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(client.size("slow"), 0.2)
        with pytest.raises(RuntimeError, match="dropped"):
            await client.size("other")
        await client.close()


async def test_overlong_reply_line_drops_the_connection():
    async def huge(verb: str, arg: str, writer: asyncio.StreamWriter) -> None:
        writer.write(b"213 " + b"1" * 200_000 + b"\r\n" if verb == "SIZE" else b"200 ok\r\n")

    async with one_off(huge) as port:
        client = Client("127.0.0.1", port, timeout=3.0)
        await client.connect()
        with pytest.raises(ReplyError):
            await client.size("f")
        with pytest.raises(RuntimeError, match="dropped"):
            await client.pwd()
        await client.close()


# -- 4: nothing learned on one connection carries to the next ---------------------------------


async def test_reconnect_resends_type_and_forgets_features():
    server = FakeFTP(files={"f": b"abc"})
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        await client.login("guest")
        await client.size("f")
        await client.mlsd()
        client.control.abort()
        await client.connect()
        await client.login("guest")
        assert not client.feat_known
        await client.size("f")
        await client.mlsd()
        await client.close()
    assert server.log.count("TYPE I") == 2
    assert server.log.count("FEAT") == 2


# -- 5: a failed upload is not a finished one -------------------------------------------------


class _Spy:
    def __init__(self, target: object, calls: list[str]) -> None:
        self._target = target
        self._calls = calls

    def __getattr__(self, name: str) -> object:
        return getattr(self._target, name)

    def close(self) -> None:
        self._calls.append("close")
        self._target.close()  # type: ignore[attr-defined]

    @property
    def transport(self) -> _Spy:
        return _Spy(self._target.transport, self._calls)  # type: ignore[attr-defined]

    def abort(self) -> None:
        self._calls.append("abort")
        self._target.abort()  # type: ignore[attr-defined]


async def test_failed_upload_aborts_the_data_connection_without_a_clean_close(monkeypatch):
    from asyncio_ftp import client as client_module

    calls: list[str] = []
    real = client_module.open_data_connection

    async def spied(*args, **kwargs):
        reader, writer = await real(*args, **kwargs)
        return reader, _Spy(writer, calls)

    monkeypatch.setattr(client_module, "open_data_connection", spied)

    async def source() -> AsyncIterator[bytes]:
        yield b"partial"
        raise OSError("disk read failed")

    server = FakeFTP()
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        await client.login("guest")
        with pytest.raises(OSError, match="disk read failed"):
            await client.store("f", source())
        assert client._control is None
    assert calls == ["abort"]


# -- 6: a stalled peer cannot hang an upload --------------------------------------------------


async def test_stalled_upload_times_out():
    async def endless() -> AsyncIterator[bytes]:
        for _ in range(256):
            yield b"\0" * (1 << 20)

    server = FakeFTP(stall_stor=True)
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=0.5)
        await client.connect()
        await client.login("guest")
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(client.store("f", endless()), 20)
        # The client's own 0.5 s timeout fired, not the 20 s guard around the call.
        assert time.monotonic() - started < 5
        assert client._control is None


# -- 7: what a TLS download can and cannot tell -----------------------------------------------


async def test_download_counts_the_octets_it_returned():
    server = FakeFTP(files={"f": b"x" * 1234})
    async with running(server), Client("127.0.0.1", server.port, timeout=3.0) as client:
        await client.login("guest")
        async with client.retrieve("f", chunk_size=100) as download:
            async for _ in download:
                pass
        assert download.received == 1234
        assert download.final is not None
        assert await client.size("f") == download.received


# -- 8: terminal escapes in names -------------------------------------------------------------


def test_printable_escapes_controls_and_surrogates():
    assert printable("a\x1b[2Jb\x85c\nd\u202ee") == "a\\x1b[2Jb\\x85c\\x0ad\\u202ee"
    assert printable("caf\udce9") == "caf\\udce9"
    assert printable("caf\u00e9") == "caf\u00e9"


async def test_ls_does_not_print_escape_sequences(capsys):
    server = FakeFTP(mlsd_lines=["type=file;size=1; evil\x1b]0;owned\x07\x9b2Jname"])
    async with running(server):
        code = await asyncio.to_thread(main, ["ls", f"ftp://guest@127.0.0.1:{server.port}/"])
    out = capsys.readouterr().out
    assert code == 0
    assert "\x1b" not in out
    assert "\x07" not in out
    assert "\x9b" not in out
    assert "evil\\x1b]0;owned\\x07\\x9b2Jname" in out


# -- 9: names that are not UTF-8 come back byte for byte --------------------------------------


async def test_non_utf8_name_round_trips():
    server = FakeFTP()
    async with running(server), Client("127.0.0.1", server.port, timeout=3.0) as client:
        await client.login("guest")
        await client.cwd("caf\udce9")
    assert "CWD caf\udce9" in server.log


# -- 10: a bad QUIT reply still closes the socket ---------------------------------------------


async def test_close_survives_a_malformed_quit_reply():
    server = FakeFTP(quit_reply="this is not a reply")
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        control = client.control
        await client.close()
        assert client._control is None
        assert control.writer.is_closing()


# -- 11: a 120 delay notice before the 220 ----------------------------------------------------


async def test_greeting_120_then_220_connects():
    server = FakeFTP(delay_notice=True)
    async with running(server), Client("127.0.0.1", server.port, timeout=3.0) as client:
        assert client.greeting is not None
        assert client.greeting.code == 220


# -- 12: a sized read that stops at the end must still see the final reply --------------------


async def test_final_error_after_exact_sized_reads_is_not_swallowed():
    server = FakeFTP(files={"f": b"0123456789"}, final_reply="550 read error on disk")
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        await client.login("guest")
        with pytest.raises(PermanentError):
            async with client.retrieve("f") as download:
                assert await download.read(10) == b"0123456789"
        await client.close()


async def test_abandoning_a_download_early_is_not_an_error():
    server = FakeFTP(files={"f": b"x" * 500_000})
    async with running(server), Client("127.0.0.1", server.port, timeout=3.0) as client:
        await client.login("guest")
        async with client.retrieve("f") as download:
            assert await download.read(10) == b"x" * 10
        assert await client.size("f") == 500_000


# -- 13: a client call inside an open download ------------------------------------------------


async def test_client_call_inside_retrieve_raises_instead_of_deadlocking():
    server = FakeFTP(files={"f": b"abc"})
    async with running(server), Client("127.0.0.1", server.port, timeout=3.0) as client:
        await client.login("guest")
        async with client.retrieve("f") as download:
            with pytest.raises(RuntimeError, match="transfer open"):
                await asyncio.wait_for(client.size("f"), 2)
            assert await download.read() == b"abc"
        assert await client.size("f") == 3


# -- review round 2: cancellation while finishing a transfer, and close() racing connect() -----


async def test_cancel_while_finishing_a_download_drops_the_connection():
    server = FakeFTP(files={"f": b"01234"}, data_hold=0.5)
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=5.0)
        await client.connect()
        await client.login("guest")

        async def read_exactly_then_leave() -> None:
            async with client.retrieve("f") as download:
                assert await download.read(5) == b"01234"

        task = asyncio.create_task(read_exactly_then_leave())
        await asyncio.sleep(0.2)  # the exit is now waiting for the data connection to end
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client._control is None
        with pytest.raises(RuntimeError):
            await client.pwd()
        await client.close()


async def test_close_waits_for_a_connect_in_progress():
    server = FakeFTP(delay_notice=True)
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        connecting = asyncio.create_task(client.connect())
        await asyncio.sleep(0)
        await client.close()
        await connecting
        assert client._control is None


# -- stronger checks for rows the mutation audit found weak ------------------------------------


async def test_close_closes_the_socket_after_an_error_reply_to_quit():
    server = FakeFTP(quit_reply="500 no")
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        control = client.control
        await client.close()
        assert not control.dead  # not a framing error: only close() can have closed it
        assert control.writer.is_closing()


async def test_early_abandon_ignores_the_owed_reply_whatever_its_code():
    server = FakeFTP(files={"f": b"x" * 500_000}, final_reply="426 transfer aborted")
    async with running(server), Client("127.0.0.1", server.port, timeout=3.0) as client:
        await client.login("guest")
        async with client.retrieve("f") as download:
            assert await download.read(10) == b"x" * 10
        assert download.final is None
        assert await client.size("f") == 500_000


async def test_dead_control_refuses_reads_and_writes():
    server = FakeFTP()
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        control = client.control
        control.abort()
        with pytest.raises(ConnectionError):
            await control.read()
        with pytest.raises(ConnectionError):
            await control.send("NOOP")


async def test_data_tls_refuses_clear_text_buffered_before_the_handshake():
    reader = asyncio.StreamReader()
    reader.feed_data(b"226 forged\r\n")
    with pytest.raises(DataError):
        await start_data_tls(reader, None, client_context(), "localhost")


async def test_ls_list_fallback_escapes_control_characters(capsys):
    server = FakeFTP(features=["SIZE"], list_lines=["-rw-r--r-- 1 u g 3 Jan 1 a\x1b[2Jb"])
    async with running(server):
        code = await asyncio.to_thread(main, ["ls", f"ftp://guest@127.0.0.1:{server.port}/"])
    out = capsys.readouterr().out
    assert code == 0
    assert "\x1b" not in out
    assert "a\\x1b[2Jb" in out


async def test_reconnect_retries_epsv_and_forgets_the_protected_data_context():
    server = FakeFTP(epsv=False)
    async with running(server):
        client = Client("127.0.0.1", server.port, timeout=3.0)
        await client.connect()
        await client.login("guest")
        await client.mlsd()
        client.control.abort()
        await client.connect()
        await client.login("guest")
        await client.mlsd()
        await client.close()
    assert server.log.count("EPSV") == 2
