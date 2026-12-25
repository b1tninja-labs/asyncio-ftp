# asyncio-ftp

<!-- PyPI badges go live with the first release. Until then a version badge renders
     "no version" on the landing page, which reads as a defect rather than a date, so
     the badges stay commented out until the tag exists.
-->

**Pre-alpha.** The control connection, reply parsing, EPSV and PASV data connections,
MLSD and LIST, RETR and STOR streaming, REST, FEAT and explicit TLS (RFC 4217) are implemented and tested
against a local scripted server only. It has not met a real server yet, and two known gaps
(TLS session reuse on data connections, which some TLS-only servers require, and detecting a protected
download cut without close_notify). Read
[ROADMAP.md](ROADMAP.md) before depending on any of it.

```python
import asyncio
from asyncio_ftp import Client, tls

async def main():
    async with Client("ftp.example.org", tls=tls.default_context()) as ftp:
        await ftp.login()
        for entry in await ftp.mlsd("/pub"):
            print(entry.type, entry.size, entry.name)
        async with ftp.retrieve("/pub/readme.txt") as download:
            async for chunk in download:
                ...

asyncio.run(main())
```

asyncio-ftp -- FTP and FTPS client on asyncio

The standard library's ftplib blocks, and the asyncio answer, aioftp, is one implementation. FTP is still how many devices, mirrors and legacy systems hand over files, and the protocol has been extended several times since RFC 959 (feature negotiation, extended passive mode, machine-readable listings, TLS). asyncio-ftp is a client that reads the extensions as a set rather than a pile of server quirks.

## The gap, with a date

PyPI was queried on 2026-11-05 for this name and for every neighbouring project. Landscape
claims rot quickly: two projects in this portfolio shipped within five days of the survey,
which is why the table below carries dates instead of adjectives.

| Project | Version | Last release | Why it is not this project |
|---|---|---|---|
| aioftp | 0.28.3 | 2026-09-19 | the maintained asyncio client and server |
| pyftpdlib | 2.2.0 | 2026-02-07 | an asyncore-style server, not a client |
| ftplib | - | - | standard library, blocking |

What this project intends to add:

- control-connection reply parsing, multi-line replies included, as its own tested layer
- passive data connections that go to the control connection's address instead of the address a PASV reply claims (a library policy against redirection; RFC 2428 gives the same rule for EPSV)
- FEAT-driven use of MLSD and REST rather than guessing from a banner

## Specification spine

Status and publication dates below were read from the RFC Editor record on 2026-11-05. A
section number is cited only where that section was read in full; everything else cites the
document, which is the honest grain size for a plan. See [docs/rfc-map.md](docs/rfc-map.md).

| Document | Status | Published | What it gives this project |
|---|---|---|---|
| RFC 959 | Internet Standard | 1985-10 | the base protocol: control connection, commands, replies, data transfer |
| RFC 2389 | Proposed Standard | 1998-08 | FEAT and OPTS: how a client learns what a server supports |
| RFC 2428 | Proposed Standard | 1998-09 | EPSV and EPRT: passive mode over IPv6 and through NATs |
| RFC 3659 | Proposed Standard | 2007-03 | MLST, MLSD, SIZE, MDTM and REST in stream mode |
| RFC 4217 | Proposed Standard | 2005-10 | AUTH TLS, PBSZ, PROT: securing the control and data connections |
| RFC 2577 | Informational | 1999-05 | security considerations: bounce attacks, passwords, address checks |

### Errata watch

- RFC 959 carries 12 verified errata and is updated by RFC 2228, 2640, 2773, 3659, 5797 and 7151 (rfc_info, 2026-12-20); read them before the reply-parsing rows.
- RFC 4217 carries 2 verified errata and is updated by RFC 8996 (rfc_info, 2026-12-20): TLS 1.0 and 1.1 are not offered.
- RFC 3659 carries 3 verified errata.

## Module layout

| Module | Responsibility |
|---|---|
| `reply` | the control reply grammar, single and multi-line (RFC 959) |
| `control` | the control connection, command and reply, FEAT parsing (RFC 959, RFC 2389) |
| `client` | `Client`: login, listings, streamed RETR and STOR, REST, TLS sequencing |
| `data` | passive data connections: PASV and EPSV (RFC 959, RFC 2428) |
| `listing` | MLST and MLSD facts (RFC 3659) |
| `tls` | AUTH TLS, PBSZ and PROT (RFC 4217) |

## What it does not do

- an FTP server
- active mode (PORT, EPRT) in the first release
- SFTP, which is a different protocol, and FTP over SSH


## Install

```bash
git clone https://github.com/b1tninja/asyncio-ftp.git
cd asyncio-ftp
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\\Scripts\\Activate.ps1
pip install -e ".[dev]"
```

Not published to PyPI yet. The name is reserved for this repository's trusted publisher at
the moment of the first release.

## Development

All four gates must pass, on Linux and Windows alike:

```bash
ruff check . && ruff format --check .
mypy asyncio_ftp tests
pytest -q --cov
python -O -m pytest -q
```

The last line is the one that matters most in a protocol library. `-O` strips `assert`, and a
parser whose bounds checks were asserts stops being a parser under production flags. Wire
paths raise named exceptions; asserts belong in tests and nowhere else.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
