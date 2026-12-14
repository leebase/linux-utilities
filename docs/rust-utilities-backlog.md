# Rust utilities for Snowflake and AI consulting

**Proposed build order · 14 December 2026.** These ten names are proposals.
The [catalog](../README.md) lists what runs today. The first three address
questions a consultant can answer from a pair of exports or an existing model
run. All examples use synthetic data.

## Design limits for every proposal

- One standalone executable per job. Safe Rust with `#![forbid(unsafe_code)]`,
  the standard library only, a committed lockfile and offline builds. No external
  crates, dynamic plug-ins, FFI, subprocesses, SDKs, model calls or database
  connections. No dependency on another utility at runtime.
- Consume explicit local files or stdin. Start with an exact documented TSV
  projection where practical (UTF-8, LF, fixed header, no embedded tabs or
  newlines). Require sorted inputs for merge comparisons. Reject invalid order,
  ambiguous duplicates and malformed fields. Never silently skip a row.
- Stream with explicit limits on record length, nesting and retained keys.
  Use checked integer or fixed-point arithmetic. Fail on overflow or excess
  precision. Keep currencies, rates, time windows and units explicit.
- Emit deterministic, versioned evidence to stdout. Keep raw payloads and
  personal data out of diagnostics. Use only approved identifiers in reports.
  Exit 0 for a complete result within policy, 1 for a complete result with
  findings, 2 for invalid input, limits or I/O failure. Discard partial results
  on 2. Test broken pipes, boundary sizes, empty inputs and reproducible output.
- Before building, obtain one representative sanitized input and the expected
  client-facing report. Before shipping, require an independent oracle,
  failure fixtures, a resource-limit test, a guide and a section-1 manual.

## Priority and rationale

Rank reflects consulting judgment, not measured customer demand. Prefer a
clear acceptance decision, reuse across engagements and a small first version.
Size **S** means one bounded scan or sorted merge. **M** adds a structured
parser, multiple joins or additional policy choices.

| Rank | Proposed command | Decision it supports | Size |
|---:|---|---|:---:|
| 1 | `loadproof` | Can we sign off the agreed migration control totals? | S |
| 2 | `grantdelta` | Did an access cleanup change exactly the approved grants? | S |
| 3 | `evaldiff` | Did a model or prompt change break previously passing cases? | S |
| 4 | `creditshift` | Which warehouses explain the increase in daily credits? | S |
| 5 | `jsonshape` | Can the consuming application accept each recovered AI response? | M |
| 6 | `fileledger` | Which expected files are missing, repeated or rejected after loading? | M |
| 7 | `tokenledger` | Which AI workflows exceed their agreed usage cost? | M |
| 8 | `pqdrift` | Which physical schema changes need review before staging? | M |
| 9 | `keywalk` | Which business keys explain an unresolved reconciliation gap? | S |
| 10 | `citecheck` | Can a reviewer locate every cited span in a frozen evidence set? | M |

## First three builds

### 1. loadproof · migration acceptance

Compare two sorted control exports keyed by dataset, partition and currency.
Each carries a row count, null count and signed amount in minor units. Report
missing and extra groups, exact per-metric deltas (target minus source) and
matched group counts. Require identical control definitions and snapshot
windows. An aggregate match cannot establish row-level equality.

Proposed invocation: `loadproof source.tsv target.tsv`. With one partition,
the following two rows would be in **separate files** under the same header.

```text
dataset  partition   currency  rows  nulls  amount_minor
orders   2026-11-01  USD       3     0      10500
orders   2026-11-01  USD       3     0      10499
```

Expected finding: `orders 2026-11-01 USD amount_minor -1`, exit 1. Also test
opposite one-cent errors in two partitions that cancel globally, one absent
partition, duplicate keys and equal negative refund totals. This comes first
because it turns two small exports into repeatable cutover evidence without
moving individual transactions.

### 2. grantdelta · access review

Merge sorted before/after direct-grant exports and an approved change list.
Identify grants by exact, separate fields for grantee type, grantee, object
type, qualified object components, privilege and grant option. Preserve case.
Emit applied, unexpected and approved-but-missing changes. Treat an option
change as removal plus addition. Do not infer effective permissions or execute SQL.

**Acceptance:** removing the requested grant while adding an unrelated one
must still exit 1. An approved removal that never happened must also surface.
An exact match exits 0. This fits a fixed-scope remediation handoff with
a smaller input contract than full role inheritance analysis.

### 3. evaldiff · AI regression review

Merge sorted baseline and candidate verdict exports by suite version and case
ID. Each row has a pass/fail verdict and a critical flag. Report regressions,
recoveries, additions and omissions separately. Require comparable suite
versions and fixed critical flags. Any regression, missing case or unreviewed
addition requires review. Highlight critical failures even when persistent.
Use existing verdicts. No model-based judging or prompt text is needed.

**Acceptance:** one recovery and one new critical failure leave the pass
rate unchanged. Report both IDs, label the critical failure and exit 1.
Reject duplicate IDs. This gives a client a concrete reason to hold a change
even when the headline metric looks good.

## Follow-on cases

| Rank | First useful input and output | Acceptance example and boundary |
|---:|---|---|
| 4 | **creditshift** compares two sorted warehouse/day exports aligned by day index over equal complete windows. Rank credit increases with a bounded top-K and report new or retired warehouses. | A +12 credit jump and a −12 drop must both remain visible. Flag missing days. Require explicit zeros. No dollar or savings estimate. |
| 5 | **jsonshape** checks RFC 7464 objects from `jsoncarve` against a short list of required top-level keys and primitive types. Emit sequence numbers and violations. | Distinguish absent, null and wrong type in multiline objects. Reject duplicate keys after unescaping. No schema inference or JSON repair. |
| 6 | **fileledger** matches a sorted delivery manifest to exported load attempts by exact relative path and batch ID. Show missing, failed, unexpected and multiple successful loads. | A failed retry followed by success counts once. Two successes trigger review. Preserve directory prefixes. No bucket listing or claims about unrecorded attempts. |
| 7 | **tokenledger** applies an explicit local price table to sorted model usage by model, rate version and workflow. Report estimated cost and unknown coverage. | Test a rate change and distinct cached-input prices. Refuse a total on missing rates or overlapping token categories. No tokenization or billing claim. |
| 8 | **pqdrift** compares two saved `pqmeta` JSON reports by ordered path segments, physical type, repetition and definition levels. Emit additions, removals, reorderings and changes. | Distinguish a literal `a.b` from nested `a`, `b`. Flag an optionality change. No page decoding or logical compatibility claim. |
| 9 | **keywalk** merges sorted pseudonymous key lists from one flagged partition. Report multiplicity differences and capped examples. | Two copies versus one must surface even with equal distinct-key counts. No raw row export. Lower priority because key-level access can be harder to obtain. |
| 10 | **citecheck** checks exported citation IDs and byte ranges against a sorted manifest of frozen document IDs and byte lengths. Report missing IDs and invalid half-open spans. | Accept a span ending exactly at EOF. Reject reversed, empty and past-EOF spans. This checks reachability only. A human still judges whether evidence supports a claim. |

Reorder when an engagement supplies a recurring example and an acceptance
decision. Keep platform integrations, SQL execution, automatic remediation
and general-purpose parsing frameworks outside these tools.

## Existing tools · deferred enhancements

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
