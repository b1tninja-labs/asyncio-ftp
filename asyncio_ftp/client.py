"""The client: one control connection, one operation at a time.

FTP has a single control connection, so every public coroutine holds a lock for the whole
operation, including the life of a streamed download. Two tasks may share a ``Client``; they
take turns.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from collections.abc import AsyncIterable, AsyncIterator, Iterable
from datetime import datetime
from types import TracebackType
from typing import Self

from . import tls as tls_module
from .control import Control, FTPError, error_for, parse_features
from .data import open_data_connection, parse_epsv, parse_pasv, start_data_tls
from .listing import MlsdEntry, parse_mlsd_line, parse_time_val
from .reply import Reply, ReplyError, decode_line

__all__ = [
    "Client",
    "Download",
    "NotSupportedError",
]

CHUNK = 65536
# How many 120 delay notices a greeting may repeat before the client gives up on a 220.
MAX_DELAY_NOTICES = 8


class NotSupportedError(Exception):
    """The server's FEAT reply says it does not offer the requested extension."""


def _pathname(reply: Reply) -> str:
    """The quoted pathname of a 257 reply, with the quote-doubling convention undone (RFC 959)."""
    text = reply.lines[0]
    if not text.startswith('"'):
        raise FTPError(reply, "PWD")
    out: list[str] = []
    i = 1
    while i < len(text):
        if text[i] == '"':
            if text[i + 1 : i + 2] == '"':
                out.append('"')
                i += 2
                continue
            return "".join(out)
        out.append(text[i])
        i += 1
    raise FTPError(reply, "PWD")


class Client:
    """An FTP or explicit FTPS client.

    ``tls`` is a context to enable explicit TLS (``AUTH TLS``, RFC 4217) before login; use
    ``asyncio_ftp.tls.default_context()`` for a verifying one. With TLS on, ``protect_data``
    sends ``PBSZ 0`` and ``PROT P`` so data connections are protected as well.

    The data connection goes to the address of the control connection, not to the address a
    PASV reply names, unless ``trust_pasv_host`` is set: a server that names another host is
    either behind NAT or trying to make the client connect elsewhere.
    """

    def __init__(
        self,
        host: str,
        port: int = 21,
        *,
        tls: ssl.SSLContext | None = None,
        protect_data: bool = True,
        timeout: float = 30.0,
        prefer_epsv: bool = True,
        trust_pasv_host: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.prefer_epsv = prefer_epsv
        self.trust_pasv_host = trust_pasv_host
        self._tls = tls
        self._protect_data = protect_data
        self._control: Control | None = None
        self._lock = asyncio.Lock()
        self._owner: asyncio.Task[object] | None = None
        self.greeting: Reply | None = None
        self._reset_session()

    def _reset_session(self) -> None:
        """Forget everything learned on a previous control connection."""
        self._features: dict[str, str] | None = None
        self._feat_known = False
        self._epsv_refused = False
        self._type = ""
        self._data_context: ssl.SSLContext | None = None

    # -- the one-operation-at-a-time lock ---------------------------------------------------

    async def _acquire(self) -> None:
        task = asyncio.current_task()
        if task is not None and self._owner is task:
            raise RuntimeError(
                "a Client method was called while this task has a transfer open on the same "
                "client; finish or leave the retrieve() block first"
            )
        await self._lock.acquire()
        self._owner = task

    def _release(self) -> None:
        self._owner = None
        self._lock.release()

    @contextlib.asynccontextmanager
    async def _exclusive(self) -> AsyncIterator[None]:
        await self._acquire()
        try:
            yield
        finally:
            self._release()

    # -- lifecycle -------------------------------------------------------------------------

    async def __aenter__(self) -> Self:
        await self.connect()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    @property
    def control(self) -> Control:
        if self._control is None:
            raise RuntimeError("the client is not connected")
        if self._control.dead:
            raise RuntimeError(
                "the control connection was dropped after an error; call connect() again"
            )
        return self._control

    async def connect(self) -> Reply:
        """Open the control connection, read the 220 greeting, and secure it if asked."""
        async with self._exclusive():
            if self._control is not None and not self._control.dead:
                raise RuntimeError("the client is already connected")
            # A new connection starts with the server's defaults: TYPE, FEAT and the TLS state
            # learned on the old one say nothing about it.
            self._control = None
            self._reset_session()
            control, greeting = await Control.open(self.host, self.port, timeout=self.timeout)
            try:
                # RFC 959 section 5.2: a 120 delay notice is followed by the 220 when ready.
                for _ in range(MAX_DELAY_NOTICES):
                    if greeting.code != 120:
                        break
                    greeting = await control.read()
                if greeting.code != 220:
                    raise error_for(greeting)
            except BaseException:
                control.abort()
                raise
            self._control = control
            self.greeting = greeting
            try:
                if self._tls is not None:
                    await self._secure()
            except BaseException:
                self._drop()
                raise
            return greeting

    async def _secure(self) -> None:
        """AUTH TLS, upgrade in place, then PBSZ 0 and PROT P (RFC 4217 sections 8 and 9)."""
        context = self._tls
        if context is None:
            raise RuntimeError("no TLS context")
        await self.control.expect(tls_module.AUTH_TLS, (234,))
        await self.control.start_tls(context, self.host)
        # Features advertised before the upgrade are not trusted after it (RFC 4217 section 4).
        self._features = None
        self._feat_known = False
        if self._protect_data:
            await self.control.expect(tls_module.PBSZ, (200,))
            await self.control.expect(tls_module.PROT_PRIVATE, (200,))
            self._data_context = context

    def _drop(self) -> None:
        if self._control is not None:
            self._control.abort()
        self._control = None

    async def close(self) -> None:
        """Say QUIT where possible, then close; the socket is closed whatever the server answers."""
        # Take the lock first, so a close() that races a connect() waits for it and closes
        # what it opened, rather than seeing no connection yet and returning.
        async with self._exclusive():
            control = self._control
            if control is None:
                return
            self._control = None
            try:
                if not control.dead:
                    # A bad or missing reply to QUIT is not worth failing a close for.
                    with contextlib.suppress(Exception):
                        await control.expect("QUIT", (221,))
            finally:
                await control.close()

    # -- commands --------------------------------------------------------------------------

    async def login(self, user: str = "anonymous", password: str | None = None) -> Reply:
        """USER then PASS; the default is anonymous login. A 332 account request raises ``FTPError``."""
        if password is None:
            password = "anonymous@"  # noqa: S105
        async with self._exclusive():
            reply = await self.control.expect(f"USER {user}", (230, 331))
            if reply.code == 331:
                reply = await self.control.expect(f"PASS {password}", (230,))
            return reply

    async def features(self) -> dict[str, str]:
        """The FEAT listing as ``{LABEL: parameters}``; empty if the server does not answer FEAT.

        An error reply is not proof an extension is missing (RFC 2389 section 3.2), so
        ``feat_known`` stays false and callers fall back to trying the command.
        """
        async with self._exclusive():
            return await self._load_features()

    async def _load_features(self) -> dict[str, str]:
        if self._features is not None:
            return self._features
        reply = await self.control.command("FEAT")
        if reply.code == 211:
            self._features = parse_features(reply)
            self._feat_known = True
        elif reply.code in (500, 502):
            self._features = {}
            self._feat_known = False
        else:
            raise error_for(reply, "FEAT")
        return self._features

    @property
    def feat_known(self) -> bool:
        """True once a server has answered FEAT with a 211 reply."""
        return self._feat_known

    async def pwd(self) -> str:
        async with self._exclusive():
            return _pathname(await self.control.expect("PWD", (257,)))

    async def cwd(self, path: str) -> None:
        async with self._exclusive():
            await self.control.expect(f"CWD {path}", (250,))

    async def cdup(self) -> None:
        """CDUP. 250 is the code RFC 959 errata 4869 gives; 200 is accepted from older servers."""
        async with self._exclusive():
            await self.control.expect("CDUP", (200, 250))

    async def size(self, path: str) -> int:
        """SIZE in image type, so the number is the octets a transfer would send (RFC 3659)."""
        async with self._exclusive():
            await self._set_type("I")
            reply = await self.control.expect(f"SIZE {path}", (213,))
            text = reply.lines[0].strip()
            if not (text.isascii() and text.isdigit()):
                raise FTPError(reply, "SIZE")
            return int(text)

    async def mdtm(self, path: str) -> datetime:
        """Last modification time as an aware UTC datetime (RFC 3659 section 3)."""
        async with self._exclusive():
            reply = await self.control.expect(f"MDTM {path}", (213,))
            return parse_time_val(reply.lines[0].strip())

    async def _set_type(self, code: str) -> None:
        if self._type != code:
            await self.control.expect(f"TYPE {code}", (200,))
            self._type = code

    # -- data connections ------------------------------------------------------------------

    async def _passive_address(self) -> tuple[str, int]:
        control = self.control
        if self.prefer_epsv and not self._epsv_refused:
            reply = await control.command("EPSV")
            if reply.code == 229:
                return control.peer_host, parse_epsv(reply.text)
            if reply.code not in (500, 501, 502, 522):
                raise error_for(reply, "EPSV")
            self._epsv_refused = True
        reply = await control.expect("PASV", (227,))
        address = parse_pasv(reply.text)
        return (address.host if self.trust_pasv_host else control.peer_host), address.port

    async def _begin(
        self, command: str, offset: int = 0
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        """Passive setup, optional REST, then the transfer command up to its 1yz reply.

        REST goes last before the transfer command (RFC 3659 section 5.3).
        """
        control = self.control
        host, port = await self._passive_address()
        started = False
        reader, writer = await open_data_connection(host, port, timeout=self.timeout)
        try:
            if offset:
                await self._load_features()
                if self._feat_known and "REST" not in self._features_or_empty():
                    raise NotSupportedError("server did not advertise REST STREAM")
                await control.expect(f"REST {offset}", (350,))
            reply = await control.command(command)
            started = reply.preliminary
            if not started:
                raise error_for(reply, command)
            # The handshake follows the 150 reply, not the connect (RFC 4217 section 12.7).
            if self._data_context is not None:
                await start_data_tls(
                    reader, writer, self._data_context, self.host, timeout=self.timeout
                )
        except BaseException:
            # The reply that follows the transfer is no longer in step, so drop the control
            # connection too if the transfer had started; a refused command (no 1yz) leaves it.
            writer.transport.abort()
            if started:
                self._drop()
            raise
        return reader, writer

    def _features_or_empty(self) -> dict[str, str]:
        return self._features or {}

    async def _complete(self, writer: asyncio.StreamWriter) -> Reply:
        """Close the data connection and read the transfer's final reply.

        Cancellation or a transport failure here leaves that reply unread, so the data socket is
        aborted and the control connection dropped; an error reply leaves both in step.
        """
        try:
            await self._close_data(writer)
            return await self._finish()
        except FTPError:
            raise
        except BaseException:
            writer.transport.abort()
            self._drop()
            raise

    async def _finish(self) -> Reply:
        reply = await self.control.read()
        if not reply.completion:
            raise error_for(reply)
        return reply

    async def _close_data(self, writer: asyncio.StreamWriter) -> None:
        """Close a data connection cleanly, but never wait on it longer than the timeout."""
        writer.close()
        try:
            async with asyncio.timeout(self.timeout):
                await writer.wait_closed()
        except (OSError, ssl.SSLError):
            pass
        except TimeoutError:
            writer.transport.abort()

    async def _write(self, writer: asyncio.StreamWriter, chunk: bytes) -> None:
        writer.write(chunk)
        async with asyncio.timeout(self.timeout):
            await writer.drain()

    # -- listings --------------------------------------------------------------------------

    async def _read_lines(self, command: str) -> list[str]:
        reader, writer = await self._begin(command)
        try:
            data = await asyncio.wait_for(reader.read(-1), self.timeout)
        except BaseException:
            writer.transport.abort()
            self._drop()
            raise
        await self._complete(writer)
        lines = [decode_line(raw.rstrip(b"\r")) for raw in data.split(b"\n")]
        return [line for line in lines if line]

    async def mlsd(self, path: str | None = None) -> list[MlsdEntry]:
        """List a directory with MLSD (RFC 3659 section 7).

        If FEAT was answered and does not list MLST, raises ``NotSupportedError`` without
        sending MLSD. If FEAT failed, MLSD is tried anyway, as RFC 2389 section 3.2 advises.
        """
        async with self._exclusive():
            await self._load_features()
            if self._feat_known and "MLST" not in self._features_or_empty():
                raise NotSupportedError("server did not advertise MLST")
            command = f"MLSD {path}" if path else "MLSD"
            return [parse_mlsd_line(line) for line in await self._read_lines(command)]

    async def list_lines(self, path: str | None = None) -> list[str]:
        """LIST output, one string per line. Its format is not defined, so it is not parsed."""
        async with self._exclusive():
            return await self._read_lines(f"LIST {path}" if path else "LIST")

    # -- transfers -------------------------------------------------------------------------

    def retrieve(self, path: str, *, offset: int = 0, chunk_size: int = CHUNK) -> Download:
        """Stream a file with RETR; ``offset`` restarts it with REST (RFC 3659 section 5).

        Use as ``async with client.retrieve(p) as d: async for chunk in d: ...``.
        """
        if offset < 0:
            raise ValueError("offset may not be negative")
        return Download(self, path, offset, chunk_size)

    async def store(
        self,
        path: str,
        source: bytes | AsyncIterable[bytes] | Iterable[bytes],
        *,
        offset: int = 0,
    ) -> Reply:
        """Upload with STOR from bytes or an (async) iterable of chunks; ``offset`` is REST.

        If the source raises, the transfer times out or the task is cancelled, the data
        connection is aborted without a clean close and the control connection is dropped (call
        ``connect()`` again). The server decides what to do with the part it received; many keep
        a partial file, which the caller must remove or resume.
        """
        if offset < 0:
            raise ValueError("offset may not be negative")
        async with self._exclusive():
            await self._set_type("I")
            reader, writer = await self._begin(f"STOR {path}", offset)
            del reader
            try:
                if isinstance(source, bytes | bytearray | memoryview):
                    await self._write(writer, bytes(source))
                elif isinstance(source, AsyncIterable):
                    async for chunk in source:
                        await self._write(writer, chunk)
                else:
                    for chunk in source:
                        await self._write(writer, chunk)
            except BaseException:
                # Abort rather than close: a clean close (FIN, or a TLS close_notify) tells the
                # server the file is complete. The server may still keep what it received.
                writer.transport.abort()
                self._drop()
                raise
            return await self._complete(writer)


class Download:
    """An open RETR. Holds the client's lock from ``__aenter__`` to ``__aexit__``."""

    def __init__(self, client: Client, path: str, offset: int, chunk_size: int) -> None:
        self._client = client
        self._path = path
        self._offset = offset
        self._chunk_size = chunk_size
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._eof = False
        #: Octets handed to the caller so far.
        self.received = 0
        self.final: Reply | None = None

    async def __aenter__(self) -> Self:
        client = self._client
        await client._acquire()
        try:
            await client._set_type("I")
            self._reader, self._writer = await client._begin(f"RETR {self._path}", self._offset)
        except BaseException:
            client._release()
            raise
        return self

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self

    async def __anext__(self) -> bytes:
        chunk = await self.read(self._chunk_size)
        if not chunk:
            raise StopAsyncIteration
        return chunk

    async def read(self, size: int = -1) -> bytes:
        """Read up to ``size`` bytes (all, if negative); empty bytes means end of file.

        With a protected data channel, a connection cut without a TLS close_notify looks like a
        clean end to asyncio, so a truncated file cannot be told from a whole one by this
        library; compare ``received`` with ``Client.size`` where the length matters.
        """
        if self._reader is None:
            raise RuntimeError("the download is not open")
        if self._eof:
            return b""
        client = self._client
        try:
            data = await asyncio.wait_for(self._reader.read(size), client.timeout)
        except BaseException:
            client._drop()
            raise
        if size < 0 or not data:
            self._eof = True
        self.received += len(data)
        return data

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        client = self._client
        try:
            if exc_type is not None:
                if self._writer is not None:
                    self._writer.transport.abort()
                client._drop()
            elif client._control is not None and not client._control.dead:
                if not self._eof and await self._at_end():
                    # The caller read exactly the length of the file and never asked for the
                    # empty read: the transfer is complete, so its reply is checked like any.
                    self._eof = True
                if self._eof and self._writer is not None:
                    self.final = await client._complete(self._writer)
                else:
                    if self._writer is not None:
                        await client._close_data(self._writer)
                    # Stopped early: the server owes a reply, usually 426 or 226; read it
                    # so the control connection stays in step, and do not treat it as an error.
                    try:
                        await client.control.read()
                    except (OSError, TimeoutError, ReplyError):
                        client._drop()
            elif self._writer is not None:
                self._writer.transport.abort()
        except FTPError:
            raise
        except BaseException:
            # Cancelled between the data close and the final reply: nothing is in step.
            if self._writer is not None:
                self._writer.transport.abort()
            client._drop()
            raise
        finally:
            client._release()

    async def _at_end(self) -> bool:
        """True if the data connection has nothing more to send (a one octet probe sees EOF)."""
        if self._reader is None:
            return False
        try:
            async with asyncio.timeout(self._client.timeout):
                return not await self._reader.read(1)
        except (OSError, TimeoutError):
            return False
