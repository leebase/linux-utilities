"""Caller regression for actual qualified reviewer CA1; no producer code reused."""
import gzip, hashlib, json, resource, subprocess, sys, tempfile
from pathlib import Path

binary = str(Path(sys.argv[1]).resolve())
fixtures = Path(__file__).resolve().parent / 'ancestor'
limit = 256 * 1024 * 1024
def bounded():
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

def expected(name):
    h = hashlib.sha256()
    prefix = b'{"total_rows":0,"schema":['
    h.update(prefix)
    size = len(prefix)
    leaf = b'{"path":["' + name + b'","v"],"physical_type":"INT32","max_definition_level":0,"max_repetition_level":0}'
    for i in range(1000):
        chunk = (b',' if i else b'') + leaf
        h.update(chunk)
        size += len(chunk)
    suffix = b'],"row_groups":[]}\n'
    h.update(suffix)
    return h.hexdigest(), size + len(suffix)

results = []
for stem in ['ca1_control_small_malformed', 'ca1_ancestor_malformed']:
    with tempfile.TemporaryFile() as stdout:
        with tempfile.NamedTemporaryFile(suffix='.parquet') as source:
            source.write(gzip.decompress((fixtures / (stem + '.parquet.gz')).read_bytes()))
            source.flush()
            r = subprocess.run([binary, source.name],
                stdout=stdout, stderr=subprocess.PIPE, preexec_fn=bounded)
        assert r.returncode == 1, (stem, r.returncode, r.stderr)
        assert stdout.tell() == 0 and r.stderr.startswith(b'pqmeta:'), stem
    results.append({'case': stem, 'passed': True})
for char in (b'N', b'Q'):
    original = gzip.decompress((fixtures / 'ca1_ancestor_valid0rg.parquet.gz').read_bytes())
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / 'renamed.parquet'
        name = char * 1048576
        path.write_bytes(original.replace(b'N' * 1048576, name))
        p = subprocess.Popen([binary, str(path)], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, preexec_fn=bounded)
        actual = hashlib.sha256()
        size = 0
        while chunk := p.stdout.read(65536):
            actual.update(chunk)
            size += len(chunk)
        stderr = p.stderr.read()
        code = p.wait()
        wanted, wanted_size = expected(name)
        assert code == 0 and not stderr, (char, code, stderr)
        assert actual.hexdigest() == wanted and size == wanted_size, (char, size, wanted_size)
        results.append({'case': 'large_valid_' + char.decode(), 'passed': True,
                        'output_bytes': size, 'output_sha256': wanted})
print(json.dumps({'passed': True, 'address_space_bytes': limit, 'cases': results}))
