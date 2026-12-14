# Verification

## C filter previews

Run `make preview-check` on Linux with GNU Make, GCC, Clang, Python 3.11+,
pytest, groff and the usual POSIX tools. The two Python suites build fresh
executables. The shell tests exercise the built sniffcopy and a smoke test
checks termquote. For individual checks use `make sniffcopy-test` or
`make termquote-test`. Run from a clean checkout with no binary overrides.
The full historical suite has [known failures](docs/rust-utilities-validation.md).

## Rust consulting tool verification

Run `make rust-check` from a full checkout with Linux, GNU Make, Python 3.11+,
Rust/Cargo 1.98.0 (validated version), rustfmt, Clippy and groff. Python dependencies
are standard library only. No PyArrow or cloud credentials are needed.

- `make rust-tools`: release builds into `build/rust/{jsoncarve,pqmeta,snslice}`.
- `make rust-test`: public CLI, framing, exact bytes, error and resource regressions.
- `make rust-man-check`: groff lint of the three Rust section-1 manuals.
- `make rust-check`: the above plus Cargo unit tests, fmt, Clippy with warnings
  denied and compilation with `-F unsafe_code` for each standalone crate.

Cargo builds use `--offline --locked`. All crate dependencies are empty. Tests
honor Cargo on PATH or the `CARGO` environment variable and preserve the caller's
Rust configuration. Build outputs stay under ignored `build/` or temporary paths;
standalone Cargo's per-crate `target/` is ignored. `make clean` removes `build/`.

The public CLI suites are `tests/jsoncarve/check.py`, `tests/pqmeta/check.py` and
`tests/snslice/check.py`. They construct independent expected results, including
raw framing and Compact Thrift mutation cases. Separate JSON stderr/descriptor
regressions and Parquet signed-footer/resource regressions preserve concrete
failure cases. See [validation and fixture provenance](docs/rust-utilities-validation.md).

Large Parquet fixtures are losslessly gzip-compressed in Git; tests decompress
them into temporary files. `tests/pqmeta/large-fixtures.json` records original
sizes and SHA256 hashes. Ancestor-path regressions each stream roughly 1 GiB of
JSON through SHA256 under a 256 MiB process address-space limit, without keeping
the output. The splitter test writes about 96 MiB to temporary storage and checks
its exact hash under a 64 MiB process limit. Resource/I/O cases are Linux-specific
and exercise `/dev/full`, procfs-independent file descriptors and POSIX limits.

For a scoped edit, use the relevant script directly; `python3 tests/pqmeta/check.py
suite` verifies fixtures, and `python3 tests/pqmeta/check.py product` exercises the
CLI. Scripts that accept a binary operand should receive `build/rust/<tool>`.

`make test` and `make quality` remain the existing C/infrastructure gates; they do
not imply that the separate Rust gate passed. The historical strategy below is
retained for the C tools.

# Test Strategy

`sysdiff` testing is layered so behavior stays fixture-backed, privilege-free,
and deterministic across hosts. The shell suite (`tests/test_sysdiff.sh`) covers
informational commands and delegates to `tests/test_sysdiff_fixture.sh` for
acceptance of compare status classes 0/1/2, exact sorted stdout, ordering
independence, comments and blank/whitespace-only lines, CRLF equivalence,
resource-limit failures, and empty stdout on error paths. Pytest
(`tests/test_sysdiff.py`) builds a temporary binary with `$CC`/`cc` and strict
C17 flags (it does not reuse `build/sysdiff` from `make`), then covers
help/version, sorted diffs, opaque `file.` keys, NUL rejection, safe escaping
of values/paths/commands, closed-stdout `EPIPE` behavior, and snapshot
byte-limit boundaries. `tests/test_pathaudit.py` encodes the pathaudit contract
and compiles `src/pathaudit.c` into a pytest-owned temporary directory (or
honors `PATHAUDIT_BIN` / `PATHAUDIT_UNDER_VALGRIND` when memory gates supply
them). Smoke (`scripts/smoke.sh` and Agent-Orch `tests/smoke_manifest.json`)
runs the same bounded `tests/check_sysdiff_smoke.py` check: an incremental
sysdiff build and tiny unchanged, changed, and malformed snapshot comparisons.
Both startup and check budgets are ten seconds; full verification uses
`make test` separately, without special privileges. Dynamic analysis is separate: ASan/UBSan rebuild
and re-run the suite; Valgrind wraps the shell suite and `tests/test_sysdiff.py`
with reserved status `99` (not the malformed-fuzz corpus; see Valgrind
Hostile-Input Coverage). Under `SYSDIFF_UNDER_VALGRIND=1`, the fixture suite
skips the 65,536-entry and 16 MiB total-byte limit cases for runtime; those
paths still run on normal and sanitizer gates. Write-to-`/dev/full` checks run
only when `/dev/full` is writable (Linux-oriented). Shell fixtures export
`LC_ALL=C` for locale-stable diagnostics and honor `SYSDIFF_BIN` to select the
binary under test. Internal `tests/test_check_tools.py` covers routed-tool
preflight and is infrastructure, not product compare behavior. Defects should
land as failing regressions before fixes.

## pathaudit PA-W1 Test Strategy

`tests/test_pathaudit.py` pins Low `PA-W1` without widening the CLI.
`test_paw1_self_basename_buffer_is_command_bounded_and_owned` extracts
`symlink_is_self_basename` and requires command-length heap storage plus
cleanup rather than a `PATHAUDIT_MAX_ROOT_LENGTH` automatic `readlink`
buffer. Bare self-link regressions
`test_path_mode_symlink_loop_executable_candidate_is_inspection_error` and
`test_command_mode_symlink_loop_executable_is_inspection_error` keep status
`2`, empty stdout, and the exact escaped `INSPECTION_ERROR_<ELOOP>` bytes.
Paired `--path` / `--command` cases for slash-bearing (`tool -> ./tool`) and
byte-different mutual loops assert no false bare-self diagnostic, no
`MATCH`/`SHADOWED`, and no execution of planted targets. Focused runs use
`PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider
tests/test_pathaudit.py -q`; sanitizer and Valgrind routes reuse
`make pathaudit-sanitize` and `make pathaudit-valgrind`. Host-capability
skips already present in the suite remain honest skips. The sysdiff-centered
smoke manifest may provide transitive suite evidence but is not a dedicated
PA-W1 end-to-end oracle.

## permguard Test Strategy

`tests/test_permguard.py` supplies unit-style coverage for exact CLI bytes,
escaping, the four mode predicates, and statuses 0/1/2; integration coverage
combines parsing, real `lstat`, operand ordering, streaming findings,
continue-after-error behavior, final-symlink rejection, and checked stdout.
Regression cases pin one `lstat` per operand, fixed taxonomy rank, duplicate
operands, mixed hazard/error precedence, ignored `SIGPIPE`, and exact
`STDOUT_WRITE` handling. Filesystem fixtures are isolated below pytest
temporary directories, apply `chmod` after creation, verify the effective
`lstat`-visible bits, and confirm modes and contents remain unchanged.
Hostile-path cases cover spaces, quotes, backslashes, tabs, newlines, control
bytes, DEL, and non-UTF-8 bytes where the host supports them. Stdout-failure
coverage uses usable `/dev/full` and a pipe whose read end is closed, requiring
status 2 and the exact diagnostic rather than signal termination. Sanitizer
coverage runs through `make test-asan`, `make test-ubsan`, and
`make permguard-sanitize`; Valgrind coverage runs through
`make test-valgrind` and `make permguard-valgrind`, with
`PERMGUARD_BIN` selecting the temporary binary and
`PERMGUARD_UNDER_VALGRIND=1` enabling memcheck wrapping. Capability-dependent
fixtures must give an explicit skip reason and are never counted as passes.

## User journey execution verification

Governed-workflow user simulation is a distinct evidence layer. The immutable
repository-owned journey manifest is checked for its pinned authority before a
result is accepted; every required journey and AC trace must remain present.
Paths are resolved from the canonical governed workspace root, and every
claimed command is parsed into argv tokens and checked against an allowlisted
argv prefix token by token. Only a matching argv is re-executed directly,
without a shell, using the governed workspace root as `cwd`; shell operators,
malformed or unmatched claims, wrong-cwd claims, exit-code or observed-output
mismatches, and zero verifiable claims fail closed.

The canonical user-test `result.json` artifact contains `journeys` and `findings`.
Under the user-test `result.json` schema, `commands_run` must be an array of objects and not strings (e.g. `{"command": "build/sysdiff --help", "exit_code": 0}`). Each
journey records its name, status, concrete `steps_taken`, and `commands_run`;
each command claim records `command` and integer `exit_code`, with
`stdout_contains` only when observed. A failed journey needs a complete
actionable finding with `id`, `severity`, `journey`, `problem`, `reproduction`,
`expected`, `actual`, and `proposed_fix`, plus only the permitted optional
evidence fields.

Keep the three evidence types separate: deterministic smoke runs bounded
sysdiff compare fixtures; user simulation records and verifies
the declared journey claims; diff review independently inspects the contract,
plan, playbook, tests, and evidence. Passing one does not prove the others.
This repair changes no utility CLI or user-visible command, so the man-page
phase is intentionally omitted; this section is not a release or new sysdiff
behavior claim.

## Valgrind Hostile-Input Coverage

Distinguish two layers: ordinary hostile-input regression coverage proves the
parser reject-closes malformed snapshots (exit 2, empty stdout) via
`PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -p no:cacheprovider tests/test_sysdiff_malformed_fuzz.py -q`,
and memcheck coverage proves the same paths under Valgrind. Evidence for the
ordinary corpus requires both pytest collection and execution of at least one
test; collecting without running is not proof. Under `make test-valgrind`,
the full `pytest tests/ -q` tree runs with `SYSDIFF_UNDER_VALGRIND=1`, and
shell fixtures plus `tests/test_sysdiff.py` prepend Valgrind, but
`tests/test_sysdiff_malformed_fuzz.py` ignores that flag and invokes `sysdiff`
directly, so the malformed-snapshot corpus is not covered by Valgrind unless
existing executable evidence proves otherwise (none does today; corpus cases
may still execute unwrapped under that gate). Residual risk is that leak or
use-after-free defects unique to hostile parse cleanup can escape the
Valgrind gate while the ordinary corpus still passes. Smallest future action
to close the gap: wrap `run_compare_case` with the existing Valgrind helpers
from `tests/test_sysdiff.py` and raise timeouts when
`SYSDIFF_UNDER_VALGRIND=1`. This section does not claim a Valgrind or
`make quality` gate was executed in the documentation repair step.

## Running the Tests

Build the binary first with `make` (or `make sysdiff`); output is
`build/sysdiff`. `make pathaudit` compiles pathaudit under mktemp only and does
not write a workspace binary. Functional checks:

```sh
make test
python3 -m pytest tests/ -q
bash tests/test_sysdiff_fixture.sh
./scripts/smoke.sh
```

`make test` runs `test-suite`: `tests/test_sysdiff.sh` with `SYSDIFF_BIN`
pinned to `build/sysdiff`, then pytest with that same pin and with ambient
`PATHAUDIT_BIN` / `PATHAUDIT_UNDER_VALGRIND` scrubbed so a stale override
cannot redirect the pathaudit contract suite. Memory gates still set those
variables deliberately on their own pytest invocations. For the full
declared release gate (compilers, formatters, static analysis, man-check,
tests, sanitizers, Valgrind):

```sh
make quality
```

To assemble the unpublished release-candidate source archive under
`artifacts/` (`sysdiff-release.tar.gz` plus `sysdiff-release.tar.gz.sha256`),
run `make release` after tests pass. Member selection uses `git ls-files` over
`RELEASE_PATHSPECS` (tracked product paths only). Ordinary `make clean` does
not remove those artifacts. Confirm the digest with
`(cd artifacts && sha256sum -c sysdiff-release.tar.gz.sha256)`
(the checksum names the archive basename beside the tarball),
then extract under `/tmp` and run `make -C <extract>/sysdiff-release clean test`.
Pytest `test_release_archive_checksum_verifies_beside_archive` pins that
path form without rewriting the live `artifacts/` deliverable;
`test_release_excludes_untracked_files` pins the tracked-only selection.

Individual analysis targets include `make sanitizer-test`, `make asan-test`,
`make ubsan-test`, and `make valgrind-test` (the Valgrind target cleans and
rebuilds with GCC first, then sets `SYSDIFF_UNDER_VALGRIND=1` and
`PATHAUDIT_UNDER_VALGRIND=1`). Override the binary with
`SYSDIFF_BIN=/path/to/sysdiff` when running shell fixtures directly, or
`PATHAUDIT_BIN=/path/to/pathaudit` for pathaudit pytest. View man pages with
`man -l man/sysdiff.1` and `man -l man/pathaudit.1`; lint them with
`make man-check`.
Do not treat this documentation file as proof that those commands were executed
in the current documentation-writing step; run them locally or in CI when
verifying a change. Set `CC` to select the compiler used by the default build
and by pytest’s `sysdiff_bin` / `pathaudit_bin` fixtures. Maintainers: keep
shell goldens, parametrize cases, and man-page EXAMPLES aligned when changing
output or limits; ownership and cleanup expectations for parse buffers are
documented in `architecture.md`.
