"""Caller regression for real-layout signed plaintext encrypted footer refusal."""
import json, struct, subprocess, sys, tempfile
from pathlib import Path
binary = str(Path(sys.argv[1]).resolve())
base = Path(__file__).resolve().parent
signed = base / 'signed-footer/real_layout_plaintext_footer_with_signature.parquet'
ordinary = base / 'fixtures/empty.parquet'
results = []
def check(path, kind):
    r = subprocess.run([binary, str(path)], capture_output=True)
    assert r.returncode == 1 and not r.stdout and r.stderr.startswith(b'pqmeta:'), (kind, r.returncode, r.stderr)
    assert r.stderr.startswith(b'pqmeta: unsupported:') == (kind == 'encrypted'), (kind, r.stderr)
    results.append({'case': kind, 'stderr': r.stderr.decode(), 'passed': True})
check(signed, 'encrypted')
with tempfile.TemporaryDirectory() as temp:
    raw = ordinary.read_bytes()
    size = struct.unpack('<I', raw[-8:-4])[0]
    path = Path(temp) / 'unsigned_with_28_garbage.parquet'
    path.write_bytes(raw[:-8] + bytes(range(28)) + struct.pack('<I', size + 28) + raw[-4:])
    check(path, 'ordinary_trailing_garbage')
    r = subprocess.run([binary, str(ordinary)], capture_output=True)
    assert r.returncode == 0 and not r.stderr and json.loads(r.stdout)['total_rows'] == 0
    results.append({'case': 'ordinary_control', 'passed': True})
print(json.dumps({'passed': True, 'cases': results}))
