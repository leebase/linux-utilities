"""Caller regression for native standard descriptor failures and CLI precedence."""
import json, os, subprocess, sys
from pathlib import Path
binary = str(Path(sys.argv[1]).resolve())
# Installed native Rust sanitizes pre-exec closed stdio to O_RDWR /dev/null.
# Those entrypoint operations succeed/EOF. Open wrong-direction descriptors
# below still produce observable EBADF and MUST return status4.
# Native startup behavior verified with Rust source commit
# 88d9e12ae178fab0fb5cc050a94da85685d449ea.
results = []
for fd, args, data, code, diagnostic in [
    (1, [], b'{}', 0, None),
    (1, ['--help'], b'', 0, None),
    (1, ['--version'], b'', 0, None),
    (0, [], b'', 1, None),
    (0, ['--help'], b'', 0, None),
    (0, ['--version'], b'', 0, None),
    (0, ['--bogus'], b'', 2, b'USAGE_ERROR'),
    (1, ['--bogus'], b'', 2, b'USAGE_ERROR'),
]:
    r = subprocess.run([binary] + args, input=data, capture_output=True,
                       preexec_fn=lambda fd=fd: os.close(fd))
    assert r.returncode == code, (fd, args, r.returncode, code, r.stderr)
    assert not r.stderr if diagnostic is None else diagnostic in r.stderr
    if code in (2, 4):
        assert not r.stdout, (fd, args, r.stdout)
    results.append({'closed_fd': fd, 'args': args, 'status': code})
with open('/dev/null', 'wb') as wrong_input:
    r = subprocess.run([binary], stdin=wrong_input, capture_output=True)
    assert r.returncode == 4 and not r.stdout and b'INPUT_READ_ERROR' in r.stderr, (r.returncode, r.stderr)
    results.append({'case': 'stdin_write_only', 'status': 4})
with open('/dev/null', 'rb') as wrong_output:
    for args, data in [([], b'{}'), (['--help'], b''), (['--version'], b'')]:
        r = subprocess.run([binary] + args, input=data, stdout=wrong_output, stderr=subprocess.PIPE)
        assert r.returncode == 4 and b'OUTPUT_WRITE_ERROR' in r.stderr, (args, r.returncode, r.stderr)
        results.append({'case': 'stdout_read_only', 'args': args, 'status': 4})
print(json.dumps({'passed': True, 'cases': results}))
