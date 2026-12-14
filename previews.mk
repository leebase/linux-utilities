# Optional C filters in a full checkout. Keep sysdiff packaging independent.
.PHONY: sniffcopy termquote sniffcopy-test termquote-test preview-check
sniffcopy: build/sniffcopy
termquote: build/termquote

build/sniffcopy: src/sniffcopy.c previews.mk
	mkdir -p build
	$(CC) $(STRICT_CFLAGS) -o $@ $<

build/termquote: src/termquote.c previews.mk
	mkdir -p build
	$(CC) $(STRICT_CFLAGS) -D_POSIX_C_SOURCE=200809L -o $@ $<

sniffcopy-test: sniffcopy
	$(PYTEST_NO_CACHE) tests/test_sniffcopy_first_slice.py -q
	SNIFFCOPY_BIN="$(CURDIR)/build/sniffcopy" sh tests/test_sniffcopy.sh

termquote-test: termquote
	$(PYTEST_NO_CACHE) tests/test_termquote.py -q
	printf 'a\033\n' | build/termquote | grep -Fx 'a\x1B'

preview-check: sniffcopy-test termquote-test
	groff -ww -man -Tutf8 man/sniffcopy.1 >/dev/null
	groff -ww -man -Tutf8 man/termquote.1 >/dev/null
