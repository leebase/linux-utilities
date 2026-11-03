# Agent Guide: Linux Utilities

Build small, auditable Linux command-line tools with explicit input, output,
resource and failure contracts. Existing tools use C17. The consulting utilities
jsoncarve, pqmeta and snslice use safe Rust with only the standard library.

## Start here

Read README.md, context.md, result-review.md and sprint-plan.md. Consult the
utility guide and its tests before changing behavior. Historical Agent-Orch
playbooks and repair records remain evidence, not instructions to start work.
Agent-Orch is retired for current work; do not launch it. Use the caller's current
supervision instructions and independent review of final material changes.

## Constraints

- Keep each utility intentionally small and auditable.
- Preserve exact bytes, exit statuses and documented limits.
- No unnecessary dependencies, networking, telemetry or hidden background work.
- Rust crates live independently under rust/<tool>, with committed Cargo.lock;
  no root Cargo workspace. Keep unsafe code forbidden.
- Existing C code retains strict ISO C17 and POSIX feature-test flags.
- Preserve unrelated work and historical run evidence.

## Verification and documentation

For Rust changes run make rust-check; for C changes use the relevant focused
checks and make quality. Test material build/install changes in a clean checkout
and stage installations with DESTDIR. Keep guides, section-1 manuals, README,
TESTING and CHANGELOG consistent. Update context.md, result-review.md and
sprint-plan.md after meaningful delivery. Record unsupported expansion ideas with
entry conditions in docs/rust-utilities-backlog.md.

Existing sysdiff archives remain C-focused. The optional rust.mk inclusion must
not make those archives depend on Rust files or toolchains. Makefile integrity
pins in historical regression modules must match explicitly authorized changes;
do not remove their assertions or change unrelated expected behavior.
