# `sniffcopy` First-Slice Contract

## Overview

`sniffcopy` is a deliberately small ISO C17 filter for preflighting explicitly selected CSV or TSV streams. It reads bytes only from standard input, offers those same bytes to standard output in the same order, and reports a closed set of integrity hazards on standard error. The caller must select either `--csv` or `--tsv`; there is no inferred or default dialect. The first slice detects invalid UTF-8, inconsistent field counts, malformed quoting, and embedded-newline hazards while keeping memory use independent of input, record, and field size. It opens no paths and performs no repair, conversion, persistence, networking, telemetry, or background work.

This document is the normative behavior contract for the first vertical slice. It intentionally describes an auditable preflight rather than a feature-complete CSV implementation. A successful copy does not certify a schema, data type, application meaning, or general safety; it says only that the selected stream completed without a hazard in this contract's closed taxonomy or an operational failure.

## Problem

Import pipelines often discover broken encoding or delimited-record structure only after a downstream parser has buffered, normalized, or partly ingested the data. Operators need a predictable filter that preserves the original byte evidence while identifying a few high-value hazards before ingestion. General spreadsheet and data-frame tools are too broad for this role: their dialect inference, multiline rules, type conversion, and recovery policies can obscure which bytes were actually supplied.

The bounded slice therefore answers one narrow question: can an explicitly identified comma- or tab-delimited byte stream be copied while auditing its UTF-8, physical-record field counts, quoting transitions, and quoted newline use? It does not promise all-or-nothing output. Because copying is streaming, a content hazard or late I/O failure may be reported after a prefix or the complete input has already reached stdout; callers needing atomic acceptance must stage the output and commit it only after exit status 0.

## Constraints

### CLI and streams

The complete data CLI is exactly `sniffcopy --csv` or `sniffcopy --tsv`, with one sole argument. `--csv` selects byte `0x2c` as the delimiter and `--tsv` selects byte `0x09`. Sole-argument `--help` and `--version` are informational forms: each writes fixed text to stdout, writes nothing to stderr, does not read stdin, and exits 0. No argument, omission of `--csv` or `--tsv`, mixed modes, an unknown option, a path operand, or any extra argument is a usage error: it writes one `sniffcopy: USAGE:` diagnostic, writes no stdout, does not consume stdin, and exits 2. Environment variables do not alter parsing.

All content input is borrowed stdin; all copied content goes to borrowed stdout; diagnostics go to borrowed stderr. File-backed input is supported only when the caller opens or redirects the file. The utility never interprets a filename, invokes a shell, or opens an input or output path. Every byte successfully accepted for copying is written unchanged and in order. Auditing never deletes, inserts, reorders, normalizes, transcodes, or repairs bytes.

### Records and parsing

UTF-8 validation is incremental and locale-independent. It accepts only shortest-form encodings of Unicode scalar values. Invalid lead bytes, stray or bad continuation bytes, overlong encodings, surrogate code points, values above U+10FFFF, and incomplete sequences at EOF are hazards. A UTF-8 BOM is ordinary valid data. After malformed input, validation resynchronizes deterministically so later physical records can still be audited. Although U+0000 has a valid UTF-8 encoding, a literal byte `0x00` is separately rejected as `EMBEDDED_NUL` because the intended downstream text formats cannot safely carry C-string terminators.

A physical record ends at LF outside a quoted field. CRLF outside quotes is one terminator; a bare CR is field data. EOF closes a non-empty final record without requiring LF. Empty input has no records. Empty fields count, including leading and trailing empty fields. The first completed record establishes the expected field count; each later completed record is compared with it. Counters saturate rather than wrap.

A quoted field may begin only with `"` at the start of a field. Inside it, the selected delimiter is data and `""` represents an escaped quote. After a closing quote, only the selected delimiter, LF, CRLF, or EOF is legal. A quote in an unquoted field, any other byte after a closing quote, or EOF while quoted is malformed. LF or CRLF encountered while quoted is both `MALFORMED_QUOTE` and `EMBEDDED_NEWLINE`; it is also a physical recovery boundary. Multiline quoted fields are deliberately not accepted or accumulated.

Shell metacharacters, escape sequences, and filename-looking text have no special control meaning. They are copied unchanged, are never executed or opened as paths, and are never reproduced in diagnostics. An embedded NUL is likewise copied unchanged, but it is detected and rejects the data with `EMBEDDED_NUL`; detection does not turn it into a terminator or prevent later bytes from being audited.

### Closed hazard taxonomy and diagnostics

The complete content-hazard taxonomy, in diagnostic order for a record, is `INVALID_UTF8`, `EMBEDDED_NUL`, `FIELD_COUNT_MISMATCH`, `MALFORMED_QUOTE`, and `EMBEDDED_NEWLINE`. No other content code belongs to this slice. The operational taxonomy is `USAGE`, `STDIN_READ`, and `STDOUT_WRITE`; a failed stdout flush is reported as `STDOUT_WRITE`. Every diagnostic begins `sniffcopy: CODE:` and consists only of fixed printable ASCII text plus a one-based decimal physical-record number, zero-based stream-byte offset, and applicable count values. It never includes untrusted input bytes. Each applicable content code is emitted at most once per physical record, and diagnostic lines are bounded to 256 bytes.

Exit status 0 means the selected audit found no content hazard and all checked I/O succeeded. Status 1 means at least one content hazard was found and all checked I/O still succeeded. Status 2 means usage error, stdin read failure, stdout write failure, or stdout flush failure; it takes precedence over status 1. `SIGPIPE` is ignored so a closed stdout consumer is handled as `STDOUT_WRITE` status 2. Stderr is best-effort, and bytes successfully written before an operational failure cannot be recalled.

### Ownership, resources, and portability

`argv`, argument strings, and the three standard streams are borrowed for the process lifetime and are neither freed nor closed by the utility. The implementation owns only fixed automatic or static parser state and a fixed 16 KiB I/O buffer; no input byte, record, field, or diagnostic is heap-owned or retained after processing. A fixed five-entry per-record hazard set records only taxonomy flags and locations. No pointer into the input buffer may survive buffer reuse. All counters and offset arithmetic must saturate safely without undefined behavior.

The implementation is one auditable ISO C17 translation unit and uses only the C standard library except for the narrow POSIX handling needed to ignore `SIGPIPE` on the Linux-supported runtime. It must build warning-free with GCC and Clang under `-std=c17 -Wall -Wextra -Wpedantic -Werror`. Work per byte is bounded, total processing is linear, and memory is constant with respect to total stream, record, and field length. Behavior is byte-defined and locale-independent.

Explicit non-goals are dialect inference; a default mode; configurable or multibyte delimiters; RFC 4180 completeness; multiline quoted fields; comments; headers; schemas; type validation; JSON or JSONL; Unicode normalization; encoding conversion; decompression; repair or row deletion; buffering an entire record or stream; random access; path operands; file discovery; recursive traversal; persistence; networking; parallel parsing; installation; packaging; publication; and any claim of general data safety or release readiness.

## Acceptance Checks

The following checks are normative and collectively define the slice. Run the [Python suite](../tests/test_sniffcopy_first_slice.py) and [shell checks](../tests/test_sniffcopy.sh) with `make sniffcopy-test`. They exercise the public byte, diagnostic and exit-status contracts.

- **AC-1:** `--help` and `--version` are sole-argument informational forms. Exactly one of `--csv` and `--tsv` is required for data auditing. No argument—including omission of the mode—mixed modes, unknown or extra arguments, and path operands copy no stdin, emit exactly one `USAGE` diagnostic, and exit 2.
- **AC-2:** Clean CSV and TSV streams supplied through a pipe or caller-opened stdin, including empty input, valid UTF-8, empty fields, CRLF, quoted delimiters, escaped quotes, bare CR data, and a final record without LF, are copied byte-for-byte with empty stderr and status 0.
- **AC-3:** Every forbidden UTF-8 class, including an incomplete sequence at EOF and a malformed sequence spanning the 16 KiB buffer boundary, emits `INVALID_UTF8` at the deterministic lead-byte offset, preserves copied output, resynchronizes for later records, and returns 1 absent operational failure.
- **AC-4:** The first physical record establishes the field-count baseline. Every later short or long CSV/TSV record emits one `FIELD_COUNT_MISMATCH` with expected and observed counts; empty fields, quoted delimiters, and escaped quotes are counted correctly.
- **AC-5:** A quote in an unquoted field, a disallowed byte after a closing quote, or EOF in a quoted field emits one record-scoped `MALFORMED_QUOTE`, without repair and without preventing later physical records from being audited.
- **AC-6:** LF and CRLF within a quoted field each emit `EMBEDDED_NEWLINE` and `MALFORMED_QUOTE`, terminate that physical record for recovery, and do not cause unbounded multiline buffering.
- **AC-7:** Every record containing one or more literal `0x00` bytes is copied exactly but emits one `EMBEDDED_NUL` at the first such byte's offset; later bytes and records are still audited, and successful I/O yields status 1.
- **AC-8:** When hazards combine, diagnostics are bounded, deterministic, deduplicated per record, free of input bytes, location-bearing, and ordered `INVALID_UTF8`, `EMBEDDED_NUL`, `FIELD_COUNT_MISMATCH`, `MALFORMED_QUOTE`, `EMBEDDED_NEWLINE`; successful I/O yields status 1.
- **AC-9:** Stdin read failures and stdout write, flush, or closed-pipe failures emit the applicable operational code and return 2, overriding content status while permitting only a prefix already successfully written.
- **AC-10:** Streams much larger than the fixed buffer and a single extremely long record copy with linear progress and constant memory; parser state crosses buffer boundaries, counters saturate without wrapping, and no record-sized allocation occurs.
- **AC-11:** NUL bytes, shell metacharacters, hostile filename text redirected through stdin, malformed encodings, and combined hazards remain data: none is executed, treated as an option or path, or interpolated into diagnostics.
- **AC-12:** The implementation remains one warning-free ISO C17 source accepted strictly by GCC and Clang, with focused boundary fixtures and appropriate sanitizer, static-analysis, and Valgrind coverage for the ownership and arithmetic rules.
- **AC-13:** Documentation, tests, and implementation preserve the closed five-code content taxonomy, the explicit CSV/TSV-only modes, all ownership and portability constraints, and every listed non-goal—including JSON and JSONL—without claiming feature completeness, installation, or release readiness.
