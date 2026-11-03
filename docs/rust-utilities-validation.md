# Rust utility validation and provenance

The first Rust previews were completed and independently reviewed on 2026-11-02.
The repository integrates the exact accepted `Cargo.toml`, `Cargo.lock` and
`src/main.rs` bytes from these source snapshots:

| Utility | Accepted source commit |
| --- | --- |
| jsoncarve | `9c1a10d39070524715ef5e3e633679c33048ce4e` |
| pqmeta | `076b5651de16cc51989196ae1f2162d91e8f509a` |
| snslice | `a56d276f253b8de1674aba85a9edd30355f4255d` |

These are isolated review snapshot identifiers, not release tags or promises
that those commits are ancestors of this repository's main branch. The source
is directly available under `rust/<tool>` in this checkout. Public guides,
manuals and build/test paths were integrated separately; no parser changes were
made during publication. The root MIT license applies to all three.

## Reproduce the checks

```sh
make rust-check
make install-rust DESTDIR="$PWD/stage" prefix=/usr/local
stage/usr/local/bin/jsoncarve --version
stage/usr/local/bin/pqmeta --version
stage/usr/local/bin/snslice --version
make uninstall-rust DESTDIR="$PWD/stage" prefix=/usr/local
```

Use a clean staging directory. The explicit install places the Rust snslice
manual at `share/man/man1/snslice.1`. Repository `man/snslice.1` is the historical
C manual; `man/snslice-rust.1` is the Rust source manual.

The gate uses offline locked builds and checks each crate with Cargo tests,
rustfmt, Clippy (warnings denied) and `rustc -F unsafe_code`. Public CLI tests
verify actual executable output, statuses and side effects rather than trusting
help text. See TESTING.md for required tools and resource use. Rust/Cargo 1.98.0
is the tested toolchain; no lower minimum version has been established.

## Fixture and regression provenance

`tests/pqmeta/generate_fixtures.py` documents six ordinary Parquet fixtures
generated with PyArrow 25.0.1. The expected `.json` files come from PyArrow's
metadata API, independently of pqmeta: uncompressed, Snappy, Gzip, Zstd, empty
and INT96 cases, including nested/list columns, nullable fields, multiple row
groups and a literal dot in a field name. PyArrow is needed only to regenerate
these fixtures, not to build, run or test the utility. Regeneration is an
intentional fixture change and must be reviewed with its expected JSON.

`tests/pqmeta/check.py` also contains an independent Compact Thrift encoder for
malformed metadata, enums, framing, offset and schema cases. The signed-footer
regression distinguishes an actual encrypted plaintext-footer layout from
unsigned trailing garbage and an ordinary empty-file control. No encryption or
decryption capability is implied.

Large unused-metadata and ancestor-path regressions preserve the input bytes
that exposed memory amplification. Gzip compression keeps them small in Git;
`tests/pqmeta/large-fixtures.json` records uncompressed sizes and SHA256 hashes.
The tests expand these into temporary files, check valid output and malformed
empty stdout under 256 MiB limits, and hash the large streamed outputs.

JSON tests independently assert strict grammar, Unicode, huge numbers, exact
byte sequences, recovery, nesting/input/candidate boundaries, diagnostic bounds
and observed I/O errors. Rust can replace descriptors closed before startup
with `/dev/null`; the descriptor regression distinguishes that native behavior
from genuinely open wrong-direction descriptors which must report I/O failure.
Stderr failures must not panic or replace the intended error status.

Splitter tests cover CSV multiline/doubled quotes, NDJSON final delimiters,
threshold boundaries, non-UTF-8 names, collisions, incomplete-chunk cleanup,
real I/O failures and byte-exact streaming under bounded memory. These establish
framing behavior, not full CSV or JSON semantic validation.

## Publication boundary

These tools are source previews, each reporting version 0.1.0. This delivery does
not create a release tag or a supported binary distribution. Existing sysdiff
archives and legacy C quality gates remain distinct from the Rust gate. Source
reviews and final integration verification support this publication; historical
workflow receipts remain historical and are not changed into successful runs.

## Integration verification

The integrated `make rust-check` passed: three offline builds, public CLI suites,
concrete I/O/resource regressions, Cargo tests, formatting, Clippy and unsafe-code
denial. Guides/manuals received independent cross-review and groff lint.
Independent staged install/uninstall checks verified exactly three binaries and
three manuals, correct modes, paths containing spaces and preservation of
unrelated files. Existing binaries install without invoking Cargo; missing or
stale binaries trigger the appropriate offline builds. The existing sysdiff
source distribution extracted, built and passed its product tests.

The existing checkout-wide `make test` also exercises retired workflow fixtures.
On a clean current-main baseline, 37 selected historical tests fail because
generated workflow artifacts or scratch state are absent. The integrated
candidate has the same 37 failures, with no new failures in that comparison.
The README's openunlink NFS/link-count disclaimer was restored after the suite
caught its omission, and the corresponding documentation regression passed.
Authorized Makefile integrity pins were advanced in tests and three historical
verifiers; their assertions and utility source pins remain enforced. This is
not a claim that the entire historical suite is green in a fresh checkout.
