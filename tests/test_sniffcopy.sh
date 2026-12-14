#!/bin/sh
# Portable regression and integration tests for the sniffcopy first slice.
#
# AC-13 scope guard: sniffcopy is not an RFC 4180/multiline CSV parser.  It
# does not infer dialects, validate schemas or types, repair
# records, normalize Unicode, accept path operands, or open input/output files.
set -eu

LC_ALL=C
export LC_ALL

ROOT=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d "${TMPDIR:-/tmp}/sniffcopy-test.XXXXXXXX")
SOURCE=$ROOT/src/sniffcopy.c
BIN=${SNIFFCOPY_BIN:-$WORK/sniffcopy}
TESTS=0

cleanup() {
    rm -rf "$WORK"
}
trap cleanup EXIT HUP INT TERM

fail() {
    printf 'test_sniffcopy: %s\n' "$*" >&2
    exit 1
}

pass() {
    TESTS=$((TESTS + 1))
}

expect_status() {
    expected=$1
    shift
    set +e
    "$@"
    actual=$?
    set -e
    [ "$actual" -eq "$expected" ] ||
        fail "expected status $expected, got $actual: $*"
}

assert_empty() {
    [ ! -s "$1" ] || fail "expected empty file: $1"
}

assert_same() {
    cmp -s "$1" "$2" || fail "files differ: $1 $2"
}

assert_code_count() {
    code=$1
    expected=$2
    file=$3
    actual=$(grep -c "^sniffcopy: $code:" "$file" || true)
    [ "$actual" -eq "$expected" ] ||
        fail "expected $expected $code diagnostics, got $actual"
}

run_stream() {
    mode=$1
    input=$2
    output=$3
    error=$4
    set +e
    "$BIN" "$mode" <"$input" >"$output" 2>"$error"
    RUN_STATUS=$?
    set -e
}

expect_clean() {
    mode=$1
    input=$2
    run_stream "$mode" "$input" "$WORK/out" "$WORK/err"
    [ "$RUN_STATUS" -eq 0 ] || fail "clean $mode stream returned $RUN_STATUS"
    assert_same "$input" "$WORK/out"
    assert_empty "$WORK/err"
    pass
}

expect_hazard() {
    mode=$1
    input=$2
    run_stream "$mode" "$input" "$WORK/out" "$WORK/err"
    [ "$RUN_STATUS" -eq 1 ] || fail "hazardous $mode stream returned $RUN_STATUS"
    assert_same "$input" "$WORK/out"
    [ -s "$WORK/err" ] || fail "hazardous stream had no diagnostic"
    # Diagnostics are bounded ASCII location text and must not echo input.
    awk 'length($0) > 256 { exit 1 }
         $0 !~ /^sniffcopy: [A-Z0-9_]+:/ { exit 1 }' "$WORK/err" ||
        fail "malformed or unbounded diagnostic"
    awk '/^sniffcopy: (INVALID_UTF8|EMBEDDED_NUL|FIELD_COUNT_MISMATCH|MALFORMED_QUOTE|EMBEDDED_NEWLINE):/ {
             if ($0 !~ /record[^0-9]+[1-9][0-9]*/ ||
                 $0 !~ /(byte|offset)[^0-9]+[0-9]+/) exit 1
         }' "$WORK/err" || fail "content diagnostic omitted record or byte offset"
}

if [ -z "${SNIFFCOPY_BIN:-}" ]; then
    command -v "${CC:-cc}" >/dev/null 2>&1 || fail "C compiler not found"
    [ -f "$SOURCE" ] || fail "implementation is missing: $SOURCE"
    "${CC:-cc}" -std=c17 -Wall -Wextra -Wpedantic -Werror -O2 \
        "$SOURCE" -o "$BIN"
fi
[ -x "$BIN" ] || fail "binary is not executable: $BIN"

# AC-1: the complete four-form CLI and fail-closed unsupported forms.
printf 'unread input\n' >"$WORK/input"
expect_status 0 "$BIN" --help >"$WORK/out" 2>"$WORK/err"
[ "$(cat "$WORK/out")" = 'usage: sniffcopy --csv|--tsv' ] ||
    fail "unexpected help output"
assert_empty "$WORK/err"
expect_status 0 "$BIN" --version >"$WORK/out" 2>"$WORK/err"
[ "$(cat "$WORK/out")" = 'sniffcopy 0.1.0' ] || fail "unexpected version"
assert_empty "$WORK/err"
for args in '' '--bogus' '--jsonl' '--csv=comma' '--csv extra' '--csv --tsv'; do
    set -- $args
    set +e
    "$BIN" "$@" <"$WORK/input" >"$WORK/out" 2>"$WORK/err"
    status=$?
    set -e
    [ "$status" -eq 2 ] || fail "unsupported arguments returned $status: $args"
    assert_empty "$WORK/out"
    assert_code_count USAGE 1 "$WORK/err"
done
pass

# Keep the real missing-mode oracle distinct from instrumented mode runs.
set +e
"$BIN" <"$WORK/input" >"$WORK/out" 2>"$WORK/err"
status=$?
set -e
[ "$status" -eq 2 ] || fail "missing mode returned $status"
assert_empty "$WORK/out"
assert_code_count USAGE 1 "$WORK/err"
pass

# AC-2 and AC-4: empty input; UTF-8; CRLF; final no-LF record; stable CSV/TSV
# counts; empty fields; quoted delimiters; escaped quotes; bare CR data.
: >"$WORK/empty"
expect_clean --csv "$WORK/empty"
expect_clean --tsv "$WORK/empty"
printf 'name,city\r\nJos\303\251,Z\303\274rich\r\nlast,row' >"$WORK/clean.csv"
expect_clean --csv "$WORK/clean.csv"
printf '\357\273\277head\tvalue\nplain\t\342\230\203\n' >"$WORK/clean.tsv"
expect_clean --tsv "$WORK/clean.tsv"
printf ',,\n"a,b","x""y",\nleft,right,\rdata\n' >"$WORK/quoted.csv"
expect_clean --csv "$WORK/quoted.csv"
printf '\t\t\n"a\tb"\t"x""y"\t\nleft\tright\t\rdata\n' >"$WORK/quoted.tsv"
expect_clean --tsv "$WORK/quoted.tsv"

# Hostile fixture names remain harmless stdin redirections; path operands are
# forbidden.  This also checks a final record without LF.
HOSTILE=$WORK/'input name;$(touch SHOULD_NOT_EXIST).csv'
printf 'a,b\n1,2' >"$HOSTILE"
expect_clean --csv "$HOSTILE"
[ ! -e "$ROOT/SHOULD_NOT_EXIST" ] && [ ! -e "$WORK/SHOULD_NOT_EXIST" ] ||
    fail "hostile filename was interpreted"
set +e
"$BIN" --csv "$HOSTILE" >"$WORK/out" 2>"$WORK/err"
status=$?
set -e
[ "$status" -eq 2 ] || fail "path operand was accepted"
assert_empty "$WORK/out"
assert_code_count USAGE 1 "$WORK/err"
pass

# AC-3: all forbidden UTF-8 classes, unchanged output, deterministic byte
# offsets, EOF truncation, and continued audit after malformed sequences.
utf8_case() {
    name=$1
    bytes=$2
    offset=$3
    printf 'ok' >"$WORK/$name"
    printf "$bytes" >>"$WORK/$name"
    expect_hazard --csv "$WORK/$name"
    assert_code_count INVALID_UTF8 1 "$WORK/err"
    grep -Eq "(^|[^0-9])$offset([^0-9]|$)" "$WORK/err" ||
        fail "$name did not report byte offset $offset"
}
utf8_case invalid-lead '\377' 2
utf8_case stray-continuation '\200' 2
utf8_case bad-continuation '\342A' 2
utf8_case overlong-two '\300\257' 2
utf8_case overlong-three '\340\200\200' 2
utf8_case overlong-four '\360\200\200\200' 2
utf8_case surrogate '\355\240\200' 2
utf8_case above-unicode '\364\220\200\200' 2
utf8_case truncated-eof '\360\237' 2
printf '\342A\nclean\n\200\n' >"$WORK/resync"
expect_hazard --csv "$WORK/resync"
assert_code_count INVALID_UTF8 2 "$WORK/err"
pass

# Observed regression: invalid UTF-8 must return content status 1, not success.
printf 'valid,row\ninvalid,\377\n' >"$WORK/invalid-status"
expect_hazard --csv "$WORK/invalid-status"
assert_code_count INVALID_UTF8 1 "$WORK/err"
pass

# AC-4: first-record baseline and one mismatch for every short/long record.
printf 'a,b,c\n1,2\n3,4,5,6\n7,8' >"$WORK/count.csv"
expect_hazard --csv "$WORK/count.csv"
assert_code_count FIELD_COUNT_MISMATCH 3 "$WORK/err"
grep -Eq 'expected[^0-9]*3.*observed[^0-9]*2' "$WORK/err" ||
    fail "missing CSV expected/observed count"
grep -Eq 'expected[^0-9]*3.*observed[^0-9]*4' "$WORK/err" ||
    fail "missing CSV long-record count"
printf 'a\tb\n"x\ty"\n1\t2\t3\n' >"$WORK/count.tsv"
expect_hazard --tsv "$WORK/count.tsv"
assert_code_count FIELD_COUNT_MISMATCH 2 "$WORK/err"
pass


# AC-7 observed regression: NUL remains copied data and a containing malformed
# record reports EMBEDDED_NUL while returning content status 1.
printf 'left,right\nsecret\000\n' >"$WORK/nul-input"
expect_hazard --csv "$WORK/nul-input"
assert_code_count EMBEDDED_NUL 1 "$WORK/err"
assert_code_count FIELD_COUNT_MISMATCH 1 "$WORK/err"
if grep 'secret' "$WORK/err" >/dev/null 2>&1; then
    fail "NUL record diagnostic interpolated untrusted input"
fi
pass

# AC-5: each illegal quote transition is record-scoped and never repaired.
quote_case() {
    name=$1
    bytes=$2
    printf "$bytes" >"$WORK/$name"
    expect_hazard --csv "$WORK/$name"
    assert_code_count MALFORMED_QUOTE 1 "$WORK/err"
}
quote_case quote-in-unquoted 'a,b\nabc"def,x\n'
quote_case trailing-after-close 'a,b\n"ok"junk,x\n'
quote_case unterminated-eof 'a,b\n"open,x'
quote_case repeated-bad 'a,b\nx"y"z"again,q\nclean,row\n'
pass

# AC-6: LF and CRLF inside quotes are hazards, terminate the physical record,
# and allow a later physical record to be audited independently.
for newline in lf crlf; do
    if [ "$newline" = lf ]; then nl='\n'; else nl='\r\n'; fi
    printf "h,h${nl}\"broken${nl}one${nl}" >"$WORK/embedded-$newline"
    expect_hazard --csv "$WORK/embedded-$newline"
    assert_code_count EMBEDDED_NEWLINE 1 "$WORK/err"
    assert_code_count MALFORMED_QUOTE 1 "$WORK/err"
    assert_code_count FIELD_COUNT_MISMATCH 2 "$WORK/err"
done
pass

# AC-8: one of each hazard per record, fixed taxonomy order, no hostile bytes
# in stderr, and content status 1 when all I/O succeeds.
printf 'a,b\n"secret\000\377\200\n' >"$WORK/combined"
expect_hazard --csv "$WORK/combined"
sed 's/:.*//' "$WORK/err" >/dev/null # exercise diagnostics as text only
codes=$(sed -n 's/^sniffcopy: \([A-Z0-9_]*\):.*/\1/p' "$WORK/err")
expected='INVALID_UTF8
EMBEDDED_NUL
FIELD_COUNT_MISMATCH
MALFORMED_QUOTE
EMBEDDED_NEWLINE'
[ "$codes" = "$expected" ] || fail "content taxonomy order or deduplication failed"
if grep 'secret' "$WORK/err" >/dev/null 2>&1; then
    fail "diagnostic interpolated untrusted input"
fi
pass

# AC-13: JSON-looking bytes remain ordinary CSV/TSV data; JSONL is unsupported.
printf 'null\ntrue,false\n' >"$WORK/json-looking"
expect_hazard --csv "$WORK/json-looking"
assert_code_count FIELD_COUNT_MISMATCH 1 "$WORK/err"
expect_clean --tsv "$WORK/json-looking"
set +e
"$BIN" --jsonl <"$WORK/json-looking" >"$WORK/out" 2>"$WORK/err"
status=$?
set -e
[ "$status" -eq 2 ] || fail "JSONL mode returned $status"
assert_empty "$WORK/out"
assert_code_count USAGE 1 "$WORK/err"
pass

# AC-9: read, write/flush and closed-pipe failures are operational status 2.
# /dev/full can expose either buffered flush failure or an earlier write failure.
if [ -e /dev/full ]; then
    printf '\377' >"$WORK/hazard"
    set +e
    "$BIN" --csv <"$WORK/hazard" >/dev/full 2>"$WORK/err"
    status=$?
    set -e
    [ "$status" -eq 2 ] || fail "/dev/full failure returned $status"
    assert_code_count STDOUT_WRITE 1 "$WORK/err"
fi
cat >"$WORK/stdio-faults.c" <<'EOF'
#include <errno.h>
#include <stdio.h>
#include <string.h>

size_t __real_fwrite(const void *, size_t, size_t, FILE *);
int __real_fflush(FILE *);

size_t __wrap_fwrite(const void *ptr, size_t size, size_t count, FILE *stream) {
    if (stream == stdout && strcmp(FAILURE, "write") == 0) {
        errno = ENOSPC;
        return 0;
    }
    return __real_fwrite(ptr, size, count, stream);
}

int __wrap_fflush(FILE *stream) {
    if (stream == stdout && strcmp(FAILURE, "flush") == 0) {
        errno = ENOSPC;
        return EOF;
    }
    return __real_fflush(stream);
}
EOF
for failure in write flush; do
    "${CC:-cc}" -std=c17 -Wall -Wextra -Wpedantic -Werror -O2 \
        -DFAILURE=\"$failure\" "$SOURCE" "$WORK/stdio-faults.c" \
        -Wl,--wrap=fwrite -Wl,--wrap=fflush -o "$WORK/fail-$failure"
    printf 'hazard,\377\n' >"$WORK/io-hazard"
    set +e
    "$WORK/fail-$failure" --csv <"$WORK/io-hazard" \
        >"$WORK/out" 2>"$WORK/err"
    status=$?
    set -e
    [ "$status" -eq 2 ] || fail "$failure failure returned $status"
    assert_code_count STDOUT_WRITE 1 "$WORK/err"
done
command -v python3 >/dev/null 2>&1 ||
    fail "python3 is required for deterministic I/O failure injection"
python3 - "$BIN" "$WORK" <<'PY'
import os
import subprocess
import sys

binary, work = sys.argv[1:]
directory_fd = os.open(work, os.O_RDONLY)
try:
    result = subprocess.run(
        [binary, "--csv"], stdin=directory_fd,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
finally:
    os.close(directory_fd)
assert result.returncode == 2, result
assert b"sniffcopy: STDIN_READ:" in result.stderr

read_fd, write_fd = os.pipe()
os.close(read_fd)
try:
    process = subprocess.Popen(
        [binary, "--csv"], stdin=subprocess.PIPE, stdout=write_fd,
        stderr=subprocess.PIPE)
finally:
    os.close(write_fd)
_, stderr = process.communicate(b"x" * (1024 * 1024), timeout=10)
assert process.returncode == 2, process.returncode
assert b"sniffcopy: STDOUT_WRITE:" in stderr
PY
pass

# AC-10: a stream much larger than the I/O buffer and one extremely long
# record copy exactly.  A low address-space ceiling rejects record-sized
# allocation while leaving ample room for the executable and fixed buffers.
dd if=/dev/zero of="$WORK/zeros" bs=1048576 count=48 2>/dev/null
tr '\000' x <"$WORK/zeros" >"$WORK/long-record"
printf '\n' >>"$WORK/long-record"
if [ -z "${SNIFFCOPY_BIN:-}" ]; then
    (
        ulimit -v 32768 2>/dev/null || true
        "$BIN" --csv <"$WORK/long-record" \
            >"$WORK/large-out" 2>"$WORK/large-err"
    ) || fail "extremely long record failed under memory ceiling"
else
    "$BIN" --csv <"$WORK/long-record" \
        >"$WORK/large-out" 2>"$WORK/large-err" ||
        fail "extremely long record failed with injected instrumentation"
fi
assert_same "$WORK/long-record" "$WORK/large-out"
assert_empty "$WORK/large-err"
pass

# The test seam makes counter saturation reachable without enormous input.
if [ -z "${SNIFFCOPY_BIN:-}" ]; then
    "${CC:-cc}" -std=c17 -Wall -Wextra -Wpedantic -Werror -O2 \
        -DSNIFFCOPY_FIELD_COUNTER_MAX=3 "$SOURCE" -o "$WORK/counter-sniffcopy"
    printf 'a,b\n1,2,3,4\n' >"$WORK/counter-input"
    original_bin=$BIN
    BIN=$WORK/counter-sniffcopy
    expect_hazard --csv "$WORK/counter-input"
    assert_code_count FIELD_COUNT_MISMATCH 1 "$WORK/err"
    BIN=$original_bin
fi
pass

# AC-12: strict C17 GCC and Clang builds, plus the available sanitizer, static
# analyzer, and Valgrind checks.  An injected binary lets repository quality
# targets run the behavioral suite against their own instrumentation.
if [ -z "${SNIFFCOPY_BIN:-}" ]; then
    for compiler in gcc clang; do
        if command -v "$compiler" >/dev/null 2>&1; then
            "$compiler" -std=c17 -Wall -Wextra -Wpedantic -Werror -O2 \
                "$SOURCE" -o "$WORK/sniffcopy-$compiler"
        fi
    done
    if command -v clang >/dev/null 2>&1; then
        clang --analyze -std=c17 -Wall -Wextra -Wpedantic -Werror "$SOURCE" \
            -o "$WORK/sniffcopy.plist"
        clang -std=c17 -Wall -Wextra -Wpedantic -Werror -O1 -g \
            -fsanitize=address,undefined -fno-omit-frame-pointer \
            "$SOURCE" -o "$WORK/sniffcopy-sanitize"
        printf 'a,b\n1,2\n' | "$WORK/sniffcopy-sanitize" --csv \
            >"$WORK/san-out" 2>"$WORK/san-err"
        assert_empty "$WORK/san-err"
    fi
    if command -v valgrind >/dev/null 2>&1; then
        printf 'a,b\n1,2\n' | valgrind --quiet --error-exitcode=99 \
            --leak-check=full --errors-for-leak-kinds=definite,possible \
            "$BIN" --csv >"$WORK/vg-out" 2>"$WORK/vg-err"
        assert_empty "$WORK/vg-err"
    fi
fi
pass

printf 'test_sniffcopy: %s checks passed\n' "$TESTS"
