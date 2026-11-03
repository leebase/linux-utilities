"""Caller cases for qualified review finding: diagnostic failure must not panic."""
import json, os, subprocess, sys
from pathlib import Path
binary = str(Path(sys.argv[1]).resolve())
cases = []
with open('/dev/full', 'wb') as full:
    for args in [['--bogus'], ['--help', '--version'], ['--help'], ['--version']]:
        usage = args not in [['--help'], ['--version']]
        wanted = 2 if usage else 4
        r = subprocess.run([binary] + args, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if usage else full, stderr=full)
        assert r.returncode == wanted, (args, r.returncode, wanted)
        if usage:
            assert r.stdout == b''
        cases.append({'args': args, 'stderr': 'dev_full', 'status': wanted})
    read, write = os.pipe()
    os.close(read)
    try:
        for args in [['--bogus'], ['--help'], ['--version']]:
            usage = args == ['--bogus']
            wanted = 2 if usage else 4
            r = subprocess.run([binary] + args, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if usage else full, stderr=write)
            assert r.returncode == wanted, (args, r.returncode, wanted)
            if usage:
                assert r.stdout == b''
            cases.append({'args': args, 'stderr': 'broken_pipe', 'status': wanted})
    finally:
        os.close(write)
print(json.dumps({'passed': True, 'cases': cases}))
