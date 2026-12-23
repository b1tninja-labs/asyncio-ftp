"""The client against a local scripted server: control, passive modes, listings, transfers."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from asyncio_ftp import Client, FTPError, NotSupportedError, PermanentError
from tests.fakeserver import FakeFTP, running

PAYLOAD = bytes(range(256)) * 1000  # 256000 octets, every byte value


async def logged_in(server: FakeFTP, **kwargs) -> Client:
    client = Client("127.0.0.1", server.port, timeout=5.0, **kwargs)
    await client.connect()
    await client.login("alice", "secret")
    return client


async def test_connect_login_pwd_cwd_quit():
    async with running(FakeFTP()) as server:
        async with Client("127.0.0.1", server.port, timeout=5.0) as client:
            assert client.greeting is not None
            assert client.greeting.code == 220
            await client.login("alice", "secret")
            assert await client.pwd() == '/a "quoted" dir'  # quote-doubling undone
            await client.cwd("sub")
            await client.cdup()
            with pytest.raises(PermanentError) as caught:
                await client.cwd("missing")
            assert caught.value.reply.code == 550
        assert server.log[-1] == "QUIT"
        assert server.log[:2] == ["USER alice", "PASS secret"]


async def test_multiline_greeting_and_user_without_password():
    async with running(FakeFTP(multiline_greeting=True)) as server:
        async with Client("127.0.0.1", server.port, timeout=5.0) as client:
            assert client.greeting is not None
            assert client.greeting.lines == ("Welcome", "service ready")
            await client.login("guest")
        assert not any(line.startswith("PASS") for line in server.log)


async def test_failed_login_hides_password_in_error():
    async with (
        running(FakeFTP()) as server,
        Client("127.0.0.1", server.port, timeout=5.0) as client,
    ):
        with pytest.raises(FTPError) as caught:
            await client.login("alice", "wrong-password")
        assert "wrong-password" not in str(caught.value)
        assert "PASS ****" in str(caught.value)


async def test_command_injection_is_refused():
    async with running(FakeFTP()) as server:
        async with Client("127.0.0.1", server.port, timeout=5.0) as client:
            await client.login("alice", "secret")
            with pytest.raises(ValueError, match="CR or LF"):
                await client.cwd("a\r\nDELE b")
        assert not any("DELE" in line for line in server.log)


async def test_features_size_mdtm():
    server = FakeFTP(files={"f.bin": b"x" * 12})
    async with running(server):
        client = await logged_in(server)
        try:
            features = await client.features()
            assert features["REST"] == "STREAM"
            assert features["SIZE"] == ""
            assert client.feat_known
            assert await client.size("f.bin") == 12
            assert await client.mdtm("f.bin") == datetime(2021, 1, 2, 3, 4, 5, 250000, tzinfo=UTC)
            with pytest.raises(PermanentError):
                await client.size("nope")
        finally:
            await client.close()


async def test_feat_unsupported_is_not_proof_of_absence():
    server = FakeFTP(features=None, mlsd_lines=["type=file;size=3; a.txt"])
    async with running(server):
        client = await logged_in(server)
        try:
            assert await client.features() == {}
            assert not client.feat_known
            # FEAT failed, so MLSD is attempted anyway (RFC 2389 section 3.2).
            assert [e.name for e in await client.mlsd()] == ["a.txt"]
        finally:
            await client.close()


async def test_mlsd_refused_when_feat_lacks_mlst():
    server = FakeFTP(features=["SIZE"], list_lines=["-rw-r--r-- 1 u g 3 Jan 1 a.txt"])
    async with running(server):
        client = await logged_in(server)
        try:
            with pytest.raises(NotSupportedError):
                await client.mlsd()
            assert not any(line.startswith("MLSD") for line in server.log)
            assert await client.list_lines() == ["-rw-r--r-- 1 u g 3 Jan 1 a.txt"]
        finally:
            await client.close()


async def test_mlsd_listing_over_epsv():
    server = FakeFTP(
        mlsd_lines=[
            "type=cdir;modify=20200101000000; /pub",
            "type=file;size=7;modify=20200102030405; a b.txt",
            "type=dir; sub",
        ]
    )
    async with running(server):
        client = await logged_in(server)
        try:
            entries = await client.mlsd("/pub")
        finally:
            await client.close()
    assert [e.name for e in entries] == ["/pub", "a b.txt", "sub"]
    assert entries[1].size == 7
    assert entries[2].is_dir
    assert "EPSV" in server.log
    assert "PASV" not in server.log
    assert "MLSD /pub" in server.log


async def test_epsv_refused_falls_back_to_pasv_and_remembers():
    server = FakeFTP(epsv=False, files={"f": b"data"})
    async with running(server):
        client = await logged_in(server)
        try:
            for _ in range(2):
                async with client.retrieve("f") as download:
                    assert b"".join([c async for c in download]) == b"data"
        finally:
            await client.close()
    assert server.log.count("EPSV") == 1  # not retried once the server said no
    assert server.log.count("PASV") == 2


async def test_pasv_host_claim_is_ignored_by_default():
    # The server claims an address on which nothing listens; the client must connect to
    # the control connection's peer anyway, or this would hang or fail.
    server = FakeFTP(epsv=False, pasv_claim="203.0.113.9", files={"f": b"ok"})
    async with running(server):
        client = await logged_in(server)
        try:
            async with client.retrieve("f") as download:
                assert await download.read() == b"ok"
        finally:
            await client.close()


async def test_retrieve_streams_large_file_in_chunks():
    server = FakeFTP(files={"big": PAYLOAD})
    async with running(server):
        client = await logged_in(server)
        try:
            chunks = []
            async with client.retrieve("big", chunk_size=4096) as download:
                async for chunk in download:
                    assert 0 < len(chunk) <= 4096
                    chunks.append(chunk)
            assert download.final is not None
            assert download.final.code == 226
            assert b"".join(chunks) == PAYLOAD
            assert len(chunks) > 10
            # The control connection is still in step afterwards.
            assert await client.pwd()
        finally:
            await client.close()


async def test_retrieve_restart_sends_rest_before_retr():
    server = FakeFTP(files={"big": PAYLOAD})
    async with running(server):
        client = await logged_in(server)
        try:
            async with client.retrieve("big", offset=1000) as download:
                data = await download.read()
        finally:
            await client.close()
    assert data == PAYLOAD[1000:]
    assert server.log.index("REST 1000") + 1 == server.log.index("RETR big")


async def test_restart_refused_when_server_does_not_advertise_rest():
    server = FakeFTP(features=["MLST size*;"], files={"f": b"abc"})
    async with running(server):
        client = await logged_in(server)
        try:
            with pytest.raises(NotSupportedError):
                async with client.retrieve("f", offset=1):
                    pass
            assert not any(line.startswith("REST") for line in server.log)
            assert await client.pwd()  # the data setup was abandoned cleanly
        finally:
            await client.close()


async def test_retrieve_missing_file_raises_and_connection_survives():
    server = FakeFTP()
    async with running(server):
        client = await logged_in(server)
        try:
            with pytest.raises(PermanentError):
                async with client.retrieve("nope"):
                    pass
            assert await client.pwd()
        finally:
            await client.close()


async def test_retrieve_abandoned_early_keeps_control_in_step():
    server = FakeFTP(files={"big": PAYLOAD})
    async with running(server):
        client = await logged_in(server)
        try:
            async with client.retrieve("big", chunk_size=10) as download:
                assert len(await download.read(10)) == 10
            assert await client.pwd()
        finally:
            await client.close()


async def test_store_bytes_and_async_stream_and_restart():
    server = FakeFTP()
    async with running(server):
        client = await logged_in(server)
        try:
            reply = await client.store("one", PAYLOAD)
            assert reply.code == 226

            async def source():
                for start in range(0, len(PAYLOAD), 50000):
                    yield PAYLOAD[start : start + 50000]

            await client.store("two", source())
            await client.store("three", [b"ab", b"cd"], offset=4)
            assert await client.pwd()
        finally:
            await client.close()
    assert server.stored["one"] == PAYLOAD
    assert server.stored["two"] == PAYLOAD
    assert server.stored["three"] == b"abcd"
    assert server.stor_offsets["three"] == 4
    assert server.log.index("REST 4") + 1 == server.log.index("STOR three")


async def test_operations_serialise_on_one_control_connection():
    server = FakeFTP(files={"big": PAYLOAD})
    async with running(server):
        client = await logged_in(server)
        try:
            async with client.retrieve("big") as download:
                other = asyncio.ensure_future(client.pwd())
                await asyncio.sleep(0.05)
                assert not other.done()  # waits for the download to release the lock
                data = await download.read()
            assert data == PAYLOAD
            assert await asyncio.wait_for(other, 5)
        finally:
            await client.close()


async def test_connect_refused_greeting_is_an_error():
    async def refuse(reader, writer):
        writer.write(b"421 go away\r\n")
        await writer.drain()
        writer.close()

    listener = await asyncio.start_server(refuse, "127.0.0.1", 0)
    port = listener.sockets[0].getsockname()[1]
    try:
        client = Client("127.0.0.1", port, timeout=5.0)
        with pytest.raises(FTPError) as caught:
            await client.connect()
        assert caught.value.reply.code == 421
    finally:
        listener.close()
        await listener.wait_closed()
