"""A small scripted FTP server on localhost, for tests. It is not part of the package.

It speaks just enough of RFC 959, 2389, 2428, 3659 and 4217 to exercise the client, and it
records every command line it receives so a test can assert what was (and was not) sent.
"""

from __future__ import annotations

import asyncio
import contextlib
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass, field


@dataclass
class FakeFTP:
    files: dict[str, bytes] = field(default_factory=dict)
    features: list[str] | None = field(
        default_factory=lambda: ["MLST type*;size*;modify*;", "SIZE", "MDTM", "REST STREAM", "UTF8"]
    )
    mlsd_lines: list[str] = field(default_factory=list)
    list_lines: list[str] = field(default_factory=list)
    epsv: bool = True
    pasv_claim: str | None = None  # the host a PASV reply claims, if not 127.0.0.1
    multiline_greeting: bool = False
    delay_notice: bool = False  # greet with "120" first, then "220" (RFC 959 section 5.2)
    quit_reply: str = "221 bye"
    final_reply: str = "226 transfer complete"  # what follows a transfer's data
    data_hold: float = 0.0  # seconds a RETR keeps its data connection open after the data
    stall_stor: bool = False  # accept STOR but never read the data
    inject_after_auth: bytes = b""  # clear text sent right behind the 234 reply
    release: asyncio.Event = field(default_factory=asyncio.Event)  # ends a stalled STOR
    events: list[str] = field(default_factory=list)
    tls: ssl.SSLContext | None = None
    require_prot_p: bool = False
    log: list[str] = field(default_factory=list)
    stored: dict[str, bytes] = field(default_factory=dict)
    stor_offsets: dict[str, int] = field(default_factory=dict)
    port: int = 0
    _server: asyncio.Server | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._session, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self.release.set()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _session(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await self._serve(reader, writer)
        except (ConnectionError, ssl.SSLError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        state = _State()

        def say(text: str) -> None:
            writer.write(text.encode("utf-8") + b"\r\n")

        if self.delay_notice:
            say("120 service ready in 0 minutes")
        if self.multiline_greeting:
            say("220-Welcome")
            say("220 service ready")
        else:
            say("220 service ready")
        while True:
            raw = await reader.readline()
            if not raw:
                return
            line = raw.decode("utf-8", errors="surrogateescape").rstrip("\r\n")
            self.log.append(line)
            verb, _, arg = line.partition(" ")
            verb = verb.upper()
            if verb == "QUIT":
                say(self.quit_reply)
                await writer.drain()
                return
            if verb == "AUTH" and self.tls is not None and arg.upper() == "TLS":
                say("234 go ahead")
                writer.write(self.inject_after_auth)
                await writer.drain()
                await writer.start_tls(self.tls)
                state.secure = True
            elif verb == "USER":
                say("331 need password" if arg != "guest" else "230 hi")
            elif verb == "PASS":
                say("230 logged in" if arg == "secret" or arg == "anonymous@" else "530 no")
            elif verb == "FEAT":
                if self.features is None:
                    say("502 not implemented")
                elif not self.features:
                    say("211 no extensions")
                else:
                    say("211-Extensions supported:")
                    for feature in self.features:
                        say(" " + feature)
                    say("211 END")
            elif verb == "PBSZ":
                say("200 PBSZ=0" if state.secure else "503 AUTH first")
            elif verb == "PROT":
                if arg == "P":
                    state.prot_p = True
                    say("200 PROT P")
                elif arg == "C":
                    state.prot_p = False
                    say("200 PROT C")
                else:
                    say("504 no")
            elif verb == "PWD":
                say('257 "/a ""quoted"" dir" is current')
            elif verb == "CWD":
                say("250 ok" if arg != "missing" else "550 no such directory")
            elif verb == "CDUP":
                say("250 ok")
            elif verb == "TYPE":
                say("200 type set")
            elif verb == "SIZE":
                say(f"213 {len(self.files[arg])}" if arg in self.files else "550 no such file")
            elif verb == "MDTM":
                say("213 20210102030405.25" if arg in self.files else "550 no such file")
            elif verb in ("EPSV", "PASV"):
                await self._passive(verb, say, state)
            elif verb == "REST":
                state.rest = int(arg)
                say(f"350 restarting at {arg}")
            elif verb in ("RETR", "STOR", "MLSD", "LIST"):
                if self.require_prot_p and not state.prot_p:
                    say("522 protect the data channel")
                    continue
                await self._transfer(verb, arg, say, writer, state)
            else:
                say("502 command not implemented")
            await writer.drain()

    async def _passive(self, verb: str, say, state: _State) -> None:
        if verb == "EPSV" and not self.epsv:
            say("500 EPSV not understood")
            return
        if state.listener is not None:
            state.listener.close()
        state.queue = asyncio.Queue()
        queue = state.queue

        async def accepted(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            await queue.put((r, w))

        # The data listener is plain TCP: the handshake comes after the 150 reply (RFC 4217
        # section 12.7), in ``_transfer``.
        state.listener = await asyncio.start_server(accepted, "127.0.0.1", 0)
        port = state.listener.sockets[0].getsockname()[1]
        if verb == "EPSV":
            say(f"229 Entering Extended Passive Mode (|||{port}|)")
        else:
            host = (self.pasv_claim or "127.0.0.1").replace(".", ",")
            say(f"227 Entering Passive Mode ({host},{port // 256},{port % 256})")

    async def _transfer(self, verb: str, arg: str, say, writer, state: _State) -> None:
        if state.queue is None:
            say("425 use PASV first")
            return
        if verb == "RETR" and arg not in self.files:
            say("550 no such file")
            return
        say("150 opening data connection")
        await writer.drain()
        data_reader, data_writer = await state.queue.get()
        offset, state.rest = state.rest, 0
        try:
            if state.prot_p and self.tls is not None:
                await data_writer.start_tls(self.tls)
                self.events.append("data tls after 150")
            if verb == "RETR":
                data_writer.write(self.files[arg][offset:])
                await data_writer.drain()
                await asyncio.sleep(self.data_hold)
            elif verb == "MLSD":
                data_writer.write("".join(line + "\r\n" for line in self.mlsd_lines).encode())
                await data_writer.drain()
            elif verb == "LIST":
                data_writer.write("".join(line + "\r\n" for line in self.list_lines).encode())
                await data_writer.drain()
            elif self.stall_stor:
                await self.release.wait()
            else:
                self.stored[arg] = await data_reader.read(-1)
                self.stor_offsets[arg] = offset
        except (ConnectionError, ssl.SSLError):
            say("426 connection closed")
            return
        finally:
            data_writer.close()
            with contextlib.suppress(OSError, ssl.SSLError):
                await data_writer.wait_closed()
            if state.listener is not None:
                state.listener.close()
                state.listener = None
            state.queue = None
        say(self.final_reply)


@dataclass
class _State:
    secure: bool = False
    prot_p: bool = False
    rest: int = 0
    queue: asyncio.Queue[tuple[asyncio.StreamReader, asyncio.StreamWriter]] | None = None
    listener: asyncio.Server | None = None


@contextlib.asynccontextmanager
async def running(server: FakeFTP) -> AsyncIterator[FakeFTP]:
    await server.start()
    try:
        yield server
    finally:
        await server.stop()
