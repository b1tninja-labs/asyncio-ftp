"""Explicit FTP over TLS (RFC 4217) against the local server, with a test-only certificate."""

from __future__ import annotations

import pathlib
import ssl

import pytest

from asyncio_ftp import Client, FTPError, tls
from tests.fakeserver import FakeFTP, running

DATA = pathlib.Path(__file__).parent / "data"
CERT = DATA / "test-cert.pem"
KEY = DATA / "test-key.pem"


def server_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT, KEY)
    return context


def client_context() -> ssl.SSLContext:
    context = tls.default_context()
    context.load_verify_locations(CERT)
    return context


def test_default_context_verifies_and_refuses_old_tls():
    context = tls.default_context()
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


async def test_auth_tls_then_pbsz_prot_then_protected_transfer():
    payload = b"secret payload " * 5000
    server = FakeFTP(tls=server_context(), require_prot_p=True, files={"f": payload})
    async with (
        running(server),
        Client("127.0.0.1", server.port, tls=client_context(), timeout=10.0) as client,
    ):
        await client.login("alice", "secret")
        async with client.retrieve("f") as download:
            assert b"".join([c async for c in download]) == payload
        await client.store("g", b"upload")
        assert [e.name for e in await client.mlsd()] == []
    assert server.stored["g"] == b"upload"
    # The order RFC 4217 requires: AUTH, then PBSZ 0, then PROT, and only then the login.
    assert server.log[:5] == ["AUTH TLS", "PBSZ 0", "PROT P", "USER alice", "PASS secret"]


async def test_login_is_sent_only_after_the_control_connection_is_encrypted():
    server = FakeFTP(tls=server_context())
    async with (
        running(server),
        Client("127.0.0.1", server.port, tls=client_context(), timeout=10.0) as client,
    ):
        await client.login("alice", "secret")
        assert client.control.writer.get_extra_info("ssl_object") is not None


async def test_untrusted_certificate_is_rejected():
    server = FakeFTP(tls=server_context())
    async with running(server):
        client = Client("127.0.0.1", server.port, tls=tls.default_context(), timeout=10.0)
        with pytest.raises(ssl.SSLError):
            await client.connect()
        assert not any(line.startswith(("USER", "PASS")) for line in server.log)


async def test_server_without_tls_refuses_auth():
    server = FakeFTP()  # answers 502 to AUTH
    async with running(server):
        client = Client("127.0.0.1", server.port, tls=client_context(), timeout=10.0)
        with pytest.raises(FTPError):
            await client.connect()


async def test_protect_data_false_leaves_data_clear():
    server = FakeFTP(tls=server_context(), files={"f": b"clear"})
    async with (
        running(server),
        Client(
            "127.0.0.1", server.port, tls=client_context(), protect_data=False, timeout=10.0
        ) as client,
    ):
        await client.login("alice", "secret")
        async with client.retrieve("f") as download:
            assert await download.read() == b"clear"
    assert "PROT P" not in server.log
