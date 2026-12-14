"""Contract tests for the deliberately narrow first ``sniffcopy`` slice.

These tests are authored before the implementation.  They intentionally do not
exercise dialect inference, repair, RFC-4180 multiline records, JSONL, or
schemas: those are explicit AC-13 non-goals.  Every fixture is made
under pytest's temporary root and the executable is built outside the checkout.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "sniffcopy.c"
STRICT_C17 = ("-std=c17", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-O2")
HELP = b"usage: sniffcopy --csv|--tsv\n"
VERSION = b"sniffcopy 0.1.0\n"
IO_BUFFER_SIZE = 16384
CONTENT_CODES = (
    b"INVALID_UTF8",
    b"EMBEDDED_NUL",
    b"FIELD_COUNT_MISMATCH",
    b"MALFORMED_QUOTE",
    b"EMBEDDED_NEWLINE",
)


@pytest.fixture(scope="session")
def sniffcopy_bin() -> Path:
    """Build in /tmp, or use the instrumentation binary supplied by a gate."""
    injected = os.environ.get("SNIFFCOPY_BIN")
    if injected:
        binary = Path(injected)
        assert binary.is_file(), f"SNIFFCOPY_BIN is not a file: {binary}"
        yield binary
        return

    compiler = shutil.which("gcc")
    assert compiler is not None, "gcc is required for the focused fixture suite"
    assert SOURCE.is_file(), f"implementation is missing: {SOURCE}"
    with tempfile.TemporaryDirectory(prefix="sniffcopy-build-", dir="/tmp") as name:
        binary = Path(name) / "sniffcopy"
        subprocess.run(
            [compiler, *STRICT_C17, str(SOURCE), "-o", str(binary)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        yield binary


def run_sniffcopy(
    binary: Path, mode: str, data: bytes = b"", *, timeout: float = 10.0
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [str(binary), mode],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
        env={**os.environ, "LC_ALL": "C"},
    )


def diagnostic_lines(stderr: bytes) -> list[bytes]:
    lines = stderr.splitlines()
    assert lines, "a hazardous stream must produce a diagnostic"
    assert all(line.startswith(b"sniffcopy: ") for line in lines)
    for line in lines:
        if any(b"sniffcopy: " + code + b":" in line for code in CONTENT_CODES):
            assert re.search(rb"\brecord\D+[1-9]\d*\b", line), line
            assert re.search(rb"\b(?:byte|offset)\D+\d+\b", line), line
    return lines


def codes(stderr: bytes) -> list[bytes]:
    lines = diagnostic_lines(stderr)
    found: list[bytes] = []
    for line in lines:
        match = re.match(rb"sniffcopy: ([A-Z0-9_]+):", line)
        assert match, f"malformed diagnostic: {line!r}"
        found.append(match.group(1))
        # Diagnostics are fixed ASCII text and decimal locations, never input.
        assert all(byte in b"\t\n\r " or 0x20 <= byte <= 0x7E for byte in line)
    return found


def assert_content_result(result: subprocess.CompletedProcess[bytes], data: bytes) -> None:
    assert result.returncode == 1
    assert result.stdout == data
    assert all(len(line) <= 256 for line in diagnostic_lines(result.stderr))


def assert_has_numbers(line: bytes, *values: int) -> None:
    numbers = [int(item) for item in re.findall(rb"\d+", line)]
    for value in values:
        assert value in numbers, (line, values)


def build_io_fault_binary(tmp_path: Path, failure: str) -> Path:
    """Build sniffcopy with one deterministic stdio failure at the link seam."""
    compiler = shutil.which("gcc")
    assert compiler is not None, "gcc is required for deterministic I/O faults"
    wrappers = tmp_path / "stdio_faults.c"
    wrappers.write_text(
        """
#include <errno.h>
#include <stdio.h>
#include <string.h>

size_t __real_fwrite(const void *, size_t, size_t, FILE *);
size_t __real_fread(void *, size_t, size_t, FILE *);
int __real_ferror(FILE *);
int __real_fflush(FILE *);
static int injected_read_error;
static int injected_write_error;

size_t __wrap_fread(void *ptr, size_t size, size_t count, FILE *stream) {
    static unsigned int calls;
    if (stream == stdin && strcmp(FAILURE, "read") == 0 && calls++ > 0) {
        errno = EIO;
        injected_read_error = 1;
        return 0;
    }
    return __real_fread(ptr, size, count, stream);
}

int __wrap_ferror(FILE *stream) {
    if (stream == stdin && injected_read_error) {
        return 1;
    }
    if (stream == stdout && injected_write_error) {
        return 1;
    }
    return __real_ferror(stream);
}

size_t __wrap_fwrite(const void *ptr, size_t size, size_t count, FILE *stream) {
    static unsigned int calls;
    if (stream == stdout && strcmp(FAILURE, "write") == 0 && calls++ > 0) {
        errno = ENOSPC;
        return 0;
    }
    if (stream == stdout && strcmp(FAILURE, "short") == 0 && calls++ == 0) {
        injected_write_error = 1;
        return __real_fwrite(ptr, size, 3, stream);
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
""",
        encoding="ascii",
    )
    binary = tmp_path / f"sniffcopy-fail-{failure}"
    subprocess.run(
        [
            compiler,
            *STRICT_C17,
            f'-DFAILURE="{failure}"',
            str(SOURCE),
            str(wrappers),
            "-Wl,--wrap=fread",
            "-Wl,--wrap=ferror",
            "-Wl,--wrap=fwrite",
            "-Wl,--wrap=fflush",
            "-o",
            str(binary),
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return binary


# AC-1: exact sole-argument CLI and fail-closed usage behavior.
def test_ac1_help_and_version_are_informational(sniffcopy_bin: Path) -> None:
    for option, expected in (("--help", HELP), ("--version", VERSION)):
        result = run_sniffcopy(sniffcopy_bin, option, b"must not be read")
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b"")


@pytest.mark.parametrize(
    "arguments",
    [
        (),
        ("--bogus",),
        ("--jsonl",),
        ("--csv=comma",),
        ("--csv", "extra"),
        ("--csv", "--tsv"),
    ],
)
def test_ac1_invalid_argv_is_usage_without_copying(
    sniffcopy_bin: Path, arguments: tuple[str, ...]
) -> None:
    result = subprocess.run(
        [str(sniffcopy_bin), *arguments],
        input=b"untrusted,stdin\n",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert result.returncode == 2
    assert result.stdout == b""
    assert result.stderr.startswith(b"sniffcopy: USAGE:")


def test_ac1_missing_mode_is_usage_without_copying(sniffcopy_bin: Path) -> None:
    result = subprocess.run(
        [str(sniffcopy_bin)], input=b"must remain unread", stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, check=False
    )
    assert (result.returncode, result.stdout) == (2, b"")
    assert codes(result.stderr) == [b"USAGE"]


# AC-2, AC-4: clean streaming, file-backed stdin, empty fields, and narrow CSV quoting.
@pytest.mark.parametrize(
    ("mode", "data"),
    [
        ("--csv", b""),
        ("--tsv", b""),
        ("--csv", b"name,city\r\nJos\xc3\xa9,Z\xc3\xbcrich\r\nlast,row"),
        ("--tsv", b"\xef\xbb\xbfhead\tvalue\nplain\t\xe2\x98\x83\n"),
        ("--csv", b",,\n\"a,b\",\"x\"\"y\",\nleft,right,\rdata\n"),
        ("--tsv", b"\t\t\n\"a\tb\"\t\"x\"\"y\"\t\nleft\tright\t\rdata\n"),
        ("--csv", b'h1,h2\n"last,field",ok'),
    ],
)
def test_ac2_ac4_clean_streams_copy_exactly(
    sniffcopy_bin: Path, mode: str, data: bytes
) -> None:
    result = run_sniffcopy(sniffcopy_bin, mode, data)
    assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")


@pytest.mark.parametrize(
    ("mode", "data"),
    [
        ("--csv", b"name,city\nJos\xc3\xa9,Z\xc3\xbcrich\n"),
        ("--tsv", b"name\tcity\nJos\xc3\xa9\tZ\xc3\xbcrich\n"),
    ],
)
def test_regression_clean_modes_return_success_and_copy_exactly(
    sniffcopy_bin: Path, mode: str, data: bytes
) -> None:
    result = run_sniffcopy(sniffcopy_bin, mode, data)
    assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")


def test_ac2_file_fixture_is_consumed_only_through_stdin(
    sniffcopy_bin: Path, tmp_path: Path
) -> None:
    fixture = tmp_path / "golden.csv"
    expected = b"alpha,beta\r\n\xe2\x82\xac,final"
    fixture.write_bytes(expected)
    with fixture.open("rb") as stream:
        result = subprocess.run(
            [str(sniffcopy_bin), "--csv"],
            stdin=stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, b"")


def test_ac1_ac2_hostile_path_is_only_an_opaque_stdin_fixture(
    sniffcopy_bin: Path, tmp_path: Path
) -> None:
    fixture = tmp_path / "input name;$(touch SHOULD_NOT_EXIST).csv"
    data = b"a,b\n1,2"
    fixture.write_bytes(data)
    with fixture.open("rb") as stream:
        result = subprocess.run(
            [str(sniffcopy_bin), "--csv"],
            stdin=stream,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")
    assert not (tmp_path / "SHOULD_NOT_EXIST").exists()

    rejected = subprocess.run(
        [str(sniffcopy_bin), "--csv", str(fixture)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert rejected.returncode == 2
    assert rejected.stdout == b""
    assert rejected.stderr.startswith(b"sniffcopy: USAGE:")


@pytest.mark.parametrize("mode", ["--csv", "--tsv"])
def test_ac11_shell_metacharacters_are_copied_never_executed(
    sniffcopy_bin: Path, tmp_path: Path, mode: str
) -> None:
    marker = tmp_path / "executed"
    delimiter = b"," if mode == "--csv" else b"\t"
    command_text = f"$(touch {marker});`touch {marker}`|&<>".encode("ascii")
    data = b"value" + delimiter + b"text\n" + command_text + delimiter + b"safe\n"
    result = subprocess.run(
        [str(sniffcopy_bin), mode],
        input=data,
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")
    assert not marker.exists()


@pytest.mark.parametrize(
    ("suffix", "expected_code"),
    [(b"\xc3\xa9\n", None), (b"\xe2A\n", b"INVALID_UTF8")],
    ids=["valid-utf8", "invalid-utf8"],
)
def test_ac2_ac3_utf8_state_crosses_io_buffer_boundary(
    sniffcopy_bin: Path, suffix: bytes, expected_code: bytes | None
) -> None:
    data = b"x" * (IO_BUFFER_SIZE - 1) + suffix
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    if expected_code is None:
        assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")
    else:
        assert_content_result(result, data)
        assert codes(result.stderr) == [expected_code]
        assert_has_numbers(result.stderr, 1, IO_BUFFER_SIZE - 1)


def test_ac4_quoted_field_state_crosses_io_buffer_boundary(
    sniffcopy_bin: Path,
) -> None:
    prefix = b"h,h\n"
    data = (
        prefix
        + b'"'
        + b"x" * (IO_BUFFER_SIZE - len(prefix) - 1)
        + b'",ok\n'
    )
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")


# AC-3: every forbidden UTF-8 class, exact preservation, and lead-offset EOF handling.
@pytest.mark.parametrize(
    ("name", "bad", "offset"),
    [
        ("invalid-lead", b"\xff", 2),
        ("stray-continuation", b"\x80", 2),
        ("bad-continuation", b"\xe2A", 2),
        ("overlong-two", b"\xc0\xaf", 2),
        ("overlong-three", b"\xe0\x80\x80", 2),
        ("overlong-four", b"\xf0\x80\x80\x80", 2),
        ("surrogate", b"\xed\xa0\x80", 2),
        ("above-unicode", b"\xf4\x90\x80\x80", 2),
        ("truncated-eof", b"\xf0\x9f", 2),
    ],
)
def test_ac3_invalid_utf8_classes(
    sniffcopy_bin: Path, name: str, bad: bytes, offset: int
) -> None:
    del name
    data = b"ok" + bad
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert_content_result(result, data)
    assert codes(result.stderr)[0] == b"INVALID_UTF8"
    assert_has_numbers(result.stderr.splitlines()[0], 1, offset)


@pytest.mark.parametrize(
    ("mode", "data"),
    [
        ("--csv", b"valid,row\ninvalid,\xff\n"),
        ("--tsv", b"valid\trow\ninvalid\t\xff\n"),
    ],
)
def test_regression_invalid_utf8_returns_content_status(
    sniffcopy_bin: Path, mode: str, data: bytes
) -> None:
    result = run_sniffcopy(sniffcopy_bin, mode, data)
    assert_content_result(result, data)
    assert codes(result.stderr) == [b"INVALID_UTF8"]


def test_ac3_resynchronizes_and_reports_later_physical_record(sniffcopy_bin: Path) -> None:
    data = b"\xe2A\nclean\n\x80\n"
    first = run_sniffcopy(sniffcopy_bin, "--csv", data)
    second = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert_content_result(first, data)
    assert first.stderr == second.stderr
    assert codes(first.stderr) == [b"INVALID_UTF8", b"INVALID_UTF8"]
    assert_has_numbers(first.stderr.splitlines()[0], 1, 0)
    assert_has_numbers(first.stderr.splitlines()[1], 3, 9)


# AC-4: first-record baseline and one deterministic mismatch per later record.
@pytest.mark.parametrize(
    ("mode", "data", "counts"),
    [
        ("--csv", b"a,b,c\n1,2\n3,4,5,6\n7,8", [(3, 2), (3, 4), (3, 2)]),
        ("--tsv", b"a\tb\n\"x\ty\"\n1\t2\t3\n", [(2, 1), (2, 3)]),
    ],
)
def test_ac4_mismatched_field_counts(
    sniffcopy_bin: Path, mode: str, data: bytes, counts: list[tuple[int, int]]
) -> None:
    result = run_sniffcopy(sniffcopy_bin, mode, data)
    assert_content_result(result, data)
    lines = result.stderr.splitlines()
    assert codes(result.stderr) == [b"FIELD_COUNT_MISMATCH"] * len(counts)
    for line, (expected, observed) in zip(lines, counts, strict=True):
        assert_has_numbers(line, expected, observed)


# AC-5: illegal transitions are record-scoped and never repaired.
@pytest.mark.parametrize(
    "data",
    [
        b"a,b\nabc\"def,x\n",
        b"a,b\n\"ok\"junk,x\n",
        b"a,b\n\"open,x",
        b'a,b\n"ok"\r',
        b'a,b\n"ok"\rX,b\n',
    ],
)
def test_ac5_malformed_quote_forms(sniffcopy_bin: Path, data: bytes) -> None:
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert_content_result(result, data)
    assert codes(result.stderr).count(b"MALFORMED_QUOTE") == 1


def test_ac5_repeated_bad_quotes_deduplicate_and_recover(sniffcopy_bin: Path) -> None:
    data = b"a,b\nx\"y\"z,q\nclean,row\n"
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert_content_result(result, data)
    assert codes(result.stderr) == [b"MALFORMED_QUOTE"]


# AC-6: physical newline recovery and bounded diagnostics.
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
@pytest.mark.parametrize("mode", ["--csv", "--tsv"])
def test_ac6_embedded_newline_recovers_for_following_record(
    sniffcopy_bin: Path, mode: str, newline: bytes
) -> None:
    delimiter = b"," if mode == "--csv" else b"\t"
    data = b"h" + delimiter + b"h" + newline + b'"broken' + newline + b"one" + newline
    result = run_sniffcopy(sniffcopy_bin, mode, data)
    assert_content_result(result, data)
    seen = codes(result.stderr)
    assert seen[:3] == [
        b"FIELD_COUNT_MISMATCH",
        b"MALFORMED_QUOTE",
        b"EMBEDDED_NEWLINE",
    ]
    assert seen[-1] == b"FIELD_COUNT_MISMATCH"


def test_ac6_quoted_crlf_split_at_io_buffer_boundary_recovers(
    sniffcopy_bin: Path,
) -> None:
    baseline = b"a,b\n"
    data = (
        baseline
        + b'"'
        + b"x" * (IO_BUFFER_SIZE - len(baseline) - 2)
        + b"\r\none\n"
    )
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert_content_result(result, data)
    assert codes(result.stderr) == [
        b"FIELD_COUNT_MISMATCH",
        b"MALFORMED_QUOTE",
        b"EMBEDDED_NEWLINE",
        b"FIELD_COUNT_MISMATCH",
    ]


def test_ac8_combined_hostile_record_is_ordered_deduplicated_and_safe(
    sniffcopy_bin: Path,
) -> None:
    hostile = b'"secret\x00\xff\x80\n'
    data = b"a,b\n" + hostile
    result = run_sniffcopy(sniffcopy_bin, "--csv", data)
    assert_content_result(result, data)
    assert codes(result.stderr) == [
        b"INVALID_UTF8",
        b"EMBEDDED_NUL",
        b"FIELD_COUNT_MISMATCH",
        b"MALFORMED_QUOTE",
        b"EMBEDDED_NEWLINE",
    ]
    assert b"secret" not in result.stderr
    assert b"\xff" not in result.stderr


@pytest.mark.parametrize(
    ("mode", "data"),
    [
        ("--csv", b"left,right\nsecret\x00,value\n"),
        ("--tsv", b"left\tright\nsecret\x00\tvalue\n"),
    ],
)
def test_ac7_nul_is_copied_and_rejected_consistently(
    sniffcopy_bin: Path, mode: str, data: bytes
) -> None:
    result = run_sniffcopy(sniffcopy_bin, mode, data)
    assert_content_result(result, data)
    assert codes(result.stderr) == [b"EMBEDDED_NUL"]
    assert_has_numbers(result.stderr, 2, data.index(b"\x00"))
    assert b"secret" not in result.stderr


# AC-9: operational failures take status 2, including when content is hazardous.
def test_ac9_stdin_read_failure_is_operational(sniffcopy_bin: Path, tmp_path: Path) -> None:
    directory_fd = os.open(tmp_path, os.O_RDONLY)
    try:
        result = subprocess.run(
            [str(sniffcopy_bin), "--csv"],
            stdin=directory_fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    finally:
        os.close(directory_fd)
    assert result.returncode == 2
    assert b"sniffcopy: STDIN_READ:" in result.stderr


@pytest.mark.parametrize(
    "data",
    [b"x", b"\xff" + b"x" * (1024 * 1024)],
    ids=["flush-failure", "write-failure-after-hazard"],
)
def test_ac9_stdout_write_or_flush_failure_has_precedence(
    sniffcopy_bin: Path, data: bytes
) -> None:
    with open("/dev/full", "wb") as full:
        result = subprocess.run(
            [str(sniffcopy_bin), "--csv"],
            input=data,
            stdout=full,
            stderr=subprocess.PIPE,
            check=False,
            timeout=10,
        )
    assert result.returncode == 2
    assert b"sniffcopy: STDOUT_WRITE:" in result.stderr


@pytest.mark.parametrize(
    ("failure", "expected_prefix"),
    [
        ("read", b"bad,utf8\xff\n" + b"x" * (IO_BUFFER_SIZE - 10)),
        ("write", b"bad,utf8\xff\n" + b"x" * (IO_BUFFER_SIZE - 10)),
        ("short", b"bad"),
        ("flush", b"bad,utf8\xff\n" + b"x" * (IO_BUFFER_SIZE * 2)),
    ],
)
def test_regression_deterministic_io_failures_override_content_status(
    tmp_path: Path, failure: str, expected_prefix: bytes
) -> None:
    binary = build_io_fault_binary(tmp_path, failure)
    data = b"bad,utf8\xff\n" + b"x" * (IO_BUFFER_SIZE * 2)
    result = run_sniffcopy(binary, "--csv", data)
    assert result.returncode == 2
    operational_code = b"STDIN_READ" if failure == "read" else b"STDOUT_WRITE"
    assert b"sniffcopy: INVALID_UTF8:" in result.stderr
    assert b"sniffcopy: " + operational_code + b":" in result.stderr
    assert result.stdout == expected_prefix


def test_ac9_closed_pipe_is_reported_not_signaled(sniffcopy_bin: Path) -> None:
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        process = subprocess.Popen(
            [str(sniffcopy_bin), "--csv"],
            stdin=subprocess.PIPE,
            stdout=write_fd,
            stderr=subprocess.PIPE,
        )
    finally:
        os.close(write_fd)
    _, stderr = process.communicate(b"bad,utf8\xff\n" + b"x" * (1024 * 1024), timeout=10)
    assert process.returncode == 2
    assert b"sniffcopy: INVALID_UTF8:" in stderr
    assert b"sniffcopy: STDOUT_WRITE:" in stderr


# AC-10: large file-backed streams and one huge record must not induce record allocation.
@pytest.mark.parametrize("single_record", [False, True])
def test_ac10_large_stream_has_bounded_memory_and_exact_output(
    sniffcopy_bin: Path, tmp_path: Path, single_record: bool
) -> None:
    time_bin = Path("/usr/bin/time")
    if not time_bin.is_file():
        pytest.skip("/usr/bin/time is required for Linux peak-RSS measurement")
    source = tmp_path / "large.input"
    copied = tmp_path / "large.output"
    rss = tmp_path / "peak-rss.txt"
    chunk = b"x" * (1024 * 1024)
    with source.open("wb") as stream:
        for _ in range(24):
            stream.write(chunk)
            if not single_record:
                stream.write(b"\n")
        if single_record:
            stream.write(b"\n")
    with source.open("rb") as stdin, copied.open("wb") as stdout:
        result = subprocess.run(
            [str(time_bin), "-f", "%M", "-o", str(rss), str(sniffcopy_bin), "--csv"],
            stdin=stdin,
            stdout=stdout,
            stderr=subprocess.PIPE,
            check=False,
            timeout=30,
        )
    assert result.returncode == 0
    assert result.stderr == b""
    assert copied.read_bytes() == source.read_bytes()
    if os.environ.get("SNIFFCOPY_UNDER_VALGRIND") != "1":
        assert int(rss.read_text(encoding="ascii").strip()) < 32 * 1024


def test_ac10_field_counter_saturates_without_wrapping() -> None:
    compiler = shutil.which("gcc")
    assert compiler is not None, "gcc is required for the counter seam"
    with tempfile.TemporaryDirectory(prefix="sniffcopy-counter-", dir="/tmp") as name:
        binary = Path(name) / "sniffcopy"
        subprocess.run(
            [
                compiler,
                *STRICT_C17,
                "-DSNIFFCOPY_FIELD_COUNTER_MAX=3",
                str(SOURCE),
                "-o",
                str(binary),
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        data = b"a,b\n1,2,3,4\n"
        result = run_sniffcopy(binary, "--csv", data)
        assert_content_result(result, data)
        assert codes(result.stderr) == [b"FIELD_COUNT_MISMATCH"]
        assert_has_numbers(result.stderr, 2, 3)


# AC-13 is documented in this module's opening contract note.
def test_ac13_scope_guard_rejects_invented_breadth(sniffcopy_bin: Path) -> None:
    for option in ("--auto", "--repair", "--delimiter=;", "--jsonl", "--json5"):
        result = run_sniffcopy(sniffcopy_bin, option, b"a,b\n")
        assert result.returncode == 2
        assert result.stdout == b""
        assert result.stderr.startswith(b"sniffcopy: USAGE:")


# AC-12: both required compilers accept the single C17 translation unit strictly.
@pytest.mark.parametrize("compiler_name", ["gcc", "clang"])
def test_ac12_strict_c17_builds_outside_repository(compiler_name: str) -> None:
    compiler = shutil.which(compiler_name)
    if compiler is None:
        pytest.skip(f"{compiler_name} is not installed")
    with tempfile.TemporaryDirectory(prefix=f"sniffcopy-{compiler_name}-", dir="/tmp") as name:
        output = Path(name) / "sniffcopy"
        result = subprocess.run(
            [compiler, *STRICT_C17, str(SOURCE), "-o", str(output)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
        assert output.is_file()


def test_missing_mode_with_closed_stderr_returns_usage_status(sniffcopy_bin: Path) -> None:
    """A broken diagnostics pipe must not turn a usage error into SIGPIPE."""
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    try:
        result = subprocess.run(
            [str(sniffcopy_bin)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=write_fd,
            timeout=10,
        )
    finally:
        os.close(write_fd)
    assert result.returncode == 2
    assert result.stdout == b""
