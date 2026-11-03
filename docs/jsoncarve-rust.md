# jsoncarve

`jsoncarve` extracts complete JSON objects and arrays from noisy AI responses,
logs and transcripts. It preserves every byte inside an accepted value and
writes an RFC 7464 JSON text sequence. It uses Rust's standard library and has
no third-party crates or runtime services.

## Build and install

From the repository root, with a current Rust toolchain and Cargo on `PATH`:

```sh
make jsoncarve-rust
build/rust/jsoncarve --help
```

`make rust-tools` builds all three Rust utilities. To install the binaries and
section 1 manuals into a user prefix:

```sh
make install-rust prefix="$HOME/.local"
```

Add the selected prefix's `bin` directory to `PATH` if necessary. After
installation, use `jsoncarve` in place of `build/rust/jsoncarve` below.

The crate can also be built directly, without Make or a Cargo workspace:

```sh
CARGO_TARGET_DIR=build/cargo-jsoncarve \
    cargo build --release --offline --locked \
    --manifest-path rust/jsoncarve/Cargo.toml
build/cargo-jsoncarve/release/jsoncarve --version
```

The lockfile is included. An installed toolchain is sufficient for an offline
build; there are no crate dependencies to download.

## Command line

```text
jsoncarve
jsoncarve --help
jsoncarve --version
```

With no arguments, the program reads one finite byte stream from stdin through
EOF and writes extracted records to stdout. Redirect files through the shell;
there are no filename operands. Each informational option must appear alone
and does not read stdin. Every other argument form returns status 2.

## AI consulting examples

Save structured artifacts embedded in an agent response:

```sh
build/rust/jsoncarve < agent-response.txt > artifacts.jsonseq
status=$?
printf 'jsoncarve exit status: %s\n' "$status" >&2
```

For a small demonstration:

```sh
printf '%s\n' 'Analysis: {"account":"Acme","actions":["review"]} Done. [1,2]' \
    | build/rust/jsoncarve > artifacts.jsonseq
```

The two output records contain the exact object and array bytes. Braces inside
JSON strings do not end a value, and nested containers inside an accepted outer
value are not emitted separately.

For an ingestion step that requires at least one complete artifact, promote the
output only after extraction succeeds:

```sh
if build/rust/jsoncarve < workshop-transcript.txt > artifacts.jsonseq.tmp; then
    mv artifacts.jsonseq.tmp artifacts.jsonseq
else
    status=$?
    printf 'Extraction stopped with status %s; inspect stderr and the temporary output.\n' "$status" >&2
    exit "$status"
fi
```

Status 0 can accompany malformed-candidate diagnostics when a later valid
value was recovered. Check the diagnostic stream when rejected content matters,
and validate extracted artifacts against the downstream application's schema.

## Output format

Each record is exactly:

```text
0x1e + original JSON object or array bytes + 0x0a
```

`0x1e` is ASCII Record Separator; `0x0a` is LF. Formatting newlines, spaces,
UTF-8, escape spelling and numeric spelling inside the value are preserved.
For example, input `noise {"a":[1]} []` yields the following escaped byte notation:

```text
\x1e{"a":[1]}\n\x1e[]\n
```

The backslash escapes above describe bytes; they are not literal output text.
The stream is **RFC 7464 JSON text sequences, not NDJSON**. Use a sequence-aware
reader. A line-oriented loader, including an NDJSON staging workflow, needs an
explicit format conversion first; a multiline JSON value occupies several
physical lines in this output.

## Recognition and recovery

An ASCII `{` or `[` outside the current candidate starts recognition. Surrounding
prose, Markdown fences and arbitrary binary noise are ignored. Top-level
strings, numbers, booleans and null are not extracted. Surrounding transcript
syntax is not interpreted: a brace in quoted prose can still start a candidate.

Inside a container, recognition enforces JSON grammar: quoted member names,
colons and separators, valid number and literal spelling, legal escapes,
well-formed UTF-8 and paired UTF-16 surrogate escapes. Trailing commas,
comments, bare keys, NaN, Infinity, raw string control bytes and mismatched
closing delimiters are rejected. Numbers remain byte strings during recognition;
large integers and exponents are not converted to machine numeric types.

A malformed candidate emits no record for that candidate. Recovery resumes at
the byte immediately after its opening delimiter. Valid containers inside the
rejected bytes may therefore be recovered. For example:

```sh
printf '%s\n' '{"draft": oops, "fallback": {"ok":true}}' \
    | build/rust/jsoncarve > recovered.jsonseq
```

This emits the exact `{"ok":true}` span, diagnoses the rejected outer candidate,
and returns 0. An accepted outer value suppresses all its nested values as
separate records. An unfinished candidate at EOF is discarded and diagnosed
as truncated; scanning can still recover complete nested values from its bytes.

## Limits and errors

| Limit | Inclusive maximum |
| --- | --- |
| Total stdin, including ignored noise | 67,108,864 bytes (64 MiB) |
| One candidate, including its opening and closing delimiters | 1,048,576 bytes (1 MiB) |
| Simultaneously open objects and arrays | 256 levels |
| Detailed nonfatal candidate diagnostics | 32 lines |

The first byte or level beyond a data limit is fatal. An exactly-at-limit
unfinished candidate at EOF is truncated, because no excess byte exists.
Reads use blocks of at most 8192 bytes; an already fetched block can contain
bytes after the logical failure position. No further input read follows a
fatal condition. Parser storage and bookkeeping are fixed, independent of total
input length or the number of extracted records.

| Status | Meaning |
| --- | --- |
| 0 | Reached EOF with at least one emitted value, or completed an informational form |
| 1 | Reached EOF without emitting a value, including empty input or noise |
| 2 | Invalid command line, rejected before reading stdin |
| 3 | Input size, candidate size or nesting depth exceeded its limit |
| 4 | An observed input read, output write or output flush failure |

Malformed or truncated candidates are nonfatal. Status 3 or 4 can follow
successfully written records, so a caller must check the final status before
committing any output. The final buffered stdout flush is checked even after
another fatal error; an observed I/O error takes precedence over a limit error.
Usage status 2 is decided before data processing.

On Unix, native descriptor handling exposes wrong-direction read/write errors
as status 4. Rust's runtime may replace a standard descriptor already closed
before `main` with `/dev/null`; such a stream then behaves as EOF or a successful
sink. Status 4 describes errors actually observed by the application.

Diagnostics go to stderr as printable ASCII lines beginning `jsoncarve: CODE:`.
Relevant input offsets are one-based. Untrusted input bytes are not copied into
diagnostics. The closed code set is:

- `MALFORMED_CANDIDATE`: invalid JSON inside a candidate.
- `TRUNCATED_CANDIDATE`: the candidate needs more bytes at EOF.
- `CANDIDATE_BYTES_LIMIT`: the candidate exceeds 1 MiB.
- `DEPTH_LIMIT`: nesting exceeds 256 levels.
- `INPUT_BYTES_LIMIT`: stdin exceeds 64 MiB.
- `INPUT_READ_ERROR`: an input operation fails.
- `OUTPUT_WRITE_ERROR`: an output write or flush fails.
- `USAGE_ERROR`: unsupported arguments.

After 32 detailed nonfatal lines, one further rejection emits exactly
`jsoncarve: MALFORMED_CANDIDATE: further candidate diagnostics suppressed`.
Later nonfatal detail is suppressed; fatal diagnostics remain enabled. A failed
diagnostic write does not replace the intended exit status or cause a panic.

## Verification and scope

Run the repository's Rust checks with:

```sh
make rust-check
```

The checks require Python 3 and the toolchain's rustfmt and Clippy components.
For crate-only checks, run Cargo from the repository root:

```sh
export CARGO_TARGET_DIR=build/cargo-jsoncarve
cargo test --offline --locked --manifest-path rust/jsoncarve/Cargo.toml
cargo fmt --manifest-path rust/jsoncarve/Cargo.toml -- --check
cargo clippy --offline --locked --manifest-path rust/jsoncarve/Cargo.toml \
    --all-targets -- -D warnings
```

The supported interface is a finite local stdin/stdout stream on Linux.
There are no queries, schema checks, repair, canonicalization, scalar extraction,
file traversal, compression, encoding conversion, network inputs, daemon mode,
configuration files or telemetry. These are separate capabilities requiring
explicit new behavior and acceptance examples. Extraction establishes JSON
syntax for emitted containers, rather than the business meaning of their data.
See [jsoncarve(1)](../man/jsoncarve.1) for the command reference.
