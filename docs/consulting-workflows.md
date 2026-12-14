# Local data preparation for consulting

Build with `make rust-tools` from the repository root. These tools run locally;
they do not connect to Snowflake, call a model, upload data or require credentials.
Their jobs fit different stages of an AI or warehouse engagement.

## Recover structured values from model output

```sh
printf 'Answer follows: {"customer":"example","score":7} done\n' \
  | build/rust/jsoncarve > response.jsonseq
status=$?
test "$status" -eq 0
```

Check the status before consuming results. `jsoncarve` copies accepted object or
array bytes exactly and adds RFC 7464 framing: RS (`0x1e`), JSON value, LF. It can
recover later candidates after malformed text; a successful extraction does not
mean the entire transcript was valid or the extracted value satisfies a business
schema. Status 1 means no value was found; 2 usage, 3 resource limit and 4 I/O error.
A nonzero fatal status can follow an already emitted prefix.

JSON text sequences are not NDJSON. Multiline values make splitting on lines an incorrect conversion; delimiter
removal alone does not normalize the original JSON values.
Use a proper JSON text-sequence reader if a later stage requires normalization.
The NDJSON mode of `snslice` cannot directly consume this output. Also validate
the recovered application schema separately.

## Inspect an export before warehouse staging

```sh
build/rust/pqmeta tests/pqmeta/fixtures/zstd.parquet > metadata.json
python3 - <<'PY'
import json
with open('metadata.json') as stream:
    m = json.load(stream)
print('rows:', m['total_rows'], 'row groups:', len(m['row_groups']))
for leaf in m['schema']:
    print(leaf['path'], leaf['physical_type'])
PY
```

Replace the fixture path with a local regular Parquet export. Segment arrays
preserve nested paths and names containing literal dots. Column metadata reports
the compression declared in the footer without decompressing pages. Compare
physical types, row-group counts and codecs across exports before deciding what
needs investigation. This does not check logical type interpretations, page
checksums, data values or a Snowflake load. Invalid, unreadable and unsupported
files return status 1 and empty stdout. CLI errors return 2.

## Partition a separate CSV or NDJSON export

```sh
mkdir staging-chunks
printf 'id,note\n1,"first line\nsecond line"\n2,done\n' \
  | build/rust/snslice -f csv -b 10485760 -r 10000 -d staging-chunks
```

For real exports, provide an input filename or pipe an external decompressor's
stdout. A cut happens only after a complete record reaches either threshold.
The byte threshold is a trigger, so an individual record can make a chunk larger.
Records cannot exceed 16 MiB, including delimiters. NDJSON requires a final LF
and checks framing rather than JSON syntax. CSV framing handles quoted multiline
fields and doubled quotes; it is not a full dialect validator.

CSV headers are ordinary records and occur only where they appeared in the input;
there is no header replication. Chunks use `chunk_00001.csv` (or `.ndjson`) and
increasing indexes. Use a fresh existing output directory for each run. Existing
names are never overwritten; an error removes the current incomplete chunk and
preserves completed chunks. Inspect the final status (0 success, 2 failure) before
staging the results. `snslice` performs no upload or retry of completed chunks.

## References

- [jsoncarve guide](jsoncarve-rust.md): grammar, recovery, limits and diagnostics.
- [pqmeta guide](pqmeta.md): exact metadata shape, bounds and refusal behavior.
- [snslice guide](snslice-rust.md): complete options, framing and file effects.
- [Backlog](rust-utilities-backlog.md): supported scope and expansion conditions.
- [Validation](rust-utilities-validation.md): reproducible checks and provenance.

## Check a single-line CSV before handing it off

```sh
make sniffcopy
printf 'id,amount\n1,12.50\n2\n' | build/sniffcopy --csv > provisional.csv
status=$?
printf 'audit status %s\n' "$status"
```

Expect status 1 and a field-count mismatch on record 3. The copied file
still contains **all** three lines. Only pass a provisional file downstream
after status 0. Status 2 means a usage or I/O failure. Use a fresh output
path. A valid quoted multiline field triggers a warning by design.

## Read a raw agent transcript

```sh
make termquote
printf 'step\033[31mfailed\rretry\n' | build/termquote
```

Expect `step\x1B[31mfailed\x0Dretry` followed by a newline. Backslashes
are escaped too. Preserve the original for analysis. The display copy
can still contain sensitive values and misleading lines.
