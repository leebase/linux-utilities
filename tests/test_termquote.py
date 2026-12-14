"""Contract tests for the deliberately narrow first ``termquote`` slice.

These tests are authored before the implementation.  They do not decode ANSI,
validate UTF-8, preserve non-ASCII glyphs, reverse the transform, parse logs,
authenticate evidence, or accept file operands: all of those are explicit
non-goals.  Every fixture is made under pytest's temporary root and the
executable is built under ``/tmp``.

The fault-injection cases link a temporary GNU-linker ``--wrap=read`` and
``--wrap=write`` seam and prove the seam was actually invoked before trusting
any result.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "termquote.c"
STRICT_C17 = ("-std=c17", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-O2")
PLATFORM_CFLAGS = ("-D_POSIX_C_SOURCE=200809L",)

INPUT_BUFFER_SIZE = 16384
OUTPUT_BUFFER_SIZE = 65536
VERSION = b"termquote 0.1.0\n"
USAGE = b"termquote: USAGE\n"
READ_ERROR = b"termquote: STDIN_READ\n"
WRITE_ERROR = b"termquote: STDOUT_WRITE\n"
SIGNAL_ERROR = b"termquote: SIGNAL_SETUP\n"

PRINTABLE = bytes(byte for byte in range(0x20, 0x7F) if byte != 0x5C)
ALL_BYTES = bytes(range(256))
EDGE_LENGTHS = (0, 1, 16383, 16384, 16385, 32767, 32768, 32769, 65536)
HEAP_SYMBOLS = {
    "malloc",
    "calloc",
    "realloc",
    "free",
    "mmap",
    "mmap64",
    "brk",
    "sbrk",
}

WRAP_SOURCE = r"""
#include <errno.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

ssize_t __real_read(int fd, void *buf, size_t count);
ssize_t __real_write(int fd, const void *buf, size_t count);
int __real_sigemptyset(sigset_t *set);
int __real_sigaction(int signum, const struct sigaction *act,
                     struct sigaction *oldact);

static unsigned long read_calls;
static unsigned long write_calls;
static int proof_written;

static int flag_enabled(const char *name) {
  const char *value = getenv(name);
  return value != NULL && value[0] != '\0' && strcmp(value, "0") != 0;
}

static long number_option(const char *name) {
  const char *value = getenv(name);
  char *end = NULL;
  long parsed;
  if (value == NULL || value[0] == '\0')
    return 0;
  parsed = strtol(value, &end, 10);
  if (end == value || *end != '\0')
    return 0;
  return parsed;
}

static void record_proof(void) {
  const char *path = getenv("TERMQUOTE_WRAP_PROOF");
  FILE *file;
  if (proof_written)
    return;
  proof_written = 1;
  if (path == NULL || path[0] == '\0')
    return;
  file = fopen(path, "w");
  if (file == NULL)
    return;
  (void)fputs("1\n", file);
  (void)fclose(file);
}

static void record_call(char kind, int fd, size_t count) {
  const char *path = getenv("TERMQUOTE_WRAP_OBSERVE");
  FILE *file;
  if (path == NULL || path[0] == '\0')
    return;
  file = fopen(path, "a");
  if (file == NULL)
    return;
  (void)fprintf(file, "%c %d %lu\n", kind, fd, (unsigned long)count);
  (void)fclose(file);
}

ssize_t __wrap_read(int fd, void *buf, size_t count) {
  if (fd == STDIN_FILENO) {
    const long eintr_at = number_option("TERMQUOTE_WRAP_READ_EINTR_AT");
    const long eio_at = number_option("TERMQUOTE_WRAP_READ_EIO_AT");
    const long short_max = number_option("TERMQUOTE_WRAP_READ_SHORT_MAX");
    read_calls++;
    record_proof();
    record_call('r', fd, count);
    if (eintr_at != 0 && (long)read_calls == eintr_at) {
      errno = EINTR;
      return -1;
    }
    if (eio_at != 0 && (long)read_calls == eio_at) {
      errno = EIO;
      return -1;
    }
    if (flag_enabled("TERMQUOTE_WRAP_ONEBYTE_READ") && count > 1)
      count = 1;
    if (short_max > 0 && (unsigned long)short_max < count)
      count = (size_t)short_max;
  }
  return __real_read(fd, buf, count);
}

ssize_t __wrap_write(int fd, const void *buf, size_t count) {
  if (fd == STDOUT_FILENO) {
    const long eintr_at = number_option("TERMQUOTE_WRAP_WRITE_EINTR_AT");
    const long eio_at = number_option("TERMQUOTE_WRAP_WRITE_EIO_AT");
    const long zero_at = number_option("TERMQUOTE_WRAP_WRITE_ZERO_AT");
    const long short_max = number_option("TERMQUOTE_WRAP_WRITE_SHORT_MAX");
    write_calls++;
    record_proof();
    record_call('w', fd, count);
    if (eintr_at != 0 && (long)write_calls == eintr_at) {
      errno = EINTR;
      return -1;
    }
    if (eio_at != 0 && (long)write_calls == eio_at) {
      errno = EIO;
      return -1;
    }
    if (zero_at != 0 && (long)write_calls == zero_at)
      return 0;
    if (flag_enabled("TERMQUOTE_WRAP_ONEBYTE_WRITE") && count > 1)
      count = 1;
    if (short_max > 0 && (unsigned long)short_max < count)
      count = (size_t)short_max;
  }
  return __real_write(fd, buf, count);
}

int __wrap_sigemptyset(sigset_t *set) {
  record_proof();
  if (flag_enabled("TERMQUOTE_WRAP_SIGEMPTY_FAIL")) {
    errno = EINVAL;
    return -1;
  }
  return __real_sigemptyset(set);
}

int __wrap_sigaction(int signum, const struct sigaction *act,
                     struct sigaction *oldact) {
  record_proof();
  if (flag_enabled("TERMQUOTE_WRAP_SIGACTION_FAIL")) {
    errno = EINVAL;
    return -1;
  }
  return __real_sigaction(signum, act, oldact);
}
"""


def reference_quote(data: bytes) -> bytes:
    """Independent reference implementation of the documented mapping."""

    out = bytearray()
    for byte in data:
        if byte == 0x0A:
            out.append(byte)
        elif 0x20 <= byte <= 0x7E and byte != 0x5C:
            out.append(byte)
        else:
            out += b"\\x%02X" % byte
    return bytes(out)


def patterned_bytes(length: int) -> bytes:
    return (ALL_BYTES * (length // len(ALL_BYTES) + 1))[:length]


def _resolve_binary() -> Path:
    injected = os.environ.get("TERMQUOTE_BIN")
    if injected:
        binary = Path(injected)
        assert binary.is_file(), f"TERMQUOTE_BIN is not a file: {binary}"
        return binary
    compiler = shutil.which(os.environ.get("CC", "cc"))
    assert compiler is not None, "a C compiler is required for the focused suite"
    assert SOURCE.is_file(), f"implementation is missing: {SOURCE}"
    build_dir = Path(tempfile.mkdtemp(prefix="termquote-build-", dir="/tmp"))
    binary = build_dir / "termquote"
    subprocess.run(
        [compiler, *STRICT_C17, *PLATFORM_CFLAGS, str(SOURCE), "-o", str(binary)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return binary


@pytest.fixture(scope="session")
def termquote_bin() -> Path:
    return _resolve_binary()


def _valgrind_command(command: list[str]) -> tuple[list[str], str | None]:
    if os.environ.get("TERMQUOTE_UNDER_VALGRIND") != "1":
        return command, None
    valgrind = shutil.which("valgrind")
    assert valgrind is not None, (
        "TERMQUOTE_UNDER_VALGRIND=1 but valgrind was not found on PATH"
    )
    fd, log_path = tempfile.mkstemp(prefix="termquote-valgrind.", dir="/tmp")
    os.close(fd)
    wrapped = [
        valgrind,
        "--quiet",
        "--error-exitcode=99",
        "--leak-check=full",
        "--show-leak-kinds=all",
        "--errors-for-leak-kinds=definite,possible",
        "--track-fds=yes",
        f"--log-file={log_path}",
        *command,
    ]
    return wrapped, log_path


def _check_valgrind(returncode: int, log_path: str | None) -> None:
    if log_path is None:
        return
    try:
        detail = Path(log_path).read_text(encoding="utf-8", errors="replace")
        if returncode == 99:
            raise AssertionError(
                f"valgrind reported errors (status {returncode}):\n{detail}"
            )
        # Valgrind's own --log-file descriptor is reported by --track-fds=yes.
        # Ignore that known bookkeeping; any other log content fails the gate.
        residual = []
        for line in detail.splitlines():
            content = re.sub(r"^==\d+==\s?", "", line).strip()
            if not content:
                continue
            if log_path in content:
                continue
            if content.startswith("FILE DESCRIPTORS:"):
                continue
            if content.startswith("<inherited from parent>"):
                continue
            residual.append(line)
        if residual:
            raise AssertionError(
                "valgrind reported errors (status "
                f"{returncode}):\n" + "\n".join(residual)
            )
    finally:
        os.unlink(log_path)


def run_termquote(
    binary: Path,
    args: tuple[str, ...] = (),
    data: bytes = b"",
    *,
    env_extra: dict[str, str] | None = None,
    timeout: float = 120.0,
) -> subprocess.CompletedProcess[bytes]:
    command, log_path = _valgrind_command([str(binary), *args])
    env = {**os.environ, "LC_ALL": "C"}
    if env_extra:
        env.update(env_extra)
    result = subprocess.run(
        command,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
        env=env,
    )
    _check_valgrind(result.returncode, log_path)
    return result


@pytest.fixture(scope="session")
def wrapped_termquote_bin() -> Path:
    compiler = shutil.which(os.environ.get("CC", "cc"))
    assert compiler is not None, "a C compiler is required for the seam suite"
    assert SOURCE.is_file(), f"implementation is missing: {SOURCE}"
    build_dir = Path(tempfile.mkdtemp(prefix="termquote-wrap-", dir="/tmp"))
    wrap_source = build_dir / "termquote_wrap.c"
    wrap_source.write_text(WRAP_SOURCE, encoding="utf-8")
    binary = build_dir / "termquote-wrap"
    extra = os.environ.get("TERMQUOTE_SEAM_CFLAGS", "").split()
    command = [
        compiler,
        *STRICT_C17,
        *extra,
        *PLATFORM_CFLAGS,
        # Fortified ``read`` becomes ``__read_chk`` and would bypass --wrap=read.
        "-U_FORTIFY_SOURCE",
        str(SOURCE),
        str(wrap_source),
        "-Wl,--wrap=read",
        "-Wl,--wrap=write",
        "-Wl,--wrap=sigemptyset",
        "-Wl,--wrap=sigaction",
        "-o",
        str(binary),
    ]
    completed = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False
    )
    assert completed.returncode == 0, (
        "failed to build the linker-wrapped seam binary:\n"
        + completed.stderr.decode("utf-8", errors="replace")
    )
    return binary


def run_wrapped(
    wrapped_bin: Path,
    data: bytes,
    tmp_path: Path,
    *,
    args: tuple[str, ...] = (),
    env_extra: dict[str, str] | None = None,
    timeout: float = 120.0,
) -> subprocess.CompletedProcess[bytes]:
    proof = tmp_path / "termquote-wrap-proof"
    extra = {**(env_extra or {}), "TERMQUOTE_WRAP_PROOF": str(proof)}
    result = run_termquote(
        wrapped_bin, args=args, data=data, env_extra=extra, timeout=timeout
    )
    assert proof.is_file(), "the linker-wrap seam was not invoked"
    assert proof.read_text(encoding="ascii").strip() == "1"
    return result


def assert_terminal_safe(data: bytes) -> None:
    for byte in data:
        assert byte == 0x0A or 0x20 <= byte <= 0x7E, (
            f"unsafe raw byte 0x{byte:02X} in quoted output"
        )


# AC-1: empty input and byte-exact printable lines.
def test_ac1_empty_input_is_empty_success(termquote_bin: Path) -> None:
    result = run_termquote(termquote_bin, data=b"")
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")


def test_usage_with_closed_stderr_pipe_retains_status_2(termquote_bin: Path) -> None:
    """Best-effort diagnostics must not turn a usage error into SIGPIPE death."""
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    command, log_path = _valgrind_command([str(termquote_bin), "--bogus"])
    try:
        result = subprocess.run(command,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=write_fd, timeout=10)
    finally:
        os.close(write_fd)
    _check_valgrind(result.returncode, log_path)
    assert result.returncode == 2
    assert result.stdout == b""


def test_ac1_printable_lines_are_byte_exact(termquote_bin: Path) -> None:
    data = PRINTABLE + b"\n" + PRINTABLE[::-1] + b"\n"
    result = run_termquote(termquote_bin, data=data)
    assert (result.returncode, result.stdout, result.stderr) == (0, data, b"")


# AC-2: exact mapping and the all-256-byte fixture.
def test_ac2_frozen_mapping_sequence(termquote_bin: Path) -> None:
    data = bytes.fromhex("41 1B 5C 00 0A FF")
    expected = bytes.fromhex(
        "41 5C 78 31 42 5C 78 35 43 5C 78 30 30 0A 5C 78 46 46"
    )
    result = run_termquote(termquote_bin, data=data)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, b"")


def test_ac2_all_256_bytes_follow_mapping(termquote_bin: Path) -> None:
    result = run_termquote(termquote_bin, data=ALL_BYTES)
    assert result.returncode == 0
    assert result.stderr == b""
    assert result.stdout == reference_quote(ALL_BYTES)
    assert_terminal_safe(result.stdout)


def test_ac2_literal_backslash_escape_is_injective() -> None:
    literal = b"\\x1B"
    escaped = b"\x1b"
    assert reference_quote(literal) != reference_quote(escaped)
    assert reference_quote(literal) == b"\\x5Cx1B"


# AC-3: results are identical at buffer edges and under forced short I/O.
@pytest.mark.parametrize("length", EDGE_LENGTHS)
def test_ac3_buffer_edge_neighbors(termquote_bin: Path, length: int) -> None:
    data = patterned_bytes(length)
    result = run_termquote(termquote_bin, data=data)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


def test_ac3_forced_one_byte_reads(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = patterned_bytes(5000)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_ONEBYTE_READ": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


def test_ac3_forced_one_byte_writes(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = patterned_bytes(5000)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_ONEBYTE_WRITE": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


# AC-4: informational and fail-closed CLI forms.
def test_ac4_help_is_a_synopsis(termquote_bin: Path) -> None:
    result = run_termquote(termquote_bin, args=("--help",), data=b"ignored")
    assert result.returncode == 0
    assert result.stderr == b""
    assert result.stdout.endswith(b"\n")
    assert b"termquote" in result.stdout


def test_ac4_version_is_exact(termquote_bin: Path) -> None:
    result = run_termquote(termquote_bin, args=("--version",), data=b"ignored")
    assert (result.returncode, result.stdout, result.stderr) == (0, VERSION, b"")


@pytest.mark.parametrize(
    "args",
    [
        ("--bogus",),
        ("foo",),
        ("--help=1",),
        ("--version=1",),
        ("--help", "--version"),
        ("--version", "extra"),
        ("-",),
        ("",),
    ],
)
def test_ac4_invalid_argv_is_usage_without_reading(
    termquote_bin: Path, args: tuple[str, ...]
) -> None:
    result = run_termquote(termquote_bin, args=args, data=b"unread stdin")
    assert (result.returncode, result.stdout, result.stderr) == (2, b"", USAGE)


# AC-5: deterministic interruption, short I/O, hard errors, and SIGPIPE.
def test_ac5_read_eintr_retries(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = patterned_bytes(4096)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_READ_EINTR_AT": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


def test_ac5_read_eintr_retries_mid_stream(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = patterned_bytes(40000)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_READ_EINTR_AT": "2"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


def test_ac5_write_eintr_retries(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = patterned_bytes(8000)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_WRITE_EINTR_AT": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


@pytest.mark.parametrize("short_max", ("1", "3", "17"))
def test_ac5_partial_writes_preserve_output(
    wrapped_termquote_bin: Path, tmp_path: Path, short_max: str
) -> None:
    data = patterned_bytes(6000)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_WRITE_SHORT_MAX": short_max},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )


def test_ac5_read_eio_reports_stdin_read(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    result = run_wrapped(
        wrapped_termquote_bin,
        patterned_bytes(100),
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_READ_EIO_AT": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (2, b"", READ_ERROR)


def test_ac5_read_eio_after_safe_prefix(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = patterned_bytes(40000)
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_READ_EIO_AT": "2"},
    )
    assert result.returncode == 2
    assert result.stderr == READ_ERROR
    assert result.stdout
    assert reference_quote(data).startswith(result.stdout)


def test_ac5_write_eio_reports_stdout_write(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    result = run_wrapped(
        wrapped_termquote_bin,
        patterned_bytes(100),
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_WRITE_EIO_AT": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (2, b"", WRITE_ERROR)


def test_ac5_write_eio_after_safe_prefix(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    data = b"\xff" * 20000
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_WRITE_EIO_AT": "2"},
    )
    assert result.returncode == 2
    assert result.stderr == WRITE_ERROR
    assert result.stdout
    assert reference_quote(data).startswith(result.stdout)


def test_ac5_zero_write_reports_stdout_write(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    result = run_wrapped(
        wrapped_termquote_bin,
        patterned_bytes(100),
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_WRITE_ZERO_AT": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (2, b"", WRITE_ERROR)


def test_ac5_closed_pipe_selects_stdout_write(termquote_bin: Path) -> None:
    command, log_path = _valgrind_command([str(termquote_bin)])
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "LC_ALL": "C"},
    )
    assert process.stdin is not None
    assert process.stdout is not None
    assert process.stderr is not None
    process.stdout.close()
    try:
        process.stdin.write(b"\xff" * (4 * 1024 * 1024))
    except (BrokenPipeError, OSError):
        pass
    finally:
        try:
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass
    stderr = process.stderr.read()
    returncode = process.wait(timeout=120)
    _check_valgrind(returncode, log_path)
    assert (returncode, stderr) == (2, WRITE_ERROR)


# SIGNAL_SETUP: deterministic signal-setup failure and argv precedence.
def test_signal_empty_failure_reports_signal_setup(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    result = run_wrapped(
        wrapped_termquote_bin,
        patterned_bytes(64),
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_SIGEMPTY_FAIL": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        2,
        b"",
        SIGNAL_ERROR,
    )


def test_signal_action_failure_reports_signal_setup(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    result = run_wrapped(
        wrapped_termquote_bin,
        patterned_bytes(64),
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_SIGACTION_FAIL": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        2,
        b"",
        SIGNAL_ERROR,
    )


def test_signal_setup_failure_precedes_help_output(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    result = run_wrapped(
        wrapped_termquote_bin,
        b"",
        tmp_path,
        args=("--help",),
        env_extra={"TERMQUOTE_WRAP_SIGEMPTY_FAIL": "1"},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        2,
        b"",
        SIGNAL_ERROR,
    )


def test_bad_argv_precedes_signal_setup_failure(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    proof = tmp_path / "signal-setup-proof"
    result = run_termquote(
        wrapped_termquote_bin,
        args=("--bogus",),
        data=b"unread stdin",
        env_extra={
            "TERMQUOTE_WRAP_PROOF": str(proof),
            "TERMQUOTE_WRAP_SIGEMPTY_FAIL": "1",
            "TERMQUOTE_WRAP_SIGACTION_FAIL": "1",
        },
    )
    assert (result.returncode, result.stdout, result.stderr) == (2, b"", USAGE)
    assert proof.is_file(), "signal protection is attempted before emitting usage"


# AC-6: multi-megabyte stream, fixed buffers, and no heap use.
def test_ac6_multi_megabyte_stream(termquote_bin: Path) -> None:
    data = patterned_bytes(2 * 1024 * 1024)
    result = run_termquote(termquote_bin, data=data, timeout=240.0)
    assert result.returncode == 0
    assert result.stderr == b""
    assert result.stdout == reference_quote(data)


def test_ac6_source_uses_fixed_buffers() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    assert "16384" in text
    assert "65536" in text
    assert "_Static_assert" in text


def test_ac6_plain_binary_has_no_heap_symbols(termquote_bin: Path) -> None:
    if os.environ.get("TERMQUOTE_BIN"):
        pytest.skip("instrumented binaries link their own sanitizer runtime")
    nm = shutil.which("nm")
    assert nm is not None, "nm (binutils) is required for the heap-free check"
    listing = subprocess.run(
        [nm, "-u", str(termquote_bin)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    symbols = {
        line.split()[-1].split("@")[0]
        for line in listing.splitlines()
        if line.strip()
    }
    assert symbols.isdisjoint(HEAP_SYMBOLS), symbols & HEAP_SYMBOLS


def test_ac6_buffer_requests_match_fixed_sizes(
    wrapped_termquote_bin: Path, tmp_path: Path
) -> None:
    observe = tmp_path / "termquote-observe.txt"
    data = b"\xff" * INPUT_BUFFER_SIZE
    result = run_wrapped(
        wrapped_termquote_bin,
        data,
        tmp_path,
        env_extra={"TERMQUOTE_WRAP_OBSERVE": str(observe)},
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        reference_quote(data),
        b"",
    )
    reads: list[int] = []
    writes: list[int] = []
    for line in observe.read_text(encoding="ascii").splitlines():
        kind, _fd, count = line.split()
        (reads if kind == "r" else writes).append(int(count))
    assert max(reads) == INPUT_BUFFER_SIZE
    assert max(writes) == OUTPUT_BUFFER_SIZE


# AC-7: the documented user pipeline is terminal-safe.
def test_ac7_documented_pipeline_is_terminal_safe(
    termquote_bin: Path, tmp_path: Path
) -> None:
    command, log_path = _valgrind_command([str(termquote_bin)])
    runner = tmp_path / "termquote-run"
    runner.write_text(
        "#!/bin/sh\nexec " + " ".join(shlex.quote(part) for part in command) + ' "$@"\n',
        encoding="utf-8",
    )
    runner.chmod(0o755)
    log = tmp_path / "agent.log"
    status = tmp_path / "pipeline-status"
    script = (
        "set -o pipefail\n"
        "printf 'ok\\033[31mRED\\033[0m\\\\x41\\000\\r\\377\\n' | \"$1\" | tee \"$2\" >/dev/null\n"
        "printf '%s' \"${PIPESTATUS[1]}\" > \"$3\"\n"
    )
    completed = subprocess.run(
        ["bash", "-c", script, "bash", str(runner), str(log), str(status)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=120,
        env={**os.environ, "LC_ALL": "C"},
    )
    assert completed.returncode == 0, completed.stderr
    assert status.read_text(encoding="ascii") == "0"
    produced = log.read_bytes()
    expected_input = b"ok\x1b[31mRED\x1b[0m\\x41\x00\r\xff\n"
    assert produced == reference_quote(expected_input)
    assert produced.endswith(b"\n")
    assert_terminal_safe(produced)
    assert b"\\x5Cx41" in produced
    if log_path is not None:
        _check_valgrind(0, log_path)
