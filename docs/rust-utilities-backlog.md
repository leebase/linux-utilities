# Rust utility scope and backlog

These are future options, not delivered features or scheduled work. Each requires
an explicit scope decision, a concrete user case and new acceptance tests.

| Tool | Outside current scope | Entry condition |
| --- | --- | --- |
| jsoncarve | Top-level scalar extraction | A caller needs scalar values and defines unambiguous boundaries in noisy text |
| jsoncarve | Query, repair, schema validation or canonicalization | A separate transformation contract preserves the existing exact-byte extraction mode |
| jsoncarve | Multiple files, compression, network or service operation | A concrete workflow justifies separate I/O behavior and resource limits |
| jsoncarve | Configurable input/candidate/depth limits | Measured valid workload exceeds 64 MiB input, 1 MiB candidate or depth 256 and a bounded-memory design is reviewed |
| jsoncarve | Consolidate repeated output-error diagnostics | A user-facing failure transcript demonstrates the need without changing error precedence |
| pqmeta | Logical/converted type annotations | An engagement needs semantic type interpretation and specifies exact output/version compatibility |
| pqmeta | Page decoding, decompression, checksums or Snowflake load validation | A separate integrity/load contract and suitable independent fixtures are approved |
| pqmeta | Encrypted footers or column metadata | Key handling, format scope and security review are explicitly authorized |
| pqmeta | External column files or summary metadata | Ownership of all referenced files and safe path resolution are specified |
| pqmeta | Footer >16 MiB, nesting >64 or collections >100000 | Real valid files justify revised limits and bounded-resource acceptance |
| pqmeta | Stdin, cloud URLs or object stores | A seekable-input or access contract is approved; current input remains one named local regular file |
| pqmeta | Racing adversaries or restoring atime | A concrete threat/side-effect contract requires it; current files must remain stable during inspection |
| snslice | Header replication, format conversion or value validation | A concrete downstream loader requires it and byte-preservation changes are explicit |
| snslice | Compression, cloud staging or uploads | A separate transport/compression contract is approved; callers currently use external pipelines |
| snslice | Resume, retry, manifest or run-wide rollback | A user workflow defines collision, partial failure and durability semantics |
| snslice | Records >16 MiB or strict maximum chunk bytes | Real record sizes justify a new memory/oversize-record policy |
| snslice | Detect operating-system errors reported only by close | A safe Rust API can expose them without changing the no-unsafe/no-dependency contract; current flush and sync_all are checked |

All tools exclude network access, background services and hidden runtime commands.
The current build keeps three independent standard-library-only crates. Shared
frameworks, dependencies and new packaging need demonstrated value and review.
