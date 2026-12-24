"""the control connection and command sequencing (RFC 959, RFC 2389).

``Control`` owns the socket: it sends one command line and reads one complete reply, and it
can upgrade the same connection to TLS in place (RFC 4217 section 8). It knows nothing about
which commands exist; ``Client`` sequences them.
"""

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Iterable

from .reply import Reply, ReplyError, encode_line, read_reply, reader_buffered

__all__ = [
    "Control",
    "FTPError",
    "PermanentError",
    "TransientError",
    "parse_features",
]


class FTPError(Exception):
    """The server answered a command with a reply the caller did not expect."""

    def __init__(self, reply: Reply, command: str | None = None) -> None:
        self.reply = reply
        self.command = command
        # Never echo a PASS argument into a message that may reach a log.
        shown = "PASS ****" if command and command.upper().startswith("PASS") else command
        super().__init__(f"{reply.code} {reply.lines[0]}" + (f" (to {shown})" if shown else ""))


class TransientError(FTPError):
    """A 4yz reply: temporary, the command may be tried again (RFC 959 section 4.2)."""


class PermanentError(FTPError):
    """A 5yz reply: the command failed and repeating it will not help."""


def error_for(reply: Reply, command: str | None = None) -> FTPError:
    if reply.transient:
        return TransientError(reply, command)
    if reply.permanent:
        return PermanentError(reply, command)
    return FTPError(reply, command)


def parse_features(reply: Reply) -> dict[str, str]:
    """Turn a 211 FEAT reply into ``{LABEL: parameters}`` (RFC 2389 section 3.2).

    The no-features reply is one line and yields an empty mapping. In a feature listing, the
    first and last lines are free text and each line between is one space and a feature. Labels
    are upper-cased; parameters are kept as sent.
    """
    features: dict[str, str] = {}
    if not reply.multiline:
        return features
    for line in reply.lines[1:-1]:
        entry = line[1:] if line.startswith(" ") else line
        label, _, params = entry.partition(" ")
        if label:
            features[label.upper()] = params
    return features


class Control:
    """One FTP control connection."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        host: str,
        timeout: float,
    ) -> None:
        self.reader = reader
        self.writer = writer
        self.host = host
        self.timeout = timeout
        # Set once the connection has been aborted. After a timeout, a cancellation or a
        # malformed reply the stream may be one reply behind, so it is never reused.
        self.dead = False

    @classmethod
    async def open(
        cls, host: str, port: int = 21, *, timeout: float = 30.0
    ) -> tuple[Control, Reply]:
        """Connect and read the greeting (RFC 959: the server sends 220 when ready)."""
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(host, port)
        control = cls(reader, writer, host, timeout)
        return control, await control.read()

    @property
    def peer_host(self) -> str:
        """The address of the server as the socket sees it."""
        peer = self.writer.get_extra_info("peername")
        return str(peer[0]) if peer else self.host

    async def read(self) -> Reply:
        """Read one reply. Any failure, a timeout or cancellation included, aborts the connection."""
        if self.dead:
            raise ConnectionError("the control connection was aborted")
        try:
            async with asyncio.timeout(self.timeout):
                return await read_reply(self.reader)
        except BaseException:
            self.abort()
            raise

    async def send(self, command: str) -> None:
        if "\r" in command or "\n" in command:
            raise ValueError("a command line may not contain CR or LF")
        data = encode_line(command) + b"\r\n"
        if self.dead:
            raise ConnectionError("the control connection was aborted")
        try:
            self.writer.write(data)
            async with asyncio.timeout(self.timeout):
                await self.writer.drain()
        except BaseException:
            self.abort()
            raise

    async def command(self, command: str) -> Reply:
        """Send one command and return its first reply."""
        await self.send(command)
        return await self.read()

    async def expect(self, command: str, codes: Iterable[int]) -> Reply:
        """Send a command; return the reply if its code is wanted, else raise ``FTPError``."""
        reply = await self.command(command)
        if reply.code not in tuple(codes):
            raise error_for(reply, command)
        return reply

    async def start_tls(self, context: ssl.SSLContext, server_hostname: str | None = None) -> None:
        """Upgrade this connection to TLS in place, after a 234 reply to AUTH (RFC 4217)."""
        # A server that sent more after its 234 reply, or an attacker on the path, could leave
        # clear text in the buffer; it would be read after the handshake as if it were protected.
        if reader_buffered(self.reader):
            self.abort()
            raise ReplyError("data followed the AUTH reply before the TLS handshake")
        try:
            async with asyncio.timeout(self.timeout):
                await self.writer.start_tls(context, server_hostname=server_hostname or self.host)
        except BaseException:
            self.abort()
            raise
        if reader_buffered(self.reader):
            self.abort()
            raise ReplyError("clear text was received during the TLS handshake")

    def abort(self) -> None:
        """Drop the connection at once: no close_notify, no waiting, buffered output discarded."""
        self.dead = True
        self.writer.transport.abort()

    async def close(self) -> None:
        if self.dead:
            return
        self.writer.close()
        try:
            async with asyncio.timeout(self.timeout):
                await self.writer.wait_closed()
        except (OSError, TimeoutError, ssl.SSLError):
            pass
