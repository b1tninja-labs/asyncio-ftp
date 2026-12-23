# Where every claim in this repository comes from

| Document | Status | Published | Verified against the publisher record on |
|---|---|---|---|
| RFC 959 | Internet Standard | 1985-10 | 2026-11-05 |
| RFC 2389 | Proposed Standard | 1998-08 | 2026-11-05 |
| RFC 2428 | Proposed Standard | 1998-09 | 2026-11-05 |
| RFC 3659 | Proposed Standard | 2007-03 | 2026-11-05 |
| RFC 4217 | Proposed Standard | 2005-10 | 2026-11-05 |
| RFC 2577 | Informational | 1999-05 | 2026-11-05 |

Citation rules, in the order they most often get broken:

1. Cite the document. A secondary write-up is a lead, not a source.
2. A section number is cited only if that section was read in full.
3. Errata are checked at each milestone freeze, not once at the start.
4. Where a claim came from a body outside the RFC series, that body is named here.

Re-verify with the RFC library rather than memory: `info('RFCnnnn')` for current status, `errata('RFCnnnn')` for corrections, and `read('RFCnnnn', view='normative')` for the MUST and SHOULD statements that become obligation rows.

## Sections read in full for the implementation (rfc_read, 2026-12-23)

| Document | Sections | Used for |
|---|---|---|
| RFC 959 | multi-line reply format (section 4.2 text), reply code classes, erratum 3039 (host-number 0 to 255), erratum 4869 (CDUP replies 250) | `reply`, `data.parse_pasv`, `Client.cdup` |
| RFC 2389 | section 3 | `control.parse_features` and the FEAT fallback |
| RFC 2428 | sections 2 and 3 | `data.parse_epsv`, EPSV before PASV |
| RFC 3659 | sections 2.3, 3.1, 4, 5 and 7 through 7.5.4 | time-val, MDTM, SIZE, REST, MLSD facts |
| RFC 4217 | normative statements, sections 4, 8, 9, 17 | AUTH TLS, PBSZ 0, PROT P ordering |

RFC 2577 was searched but its sections were not read in full for this change. The decision
to connect passive data connections to the control peer is a library policy, not a quotation.
