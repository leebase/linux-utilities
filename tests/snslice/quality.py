"""Rust quality oracle; fails before implementation exists."""
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import check

manifest = check.CRATE / 'Cargo.toml'
package = tomllib.loads(manifest.read_text())
assert package['package']['name'] == 'snslice'
assert package['package']['version'] == '0.1.0'
assert (check.CRATE / 'Cargo.lock').is_file()
assert (check.ROOT / 'docs/snslice-rust.md').is_file()
metadata = json.loads(subprocess.check_output(
    [check.CARGO, 'metadata', '--offline', '--locked', '--format-version', '1',
     '--manifest-path', str(manifest)], text=True))
assert len(metadata['packages']) == 1, 'standard-library-only crate expected'
assert metadata['packages'][0]['dependencies'] == [], 'no external crates'
commands = [
    [check.CARGO, 'test', '--offline', '--locked', '--manifest-path', str(manifest)],
    [check.CARGO, 'fmt', '--check', '--manifest-path', str(manifest)],
    [check.CARGO, 'clippy', '--offline', '--locked', '--manifest-path', str(manifest), '--', '-D', 'warnings'],
    [check.CARGO, 'rustc', '--offline', '--locked', '--manifest-path', str(manifest), '--', '-F', 'unsafe_code'],
]
for command in commands:
    print('RUN', ' '.join(command), flush=True)
    subprocess.run(command, cwd=check.ROOT, check=True, timeout=120)
