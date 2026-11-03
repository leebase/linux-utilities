# Optional Rust previews. Legacy C targets and sysdiff packaging stay separate.
CARGO ?= cargo
export CARGO
RUST_TOOLS := jsoncarve pqmeta snslice
RUST_TARGET_DIR := $(CURDIR)/build/rust-target

.PHONY: rust-tools jsoncarve-rust pqmeta-rust snslice-rust rust-test rust-check rust-man-check install-rust uninstall-rust

rust-tools: $(addsuffix -rust,$(RUST_TOOLS))

jsoncarve-rust pqmeta-rust snslice-rust: %-rust: build/rust/%

build/rust/%: rust/%/Cargo.toml rust/%/Cargo.lock rust/%/src/main.rs
	CARGO_TARGET_DIR="$(RUST_TARGET_DIR)" $(CARGO) build --release --offline --locked --manifest-path rust/$*/Cargo.toml
	mkdir -p build/rust
	install -m 755 "$(RUST_TARGET_DIR)/release/$*" "$@"

rust-test: rust-tools
	$(PYTHON) tests/jsoncarve/check.py
	$(PYTHON) tests/jsoncarve/stderr_regression.py build/rust/jsoncarve
	$(PYTHON) tests/jsoncarve/stdio_regression.py build/rust/jsoncarve
	$(PYTHON) tests/pqmeta/check.py suite
	$(PYTHON) tests/pqmeta/check.py product
	$(PYTHON) tests/pqmeta/amplification_regression.py
	$(PYTHON) tests/pqmeta/ancestor_regression.py build/rust/pqmeta
	$(PYTHON) tests/pqmeta/signed_footer_regression.py build/rust/pqmeta
	$(PYTHON) tests/snslice/check.py suite
	$(PYTHON) tests/snslice/check.py product

rust-check: rust-test rust-man-check
	@set -e; for tool in $(RUST_TOOLS); do \
		CARGO_TARGET_DIR="$(RUST_TARGET_DIR)" $(CARGO) test --offline --locked --manifest-path rust/$$tool/Cargo.toml; \
		$(CARGO) fmt --check --manifest-path rust/$$tool/Cargo.toml; \
		CARGO_TARGET_DIR="$(RUST_TARGET_DIR)" $(CARGO) clippy --offline --locked --all-targets --manifest-path rust/$$tool/Cargo.toml -- -D warnings; \
		CARGO_TARGET_DIR="$(RUST_TARGET_DIR)" $(CARGO) rustc --offline --locked --manifest-path rust/$$tool/Cargo.toml -- -F unsafe_code; \
	done

rust-man-check:
	@set -e; for page in man/jsoncarve.1 man/pqmeta.1 man/snslice-rust.1; do \
		groff -man -Tutf8 -ww -z "$$page"; \
	done

# Explicit opt-in: this installs the Rust snslice under the name snslice.
install-rust: rust-tools
	install -d "$(DESTDIR)$(bindir)" "$(DESTDIR)$(man1dir)"
	@set -e; for tool in $(RUST_TOOLS); do \
		install -m 755 "build/rust/$$tool" "$(DESTDIR)$(bindir)/$$tool"; \
	done
	install -m 644 man/jsoncarve.1 "$(DESTDIR)$(man1dir)/jsoncarve.1"
	install -m 644 man/pqmeta.1 "$(DESTDIR)$(man1dir)/pqmeta.1"
	install -m 644 man/snslice-rust.1 "$(DESTDIR)$(man1dir)/snslice.1"

uninstall-rust:
	rm -f "$(DESTDIR)$(bindir)/jsoncarve" "$(DESTDIR)$(bindir)/pqmeta" "$(DESTDIR)$(bindir)/snslice"
	rm -f "$(DESTDIR)$(man1dir)/jsoncarve.1" "$(DESTDIR)$(man1dir)/pqmeta.1" "$(DESTDIR)$(man1dir)/snslice.1"
