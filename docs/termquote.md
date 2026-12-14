# termquote

`termquote` is a small Linux/POSIX C17 stdin-to-stdout filter that quotes
arbitrary child-process bytes into terminal-safe, line-preserving ASCII. It
reads only standard input, writes only standard output, and never allocates on
the heap.

A raw child-process stream can contain ESC, carriage return, NUL, invalid
UTF-8, and other bytes that move the cursor, overwrite the display, or make
copied evidence ambiguous. `termquote` turns every unsafe byte into an explicit
`\xHH` token and preserves LF as the only control byte. It prevents terminal
control injection; it does not prevent forged text lines or prove provenance.

## Build and check

Run `make termquote` from the repository root to build `build/termquote`.
Run `make termquote-test` for the contract tests and a smoke check.

## Use

Sanitize an agent log stream:

```sh
agent-command 2>&1 | build/termquote | tee agent.log
```

The only accepted forms are:

```text
termquote
termquote --help
termquote --version
```

The data form reads stdin and writes stdout. No operand, environment setting,
or locale changes behavior. Sole `--help` prints a synopsis; sole `--version`
prints `termquote 0.1.0`. Every unknown, combined, positional, or extra
argument emits only `termquote: USAGE` and exits `2`.

## Transform

For each input byte, in order:

- LF (`0A`) remains LF.
- Printable ASCII `20`–`7E` except backslash is copied unchanged.
- Every other byte, including backslash, becomes `\xHH` with upper-case
  hexadecimal digits.

The mapping is injective. The literal four-byte sequence `\x1B` becomes
`\x5Cx1B`, which cannot be confused with the four-byte output for an input ESC.

```sh
printf 'ok\033[31mRED\033[0m\\x41\000\r\377\n' | build/termquote
```

produces only LF and printable ASCII, with no raw ESC, NUL, CR, or `FF`.

## Status and resources

- `0`: the transform completed and every produced byte was written.
- `2`: usage, signal setup, input read, or output write failure. Status `1`
is unused.

The closed stderr taxonomy is `termquote: USAGE`, `termquote: SIGNAL_SETUP`,
`termquote: STDIN_READ`, and `termquote: STDOUT_WRITE`, each followed by LF.
`SIGNAL_SETUP` means the process could not prepare or install SIGPIPE
handling; it is not an observed output-write error. Invalid arguments are
validated first, so a bad-argument `USAGE` retains precedence even when signal
setup would fail. Diagnostics are fixed ASCII and best-effort if stderr itself
is broken.

The program reads through one fixed `16384`-byte input buffer and expands into
one fixed `65536`-byte output buffer, so fourfold worst-case expansion is
bounded at compile time with no runtime `4 * n` allocation or heap use. Each
filled output buffer is drained with `write(2)`. Interrupted reads and writes
(`EINTR`) retry; partial writes advance until drained; a zero-byte write or any
other write error fails. `SIGPIPE` is ignored, so a closed downstream pipe
becomes `STDOUT_WRITE` status `2`. Failure to prepare or install that handling
before emitting output or reading input is reported as `SIGNAL_SETUP` status
`2`, never as an output-write error.

Any failure may leave an already-written safe prefix on stdout. There is no
rollback, and an output failure takes precedence once observed.

## Scope and non-goals

`termquote` is a parser-free byte transform. It does not decode ANSI escapes,
validate or preserve UTF-8, preserve non-ASCII glyphs, reverse the transform,
parse logs or JSON, add timestamps or prefixes, truncate, authenticate, accept
file operands, repair, use networking, run a daemon, install, package, or
release. Preserved LF can carry forged-looking lines. Output is terminal-safe
text, not shell-, HTML-, or JSON-escaped text. The utility is a reviewed source
preview and is not included in `make install`.

Manual: [`../man/termquote.1`](../man/termquote.1).
Tests: [`../tests/test_termquote.py`](../tests/test_termquote.py).
