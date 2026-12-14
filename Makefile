CC ?= cc
CFLAGS ?= -std=c17 -Wall -Wextra -Wpedantic -Werror -O2
PYTHON ?= python3
SHELL := /bin/bash

SRC := src/sysdiff.c
PATHAUDIT_SRC := src/pathaudit.c
PERMGUARD_SRC := src/permguard.c
OPENUNLINK_SRC := src/openunlink.c
AGENTWATCH_SRC := src/agentwatch.c
# Permguard-only POSIX feature-test flag. Keep as a dedicated := variable so
# callers who replace CFLAGS cannot drop the platform-header lstat prototype
# contract (PG-PORT-505). Applied on every permguard compile/analyze route.
PERMGUARD_POSIX_CFLAGS := -D_POSIX_C_SOURCE=200809L
# Openunlink platform feature-test flags. Keep as a dedicated := variable so
# callers who replace CFLAGS cannot drop the POSIX/large-file contract.
# Applied on every openunlink compile/analyze route.
OPENUNLINK_PLATFORM_CFLAGS := -D_POSIX_C_SOURCE=200809L -D_FILE_OFFSET_BITS=64
AGENTWATCH_PLATFORM_CFLAGS := -D_GNU_SOURCE
# Ordinary product binary. Keep under build/ so .gitignore covers it; do not
# emit a top-level ./sysdiff. Instrumented ASan/UBSan/Valgrind builds use mktemp.
# pathaudit, permguard, and openunlink have no workspace binary target; quality
# recipes compile them under mktemp.
BIN := build/sysdiff
AGENTWATCH_BIN := build/agentwatch
MANPAGE := man/sysdiff.1
PATHAUDIT_MANPAGE := man/pathaudit.1
PERMGUARD_MANPAGE := man/permguard.1
OPENUNLINK_MANPAGE := man/openunlink.1
ALL_SRCS := $(SRC) $(PATHAUDIT_SRC) $(PERMGUARD_SRC) $(OPENUNLINK_SRC) $(AGENTWATCH_SRC)
ALL_MANPAGES := $(MANPAGE) $(PATHAUDIT_MANPAGE) $(PERMGUARD_MANPAGE) $(OPENUNLINK_MANPAGE)
STRICT_WARNINGS := -std=c17 -Wall -Wextra -Wpedantic -Werror
STRICT_CFLAGS := $(STRICT_WARNINGS) -O2
ASAN_CFLAGS := $(STRICT_WARNINGS) -O1 -g -fsanitize=address -fno-omit-frame-pointer
UBSAN_CFLAGS := $(STRICT_WARNINGS) -O1 -g -fsanitize=undefined -fno-omit-frame-pointer
VALGRIND_CFLAGS := $(STRICT_WARNINGS) -O1 -g -fno-omit-frame-pointer
CLANG_TIDY_CHECKS := clang-analyzer-*,bugprone-*,performance-*,portability-*,-bugprone-easily-swappable-parameters,-clang-analyzer-security.insecureAPI.DeprecatedOrUnsafeBufferHandling
PYTEST_NO_CACHE := PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m pytest -p no:cacheprovider

DESTDIR ?=
prefix ?= /usr/local
bindir ?= $(prefix)/bin
mandir ?= $(prefix)/share/man
man1dir ?= $(mandir)/man1

DIST_DIR := dist
DIST_ARCHIVE := $(DIST_DIR)/sysdiff-source.tar.gz
DIST_CHECKSUM := $(DIST_DIR)/sysdiff-source.tar.gz.sha256
SOURCE_DATE_EPOCH ?= 0
DIST_PREFIX := sysdiff
DISTCHECK_EPOCH := 946684800
# Explicit product-source inventory for the extracted distribution. Keep this
# list file-granular: recursive source/test/doc pathspecs also select governance
# harnesses, run evidence, and development-only orchestration material. The
# full checkout still runs every tracked test; the archive carries only the
# product tests and their source/build/documentation dependencies.
DIST_PRODUCT_ROOTS := Makefile LICENSE README.md CHANGELOG.md SECURITY.md CONTRIBUTING.md .gitignore
DIST_PRODUCT_SOURCES := src/sysdiff.c src/pathaudit.c src/permguard.c src/openunlink.c src/agentwatch.c
DIST_PRODUCT_MANPAGES := man/sysdiff.1 man/pathaudit.1 man/permguard.1 man/openunlink.1
DIST_PRODUCT_SCRIPTS := scripts/benchmark_sysdiff.py scripts/check_tools.py scripts/clang scripts/clang-tidy scripts/cppcheck scripts/ensure_tools.sh scripts/install_tools.sh scripts/smoke.sh
DIST_PRODUCT_TESTS := tests/check_sysdiff_smoke.py tests/smoke_manifest.json tests/smoke_start.py tests/test_check_tools.py tests/test_openunlink.py tests/test_pathaudit.py tests/test_permguard.py tests/test_sysdiff.py tests/test_sysdiff.sh tests/test_sysdiff_benchmark.py tests/test_sysdiff_c_craftsmanship.py tests/test_sysdiff_fixture.sh tests/test_sysdiff_malformed_fuzz.py
DIST_PRODUCT_DOCS := docs/AI_DEVELOPMENT.md docs/DECISIONS.md docs/DESIGN.md docs/malformed-snapshot-fuzz-regression-contract.md docs/openunlink.md docs/pathaudit-contract.md docs/pathaudit.md docs/permguard-bootstrap-contract.md docs/permguard-first-vertical-slice-contract.md docs/permguard-hostile-filesystem-fixtures-contract.md docs/permguard-medium-repairs-contract.md docs/permguard.md docs/sixth-utility-capability-contract.md docs/snapshot-format-decision.md docs/sysdiff-c-source-contract.md docs/sysdiff-fixture-slice-contract.md docs/sysdiff-snapshot-format-and-scope.md docs/sysdiff.md
DIST_PATHSPECS := $(DIST_PRODUCT_ROOTS) $(DIST_PRODUCT_SOURCES) $(DIST_PRODUCT_MANPAGES) $(DIST_PRODUCT_SCRIPTS) $(DIST_PRODUCT_TESTS) $(DIST_PRODUCT_DOCS)

# Release-candidate archive under artifacts/ (make clean must not remove).
# Archive and checksum are co-located; the checksum records the archive
# basename so `(cd artifacts && sha256sum -c sysdiff-release.tar.gz.sha256)`
# succeeds (regression for c847e01d15fe: never verify a nested basename-only
# checksum from a different working directory).
RELEASE_ARCHIVE := artifacts/sysdiff-release.tar.gz
RELEASE_CHECKSUM := artifacts/sysdiff-release.tar.gz.sha256
RELEASE_PREFIX := sysdiff-release
# Intentional tracked product paths only: source, Makefile, license, user docs,
# man, scripts, and tests. Selected via `git ls-files` (same model as dist).
# No Git metadata, orchestration state, caches, binaries, prior dist/ archives,
# temporary trees, untracked scratch, or internal docs/ review material.
RELEASE_PATHSPECS := \
	Makefile \
	LICENSE \
	README.md \
	CHANGELOG.md \
	SECURITY.md \
	CONTRIBUTING.md \
	TESTING.md \
	DECISIONS.md \
	ROADMAP.md \
	architecture.md \
	src \
	man \
	tests \
	scripts

.PHONY: all sysdiff pathaudit permguard openunlink agentwatch test check clean quality \
	make-quality \
	test-suite test-shell install uninstall dist distcheck release \
	gcc-strict clang-strict clang-syntax format-check clang-tidy-check \
	cppcheck-check clang-analyzer-check \
	man-check sanitizer-test asan-test ubsan-test valgrind-test \
	test-sanitize test-asan test-ubsan test-valgrind \
	pathaudit-sanitize pathaudit-valgrind \
	permguard-sanitize permguard-valgrind \
	openunlink-test openunlink-sanitize openunlink-valgrind \
	benchmark benchmark-check

all: $(BIN)

sysdiff: $(BIN)

$(BIN): $(SRC)
	mkdir -p build
	$(CC) $(CFLAGS) -o $@ $<

agentwatch: $(AGENTWATCH_BIN)

$(AGENTWATCH_BIN): $(AGENTWATCH_SRC)
	mkdir -p build
	$(CC) $(CFLAGS) $(AGENTWATCH_PLATFORM_CFLAGS) -o $@ $<

# Non-writing pathaudit recipe: compile/link under mktemp only, then discard.
# Does not create build/pathaudit or a top-level ./pathaudit.
pathaudit:
	@set -e; \
	workdir=$$(mktemp -d) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	$(CC) $(CFLAGS) -o "$$workdir/pathaudit" $(PATHAUDIT_SRC)

# Non-writing permguard recipe: compile/link under a named /tmp workdir only,
# then discard. Does not create build/permguard or a top-level ./permguard.
permguard:
	@set -e; \
	workdir=$$(mktemp -d /tmp/permguard-build.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	$(CC) $(CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$workdir/permguard" $(PERMGUARD_SRC)

# Non-writing openunlink recipe: compile/link under a named /tmp workdir only,
# then discard. Does not create build/openunlink or a top-level ./openunlink.
openunlink:
	@set -e; \
	workdir=$$(mktemp -d /tmp/openunlink-build.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	$(CC) $(CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$workdir/openunlink" $(OPENUNLINK_SRC)

# install/uninstall remain sysdiff-only in this slice (PG-NG-3: packaging /
# installation outside the vertical slice). pathaudit, permguard, and openunlink
# stay compile-verified via quality/sanitize recipes without shipping install
# paths.
install: $(BIN)
	install -d "$(DESTDIR)$(bindir)"
	install -d "$(DESTDIR)$(man1dir)"
	install -m 755 "$(BIN)" "$(DESTDIR)$(bindir)/sysdiff"
	install -m 644 "$(MANPAGE)" "$(DESTDIR)$(man1dir)/sysdiff.1"

uninstall:
	rm -f "$(DESTDIR)$(bindir)/sysdiff"
	rm -f "$(DESTDIR)$(man1dir)/sysdiff.1"

test: test-suite

check: quality

quality:
	$(MAKE) clean
	$(MAKE) gcc-strict
	$(MAKE) clang-strict
	$(MAKE) format-check
	$(MAKE) clang-tidy-check
	$(MAKE) cppcheck-check
	$(MAKE) clang-analyzer-check
	$(MAKE) man-check
	$(MAKE) test-suite
	$(MAKE) benchmark-check
	$(MAKE) test-sanitize
	$(MAKE) test-valgrind

make-quality: quality

gcc-strict:
	@set -e; \
	if ! command -v gcc >/dev/null 2>&1; then \
		printf 'error: gcc is required for make gcc-strict\n' >&2; \
		exit 1; \
	fi; \
	workdir=$$(mktemp -d /tmp/permguard-gcc-strict.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	gcc $(STRICT_CFLAGS) -o "$$workdir/sysdiff" $(SRC); \
	gcc $(STRICT_CFLAGS) -o "$$workdir/pathaudit" $(PATHAUDIT_SRC); \
	gcc $(STRICT_CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$workdir/permguard" $(PERMGUARD_SRC); \
	gcc $(STRICT_CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$workdir/openunlink" $(OPENUNLINK_SRC); \
	gcc $(STRICT_CFLAGS) $(AGENTWATCH_PLATFORM_CFLAGS) -o "$$workdir/agentwatch" $(AGENTWATCH_SRC)

clang-strict:
	@set -e; \
	if ! command -v clang >/dev/null 2>&1; then \
		printf 'error: clang is required for make clang-strict\n' >&2; \
		exit 1; \
	fi; \
	workdir=$$(mktemp -d /tmp/permguard-clang-strict.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	clang $(STRICT_CFLAGS) -o "$$workdir/sysdiff" $(SRC); \
	clang $(STRICT_CFLAGS) -o "$$workdir/pathaudit" $(PATHAUDIT_SRC); \
	clang $(STRICT_CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$workdir/permguard" $(PERMGUARD_SRC); \
	clang $(STRICT_CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$workdir/openunlink" $(OPENUNLINK_SRC); \
	clang $(STRICT_CFLAGS) $(AGENTWATCH_PLATFORM_CFLAGS) -o "$$workdir/agentwatch" $(AGENTWATCH_SRC)

clang-syntax:
	@set -e; \
	if ! command -v clang >/dev/null 2>&1; then \
		if [ -x scripts/clang ]; then \
			scripts/clang $(STRICT_WARNINGS) -fsyntax-only $(SRC); \
			scripts/clang $(STRICT_WARNINGS) -fsyntax-only $(PATHAUDIT_SRC); \
			scripts/clang $(STRICT_WARNINGS) $(PERMGUARD_POSIX_CFLAGS) -fsyntax-only $(PERMGUARD_SRC); \
			scripts/clang $(STRICT_WARNINGS) $(OPENUNLINK_PLATFORM_CFLAGS) -fsyntax-only $(OPENUNLINK_SRC); \
			scripts/clang $(STRICT_WARNINGS) $(AGENTWATCH_PLATFORM_CFLAGS) -fsyntax-only $(AGENTWATCH_SRC); \
		else \
			printf 'error: clang is required for make clang-syntax\n' >&2; \
			exit 1; \
		fi; \
	else \
		clang $(STRICT_WARNINGS) -fsyntax-only $(SRC); \
		clang $(STRICT_WARNINGS) -fsyntax-only $(PATHAUDIT_SRC); \
		clang $(STRICT_WARNINGS) $(PERMGUARD_POSIX_CFLAGS) -fsyntax-only $(PERMGUARD_SRC); \
		clang $(STRICT_WARNINGS) $(OPENUNLINK_PLATFORM_CFLAGS) -fsyntax-only $(OPENUNLINK_SRC); \
		clang $(STRICT_WARNINGS) $(AGENTWATCH_PLATFORM_CFLAGS) -fsyntax-only $(AGENTWATCH_SRC); \
	fi

format-check:
	clang-format --dry-run --Werror $(ALL_SRCS)

clang-tidy-check:
	@set -e; \
	if ! command -v clang-tidy >/dev/null 2>&1; then \
		if [ -x scripts/clang-tidy ]; then \
			CLANG_TIDY_CMD=scripts/clang-tidy; \
		else \
			printf 'error: clang-tidy is required for make clang-tidy-check\n' >&2; \
			exit 1; \
		fi; \
	else \
		CLANG_TIDY_CMD=clang-tidy; \
	fi; \
	$$CLANG_TIDY_CMD --checks='$(CLANG_TIDY_CHECKS)' --warnings-as-errors='*' $(SRC) -- $(STRICT_WARNINGS); \
	$$CLANG_TIDY_CMD --checks='$(CLANG_TIDY_CHECKS)' --warnings-as-errors='*' $(PATHAUDIT_SRC) -- $(STRICT_WARNINGS); \
	$$CLANG_TIDY_CMD --checks='$(CLANG_TIDY_CHECKS)' --warnings-as-errors='*' $(PERMGUARD_SRC) -- $(STRICT_WARNINGS) $(PERMGUARD_POSIX_CFLAGS); \
	$$CLANG_TIDY_CMD --checks='$(CLANG_TIDY_CHECKS)' --warnings-as-errors='*' $(OPENUNLINK_SRC) -- $(STRICT_WARNINGS) $(OPENUNLINK_PLATFORM_CFLAGS); \
	$$CLANG_TIDY_CMD --checks='$(CLANG_TIDY_CHECKS)' --warnings-as-errors='*' $(AGENTWATCH_SRC) -- $(STRICT_WARNINGS) $(AGENTWATCH_PLATFORM_CFLAGS)

cppcheck-check:
	@set -e; \
	if ! command -v cppcheck >/dev/null 2>&1; then \
		if [ -x scripts/cppcheck ]; then \
			scripts/cppcheck --quiet --enable=all --inline-suppr --suppress=missingIncludeSystem --error-exitcode=1 $(ALL_SRCS); \
		else \
			printf 'error: cppcheck is required for make cppcheck-check\n' >&2; \
			exit 1; \
		fi; \
	else \
		cppcheck --quiet --enable=all --inline-suppr --suppress=missingIncludeSystem --error-exitcode=1 $(ALL_SRCS); \
	fi

# Clang static analyzer via clang --analyze (no scan-build / report dir required).
# analyzer-werror makes findings fail the gate; output stays under mktemp.
clang-analyzer-check:
	@set -euo pipefail; \
	if ! command -v clang >/dev/null 2>&1; then \
		printf 'error: clang is required for make clang-analyzer-check\n' >&2; \
		exit 1; \
	fi; \
	workdir=$$(mktemp -d /tmp/permguard-analyzer.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	clang --analyze $(STRICT_WARNINGS) -Xclang -analyzer-werror \
		-Xclang -analyzer-output=text -o "$$workdir/sysdiff" $(SRC); \
	clang --analyze $(STRICT_WARNINGS) -Xclang -analyzer-werror \
		-Xclang -analyzer-output=text -o "$$workdir/pathaudit" $(PATHAUDIT_SRC); \
	clang --analyze $(STRICT_WARNINGS) $(PERMGUARD_POSIX_CFLAGS) -Xclang -analyzer-werror \
		-Xclang -analyzer-output=text -o "$$workdir/permguard" $(PERMGUARD_SRC); \
	clang --analyze $(STRICT_WARNINGS) $(OPENUNLINK_PLATFORM_CFLAGS) -Xclang -analyzer-werror \
		-Xclang -analyzer-output=text -o "$$workdir/openunlink" $(OPENUNLINK_SRC); \
	clang --analyze $(STRICT_WARNINGS) $(AGENTWATCH_PLATFORM_CFLAGS) -Xclang -analyzer-werror \
		-Xclang -analyzer-output=text -o "$$workdir/agentwatch" $(AGENTWATCH_SRC)

man-check:
	@warnfile=$$(mktemp /tmp/permguard-manwarn.XXXXXXXXXX) || exit 1; \
	status=0; \
	for manpage in $(ALL_MANPAGES); do \
		if ! groff -man -Tutf8 -ww -z "$$manpage" 2>"$$warnfile"; then \
			status=1; \
		elif [ -s "$$warnfile" ]; then \
			status=1; \
		fi; \
		if [ "$$status" -ne 0 ]; then \
			cat "$$warnfile" >&2; \
			break; \
		fi; \
	done; \
	rm -f "$$warnfile"; \
	exit "$$status"

# Pin the ordinary product binary so an inherited SYSDIFF_BIN (e.g. from an
# outer sanitizer/Valgrind/pytest invocation) cannot redirect or skip packaging.
# Scrub PATHAUDIT_BIN / PATHAUDIT_UNDER_VALGRIND / PERMGUARD_BIN /
# PERMGUARD_UNDER_VALGRIND / OPENUNLINK_BIN / OPENUNLINK_UNDER_VALGRIND /
# OPENUNLINK_SEAM_CFLAGS on the pytest line so an inherited override (or a
# nested extract under an outer memory gate) cannot redirect those contract
# suites away from compiling their sources.
# Leave test-asan / test-ubsan / test-valgrind alone; those set the vars
# deliberately on their inlined pytest invocations.
test-shell: $(BIN)
	SYSDIFF_BIN="$(CURDIR)/$(BIN)" ./tests/test_sysdiff.sh

test-suite: $(BIN)
	$(MAKE) test-shell
	env -u PATHAUDIT_BIN -u PATHAUDIT_UNDER_VALGRIND \
		-u PERMGUARD_BIN -u PERMGUARD_UNDER_VALGRIND \
		-u OPENUNLINK_BIN -u OPENUNLINK_UNDER_VALGRIND \
		-u OPENUNLINK_SEAM_CFLAGS \
		SYSDIFF_BIN="$(CURDIR)/$(BIN)" $(PYTEST_NO_CACHE) tests/ -q

sanitizer-test: test-sanitize

asan-test: test-asan

ubsan-test: test-ubsan

valgrind-test: test-valgrind

test-sanitize: test-asan test-ubsan

test-asan:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate sanitize
	@set -eu; \
	workdir=$$(mktemp -d /tmp/permguard-asan.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/sysdiff-asan"; \
	pathaudit_bin="$$workdir/pathaudit-asan"; \
	permguard_bin="$$workdir/permguard-asan"; \
	openunlink_bin="$$workdir/openunlink-asan"; \
	agentwatch_bin="$$workdir/agentwatch-asan"; \
	if ! clang $(ASAN_CFLAGS) -o "$$tmpbin" $(SRC); then \
		printf 'error: AddressSanitizer build failed (clang or ASan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(ASAN_CFLAGS) -o "$$pathaudit_bin" $(PATHAUDIT_SRC); then \
		printf 'error: AddressSanitizer pathaudit build failed (clang or ASan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(ASAN_CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$permguard_bin" $(PERMGUARD_SRC); then \
		printf 'error: AddressSanitizer permguard build failed (clang or ASan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(ASAN_CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$openunlink_bin" $(OPENUNLINK_SRC); then \
		printf 'error: AddressSanitizer openunlink build failed (clang or ASan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(ASAN_CFLAGS) $(AGENTWATCH_PLATFORM_CFLAGS) -o "$$agentwatch_bin" $(AGENTWATCH_SRC); then \
		printf 'error: AddressSanitizer agentwatch build failed (clang or ASan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	status=0; \
	ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 SYSDIFF_BIN="$$tmpbin" \
		PATHAUDIT_BIN="$$pathaudit_bin" PERMGUARD_BIN="$$permguard_bin" \
		OPENUNLINK_BIN="$$openunlink_bin" \
		OPENUNLINK_SEAM_CFLAGS="$(ASAN_CFLAGS)" \
		./tests/test_sysdiff.sh || status=$$?; \
	if [ "$$status" -eq 0 ]; then \
		ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 SYSDIFF_BIN="$$tmpbin" \
			PATHAUDIT_BIN="$$pathaudit_bin" PERMGUARD_BIN="$$permguard_bin" \
			OPENUNLINK_BIN="$$openunlink_bin" \
			OPENUNLINK_SEAM_CFLAGS="$(ASAN_CFLAGS)" \
			$(PYTEST_NO_CACHE) tests/ -q || status=$$?; \
	fi; \
	exit "$$status"

test-ubsan:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate sanitize
	@set -eu; \
	workdir=$$(mktemp -d /tmp/permguard-ubsan.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/sysdiff-ubsan"; \
	pathaudit_bin="$$workdir/pathaudit-ubsan"; \
	permguard_bin="$$workdir/permguard-ubsan"; \
	openunlink_bin="$$workdir/openunlink-ubsan"; \
	agentwatch_bin="$$workdir/agentwatch-ubsan"; \
	if ! clang $(UBSAN_CFLAGS) -o "$$tmpbin" $(SRC); then \
		printf 'error: UndefinedBehaviorSanitizer build failed (clang or UBSan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(UBSAN_CFLAGS) -o "$$pathaudit_bin" $(PATHAUDIT_SRC); then \
		printf 'error: UndefinedBehaviorSanitizer pathaudit build failed (clang or UBSan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(UBSAN_CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$permguard_bin" $(PERMGUARD_SRC); then \
		printf 'error: UndefinedBehaviorSanitizer permguard build failed (clang or UBSan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(UBSAN_CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$openunlink_bin" $(OPENUNLINK_SRC); then \
		printf 'error: UndefinedBehaviorSanitizer openunlink build failed (clang or UBSan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	if ! clang $(UBSAN_CFLAGS) $(AGENTWATCH_PLATFORM_CFLAGS) -o "$$agentwatch_bin" $(AGENTWATCH_SRC); then \
		printf 'error: UndefinedBehaviorSanitizer agentwatch build failed (clang or UBSan runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	status=0; \
	UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 SYSDIFF_BIN="$$tmpbin" \
		PATHAUDIT_BIN="$$pathaudit_bin" PERMGUARD_BIN="$$permguard_bin" \
		OPENUNLINK_BIN="$$openunlink_bin" \
		OPENUNLINK_SEAM_CFLAGS="$(UBSAN_CFLAGS)" \
		./tests/test_sysdiff.sh || status=$$?; \
	if [ "$$status" -eq 0 ]; then \
		UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 SYSDIFF_BIN="$$tmpbin" \
			PATHAUDIT_BIN="$$pathaudit_bin" PERMGUARD_BIN="$$permguard_bin" \
			OPENUNLINK_BIN="$$openunlink_bin" \
			OPENUNLINK_SEAM_CFLAGS="$(UBSAN_CFLAGS)" \
			$(PYTEST_NO_CACHE) tests/ -q || status=$$?; \
	fi; \
	exit "$$status"

test-valgrind:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate valgrind
	@set -eu; \
	workdir=$$(mktemp -d /tmp/permguard-valgrind-suite.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/sysdiff-valgrind"; \
	pathaudit_bin="$$workdir/pathaudit-valgrind"; \
	permguard_bin="$$workdir/permguard-valgrind"; \
	openunlink_bin="$$workdir/openunlink-valgrind"; \
	agentwatch_bin="$$workdir/agentwatch-valgrind"; \
	if ! gcc $(VALGRIND_CFLAGS) -o "$$tmpbin" $(SRC); then \
		printf 'error: Valgrind debug build failed\n' >&2; \
		exit 1; \
	fi; \
	if ! gcc $(VALGRIND_CFLAGS) -o "$$pathaudit_bin" $(PATHAUDIT_SRC); then \
		printf 'error: Valgrind pathaudit debug build failed\n' >&2; \
		exit 1; \
	fi; \
	if ! gcc $(VALGRIND_CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$permguard_bin" $(PERMGUARD_SRC); then \
		printf 'error: Valgrind permguard debug build failed\n' >&2; \
		exit 1; \
	fi; \
	if ! gcc $(VALGRIND_CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$openunlink_bin" $(OPENUNLINK_SRC); then \
		printf 'error: Valgrind openunlink debug build failed\n' >&2; \
		exit 1; \
	fi; \
	if ! gcc $(VALGRIND_CFLAGS) $(AGENTWATCH_PLATFORM_CFLAGS) -o "$$agentwatch_bin" $(AGENTWATCH_SRC); then \
		printf 'error: Valgrind agentwatch debug build failed\n' >&2; \
		exit 1; \
	fi; \
	status=0; \
	SYSDIFF_BIN="$$tmpbin" SYSDIFF_UNDER_VALGRIND=1 \
		PATHAUDIT_BIN="$$pathaudit_bin" PATHAUDIT_UNDER_VALGRIND=1 \
		PERMGUARD_BIN="$$permguard_bin" PERMGUARD_UNDER_VALGRIND=1 \
		OPENUNLINK_BIN="$$openunlink_bin" OPENUNLINK_UNDER_VALGRIND=1 \
		./tests/test_sysdiff.sh || status=$$?; \
	if [ "$$status" -eq 0 ]; then \
		fuzz_wrapper="$$workdir/sysdiff-fuzz-valgrind-wrapper"; \
		printf '%s\n' '#!/bin/sh' \
			"exec valgrind --quiet --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=definite,possible \"$$tmpbin\" \"\$$@\"" \
			>"$$fuzz_wrapper"; \
		chmod 755 "$$fuzz_wrapper"; \
		SYSDIFF_BIN="$$fuzz_wrapper" SYSDIFF_UNDER_VALGRIND=0 \
			$(PYTEST_NO_CACHE) tests/test_sysdiff_malformed_fuzz.py -q || status=$$?; \
	fi; \
	if [ "$$status" -eq 0 ]; then \
		SYSDIFF_BIN="$$tmpbin" SYSDIFF_UNDER_VALGRIND=1 \
			PATHAUDIT_BIN="$$pathaudit_bin" PATHAUDIT_UNDER_VALGRIND=1 \
			PERMGUARD_BIN="$$permguard_bin" PERMGUARD_UNDER_VALGRIND=1 \
			OPENUNLINK_BIN="$$openunlink_bin" OPENUNLINK_UNDER_VALGRIND=1 \
			$(PYTEST_NO_CACHE) tests/ -q || status=$$?; \
	fi; \
	exit "$$status"

# pathaudit-only ASan+UBSan gate: compile under a secure /tmp workdir, run a
# representative --help flow, and remove the tree on every exit path. Does not
# write build/pathaudit or a top-level ./pathaudit.
pathaudit-sanitize:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate sanitize
	@set -eu; \
	workdir=$$(mktemp -d /tmp/pathaudit-sanitize.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/pathaudit-sanitize"; \
	if ! clang $(ASAN_CFLAGS) -fsanitize=undefined -o "$$tmpbin" $(PATHAUDIT_SRC); then \
		printf 'error: pathaudit AddressSanitizer/UBSan build failed (clang or sanitizer runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 \
	UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
		"$$tmpbin" --help >/dev/null

# pathaudit-only Valgrind gate: separate non-sanitized debug binary under a
# secure /tmp workdir, full leak checking with all leak kinds shown, nonzero
# error-exitcode, representative --help flow, and trap cleanup on every exit.
pathaudit-valgrind:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate valgrind
	@set -eu; \
	workdir=$$(mktemp -d /tmp/pathaudit-valgrind.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/pathaudit-valgrind"; \
	if ! gcc $(VALGRIND_CFLAGS) -o "$$tmpbin" $(PATHAUDIT_SRC); then \
		printf 'error: pathaudit Valgrind debug build failed\n' >&2; \
		exit 1; \
	fi; \
	valgrind --quiet --error-exitcode=99 --leak-check=full \
		--show-leak-kinds=all \
		"$$tmpbin" --help >/dev/null

# permguard-only ASan+UBSan gate: compile under a secure /tmp workdir, scan a
# clean temporary operand (representative path; --help is also supported for
# suite quality-floor probes), and remove the tree on every exit path. Does
# not write build/permguard or a top-level ./permguard.
permguard-sanitize:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate sanitize
	@set -eu; \
	workdir=$$(mktemp -d /tmp/permguard-sanitize.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/permguard-sanitize"; \
	fixture="$$workdir/clean"; \
	if ! clang $(ASAN_CFLAGS) -fsanitize=undefined $(PERMGUARD_POSIX_CFLAGS) -o "$$tmpbin" $(PERMGUARD_SRC); then \
		printf 'error: permguard AddressSanitizer/UBSan build failed (clang or sanitizer runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	: >"$$fixture"; \
	chmod 600 "$$fixture"; \
	ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 \
	UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
		"$$tmpbin" "$$fixture" >/dev/null

# permguard-only Valgrind gate: separate non-sanitized debug binary under a
# secure /tmp workdir, full leak checking with all leak kinds shown, nonzero
# error-exitcode, representative clean-operand scan, and trap cleanup on exit.
permguard-valgrind:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate valgrind
	@set -eu; \
	workdir=$$(mktemp -d /tmp/permguard-valgrind.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/permguard-valgrind"; \
	fixture="$$workdir/clean"; \
	if ! gcc $(VALGRIND_CFLAGS) $(PERMGUARD_POSIX_CFLAGS) -o "$$tmpbin" $(PERMGUARD_SRC); then \
		printf 'error: permguard Valgrind debug build failed\n' >&2; \
		exit 1; \
	fi; \
	: >"$$fixture"; \
	chmod 600 "$$fixture"; \
	valgrind --quiet --error-exitcode=99 --leak-check=full \
		--show-leak-kinds=all \
		"$$tmpbin" "$$fixture" >/dev/null

# openunlink-only focused pytest gate: compile is owned by pytest under /tmp;
# scrub ambient overrides so the suite builds from source. Cache and bytecode
# writes are disabled. Does not create build/openunlink or a top-level binary.
openunlink-test:
	@set -eu; \
	env -u OPENUNLINK_BIN -u OPENUNLINK_UNDER_VALGRIND -u OPENUNLINK_SEAM_CFLAGS \
		$(PYTEST_NO_CACHE) tests/test_openunlink.py -q

# openunlink-only ASan+UBSan gate: compile a production binary under /tmp, tell
# the pytest seam builder to use the same instrumentation, and run the complete
# focused module. Does not write build/openunlink or a top-level ./openunlink.
openunlink-sanitize:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate sanitize
	@set -eu; \
	workdir=$$(mktemp -d /tmp/openunlink-sanitize.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/openunlink-sanitize"; \
	if ! clang $(ASAN_CFLAGS) -fsanitize=undefined $(OPENUNLINK_PLATFORM_CFLAGS) \
		-o "$$tmpbin" $(OPENUNLINK_SRC); then \
		printf 'error: openunlink AddressSanitizer/UBSan build failed (clang or sanitizer runtime missing)\n' >&2; \
		exit 1; \
	fi; \
	ASAN_OPTIONS=detect_leaks=1:abort_on_error=1 \
	UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
	OPENUNLINK_BIN="$$tmpbin" \
	OPENUNLINK_SEAM_CFLAGS="$(ASAN_CFLAGS) -fsanitize=undefined" \
		$(PYTEST_NO_CACHE) tests/test_openunlink.py -q

# openunlink-only Valgrind gate: separate non-sanitized GCC debug binary under
# /tmp, full leak checking with all leak kinds, nonzero error-exitcode,
# --track-fds=yes via the pytest runner, and the complete focused module.
openunlink-valgrind:
	@$(PYTHON) "$(CURDIR)/scripts/check_tools.py" --memory-gate valgrind
	@set -eu; \
	workdir=$$(mktemp -d /tmp/openunlink-valgrind.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$workdir"' EXIT HUP INT TERM; \
	tmpbin="$$workdir/openunlink-valgrind"; \
	if ! gcc $(VALGRIND_CFLAGS) $(OPENUNLINK_PLATFORM_CFLAGS) -o "$$tmpbin" $(OPENUNLINK_SRC); then \
		printf 'error: openunlink Valgrind debug build failed\n' >&2; \
		exit 1; \
	fi; \
	OPENUNLINK_BIN="$$tmpbin" OPENUNLINK_UNDER_VALGRIND=1 \
		$(PYTEST_NO_CACHE) tests/test_openunlink.py -q

clean:
	rm -rf build

# Reproducible release-candidate source archive under artifacts/.
# Staging uses mktemp under /tmp (outside the workspace). make clean does not
# remove $(RELEASE_ARCHIVE) or $(RELEASE_CHECKSUM). The checksum records the
# archive basename via `(cd archive_dir && sha256sum base)` so
# `(cd artifacts && sha256sum -c sysdiff-release.tar.gz.sha256)` succeeds
# (c847e01d15fe failed when a nested SHA256SUMS listed only a basename that a
# different-cwd `sha256sum -c` could not open). Members come from
# `git ls-files` over RELEASE_PATHSPECS (same selection model as `make dist`)
# so untracked scratch under src/tests/scripts cannot ship.
release:
	@set -euo pipefail; \
	epoch="$(SOURCE_DATE_EPOCH)"; \
	case "$$epoch" in \
		''|*[!0-9]*) \
			printf 'error: SOURCE_DATE_EPOCH must be a non-negative integer (got: %s)\n' \
				"$${epoch:-<empty>}" >&2; \
			exit 1; \
			;; \
	esac; \
	for pathspec in $(RELEASE_PATHSPECS); do \
		if [ ! -e "$$pathspec" ]; then \
			printf 'error: release path missing: %s\n' "$$pathspec" >&2; \
			exit 1; \
		fi; \
	done; \
	if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then \
		printf 'error: make release requires a git work tree to select tracked files\n' >&2; \
		exit 1; \
	fi; \
	stage=$$(mktemp -d /tmp/sysdiff-release-stage.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$stage"' EXIT HUP INT TERM; \
	prefix_dir="$$stage/$(RELEASE_PREFIX)"; \
	mkdir -p "$$prefix_dir"; \
	mapfile -t release_members < <(git ls-files -z -- $(RELEASE_PATHSPECS) | tr '\0' '\n' | LC_ALL=C sort); \
	if [ "$${#release_members[@]}" -eq 0 ]; then \
		printf 'error: make release found no tracked release files\n' >&2; \
		exit 1; \
	fi; \
	for member in "$${release_members[@]}"; do \
		[ -n "$$member" ] || continue; \
		case "$$member" in \
			*/.git|*/.git/*|.git|.git/*|*/__pycache__/*|*/.pytest_cache/*|\
			*/.mypy_cache/*|*/.ruff_cache/*|*/build/*|*/dist/*|\
			*.o|*.a|*.so|*.pyc|*.pyo|*~) \
				continue; \
				;; \
		esac; \
		if [ ! -f "$$member" ]; then \
			printf 'error: release member missing: %s\n' "$$member" >&2; \
			exit 1; \
		fi; \
		dest="$$prefix_dir/$$member"; \
		mkdir -p "$$(dirname "$$dest")"; \
		cp -f "$$member" "$$dest"; \
	done; \
	for required in \
		Makefile \
		LICENSE \
		README.md \
		CHANGELOG.md \
		src/sysdiff.c \
		src/pathaudit.c \
		man/sysdiff.1 \
		man/pathaudit.1 \
		tests/test_sysdiff.sh \
		tests/test_sysdiff.py \
		tests/test_pathaudit.py \
		scripts/smoke.sh; do \
		if [ ! -f "$$prefix_dir/$$required" ]; then \
			printf 'error: release staging missing required product file: %s\n' \
				"$$required" >&2; \
			exit 1; \
		fi; \
	done; \
	find "$$prefix_dir" -type d -exec chmod 0755 {} +; \
	find "$$prefix_dir" -type f -exec chmod 0644 {} +; \
	find "$$prefix_dir" -type f -name '*.sh' -exec chmod 0755 {} +; \
	archive_dir=$$(dirname -- "$(RELEASE_ARCHIVE)"); \
	archive_base=$$(basename -- "$(RELEASE_ARCHIVE)"); \
	mkdir -p "$$archive_dir"; \
	tar \
		--format=ustar \
		--sort=name \
		--mtime="@$$epoch" \
		--owner=0 \
		--group=0 \
		--numeric-owner \
		--mode='u=rwX,go=rX' \
		-C "$$stage" \
		-cf - "$(RELEASE_PREFIX)" \
		| gzip -n -9 >"$(RELEASE_ARCHIVE).tmp"; \
	mv -f "$(RELEASE_ARCHIVE).tmp" "$(RELEASE_ARCHIVE)"; \
	( CDPATH= cd -- "$$archive_dir" && sha256sum "$$archive_base" ) \
		>"$(RELEASE_CHECKSUM).tmp"; \
	mv -f "$(RELEASE_CHECKSUM).tmp" "$(RELEASE_CHECKSUM)"; \
	printf 'wrote %s\n' "$(RELEASE_ARCHIVE)"; \
	printf 'wrote %s\n' "$(RELEASE_CHECKSUM)"

# Deterministic Linux performance/resource benchmark (temp-dir build only).
benchmark:
	@mkdir -p artifacts/performance
	$(PYTHON) scripts/benchmark_sysdiff.py --output artifacts/performance/sysdiff-benchmark.json

# Quality-gate benchmark: same harness, JSON report under mktemp (no workspace write).
benchmark-check:
	@set -euo pipefail; \
	if [ ! -f scripts/benchmark_sysdiff.py ]; then \
		printf 'error: scripts/benchmark_sysdiff.py is required for make benchmark-check\n' >&2; \
		exit 1; \
	fi; \
	outdir=$$(mktemp -d) || exit 1; \
	trap 'rm -rf "$$outdir"' EXIT HUP INT TERM; \
	$(PYTHON) scripts/benchmark_sysdiff.py --output "$$outdir/sysdiff-benchmark.json"

# Reproducible source archive from tracked release pathspecs only.
# Override SOURCE_DATE_EPOCH (non-negative integer) for bit-identical rebuilds.
dist:
	@set -euo pipefail; \
	epoch="$(SOURCE_DATE_EPOCH)"; \
	case "$$epoch" in \
		''|*[!0-9]*) \
			printf 'error: SOURCE_DATE_EPOCH must be a non-negative integer (got: %s)\n' \
				"$${epoch:-<empty>}" >&2; \
			exit 1; \
			;; \
	esac; \
	if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then \
		printf 'error: make dist requires a git work tree to select tracked files\n' >&2; \
		exit 1; \
	fi; \
	mapfile -t members < <(git ls-files -z -- $(DIST_PATHSPECS) | tr '\0' '\n' | LC_ALL=C sort); \
	if [ "$${#members[@]}" -eq 0 ]; then \
		printf 'error: make dist found no tracked release files\n' >&2; \
		exit 1; \
	fi; \
	mkdir -p "$(DIST_DIR)"; \
	stage=$$(mktemp -d /tmp/sysdiff-dist-stage.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$stage"' EXIT HUP INT TERM; \
	prefix_dir="$$stage/$(DIST_PREFIX)"; \
	mkdir -p "$$prefix_dir"; \
	for member in "$${members[@]}"; do \
		[ -n "$$member" ] || continue; \
		if [ ! -e "$$member" ]; then \
			printf 'error: tracked dist member missing: %s\n' "$$member" >&2; \
			exit 1; \
		fi; \
		dest="$$prefix_dir/$$member"; \
		mkdir -p "$$(dirname "$$dest")"; \
		cp -f "$$member" "$$dest"; \
	done; \
	find "$$prefix_dir" -type d -exec chmod 0755 {} +; \
	find "$$prefix_dir" -type f -exec chmod 0644 {} +; \
	find "$$prefix_dir" -type f -name '*.sh' -exec chmod 0755 {} +; \
	tar \
		--format=ustar \
		--sort=name \
		--mtime="@$$epoch" \
		--owner=0 \
		--group=0 \
		--numeric-owner \
		--mode='u=rwX,go=rX' \
		-C "$$stage" \
		-cf - "$(DIST_PREFIX)" \
		| gzip -n -9 >"$(DIST_ARCHIVE).tmp"; \
	mv -f "$(DIST_ARCHIVE).tmp" "$(DIST_ARCHIVE)"; \
	( cd "$(DIST_DIR)" && sha256sum "$$(basename "$(DIST_ARCHIVE)")" >"$$(basename "$(DIST_CHECKSUM)").tmp" ); \
	mv -f "$(DIST_CHECKSUM).tmp" "$(DIST_CHECKSUM)"; \
	printf 'wrote %s\n' "$(DIST_ARCHIVE)"; \
	printf 'wrote %s\n' "$(DIST_CHECKSUM)"

# Rebuild at a fixed epoch, compare digests, then build+test a clean extract
# outside the workspace. Extraction state is under /tmp and removed on exit.
distcheck:
	@set -euo pipefail; \
	epoch="$(DISTCHECK_EPOCH)"; \
	verify_root=$$(mktemp -d /tmp/sysdiff-distcheck.XXXXXXXXXX) || exit 1; \
	trap 'rm -rf "$$verify_root"' EXIT HUP INT TERM; \
	$(MAKE) dist SOURCE_DATE_EPOCH="$$epoch"; \
	cp -f "$(DIST_ARCHIVE)" "$$verify_root/first.tar.gz"; \
	cp -f "$(DIST_CHECKSUM)" "$$verify_root/first.sha256"; \
	digest1=$$(awk '{print $$1}' "$$verify_root/first.sha256"); \
	$(MAKE) dist SOURCE_DATE_EPOCH="$$epoch"; \
	cp -f "$(DIST_ARCHIVE)" "$$verify_root/second.tar.gz"; \
	cp -f "$(DIST_CHECKSUM)" "$$verify_root/second.sha256"; \
	digest2=$$(awk '{print $$1}' "$$verify_root/second.sha256"); \
	if [ "$$digest1" != "$$digest2" ]; then \
		printf 'error: source archive digests differ across same-epoch rebuilds\n' >&2; \
		exit 1; \
	fi; \
	if ! cmp -s "$$verify_root/first.tar.gz" "$$verify_root/second.tar.gz"; then \
		printf 'error: source archives differ across same-epoch rebuilds\n' >&2; \
		exit 1; \
	fi; \
	if ! cmp -s "$$verify_root/first.sha256" "$$verify_root/second.sha256"; then \
		printf 'error: source checksum files differ across same-epoch rebuilds\n' >&2; \
		exit 1; \
	fi; \
	if ! ( cd "$(DIST_DIR)" && sha256sum -c "$$(basename "$(DIST_CHECKSUM)")" >/dev/null ); then \
		printf 'error: %s does not match %s\n' "$(DIST_CHECKSUM)" "$(DIST_ARCHIVE)" >&2; \
		exit 1; \
	fi; \
	members=$$(tar -tzf "$(DIST_ARCHIVE)"); \
	while IFS= read -r member; do \
		[ -n "$$member" ] || continue; \
		case "$$member" in \
			/*|*/../*|*/..|../*|..) \
				printf 'error: unsafe archive member path: %s\n' "$$member" >&2; \
				exit 1; \
				;; \
			$(DIST_PREFIX)|$(DIST_PREFIX)/|$(DIST_PREFIX)/*) ;; \
			*) \
				printf 'error: archive member missing %s/ prefix: %s\n' \
					"$(DIST_PREFIX)" "$$member" >&2; \
				exit 1; \
				;; \
		esac; \
		case "$$member" in \
			*/.git|*/.git/*|.git|.git/*|*code-reviews*|*playbooks*|*plans*|\
			*/dist/*|*/dist|.pytest_cache*|*__pycache__*|*agent-orch*) \
				printf 'error: archive includes excluded path: %s\n' "$$member" >&2; \
				exit 1; \
				;; \
		esac; \
	done <<< "$$members"; \
	for required in \
		"$(DIST_PREFIX)/Makefile" \
		"$(DIST_PREFIX)/LICENSE" \
		"$(DIST_PREFIX)/README.md" \
		"$(DIST_PREFIX)/CHANGELOG.md" \
		"$(DIST_PREFIX)/src/sysdiff.c" \
		"$(DIST_PREFIX)/src/pathaudit.c" \
		"$(DIST_PREFIX)/man/sysdiff.1" \
		"$(DIST_PREFIX)/man/pathaudit.1" \
		"$(DIST_PREFIX)/tests/test_sysdiff.sh" \
		"$(DIST_PREFIX)/tests/test_sysdiff.py" \
		"$(DIST_PREFIX)/tests/test_pathaudit.py"; do \
		if ! printf '%s\n' "$$members" | grep -Fxq "$$required"; then \
			printf 'error: archive missing required member: %s\n' "$$required" >&2; \
			exit 1; \
		fi; \
	done; \
	extract_dir="$$verify_root/extract"; \
	mkdir -p "$$extract_dir"; \
	tar -xzf "$(DIST_ARCHIVE)" -C "$$extract_dir"; \
	sourcedir="$$extract_dir/$(DIST_PREFIX)"; \
	case "$$sourcedir" in \
		"$(CURDIR)"|"$(CURDIR)"/*) \
			printf 'error: distcheck extract resolved inside workspace\n' >&2; \
			exit 1; \
			;; \
	esac; \
	env -u SYSDIFF_BIN -u SYSDIFF_UNDER_VALGRIND -u PATHAUDIT_BIN -u PATHAUDIT_UNDER_VALGRIND \
		-u PERMGUARD_BIN -u PERMGUARD_UNDER_VALGRIND \
		-u OPENUNLINK_BIN -u OPENUNLINK_UNDER_VALGRIND -u OPENUNLINK_SEAM_CFLAGS \
		$(MAKE) -C "$$sourcedir"; \
	env -u SYSDIFF_BIN -u SYSDIFF_UNDER_VALGRIND -u PATHAUDIT_BIN -u PATHAUDIT_UNDER_VALGRIND \
		-u PERMGUARD_BIN -u PERMGUARD_UNDER_VALGRIND \
		-u OPENUNLINK_BIN -u OPENUNLINK_UNDER_VALGRIND -u OPENUNLINK_SEAM_CFLAGS \
		$(MAKE) -C "$$sourcedir" test; \
	printf 'distcheck: ok\n'

# Rust previews are available in full checkouts, independently of sysdiff archives.
-include rust.mk
-include previews.mk
