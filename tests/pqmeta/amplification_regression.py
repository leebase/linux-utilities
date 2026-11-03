"""Bounded-memory regression for large unused Parquet metadata."""
import importlib.util
import gzip
import json
import os
from pathlib import Path
import resource
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[2]
FIX=Path(__file__).parent/'amplification'
cargo=os.environ.get('CARGO', 'cargo')
with tempfile.TemporaryDirectory() as td:
    env=dict(os.environ,CARGO_TARGET_DIR=td)
    subprocess.run([cargo,'build','--offline','--locked','--manifest-path',str(ROOT/'rust/pqmeta/Cargo.toml')],env=env,check=True,capture_output=True)
    binary=str(Path(td)/'debug/pqmeta')
    def limited():
        resource.setrlimit(resource.RLIMIT_AS,(256<<20,256<<20))
    def inspect(path):
        p=subprocess.run([binary,str(path)],capture_output=True,timeout=20,preexec_fn=limited)
        assert p.returncode==0 and not p.stderr,(path.name,p.returncode,p.stderr)
        return json.loads(p.stdout)
    def expected(n,renamed=False):
        names=['z0' if renamed and i==0 else 'c'+str(i) for i in range(n)]
        return {'total_rows':1,'schema':[{'path':[s],'physical_type':'INT32','max_definition_level':0,'max_repetition_level':0} for s in names],'row_groups':[{'num_rows':1,'total_byte_size':n,'columns':[{'path':[s],'physical_type':'INT32','codec':'UNCOMPRESSED','num_values':1,'total_uncompressed_size':1,'total_compressed_size':1,'data_page_offset':4+i,'dictionary_page_offset':None} for i,s in enumerate(names)]}]}
    for n in [80,160]:
        packed=next(FIX.glob('AMP_valid_'+str(n)+'cols_*.parquet.gz'))
        source=Path(td)/packed.stem
        source.write_bytes(gzip.decompress(packed.read_bytes()))
        assert inspect(source)==expected(n)
        renamed=Path(td)/('renamed'+str(n)+'.parquet')
        raw=source.read_bytes()
        assert raw.count(b'\x02c0')==2
        renamed.write_bytes(raw.replace(b'\x02c0',b'\x02z0'))
        assert inspect(renamed)==expected(n,True)
    for packed in FIX.glob('AMP_malformed_*.parquet.gz'):
        source=Path(td)/packed.stem
        source.write_bytes(gzip.decompress(packed.read_bytes()))
        p=subprocess.run([binary,str(source)],capture_output=True,timeout=20,preexec_fn=limited)
        assert p.returncode==1 and not p.stdout and p.stderr.startswith(b'pqmeta:'),(source.name,p.returncode,p.stderr)
        assert b'panicked' not in p.stderr and b'backtrace' not in p.stderr.lower()
    spec=importlib.util.spec_from_file_location('frozen',Path(__file__).parent/'check.py')
    t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
    source=Path(td)/'unknown8MiB.parquet'
    source.write_bytes(t.wrapped(t.metadata(extra=[(30,8,t.string(b'\xff'*(8<<20)))])))
    got=inspect(source)
    assert got['total_rows']==1 and got['schema']==[{'path':['x'],'physical_type':'INT32','max_definition_level':1,'max_repetition_level':0}]
print('reviewer AMP80/160 valid+renamed, malformed fail-closed, unknown8MiB within256MiB PASS')
