# Specification completeness -- and the roadmap it implies

This is the project's north star: every protocol obligation asyncio-ftp could plausibly take on,
with an honest status against the code at `HEAD`. It is blunt about gaps on purpose. A
roadmap that overstates its coverage is not a plan, it is marketing.

**The honesty rule:** a row may read `[ok]` only when a named test would fail if the
behaviour regressed. Reading the code and agreeing with it is not enough. That is how
"decoded but never sent" quietly becomes "implemented".

Legend: `[ok]` implemented and pinned by a named test -- `[part]` partial, with what is
missing stated -- `[ ]` not implemented -- `[no]` deliberate non-goal.

A Where cell marked `(to be written)` names the test that will pin the row once it exists; no
such test has been written yet, and the row cannot leave `[ ]` until it has. The Milestone
column places the row on the ladder in section 2, and `-` means it is not placed yet.

Update the affected row in the same commit that changes the behaviour. A row and its test
drift apart within one release, and the document becomes useless exactly when it is needed.

## 1. Obligations

| Obligation | Spec | Status | Where | Milestone |
|---|---|---|---|---|
| `reply.parse_reply()` | RFC 959 | `[ ]` | `tests/test_obligations.py::test_parse_reply` (to be written) | M1 |
| `data.parse_epsv()` | RFC 2428 | `[ ]` | `tests/test_obligations.py::test_parse_epsv` (to be written) | M2 |
| `listing.parse_mlsd_line()` | RFC 3659 | `[ ]` | `tests/test_obligations.py::test_parse_mlsd_line` (to be written) | M3 |

## 2. Milestones

- M1 reply grammar and the control connection: login, PWD, CWD, QUIT
- M2 passive data connections: RETR, STOR and LIST with PASV and EPSV
- M3 FEAT, MLSD and REST
- M4 AUTH TLS with PBSZ and PROT
- M5 publication: 0.1.0 against a reference server

Every milestone is accepted by its rows above flipping to `[ok]` with a named test, not by
the code existing. Coverage in `pyproject.toml` ratchets in the same commit.

## 3. Errata watch

- RFC 959 carries 12 verified errata and is updated by RFC 2228, 2640, 2773, 3659, 5797 and 7151 (rfc_info, 2026-12-20); read them before the reply-parsing rows.
- RFC 4217 carries 2 verified errata and is updated by RFC 8996 (rfc_info, 2026-12-20): TLS 1.0 and 1.1 are not offered.
- RFC 3659 carries 3 verified errata.

## 4. Deliberate non-goals

| Non-goal | Status | Revisit when |
|---|---|---|
| an FTP server | `[no]` | a named document requires it |
| active mode (PORT, EPRT) in the first release | `[no]` | a named document requires it |
| SFTP, which is a different protocol, and FTP over SSH | `[no]` | a named document requires it |

## 5. Open questions

- is active mode ever offered, given RFC 2577 on bounce attacks
- does a server that fails FEAT get MLSD attempted anyway

## 6. Publication checklist

- [ ] every `[ ]` row above either `[ok]` or moved to a named later milestone
- [ ] `docs/research.md` claims re-verified and the dated ones either promoted or deleted
- [ ] interoperability evidence recorded in `docs/` against a non-Python implementation
- [ ] `tools/check_dist.py` proves the wheel ships the fixtures the README promises
- [ ] version 0.1.0 tagged, trusted publisher configured, README badges uncommented
