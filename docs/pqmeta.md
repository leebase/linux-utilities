# pqmeta

`pqmeta FILE` inspects a local Parquet footer and writes one deterministic JSON document containing the physical schema, row counts, row groups, compression declarations, sizes, and offsets. It uses the Rust standard library, requires no cloud credentials, and does not decode data pages.

## Build, check, and install

Run these commands from the repository root with a stable Rust toolchain and Cargo installed:

```sh
make rust-tools
make rust-check
```

`rust-tools` builds the three Rust utilities. To build only this utility:

```sh
make pqmeta-rust
build/rust/pqmeta --version
```

The Rust checks require Rustfmt, Clippy, and Python 3 as well as Cargo. Install the binaries and manual pages into a user-writable prefix with:

```sh
make install-rust prefix="$HOME/.local"
```

Ensure that the prefix's `bin` directory is on `PATH`. The default prefix is `/usr/local`; installing there requires permission to write its binary and manual directories. `DESTDIR` supports staged installation.

The individual dependency-free crate can also be built directly:

```sh
cargo build --offline --locked --release --manifest-path rust/pqmeta/Cargo.toml
cargo test --offline --locked --manifest-path rust/pqmeta/Cargo.toml
cargo clippy --offline --locked --manifest-path rust/pqmeta/Cargo.toml --all-targets -- -D warnings
cargo fmt --manifest-path rust/pqmeta/Cargo.toml -- --check
```

The direct Cargo build uses Cargo's target directory; `make pqmeta-rust` provides the repository-facing `build/rust/pqmeta` path.

## Usage

```text
pqmeta [--] FILE
pqmeta --help
pqmeta --version
```

Supply exactly one named local regular file. Relative and absolute paths work, and symlinks to regular files are accepted. Use `--` before a dash-leading filename:

```sh
build/rust/pqmeta ./exports/orders.parquet
build/rust/pqmeta ./exports/orders.parquet > orders.metadata.json
build/rust/pqmeta -- -export.parquet
```

`--help` and `--version` must be the sole argument. Unknown options, extra operands, or an omitted operand are usage errors. There is no stdin mode: `pqmeta -- -` names a file literally called `-`.

## JSON output

Success writes a single JSON document followed by one newline, with empty stderr. Array order follows the physical schema and row-group/column order in the footer. The output does not include the input filename or timestamps.

This illustrative example shows a one-column file; byte sizes and offsets depend on the producer:

```json
{
  "total_rows": 2,
  "schema": [
    {
      "path": ["id"],
      "physical_type": "INT64",
      "max_definition_level": 0,
      "max_repetition_level": 0
    }
  ],
  "row_groups": [
    {
      "num_rows": 2,
      "total_byte_size": 128,
      "columns": [
        {
          "path": ["id"],
          "physical_type": "INT64",
          "codec": "SNAPPY",
          "num_values": 2,
          "total_uncompressed_size": 128,
          "total_compressed_size": 80,
          "data_page_offset": 24,
          "dictionary_page_offset": 4
        }
      ]
    }
  ]
}
```

The root object has exactly three fields:

| Field | Meaning |
| --- | --- |
| `total_rows` | Declared file row count, checked against the sum of row-group row counts. |
| `schema` | Ordered physical leaves, including leaves inside nested groups. |
| `row_groups` | Ordered row groups; an empty array is possible for a zero-row file. |

Each schema entry contains `path`, `physical_type`, `max_definition_level`, and `max_repetition_level`. Paths are arrays of original Unicode name segments: `["a.b"]` is one segment and differs from `["a", "b"]`. Definition levels count optional/repeated steps; repetition levels count repeated steps. A required flat column has both levels zero.

Each row group contains `num_rows`, `total_byte_size`, and `columns`. `total_byte_size` is the declared total uncompressed column-data size in bytes. Column entries have these fields:

| Field | Meaning |
| --- | --- |
| `path`, `physical_type` | Column identity and storage type, checked against the corresponding physical schema leaf. |
| `codec` | Declared compression codec; no decompression is performed. |
| `num_values` | Declared column value count, which can differ from the row count for nested/repeated data. |
| `total_uncompressed_size` | Declared uncompressed chunk size in bytes, including page headers. |
| `total_compressed_size` | Declared compressed chunk size in bytes, including page headers. |
| `data_page_offset` | Byte offset of the first data page from the beginning of the file. |
| `dictionary_page_offset` | Byte offset of the dictionary page, or JSON `null` when absent. |

Physical types are `BOOLEAN`, `INT32`, `INT64`, `INT96`, `FLOAT`, `DOUBLE`, `BYTE_ARRAY`, and `FIXED_LEN_BYTE_ARRAY`. Codec names are `UNCOMPRESSED`, `SNAPPY`, `GZIP`, `LZO`, `BROTLI`, `LZ4`, `ZSTD`, and `LZ4_RAW`. A name in this output reports metadata; it does not prove that pages use the declared codec correctly.

## Use before Snowflake staging

Inspect an export before transferring it to a stage:

```sh
build/rust/pqmeta ./exports/orders.parquet > orders.metadata.json
```

Compare the reported row count, physical leaves, row-group sizes, and codec declarations with the export producer's intended output. This can expose an unexpected storage type or uneven row-group layout before transfer. For example, `INT64` alone does not tell you whether values represent numbers or timestamps: logical/converted annotations are not rendered.

The command does not upload files, connect to Snowflake, establish logical type mappings, validate data values, or prove that a load will succeed. Use the producer's schema and normal staging/load checks for those questions.

## Supported files and validation

Supported input is an ordinary plaintext-footer Parquet file with `PAR1` framing and FileMetaData version 1 or 2. Required, optional, and repeated nested groups, empty files, and multiple row groups are supported. Only the header, trailer, and footer are read by seeking; the size of the data region does not determine how much data is read.

The parser checks required fields, known wire types and duplicates, integer bounds, physical/repetition/codec enums, exact schema child arity, ordered schema/column correspondence, row totals, and declared chunk extents. Compressed extents begin at the dictionary page when present. Empty columns can use the Parquet zero data-page offset sentinel when a dictionary extent remains; empty zero-size chunks can also use zero offsets. These checks do not inspect or validate page contents.

Unknown optional metadata is skipped structurally. Unused known metadata is validated and discarded; logical annotations, statistics, and key/value metadata are not included in the output. The complete supported metadata is validated before JSON output begins. JSON is streamed, so repeated long ancestor names can produce output much larger than the footer without retaining that entire output in memory.

## Limits and unsupported input

| Limit | Maximum |
| --- | --- |
| Footer length | 16 MiB, checked before footer allocation. |
| Compact-container/schema nesting | 64 levels. |
| Declared collection length | 100000 elements per collection. |

Encrypted Parquet is unsupported, including encrypted footers and encrypted files with signed plaintext footers. External column `file_path` references, summary metadata requiring external files, unknown format versions, and inputs exceeding the limits are refused with a diagnostic beginning `pqmeta: unsupported:`. No decryption, signature verification, or external-file traversal is attempted.

Stdin, FIFOs, directories, cloud URLs, and object-store access are outside the interface. Concurrent modification of the input is unsupported. Logical/converted annotation rendering, data-page validation, and decompression are outside this utility's current scope.

## Exit status and side effects

| Status | Meaning |
| --- | --- |
| `0` | Successful JSON output, help, or version output. |
| `1` | Invalid, unsupported, unreadable/nonregular input, or a stdout write/flush failure. |
| `2` | Incorrect command-line usage. |

Diagnostics begin `pqmeta:` and are written to stderr. Input and usage failures produce no stdout. An output I/O failure can leave partial JSON; check the exit status before consuming a captured result as complete.

The input is opened read-only. Its content, mode, and modification time are not changed; access time can change. The program creates no sidecars, contacts no services, executes no external programs, and needs no credentials. Shell redirection in the examples creates the output file through the shell.

## References

See the [Parquet file layout](https://parquet.apache.org/docs/file-format/), [metadata format](https://parquet.apache.org/docs/file-format/metadata/), [canonical Thrift definitions](https://github.com/apache/parquet-format/blob/master/src/main/thrift/parquet.thrift), [Parquet encryption layout](https://parquet.apache.org/docs/file-format/data-pages/encryption/), and [Thrift Compact protocol](https://github.com/apache/thrift/blob/master/doc/specs/thrift-compact-protocol.md).
