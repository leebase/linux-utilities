# Contributing

Keep utilities small, auditable and focused on their documented contracts. Use
C17 for existing C tools and safe, standard-library-only Rust for the consulting
tools under `rust/`. Do not add networking, telemetry or background work.

Read the utility guide and tests first. Add deterministic regressions for behavior
changes, preserve exact byte and exit-status contracts, and document intentional
changes in the guide, section-1 manual and CHANGELOG. Include useful command
examples and explicit limits; avoid claiming that metadata inspection validates
file contents or that stream framing validates JSON/CSV values.

For Rust work run `make rust-check`; the tested toolchain is Rust/Cargo 1.98.0 and
Python 3.11+. Keep lockfiles committed and builds offline. Dependencies require a
specific rationale and independent review. For C work run `make quality` with the
tools described in TESTING.md and QUALITY.md. Material build/install changes also
need a staged DESTDIR check. Preserve unrelated changes and historical evidence.

Existing C and Rust snslice implementations remain separately addressable in the
checkout. Document which implementation a change affects. Rust installation is
explicit through `make install-rust`; the sysdiff release/install route stays
separate. See OPERATE.md for current work conventions and SECURITY.md for reports.
