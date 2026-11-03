# snslice: Rust record-aware file splitting

`snslice` partitions a local CSV or NDJSON stream into deterministic chunk files,
preserving the original bytes and complete logical records. It uses only the
Rust standard library, with no network access, cloud credentials, subprocesses,
compression or background service.

This guide documents `rust/snslice`, built as **`build/rust/snslice`**. The
repository also retains `src/snslice.c` and `man/snslice.1` for the legacy C
implementation. Select the Rust build explicitly; the executable's basename is
still `snslice`.

## Build, check and install

Use an installed stable Rust toolchain with Cargo, plus Make. The Rust tools have
no third-party crate dependencies; their lockfiles permit offline builds.

```sh
make snslice-rust
build/rust/snslice --help
build/rust/snslice --version

make rust-tools
make rust-check
```

`snslice-rust` builds this utility. `rust-tools` builds all three Rust utilities,
and `rust-check` checks the Rust utilities and their documented contracts. The
Rust targets are separate from the existing C targets.

For a direct Cargo build and unit tests:

```sh
cargo build --release --offline --locked --manifest-path rust/snslice/Cargo.toml
cargo test --offline --locked --manifest-path rust/snslice/Cargo.toml
```

Without a `CARGO_TARGET_DIR` override, the direct Cargo executable is
`rust/snslice/target/release/snslice`; the Make target copies its build to
`build/rust/snslice`.

Preview the Rust manual without installing it:

```sh
man -l man/snslice-rust.1
```

The explicit Rust installation target installs the Rust utilities and their
manuals. For example, to install under a user-owned prefix:

```sh
make install-rust prefix="$HOME/.local"
```

For this utility, it installs `bin/snslice` and `share/man/man1/snslice.1` under
the selected prefix. That installed manual comes from `man/snslice-rust.1`;
the legacy source manual `man/snslice.1` stays intact. The two implementations
share an installed command/manual name, so choose the prefix deliberately.

## CLI reference

```text
snslice [OPTIONS] [INPUT_FILE]
```

| Option | Meaning |
| --- | --- |
| `-f`, `--format FORMAT` | `ndjson` (default) or `csv` |
| `-b`, `--bytes N` | Chunk byte threshold, checked after each record |
| `-r`, `--records N` | Chunk record-count threshold |
| `-d`, `--out-dir DIR` | Existing output directory; defaults to `.` |
| `-p`, `--prefix PREFIX` | Filename prefix; defaults to `chunk_` |
| `--` | End option processing; a following dash-leading name is an input path |
| `--help` | Print usage; must be the sole argument |
| `--version` | Print `snslice 0.1.0`; must be the sole argument |

**At least one threshold is required. `--out-dir` is optional**, but its selected
directory must already exist. All long value options accept both
`--option VALUE` and `--option=VALUE`; short options take a separate value.
Thresholds must be positive decimal digits in `1..18446744073709551615`, with
no sign, spaces or suffixes. One input operand is allowed. Omitted input or `-`
reads stdin. Linux filenames and prefixes need not be valid UTF-8. Prefixes
must be nonempty and contain neither `/` nor `..`.

Output names are `PREFIX00001.ndjson` or `PREFIX00001.csv`, with a counter
starting at one and a minimum width of five digits. Files use mode 0644 subject
to the process umask. Existing files, directories and symlinks at intended output
names cause an error and remain untouched; there is no overwrite or append mode.
An empty input creates no chunks.

## Record boundaries and post-record thresholds

After each complete record, the current chunk closes if its byte count reaches
or exceeds `--bytes`, or its record count reaches `--records`. If both options
are supplied, either threshold closes the chunk. **A byte threshold is not a
maximum file size.** Two four-byte records with `--bytes 5` form one eight-byte
chunk. A record larger than the byte threshold is kept whole. The final short
chunk completes only at successful EOF; no empty trailing chunk is created.

NDJSON mode treats every LF as a record boundary, including blank lines. It
preserves CRLF and arbitrary non-NUL bytes. It checks framing, not JSON syntax
or text encoding. Every nonempty final NDJSON record must end with LF.

CSV mode recognizes a quote at field start, doubled quotes inside quoted fields,
and LF outside quotes as a record boundary. Commas and newlines inside quoted
fields remain data. After a closing quote, only quote, comma, CR, LF or EOF is
accepted. Quotes inside an already unquoted field are literal. CR alone does
not end a record; a bare CR at field start is unquoted content, so a following
quote is literal. Ordinary CRLF record endings are supported. A closed final
CSV record may omit LF; an open quoted field at EOF is an error.

This is a CSV framing dialect, **not a full CSV validator or converter**. It
does not check column counts or normalize dialects. Headers are ordinary
records and are not replicated into later chunks. The first chunk contains the
original header, if the input had one; later chunks contain only subsequent
records. Account for this when planning a downstream load.

Both modes reject NUL. Each logical record is limited to **16,777,216 bytes**,
including its final delimiter when present and any quoted embedded newlines.
The next byte causes `RECORD_LENGTH_LIMIT`. Input uses a fixed 65,536-byte
buffer; memory does not grow with stream length, chunk size or record length.
Paths and arguments require memory according to their own lengths.

## Examples

Split an NDJSON export into chunks with at most 10,000 records:

```sh
mkdir prepared-json
build/rust/snslice -r 10000 -d prepared-json events.ndjson
```

Keep multiline CSV rows intact and close each chunk after reaching 64 MiB or
50,000 records:

```sh
mkdir prepared-csv
build/rust/snslice -f csv -b 67108864 -r 50000 \
  -d prepared-csv -p orders_ orders.csv
```

Read stdin explicitly, and read a filename starting with a dash:

```sh
mkdir prepared-stdin
build/rust/snslice -r 10000 -d prepared-stdin - < events.ndjson

mkdir prepared-dash
build/rust/snslice -r 10000 -d prepared-dash -- -events.ndjson
```

For a successful run, concatenating only the generated chunks in increasing
numeric suffix order reconstructs the input exactly. Lexicographic filename
order matches numeric order through 99999; use numeric ordering beyond that.
No extra newline, header, summary or manifest is inserted.

These commands prepare local files only. Before a Snowflake load, separately
check encoding, schema and load settings, including header treatment and whether
the consumer permits chunks larger than the byte threshold.

## Exit status, diagnostics and recovery

| Status | Meaning |
| --- | --- |
| 0 | Successful EOF, or successful sole `--help` / `--version` |
| 1 | Reserved; not used by this version |
| 2 | Reported usage, framing, limit, filesystem or I/O failure |

Normal splitting produces no stdout or stderr. Reported failures use one fixed
ASCII line on stderr: `snslice: CODE: detail`. Paths and input bytes are omitted
from diagnostics. A broken stdout pipe during information output is reported as
`BROKEN_PIPE` with status 2.

| Codes | Meaning |
| --- | --- |
| `USAGE_ERROR`, `UNKNOWN_OPTION`, `INVALID_LIMIT`, `INVALID_FORMAT` | Invalid CLI, threshold, prefix or format |
| `INPUT_NOT_FOUND`, `INPUT_IS_DIRECTORY`, `INPUT_READ_ERROR` | Missing input, directory operand, or input open/read error |
| `MALFORMED_NDJSON`, `MALFORMED_CSV`, `RECORD_LENGTH_LIMIT` | Invalid framing, NUL or oversized record |
| `OUTPUT_DIR_ERROR`, `OUTPUT_COLLISION`, `CHUNK_OPEN_ERROR` | Invalid directory, existing target, or another creation error |
| `CHUNK_WRITE_ERROR` | Output write, flush or sync error |
| `BROKEN_PIPE` | Information output encountered a broken stdout pipe |
| `OUT_OF_MEMORY` | Reserved taxonomy member; graceful global allocation recovery is not provided |

Only one chunk is active. A normal input, framing, size, output write, flush or
sync failure removes the entire active incomplete chunk and preserves completed
chunks. Earlier valid records in that active file are removed with it. A
colliding preexisting target is never acquired for cleanup or removed. Completed
chunks have passed checked flush and file sync; a final short chunk is completed
only after clean EOF.

A failing run leaves a completed **prefix**, not a complete export. Correct the
source or I/O problem and rerun the original input into a fresh directory or with
a fresh prefix. Names restart at one, so rerunning in the same directory is not
an automatic resume mechanism. Preserve the original input for recovery.

Active chunks are visible while being written; their presence does not prove
completion. Process crashes, forced termination, allocator aborts, hostile
concurrent directory changes and hardware failures during cleanup are outside
the cleanup guarantee. Checked file sync is not a crash-durability promise: the
directory is not synced. Safe Rust file destruction cannot report a close-only
error after successful flush and sync.

## Scope and deferred features

There is no JSON content/schema validation, strict CSV dialect validation,
compression, upload, SQL execution, automatic resume or atomic publication of
complete chunks. Additions need a concrete workflow and separate acceptance
examples: strict validation for a downstream dialect, compression for a measured
export requirement, or resumable publication for interrupted/concurrent readers.
Stronger durability, adversarial race protection, close-error reporting and
recoverable allocator failures likewise require explicit requirements and a
reviewed design. They are not implied by successful partitioning.
