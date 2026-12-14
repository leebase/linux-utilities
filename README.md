# Linux Utilities

Small, auditable Linux command-line tools for local inspection and data preparation.
The tools have no third-party runtime dependencies, network access, telemetry or
background services. Existing utilities use C17; the new consulting tools use safe,
standard-library-only Rust.

| Utility | Purpose | Status |
| --- | --- | --- |
| [sysdiff](docs/sysdiff.md) | Compare explicit `key=value` system snapshots | Released v0.1.0 |
| [pathaudit](docs/pathaudit.md) | Find risky, missing or shadowed command search paths | C preview |
| [permguard](docs/permguard.md) | Inspect dangerous permission bits on named paths | C preview |
| [openunlink](docs/openunlink.md) | Find zero-link files held open by one process | C preview |
| [treehash](docs/treehash-first-slice-contract.md) | Compute deterministic SHA-256 Merkle hashes and manifests | C preview |
| [agentwatch](docs/agentwatch-first-slice-contract.md) | Inspect a named process and its descendants through procfs | C preview |
| [sniffcopy](docs/sniffcopy.md) | Audit a single-line CSV/TSV stream while copying its bytes unchanged | C preview |
| [termquote](docs/termquote.md) | Render raw agent logs as printable ASCII with preserved line feeds | C preview |
| [jsoncarve](docs/jsoncarve-rust.md) | Recover exact strict JSON objects/arrays from noisy AI output | Rust preview, version 0.1.0 |
| [pqmeta](docs/pqmeta.md) | Inspect local Parquet physical schema and row-group metadata | Rust preview, version 0.1.0 |
| [snslice](docs/snslice-rust.md) | Split CSV or NDJSON on complete record boundaries | Rust preview, version 0.1.0 |

## Start with a consulting task

- **Checking an export?** Use `sniffcopy` for single-line delimited records. For
  CSV with quoted newlines, use Rust `snslice` to split at record boundaries.
  Use `pqmeta` for Parquet metadata.
- **Reviewing a model run?** Use `termquote` to display raw logs. Give the
  original bytes to `jsoncarve` when extracting JSON. Escaping first changes the data.

See [consulting examples](docs/consulting-workflows.md) and the
[ranked Rust backlog](docs/rust-utilities-backlog.md) for proposed tools.

## Build the Rust consulting tools

Use Linux, GNU Make and a Rust toolchain with Cargo, rustfmt and Clippy. The
validated toolchain is Rust/Cargo 1.98.0; an older minimum version is not established.
The three independent crates have committed lockfiles and no external crates.
Builds work offline after the toolchain is installed.

```sh
git clone https://github.com/leebase/linux-utilities.git
cd linux-utilities
make rust-tools
build/rust/jsoncarve --help
build/rust/pqmeta --help
build/rust/snslice --help
```

Individual targets are `make jsoncarve-rust`, `make pqmeta-rust` and
`make snslice-rust`. Direct Cargo commands are documented in each guide.

Recover JSON from a noisy model transcript:

```sh
printf 'model reply: {"ok":true} trailing prose\n' | build/rust/jsoncarve > reply.jsonseq
```

The output uses RFC 7464 JSON text sequences: byte `0x1e`, the original JSON
value, then LF. It is **not NDJSON** and must not be passed directly to the NDJSON
mode of `snslice`. Check the final exit status before accepting a recovered prefix.

Inspect a Parquet export before staging and split a separate NDJSON export:

```sh
build/rust/pqmeta tests/pqmeta/fixtures/zstd.parquet > metadata.json
mkdir chunks
printf '{"id":1}\n{"id":2}\n' | build/rust/snslice -r 1 -d chunks
```

`pqmeta` inspects metadata without decoding pages. It does not establish page
integrity or Snowflake load compatibility. `snslice` cuts after a complete record
reaches either threshold, so a chunk can exceed a byte threshold. It does not
replicate CSV headers. See [consulting workflows](docs/consulting-workflows.md) for
examples, contracts and limits.

## Install or stage the Rust tools

Installation is explicit and installs all three Rust tools plus their manuals:

```sh
make install-rust DESTDIR="$PWD/stage" prefix=/usr/local
# Or, after reviewing the staged files:
sudo make install-rust
```

`make uninstall-rust` removes those executables and manuals from the selected
prefix. It does not restore an executable that installation replaced. Rust
`snslice` installs as `snslice`; select the intended prefix if a C preview or
another executable already uses that name. In the checkout the Rust binaries
live under `build/rust/`, separately from C builds. The historical C snslice source,
contract and manual remain at `src/snslice.c`, `docs/snslice-first-slice-contract.md`
and `man/snslice.1`; the Rust manual is `man/snslice-rust.1`.

## Verify and read the manuals

```sh
make rust-check
man -l man/jsoncarve.1
man -l man/pqmeta.1
man -l man/snslice-rust.1
```

The Rust gate requires Python 3.11+ and groff, and runs offline builds, unit tests,
CLI regressions, bounded-memory checks, formatting, Clippy and unsafe-code denial.
It needs no PyArrow installation. Some resource tests stream more than 1 GiB
through a hash without retaining that output. Details and fixture provenance are in
[TESTING.md](TESTING.md) and [Rust validation](docs/rust-utilities-validation.md).

## C stream filters

```sh
make sniffcopy termquote
printf 'id,amount\n1,12.50\n' | build/sniffcopy --csv
printf 'agent\033[0m\n' | build/termquote
make preview-check
```

Both are source previews in the full checkout. Neither ships inside the
`sysdiff` archive or installs with `make install`. Read their manuals with
`man -l man/sniffcopy.1` and `man -l man/termquote.1`.

## Existing C tools

`make` builds `build/sysdiff`; `make install` and `make uninstall` manage only
`sysdiff`, with the same `prefix` and `DESTDIR` conventions. The existing C quality
route remains `make quality`, and `make test` runs its Python and shell tests.
The Rust tools have their own explicit gates and are not included in the existing
sysdiff source/release archives (`make dist` and `make release`). Obtain their
source from a full checkout or a Git commit archive.

`openunlink` reports only stable regular files whose observed `st_nlink` is zero.
Status 0 does not prove that no deleted file exists: NFS silly-rename files can
retain a positive link count and are outside that report. See its guide for the
one-process scope and race limitations.

Build C previews directly using their guides/contracts; for example:

```sh
mkdir -p build
cc -std=c17 -Wall -Wextra -Wpedantic -Werror -O2 \
  -D_POSIX_C_SOURCE=200809L -D_FILE_OFFSET_BITS=64 -o build/snslice src/snslice.c
```

See [TESTING.md](TESTING.md), [QUALITY.md](QUALITY.md),
[CONTRIBUTING.md](CONTRIBUTING.md) and [OPERATE.md](OPERATE.md) for development.
[SECURITY.md](SECURITY.md) describes security reporting. License: [MIT](LICENSE).
