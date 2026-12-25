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
| `reply.parse_reply()` | RFC 959 | `[ok]` | `tests/test_obligations.py::test_parse_reply` | M1 |
| `reply.read_reply()` | RFC 959 | `[ok]` | `tests/test_obligations.py::test_read_reply_from_stream`, `tests/test_obligations.py::test_read_reply_truncated_stream_is_a_connection_error` | M1 |
| `data.parse_epsv()` | RFC 2428 | `[ok]` | `tests/test_obligations.py::test_parse_epsv` | M2 |
| `data.parse_pasv()` | RFC 959 | `[ok]` | `tests/test_obligations.py::test_parse_pasv` | M2 |
| `listing.parse_mlsd_line()` | RFC 3659 | `[ok]` | `tests/test_obligations.py::test_parse_mlsd_line` | M3 |
| `listing.parse_time_val()` | RFC 3659 | `[ok]` | `tests/test_obligations.py::test_parse_time_val` | M3 |
| `cl.control-login` greeting, USER and PASS, PWD, CWD, CDUP, QUIT | RFC 959 | `[ok]` | `tests/test_client.py::test_connect_login_pwd_cwd_quit`, `tests/test_client.py::test_multiline_greeting_and_user_without_password` | M1 |
| `cl.no-injection` CR or LF in an argument is refused, PASS never echoed in an error | RFC 959 | `[ok]` | `tests/test_client.py::test_command_injection_is_refused`, `tests/test_client.py::test_failed_login_hides_password_in_error` | M1 |
| `cl.passive` EPSV first, PASV on refusal, refusal remembered | RFC 2428 | `[ok]` | `tests/test_client.py::test_epsv_refused_falls_back_to_pasv_and_remembers` | M2 |
| `cl.passive-peer` data connects to the control peer, not the address a 227 reply claims (library policy; RFC 2428 section 3 gives the EPSV case) | RFC 2428 | `[ok]` | `tests/test_client.py::test_pasv_host_claim_is_ignored_by_default` | M2 |
| `cl.retr-stor` streamed RETR and STOR, one operation at a time on the control connection | RFC 959 | `[ok]` | `tests/test_client.py::test_retrieve_streams_large_file_in_chunks`, `tests/test_client.py::test_store_bytes_and_async_stream_and_restart`, `tests/test_client.py::test_operations_serialise_on_one_control_connection` | M2 |
| `cl.list` LIST returned as raw lines, never parsed | RFC 959 | `[ok]` | `tests/test_client.py::test_mlsd_refused_when_feat_lacks_mlst` | M2 |
| `cl.feat` FEAT parsing, SIZE and MDTM, an error reply to FEAT is not proof of absence | RFC 2389 | `[ok]` | `tests/test_client.py::test_features_size_mdtm`, `tests/test_client.py::test_feat_unsupported_is_not_proof_of_absence` | M3 |
| `cl.mlsd` MLSD gated on the MLST feature | RFC 3659 | `[ok]` | `tests/test_client.py::test_mlsd_listing_over_epsv`, `tests/test_client.py::test_mlsd_refused_when_feat_lacks_mlst` | M3 |
| `cl.rest` REST sent last before RETR or STOR, refused when REST STREAM is not advertised | RFC 3659 | `[ok]` | `tests/test_client.py::test_retrieve_restart_sends_rest_before_retr`, `tests/test_client.py::test_restart_refused_when_server_does_not_advertise_rest` | M3 |
| `cl.auth-tls` AUTH TLS, PBSZ 0 and PROT P before login, TLS 1.2 floor, certificates verified | RFC 4217 | `[ok]` | `tests/test_tls.py::test_auth_tls_then_pbsz_prot_then_protected_transfer`, `tests/test_tls.py::test_untrusted_certificate_is_rejected`, `tests/test_tls.py::test_default_context_verifies_and_refuses_old_tls` | M4 |
| `cl.tls-session-reuse` data connections resume the control connection's TLS session | RFC 4217 | `[ ]` | `tests/test_tls.py::test_data_connection_resumes_control_session` (to be written) | M4 |
| `cl.data-tls-after-150` the data connection's TLS handshake follows the 150 reply, not the TCP connect | RFC 4217 | `[ok]` | `tests/test_review_fixes.py::test_data_tls_handshake_follows_the_150_reply` | M4 |
| `cl.tls-upgrade-clean` clear text buffered behind the 234 reply, or received during the control handshake, aborts the connection | RFC 4217 | `[ok]` | `tests/test_review_fixes.py::test_clear_text_after_the_auth_reply_is_refused` | M4 |
| `cl.control-desync` a timeout, cancellation or malformed reply drops the control connection; it is never reused one reply behind | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_timeout_drops_the_connection_instead_of_answering_with_a_stale_reply`, `tests/test_review_fixes.py::test_cancellation_drops_the_connection`, `tests/test_review_fixes.py::test_overlong_reply_line_drops_the_connection` | M1 |
| `cl.reconnect` TYPE, FEAT, EPSV and TLS state are forgotten on a new control connection | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_reconnect_resends_type_and_forgets_features` | M1 |
| `cl.store-abort` a failed or cancelled upload aborts the data connection instead of closing it as complete | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_failed_upload_aborts_the_data_connection_without_a_clean_close` | M2 |
| `cl.data-timeouts` writes and closes on the data connection are bounded by the timeout | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_stalled_upload_times_out` | M2 |
| `cl.retr-final-reply` the final reply of a download is checked even when the caller never asked for the empty read | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_final_error_after_exact_sized_reads_is_not_swallowed`, `tests/test_review_fixes.py::test_abandoning_a_download_early_is_not_an_error` | M2 |
| `cl.reentrancy` a client call inside an open download raises instead of deadlocking | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_client_call_inside_retrieve_raises_instead_of_deadlocking` | M2 |
| `cl.greeting-120` a 120 delay notice before the 220 greeting | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_greeting_120_then_220_connects` | M1 |
| `cl.quit-close` a malformed reply to QUIT still closes the socket | RFC 959 | `[ok]` | `tests/test_review_fixes.py::test_close_survives_a_malformed_quit_reply` | M1 |
| `cl.octets` names that are not UTF-8 are sent back byte for byte | RFC 3659 | `[ok]` | `tests/test_review_fixes.py::test_non_utf8_name_round_trips` | M3 |
| `cl.cli-escape` `asyncio-ftp ls` prints control and format characters of server text as escapes | RFC 3659 | `[ok]` | `tests/test_review_fixes.py::test_ls_does_not_print_escape_sequences`, `tests/test_review_fixes.py::test_printable_escapes_controls_and_surrogates` | M3 |
| `cl.tls-truncation` a protected download cut without close_notify is reported as truncated (asyncio hides the difference; `Download.received` is the workaround) | RFC 4217 | `[ ]` | `tests/test_tls.py::test_truncated_protected_download_is_detected`  (to be written) | M4 |
| `cl.cli-ls` `asyncio-ftp ls` | RFC 3659 | `[ok]` | `tests/test_cli.py::test_ls_prints_mlsd_entries`, `tests/test_cli.py::test_ls_falls_back_to_list_without_mlst` | M3 |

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
- Python's asyncio does not expose TLS session resumption for outgoing connections, so
  servers that insist data connections reuse the control session (vsftpd's
  `require_ssl_reuse`) cannot be served yet; see `cl.tls-session-reuse`
- decided: a server that fails FEAT with 500 or 502 gets MLSD attempted anyway, because
  RFC 2389 section 3.2 says extensions must be tested individually in that case; a server
  that answers FEAT without MLST does not (`tests/test_client.py::test_feat_unsupported_is_not_proof_of_absence`)

## 6. Publication checklist

- [ ] every `[ ]` row above either `[ok]` or moved to a named later milestone (open: `cl.tls-session-reuse`, `cl.tls-truncation`)
- [ ] `docs/research.md` claims re-verified and the dated ones either promoted or deleted
- [ ] interoperability evidence recorded in `docs/` against a non-Python implementation
- [ ] `tools/check_dist.py` proves the wheel ships the fixtures the README promises
- [ ] version 0.1.0 tagged, trusted publisher configured, README badges uncommented
