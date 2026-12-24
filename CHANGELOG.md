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

### Fixed

Faults found by an independent review of the first client:

- Data connections negotiate TLS after the 150 reply (RFC 4217 section 12.7), not at connect;
  servers that wait for the command before the handshake no longer deadlock the client.
- Clear text buffered behind the 234 reply, or received during a handshake, aborts the connection.
- A timeout, cancellation or malformed reply drops the control connection; it is never reused
  one reply behind. `connect()` again after that, and nothing learned on the old connection
  (TYPE, FEAT, EPSV refusal, TLS state) carries over.
- A failed or cancelled upload aborts its data connection instead of closing it as complete,
  and writes and closes on a data connection are bounded by the timeout.
- `close()` closes the socket whatever the QUIT reply; a 120 notice before the 220 greeting is
  accepted; the final reply of a download is checked after exact sized reads; a client call
  inside an open `retrieve()` block raises `RuntimeError` instead of deadlocking.
- Non-UTF-8 octets in names survive a round trip (`surrogateescape`), and `asyncio-ftp ls`
  prints control, format and unpaired-surrogate characters of server text as escapes.

### Known gaps

- A protected download cut without a TLS close_notify cannot be told from a complete one,
  because asyncio does not expose it; compare `Download.received` with `Client.size`.

## 0.0.0 - 2026-11-05

### Added

- Package skeleton, obligation matrix and CI gates for asyncio-ftp.
- `asyncio_ftp.apps` namespace reserved for composition that is not protocol behaviour.
