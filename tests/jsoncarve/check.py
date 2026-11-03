#!/usr/bin/python3
"""Protected independent raw-byte CLI contract, no third-party Python packages."""
import json, os, pathlib, random, re, resource, subprocess, sys, tempfile, unittest
ROOT=pathlib.Path(__file__).resolve().parents[2]
CARGO=os.environ.get('CARGO', 'cargo')
TARGET_HOLDER=tempfile.TemporaryDirectory(prefix='jsoncarve-acceptance-')
TARGET=pathlib.Path(TARGET_HOLDER.name)
BIN=TARGET/'debug/jsoncarve'
CODES={'MALFORMED_CANDIDATE','TRUNCATED_CANDIDATE','CANDIDATE_BYTES_LIMIT','DEPTH_LIMIT','INPUT_BYTES_LIMIT','INPUT_READ_ERROR','OUTPUT_WRITE_ERROR','USAGE_ERROR'}
def frame(*parts): return b''.join(b'\x1e'+x+b'\n' for x in parts)
def env(): return dict(os.environ, CARGO_TARGET_DIR=str(TARGET))
def build():
    assert (ROOT/'rust/jsoncarve/Cargo.toml').is_file(), 'PRODUCT MISSING: rust/jsoncarve/Cargo.toml'
    subprocess.run([CARGO,'build','--offline','--locked','--manifest-path','rust/jsoncarve/Cargo.toml'],cwd=ROOT,env=env(),check=True,timeout=120)
def run(data=b'',args=(),**kw):
    def cap(): resource.setrlimit(resource.RLIMIT_AS,(48*1024*1024,48*1024*1024))
    return subprocess.run([str(BIN),*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12,preexec_fn=cap,**kw)
def valid_diag(t,expected=None):
    assert all(x in (10,*range(32,127)) for x in t),repr(t)
    lines=t.splitlines()
    for line in lines:
        m=re.match(rb'jsoncarve: ([A-Z_]+): (.+)$',line); assert m,repr(line)
        code=m[1].decode(); assert code in CODES,code
        if code in {'MALFORMED_CANDIDATE','TRUNCATED_CANDIDATE','DEPTH_LIMIT','CANDIDATE_BYTES_LIMIT','INPUT_BYTES_LIMIT'} and b'suppressed' not in line:
            assert re.search(rb'offset [1-9][0-9]*\b',line),repr(line)
    if expected: assert any(b': '+expected.encode()+b':' in x for x in lines),repr(t)
class Infrastructure(unittest.TestCase):
    def test_framing_expected_is_independent(self): self.assertEqual(frame(b'{\n"a":1}'),b'\x1e{\n"a":1}\n')
    def test_fixture_semantics(self):
        for x in [b'{}',b'[]',b'[1,-0,0.1,1e99,true,false,null,"\\uD834\\uDD1E"]']: json.loads(x)
        for x in [b'[01]',b'{"x":}',b'[truefalse]',b'[1,]']:
            with self.assertRaises(ValueError): json.loads(x)
    def test_reference_and_contract_present(self):
        self.assertIn('C17',(ROOT/'docs/jsoncarve-acceptance-contract.md').read_text())
        self.assertIn('Rust',(ROOT/'docs/jsoncarve-rust.md').read_text())
class Product(unittest.TestCase):
    @classmethod
    def setUpClass(cls): build()
    def good(self,source,*parts,code=0):
        p=run(source); self.assertEqual((p.returncode,p.stdout),(code,frame(*parts)),repr(p.stderr)); valid_diag(p.stderr); return p
    def test_exact_bytes_nested_and_binary_noise(self):
        a=b'{\n "a" : [1,-0,2.50e+2,true,false,null,{"s":"} [ \\\" \\\\ \\u001e"}],"u":"\xe2\x98\x83"\n}'
        p=self.good(b'\xff\x00noise'+a+b' prose [] end',a,b'[]');self.assertEqual(p.stderr,b'')
    def test_scalar_noise_empty_and_valid_huge_numbers(self):
        self.good(b' null true 123 "str" ',code=1);self.good(b'',code=1)
        a=b'['+b'9'*10000+b',1e99999999]';self.good(a,a)
    def test_escapes_and_unicode(self):
        for a in [b'["\\\"\\\\\\/\\b\\f\\n\\r\\t\\u0041"]',b'["\\uD834\\uDD1E"]',b'["\xf0\x9d\x84\x9e"]']:
            with self.subTest(a=a):self.good(a,a)
        for bad in [b'["\\q"]',b'["\\u123"]',b'["\\uD800"]',b'["\\uDC00"]',b'["\\uD800\\u0041"]',b'["\xff"]',b'["\xc0\xaf"]',b'["\xed\xa0\x80"]',b'["\x00"]',b'["\n"]']:
            with self.subTest(bad=bad):p=self.good(bad,code=1);valid_diag(p.stderr,'MALFORMED_CANDIDATE')
    def test_strict_grammar_and_recovery(self):
        bads=[b'{bare:1}',b'[01]',b'[+1]',b'[1.]',b'[.1]',b'[1e]',b'[truefalse]',b'[NaN]',b'[Infinity]',b'[1,]',b'{"a":1,}',b'[/* hi */1]',b'[1 2]',b'{"a" 1}',b'[}',b'[\xff]']
        for bad in bads:
            with self.subTest(bad=bad):p=self.good(bad+b'[]',b'[]');valid_diag(p.stderr,'MALFORMED_CANDIDATE')
        p=self.good(b'{bad {"inner":2} tail} []',b'{"inner":2}',b'[]');valid_diag(p.stderr,'MALFORMED_CANDIDATE')
        p=self.good(b'[{"a":1},BROKEN, {"b":2}] {}',b'{"a":1}',b'{"b":2}',b'{}');valid_diag(p.stderr,'MALFORMED_CANDIDATE')
    def test_truncation_and_diagnostic_suppression(self):
        for x in [b'{',b'["abc',b'{"x":[1']:
            p=self.good(x,code=1);valid_diag(p.stderr,'TRUNCATED_CANDIDATE')
        p=self.good(b'{} ["unfinished',b'{}');valid_diag(p.stderr,'TRUNCATED_CANDIDATE')
        p=self.good(b'{x}'*40,code=1);self.assertEqual(len(p.stderr.splitlines()),33);self.assertEqual(p.stderr.splitlines()[-1],b'jsoncarve: MALFORMED_CANDIDATE: further candidate diagnostics suppressed')
    def test_limit_boundaries(self):
        a=b'["'+b'x'*(1048576-4)+b'"]';self.good(a,a)
        p=run(b'["'+b'x'*(1048576-3)+b'"]');self.assertEqual(p.returncode,3);valid_diag(p.stderr,'CANDIDATE_BYTES_LIMIT')
        a=b'['*256+b']'*256;self.good(a,a)
        p=run(b'['*257+b']'*257);self.assertEqual(p.returncode,3);valid_diag(p.stderr,'DEPTH_LIMIT')
        p=self.good(b'{}'+b'x'*(67108864-2),b'{}');self.assertEqual(p.stderr,b'')
        p=run(b'{}'+b'x'*(67108864-1));self.assertEqual(p.returncode,3);self.assertEqual(p.stdout,frame(b'{}'));valid_diag(p.stderr,'INPUT_BYTES_LIMIT')
    def test_linear_recovery_bounded_memory_many_results(self):
        p=self.good((b'{"s":"'+b'x'*1000+b'",broken}')*5000,code=1);valid_diag(p.stderr,'MALFORMED_CANDIDATE')
        a=b'{"x":['+(b'{"n":1},'*18000)+b'BROKEN]}';p=run(a);self.assertEqual(p.returncode,0);self.assertEqual(p.stdout,frame(*([b'{"n":1}']*18000)));valid_diag(p.stderr)
        self.good(b'[]'*150000,*([b'[]']*150000))
    def test_usage_info_no_stdin_consumption(self):
        for args in [('--help',),('--version',),('--bad',),('file',),('--help','x'),('--',),('--version','--help')]:
            with self.subTest(args=args):
                p=subprocess.Popen([str(BIN),*args],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                try:
                    p.wait(timeout=2);out=p.stdout.read();err=p.stderr.read()
                    if args in [('--help',),('--version',)]:self.assertEqual(p.returncode,0);self.assertTrue(out);self.assertFalse(err)
                    else:self.assertEqual(p.returncode,2);self.assertEqual(out,b'');valid_diag(err,'USAGE_ERROR')
                finally:p.stdin.close();p.stdout.close();p.stderr.close()
    def test_real_io_failures(self):
        with open('/dev/full','wb') as sink:
            p=subprocess.run([str(BIN)],input=b'{}',stdout=sink,stderr=subprocess.PIPE,timeout=3);self.assertEqual(p.returncode,4);valid_diag(p.stderr,'OUTPUT_WRITE_ERROR')
        fd=os.open(str(ROOT),os.O_RDONLY)
        try:
            p=subprocess.run([str(BIN)],stdin=fd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=3);self.assertEqual(p.returncode,4);self.assertEqual(p.stdout,b'');valid_diag(p.stderr,'INPUT_READ_ERROR')
        finally:os.close(fd)
    def test_seeded_real_byte_corpus(self):
        rng=random.Random(4103); vals=[]
        for i in range(200):
            v={'i':i,'s': ''.join(rng.choice('abc{}[]"\\\n\t☃') for _ in range(40)),'v':[i,None,True,{'a':i%3}]}
            vals.append(json.dumps(v,ensure_ascii=i%2==0,indent=2 if i%3==0 else None).encode())
        self.good(b'noise\xff'.join(vals),*vals)
    def test_offline_quality_and_no_dependencies(self):
        manifest=ROOT/'rust/jsoncarve/Cargo.toml'
        import tomllib
        m=tomllib.loads(manifest.read_text());self.assertFalse(m.get('dependencies'));self.assertTrue((manifest.parent/'Cargo.lock').is_file())
        for args in [('test','--offline','--locked'),('clippy','--offline','--locked','--all-targets','--','-D','warnings'),('fmt','--','--check')]:
            subprocess.run([CARGO,*args],cwd=manifest.parent,env=env(),check=True,timeout=120)
if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'all'
    suite=unittest.TestSuite()
    for cls in ([Infrastructure] if mode=='infrastructure' else [Product] if mode=='product' else [Infrastructure,Product]):suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(cls))
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
