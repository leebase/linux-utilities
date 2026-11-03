#!/usr/bin/env python3
"""Independent black-box acceptance. `suite` validates pre-work infrastructure."""
import hashlib
import os
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "rust/snslice"
CARGO = os.environ.get('CARGO', 'cargo')
RUSTC = os.environ.get('RUSTC', 'rustc')
os.environ['CARGO_TARGET_DIR'] = str(ROOT / 'build/rust-tests/snslice')
BIN = ROOT / "build/rust-tests/snslice/debug/snslice"
CAP = 16 * 1024 * 1024


def run(argv, data=b"", **kwargs):
    return subprocess.run([str(BIN), *argv], input=data,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=40, **kwargs)


def expected(records, byte_limit=None, record_limit=None):
    chunks, active, count = [], b"", 0
    for record in records:
        active += record
        count += 1
        if ((byte_limit is not None and len(active) >= byte_limit) or
                (record_limit is not None and count >= record_limit)):
            chunks.append(active)
            active, count = b"", 0
    if active:
        chunks.append(active)
    return chunks


class Infrastructure(unittest.TestCase):
    def test_installed_rust_builds_in_confined_environment(self):
        with tempfile.TemporaryDirectory(prefix='snslice-toolchain-') as temp:
            source = Path(temp) / 'smoke.rs'
            binary = Path(temp) / 'smoke'
            source.write_text('fn main() { println!("toolchain-ok"); }\n')
            subprocess.run([RUSTC, str(source), '-o', str(binary)],
                           check=True, capture_output=True, timeout=30)
            self.assertEqual(subprocess.check_output([str(binary)]), b'toolchain-ok\n')

    def test_contract_and_fixture_identity(self):
        self.assertIn("post-record threshold", (ROOT / "docs/snslice-rust.md").read_text())
        self.assertTrue((ROOT / "src/snslice.c").is_file())
        self.assertEqual(expected([b"a\n", b"b\n", b"cc\n"], 3), [b"a\nb\n", b"cc\n"])
        self.assertEqual(expected([b"a\n", b"b\n"], record_limit=1), [b"a\n", b"b\n"])


class Behavior(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([CARGO, "build", "--offline", "--locked", "--manifest-path",
                        str(CRATE / "Cargo.toml")], cwd=ROOT, check=True, timeout=90)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="snslice-acceptance-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.out = self.base / "out"
        self.out.mkdir()

    def call(self, args, data=b"", **kwargs):
        return run(["--out-dir", self.out, *args], data, **kwargs)

    def files(self):
        return {p.name: p.read_bytes() for p in sorted(self.out.iterdir()) if p.is_file()}

    def ok(self, result):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

    def error(self, result, code):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertTrue(result.stderr.startswith(b"snslice: " + code.encode() + b": "), result.stderr)
        self.assertTrue(result.stderr.endswith(b"\n"), result.stderr)
        self.assertTrue(all(32 <= c <= 126 for c in result.stderr[:-1]), result.stderr)

    def assert_chunks(self, records, fmt="ndjson", byte_limit=None, record_limit=None):
        args = ["--format", fmt]
        if byte_limit:
            args += ["--bytes", str(byte_limit)]
        if record_limit:
            args += ["--records", str(record_limit)]
        self.ok(self.call(args, b"".join(records)))
        chunks = expected(records, byte_limit, record_limit)
        self.assertEqual(self.files(), {f"chunk_{i:05d}.{fmt}": chunk
                                       for i, chunk in enumerate(chunks, 1)})

    def test_ndjson_blank_crlf_nonjson_and_exact_bytes(self):
        self.assert_chunks([b"\n", b"\r\n", b'not-json\xff\n', b'{"a":1}\n'], record_limit=2)

    def test_threshold_is_after_record_not_predicted_packing(self):
        self.assert_chunks([b"abc\n", b"def\n", b"z\n"], byte_limit=5)

    def test_both_thresholds_or_and_oversized_record(self):
        self.assert_chunks([b"a\n", b"b\n", b"c" * 100 + b"\n", b"end\n"],
                           byte_limit=9, record_limit=2)

    def test_byte_threshold_one_and_exact(self):
        self.assert_chunks([b"a\n", b"\n", b"b\n"], byte_limit=1)

    def test_csv_multiline_escaped_quotes_header_not_repeated(self):
        self.assert_chunks([b'id,text\r\n', b'1,"a\r\nb,""c"""\r\n',
                            b'2,x\n', b'3,"final"'], "csv", record_limit=1)

    def test_csv_literal_quote_in_unquoted_field_and_cr_only(self):
        self.assert_chunks([b'a"b,c\rd\n', b'"x"\r\r\n', b'last,'], "csv", record_limit=1)

    def test_quote_states_across_64k_boundary(self):
        records = [b'"' + b'x' * 65534 + b'""\ninside",end\r\n', b'final,row\n']
        self.assert_chunks(records, "csv", record_limit=1)

    def test_ndjson_read_buffer_boundaries(self):
        self.assert_chunks([b'a' * 65535 + b'\n', b'b' * 65536 + b'\r\n', b'z\n'], record_limit=1)

    def test_short_pipe_reads_preserve_state(self):
        proc = subprocess.Popen([str(BIN), "-d", str(self.out), "-f", "csv", "-r", "1"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        records = [b'"x\ny"\n', b'"z""q",end\n']
        for byte in b"".join(records):
            proc.stdin.write(bytes([byte]))
            proc.stdin.flush()
        proc.stdin.close()
        proc.stdin = None
        stdout, stderr = proc.communicate(timeout=10)
        self.assertEqual((proc.returncode, stdout, stderr), (0, b"", b""))
        self.assertEqual(list(self.files().values()), records)

    def test_empty_creates_nothing(self):
        for fmt in ["csv", "ndjson"]:
            self.ok(self.call(["-f", fmt, "-r", "1"]))
            self.assertEqual(self.files(), {})

    def test_ndjson_eof_and_csv_quoted_eof_cleanup(self):
        for fmt, bad in [("ndjson", b"unfinished"), ("csv", b'"unfinished')]:
            self.error(self.call(["-f", fmt, "-r", "1"], b"done\n" + bad),
                       "MALFORMED_" + fmt.upper())
            self.assertEqual(self.files(), {f"chunk_00001.{fmt}": b"done\n"})
            for p in self.out.iterdir():
                p.unlink()

    def test_error_removes_entire_active_chunk_not_only_bad_record(self):
        self.error(self.call(["-r", "2"], b"1\n2\n3\nunfinished"), "MALFORMED_NDJSON")
        self.assertEqual(self.files(), {"chunk_00001.ndjson": b"1\n2\n"})

    def test_nul_both_formats_cleanup(self):
        for fmt in ["csv", "ndjson"]:
            self.error(self.call(["-f", fmt, "-r", "2"], b"ok\nbad\x00\n"),
                       "MALFORMED_" + fmt.upper())
            self.assertEqual(self.files(), {})

    def test_invalid_char_after_csv_quote(self):
        self.error(self.call(["-f", "csv", "-r", "1"], b'"a"oops\n'), "MALFORMED_CSV")
        self.assertEqual(self.files(), {})

    def test_record_cap_includes_delimiter_accept_exact(self):
        self.assert_chunks([b'x' * (CAP - 1) + b'\n'], record_limit=1)

    def test_record_cap_exceeded_cleanup_prior_kept(self):
        self.error(self.call(["-r", "1"], b"done\n" + b'x' * CAP + b'\n'), "RECORD_LENGTH_LIMIT")
        self.assertEqual(self.files(), {"chunk_00001.ndjson": b"done\n"})

    def test_record_cap_counts_csv_embedded_newlines(self):
        self.error(self.call(["-f", "csv", "-r", "1"], b'"' + b'\n' * CAP + b'"\n'),
                   "RECORD_LENGTH_LIMIT")
        self.assertEqual(self.files(), {})

    def test_collision_first_and_later_never_overwrite(self):
        existing = self.out / "chunk_00002.ndjson"
        existing.write_bytes(b"owner data")
        self.error(self.call(["-r", "1"], b"one\ntwo\n"), "OUTPUT_COLLISION")
        self.assertEqual(self.files(), {"chunk_00001.ndjson": b"one\n",
                                       "chunk_00002.ndjson": b"owner data"})

    def test_symlink_and_directory_collisions_preserved(self):
        target = self.base / "valuable"
        target.write_bytes(b"valuable")
        path = self.out / "chunk_00001.ndjson"
        path.symlink_to(target)
        self.error(self.call(["-r", "1"], b"bad\n"), "OUTPUT_COLLISION")
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_bytes(), b"valuable")
        path.unlink()
        path.mkdir()
        self.error(self.call(["-r", "1"], b"bad\n"), "OUTPUT_COLLISION")
        self.assertTrue(path.is_dir())

    def test_input_alias_collision_and_input_identity(self):
        source = self.out / "chunk_00001.ndjson"
        source.write_bytes(b"source\n")
        self.error(self.call(["-r", "1", source]), "OUTPUT_COLLISION")
        self.assertEqual(source.read_bytes(), b"source\n")

    def test_flags_equals_terminator_custom_prefix_and_file(self):
        source = self.base / "-source"
        source.write_bytes(b"a\nb\n")
        self.ok(run([f"--out-dir={self.out}", "--format=ndjson", "--bytes=999",
                     "--records=1", "--prefix=part_", "--", "-source"], cwd=self.base))
        self.assertEqual(self.files(), {"part_00001.ndjson": b"a\n", "part_00002.ndjson": b"b\n"})
        self.assertEqual(source.read_bytes(), b"a\nb\n")

    def test_usage_limits_and_no_side_effects(self):
        for args, code in [([], "USAGE_ERROR"), (["--wat"], "UNKNOWN_OPTION"),
                           (["-r"], "USAGE_ERROR"), (["-f", "xml", "-r", "1"], "INVALID_FORMAT"),
                           (["-r", "1", "one", "two"], "USAGE_ERROR"),
                           (["--help", "-r", "1"], "USAGE_ERROR")]:
            self.error(self.call(args), code)
        for value in ["0", "-1", "+1", " 2", "2x", "18446744073709551616", ""]:
            self.error(self.call(["--records", value]), "INVALID_LIMIT")
        for value in ["", "../bad", "a/b", "a..b"]:
            self.error(self.call(["-r", "1", "-p", value]), "USAGE_ERROR")
        self.assertEqual(self.files(), {})

    def test_input_and_output_errors_and_safe_diagnostics(self):
        self.error(self.call(["-r", "1", self.base / 'missing\x1b"\\\xff']), "INPUT_NOT_FOUND")
        self.error(self.call(["-r", "1", self.base]), "INPUT_IS_DIRECTORY")
        self.error(run(["-r", "1", "-d", self.base / "absent"], b"x\n"), "OUTPUT_DIR_ERROR")

    def test_native_non_utf8_file_and_prefix_bytes(self):
        source = os.fsencode(self.base) + b'/input-\xff.ndjson'
        with open(source, 'wb') as stream:
            stream.write(b'x\n')
        result = run([b'-r', b'1', b'-d', os.fsencode(self.out), b'-p', b'part_\xff_', source])
        self.ok(result)
        self.assertEqual(os.listdir(os.fsencode(self.out)), [b'part_\xff_00001.ndjson'])
        self.assertEqual((self.out / os.fsdecode(b'part_\xff_00001.ndjson')).read_bytes(), b'x\n')

    def test_input_read_error(self):
        fd = os.open(self.base, os.O_RDONLY | os.O_DIRECTORY)
        try:
            result = subprocess.run([str(BIN), "-r", "1", "-d", str(self.out)], stdin=fd,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        finally:
            os.close(fd)
        self.error(result, "INPUT_READ_ERROR")
        self.assertEqual(self.files(), {})

    def test_write_error_cleanup_with_completed_chunk(self):
        def small_files():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024))
        self.error(self.call(["-r", "1"], b"ok\n" + b"x" * 2000 + b"\n",
                             preexec_fn=small_files), "CHUNK_WRITE_ERROR")
        self.assertEqual(self.files(), {"chunk_00001.ndjson": b"ok\n"})

    def test_permissions_follow_umask(self):
        self.ok(self.call(["-r", "1"], b"x\n", preexec_fn=lambda: os.umask(0o027)))
        self.assertEqual((self.out / "chunk_00001.ndjson").stat().st_mode & 0o777, 0o640)

    def test_informational_and_broken_stdout(self):
        result = run(["--version"])
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"snslice 0.1.0\n", b""))
        result = run(["--help"])
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"--records", result.stdout)
        self.assertEqual(result.stderr, b"")
        read_fd, write_fd = os.pipe()
        os.close(read_fd)
        try:
            proc = subprocess.run([str(BIN), "--help"], stdout=write_fd,
                                  stderr=subprocess.PIPE, timeout=10)
        finally:
            os.close(write_fd)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertTrue(proc.stderr.startswith(b"snslice: BROKEN_PIPE: "), proc.stderr)

    def test_streaming_memory_independent_of_chunk_size(self):
        source = self.base / "large.ndjson"
        record = b'x' * 1023 + b'\n'
        digest = hashlib.sha256()
        with source.open("wb") as stream:
            block = record * 1024
            for _ in range(96):
                stream.write(block)
                digest.update(block)
        def bounded_memory():
            resource.setrlimit(resource.RLIMIT_AS, (64 * 1024 * 1024, 64 * 1024 * 1024))
        self.ok(self.call(["-r", "1000000", source], preexec_fn=bounded_memory))
        paths = list(self.out.iterdir())
        self.assertEqual([p.name for p in paths], ["chunk_00001.ndjson"])
        actual = hashlib.sha256()
        with paths[0].open("rb") as stream:
            for block in iter(lambda: stream.read(65536), b""):
                actual.update(block)
        self.assertEqual(actual.digest(), digest.digest())


if __name__ == "__main__":
    mode = sys.argv.pop(1) if len(sys.argv) > 1 else "product"
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Infrastructure if mode == "suite" else Behavior)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
