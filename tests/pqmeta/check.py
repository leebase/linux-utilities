"""Frozen public CLI and independent Compact-protocol adversarial oracles."""
import hashlib
import json
import os
import resource
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIX = Path(__file__).parent / "fixtures"
CARGO = os.environ.get("CARGO", "cargo")
RUSTC = os.environ.get("RUSTC", "rustc")

def var(n):
    out = bytearray()
    while n > 127:
        out.append((n & 127) | 128)
        n >>= 7
    return bytes(out + bytes([n]))

def integer(n):
    return var((n << 1) ^ (n >> 63))

def string(s):
    s = s.encode() if isinstance(s, str) else s
    return var(len(s)) + s

def fields(*items):
    out, last = b"", 0
    for key, typ, value in items:
        out += bytes([((key - last) << 4) | typ]) if 0 < key - last < 16 else bytes([typ]) + integer(key)
        out += value
        last = key
    return out + b"\0"

def listing(typ, values):
    return (bytes([(len(values) << 4) | typ]) if len(values) < 15 else bytes([240 | typ]) + var(len(values))) + b"".join(values)

def metadata(rows=1, group_rows=1, physical=1, codec=0, offset=4, size=32, extra=(), path="x", coltype=1, version=2, chunkextra=()):
    root = fields((4, 8, string("schema")), (5, 5, integer(1)))
    leaf = fields((1, 5, integer(physical)), (3, 5, integer(1)), (4, 8, string("x")))
    col = fields((1, 5, integer(coltype)), (2, 9, listing(5, [integer(0)])), (3, 9, listing(8, [string(path)])), (4, 5, integer(codec)), (5, 6, integer(1)), (6, 6, integer(32)), (7, 6, integer(size)), (9, 6, integer(offset)))
    chunk = fields((2, 6, integer(0)), (3, 12, col), *chunkextra)
    group = fields((1, 9, listing(12, [chunk])), (2, 6, integer(32)), (3, 6, integer(group_rows)))
    return fields((1, 5, integer(version)), (2, 9, listing(12, [root, leaf])), (3, 6, integer(rows)), (4, 9, listing(12, [group])), *extra)

def wrapped(footer, body=b"\0" * 64):
    return b"PAR1" + body + footer + struct.pack("<I", len(footer)) + b"PAR1"

def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, timeout=60, **kw)

def suite():
    for p in FIX.glob("*.parquet"):
        assert p.read_bytes()[:4] == b"PAR1"
        expected = json.loads(p.with_suffix(".json").read_text())
        assert expected["total_rows"] == sum(g["num_rows"] for g in expected["row_groups"])
    assert len(list(FIX.glob("*.parquet"))) == 6
    assert metadata().endswith(b"\0")
    print("fixture suite PASS: six real PyArrow files and independent Compact encoder")

def product():
    with tempfile.TemporaryDirectory() as td:
        target = Path(td) / "target"
        env = dict(os.environ, CARGO_TARGET_DIR=str(target), RUSTC=RUSTC)
        build = run([CARGO, "build", "--offline", "--locked", "--manifest-path", str(ROOT / "rust/pqmeta/Cargo.toml")], env=env)
        assert build.returncode == 0, build.stderr.decode()
        binary = str(target / "debug/pqmeta")
        def bounded():
            resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2, 256 * 1024**2))
        def invoke(path, ok=True, unsupported=False):
            p = run([binary, str(path)], preexec_fn=bounded)
            if ok:
                assert p.returncode == 0 and not p.stderr, (str(path), p.returncode, p.stderr)
                assert p.stdout.endswith(b"\n")
                return json.loads(p.stdout)
            assert p.returncode == 1 and not p.stdout and p.stderr.startswith(b"pqmeta:"), (str(path), p.returncode, p.stdout, p.stderr)
            assert b"panicked" not in p.stderr and b"backtrace" not in p.stderr
            if unsupported:
                assert p.stderr.startswith(b"pqmeta: unsupported:"), p.stderr
        for p in sorted(FIX.glob("*.parquet")):
            before = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns, p.stat().st_mode)
            a = invoke(p)
            assert a == json.loads(p.with_suffix(".json").read_text()), (p.name, a)
            assert invoke(p) == a
            assert before == (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns, p.stat().st_mode)
        case = Path(td) / "case.parquet"
        def check(data, ok=False, unsupported=False):
            case.write_bytes(data)
            return invoke(case, ok, unsupported)
        basic = check(wrapped(metadata()), True)
        assert basic["total_rows"] == 1 and basic["schema"] == [{"path": ["x"], "physical_type": "INT32", "max_definition_level": 1, "max_repetition_level": 0}]
        # Every enum is derived from metadata, including codecs without installed decompressors.
        for n, codec in enumerate(["UNCOMPRESSED", "SNAPPY", "GZIP", "LZO", "BROTLI", "LZ4", "ZSTD", "LZ4_RAW"]):
            assert check(wrapped(metadata(codec=n)), True)["row_groups"][0]["columns"][0]["codec"] == codec
        for n, typ in enumerate(["BOOLEAN", "INT32", "INT64", "INT96", "FLOAT", "DOUBLE", "BYTE_ARRAY", "FIXED_LEN_BYTE_ARRAY"]):
            # FIXED_LEN_BYTE_ARRAY requires a type_length, covered by real decimal fixture.
            if n == 7:
                continue
            assert check(wrapped(metadata(physical=n, coltype=n)), True)["schema"][0]["physical_type"] == typ
        # Unknown binary/container fields are skipped, not assumed UTF-8.
        unknown = [(30, 8, string(b"\xff\0")), (31, 12, fields((1, 9, listing(8, [string(b"\xff")])))), (32, 11, var(1) + b"\x81" + string("key") + b"\x01"), (33, 1, b""), (34, 10, listing(5, [integer(-4), integer(9)]))]
        assert check(wrapped(metadata(extra=unknown)), True) == basic
        bad = [b"", b"PAR1", wrapped(metadata())[:-1], b"NOPE" + wrapped(metadata())[4:], wrapped(metadata())[:-4] + b"NOPE", wrapped(b""), wrapped(metadata() + b"junk"), wrapped(b"\x15" + b"\x80" * 20), wrapped(b"\x15\x04\x29\xfc" + var(100001)), wrapped(metadata(rows=-1)), wrapped(metadata(rows=2)), wrapped(metadata(group_rows=-1)), wrapped(metadata(physical=99)), wrapped(metadata(codec=99)), wrapped(metadata(offset=-1)), wrapped(metadata(offset=20000)), wrapped(metadata(size=-1)), wrapped(metadata(size=10000)), wrapped(metadata(path="wrong")), wrapped(metadata(coltype=2)), wrapped(metadata(extra=[(3, 6, integer(1))]))]
        # Wrong required field type, missing fields, impossible child arity, excessive nested unknown struct.
        bad += [wrapped(fields((1, 8, string("2")))), wrapped(fields((1, 5, integer(2)))), wrapped(fields((1, 5, integer(2)), (2, 9, listing(12, [fields((4, 8, string("s")), (5, 5, integer(2)))])), (3, 6, integer(0)), (4, 9, listing(12, []))))]
        for data in bad:
            check(data)
        # No accidental allocation from corrupt length, no directory/FIFO opening hang.
        check(b"PAR1" + struct.pack("<I", 0xffffffff) + b"PAR1")
        invoke(Path(td), False)
        invoke(Path(td) / "absent", False)
        fifo = Path(td) / "pipe"
        os.mkfifo(fifo)
        invoke(fifo, False)
        check(b"PARE" + b"\0" * 8 + b"PARE", unsupported=True)
        check(wrapped(metadata(extra=[(8, 12, fields((1, 12, fields())))])), unsupported=True)
        check(wrapped(metadata(version=99)), unsupported=True)
        check(wrapped(b"\x15\x04\x29\xfc" + var(100001)), unsupported=True)
        check(wrapped(metadata(chunkextra=[(1, 8, string("elsewhere.parquet"))])), unsupported=True)
        check(wrapped(metadata(chunkextra=[(8, 12, fields((1, 12, fields())))])), unsupported=True)
        deep = fields()
        for _ in range(70):
            deep = fields((1, 12, deep))
        check(wrapped(metadata(extra=[(30, 12, deep)])), unsupported=True)
        # Seek instead of reading multi-GiB data region; resource bound enforced before footer allocation.
        footer = metadata()
        with case.open("wb") as f:
            f.write(b"PAR1")
            f.seek(3 * 1024**3)
            f.write(footer + struct.pack("<I", len(footer)) + b"PAR1")
        invoke(case)
        with case.open("wb") as f:
            f.write(b"PAR1")
            f.seek(16 * 1024**2 + 5)
            f.write(struct.pack("<I", 16 * 1024**2 + 1) + b"PAR1")
        invoke(case, False, True)
        for args in [[], ["--unknown"], ["a", "b"]]:
            p = run([binary] + args)
            assert p.returncode == 2 and not p.stdout and p.stderr.startswith(b"pqmeta:"), (args, p)
        for arg in ["--help", "--version"]:
            p = run([binary, arg])
            assert p.returncode == 0 and p.stdout and not p.stderr
        dash = Path(td) / "-file.parquet"
        dash.write_bytes(wrapped(metadata()))
        assert run([binary, "--", "-file.parquet"], cwd=td).returncode == 0
        link = Path(td) / "link.parquet"
        link.symlink_to(dash)
        invoke(link)
        reader, writer = os.pipe()
        os.close(reader)
        pipe = subprocess.Popen([binary, str(dash)], stdout=writer, stderr=subprocess.PIPE)
        os.close(writer)
        _, error = pipe.communicate(timeout=10)
        assert b"panicked" not in error and b"backtrace" not in error, error
        print("public CLI acceptance PASS")

if __name__ == "__main__":
    {"suite": suite, "product": product}[sys.argv[1]]()
