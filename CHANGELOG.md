# Changelog

The format follows Keep a Changelog, and this project adheres to Semantic Versioning.

## Unreleased

### Added

- Reply parsing with multi-line framing (`parse_reply`, `read_reply`), EPSV and PASV parsing,
  MLSD facts and `time-val` parsing.
- `Client`: login, PWD, CWD, CDUP, SIZE, MDTM, FEAT, MLSD, LIST, streamed RETR, STOR from
  bytes or (async) iterables, REST restarts, and explicit TLS with PBSZ 0 and PROT P.
- `asyncio-ftp ls` command.
- Tests run against a scripted local server in `tests/fakeserver.py`, with a test-only
  certificate in `tests/data/`; nothing touches a real host.

## 0.0.0 - 2026-11-05

### Added

- Package skeleton, obligation matrix and CI gates for asyncio-ftp.
- `asyncio_ftp.apps` namespace reserved for composition that is not protocol behaviour.
