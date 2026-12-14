# sniffcopy

`sniffcopy` is a small ISO C17 streaming preflight for comma- or tab-delimited
input. It reads only standard input, writes every successfully copied byte to
standard output unchanged and in order, and reports a closed set of UTF-8,
NUL, field-count, quote, and embedded-newline hazards on standard error. It audits;
it never repairs, normalizes, transcodes, or drops data.

## Build and check

From the repository root, run `make sniffcopy` to build `build/sniffcopy`.
Run `make sniffcopy-test` for the Python and shell regressions.

## Use

Select exactly one delimiter mode:

```sh
build/sniffcopy --csv < input.csv > copied.csv
build/sniffcopy --tsv < input.tsv > copied.tsv
```

The only other accepted forms are sole-argument `--help` and `--version`.
There are no path operands: use shell redirection for a file. Empty input is
clean. A final record does not need LF. An immediately preceding CR combines
with LF as the record terminator but both bytes remain unchanged on stdout.

The first record establishes the expected field count, including empty fields.
Later records must have the same count. The selected comma or tab separates
fields only outside quotes. A quoted field begins with `"` as its first byte,
uses `""` for an escaped quote, and may be followed only by the delimiter,
CRLF, LF, or EOF. Multiline quoted fields are deliberately forbidden: LF or
CRLF inside a quoted field ends the malformed physical record so auditing can
resume at the next record.

UTF-8 validation is independent of locale. The accepted input is ASCII plus
shortest-form encodings of Unicode scalar values. A BOM is ordinary data.
Invalid leads, stray or missing continuations, overlong encodings, surrogates,
values above U+10FFFF, and a sequence truncated at EOF are hazards; the original
bytes still pass through unchanged.

## Diagnostics and status

Content diagnostics use only fixed ASCII text and trusted decimal locations:

```text
sniffcopy: INVALID_UTF8: record=N offset=N
sniffcopy: EMBEDDED_NUL: record=N offset=N
sniffcopy: FIELD_COUNT_MISMATCH: record=N offset=N expected=N observed=N
sniffcopy: MALFORMED_QUOTE: record=N offset=N
sniffcopy: EMBEDDED_NEWLINE: record=N offset=N
```

Records are one-based. Offsets are zero-based absolute input-byte offsets. At
most one diagnostic of each content code is emitted per physical record, after
that record ends, in the order shown above. Input bytes are never interpolated
into diagnostics.

- `0`: the stream was copied without a content or operational hazard, or an
  informational command completed.
- `1`: at least one content hazard was reported and stream I/O succeeded.
- `2`: usage, stdin read, stdout write, or stdout flush failed.

Status `2` takes precedence over status `1`. `SIGPIPE` is ignored so a closed
output pipe follows the `STDOUT_WRITE` path instead of terminating with a
signal-dependent status. Output is streamed and therefore provisional until
the process exits: a late hazard or I/O error can follow an irrevocably copied
prefix. A caller that must fail before ingestion must spool stdout and publish
it only after status `0`.

## Scope and non-goals

`sniffcopy` uses fixed-size I/O and parser state, constant memory independent of
stream, record, field, and field-count length, and linear work per byte. It does
not infer a delimiter or dialect, implement general RFC 4180 CSV, admit
multiline fields, accept configurable or multibyte delimiters, validate headers
or schemas, infer types, normalize Unicode, convert encodings, repair records,
read path operands, decompress input, or support JSONL/NDJSON. It has no
configuration, persistence, networking, telemetry, service, or background
mode. This utility is a source preview in the full checkout; it
is not installed by `make install` and is not an external release claim.

Authority: [`sniffcopy-first-slice-contract.md`](sniffcopy-first-slice-contract.md).
Manual: [`../man/sniffcopy.1`](../man/sniffcopy.1).
Tests: [`../tests/test_sniffcopy_first_slice.py`](../tests/test_sniffcopy_first_slice.py).
