"""One-time provenance helper; acceptance needs no PyArrow installation."""
import json
from pathlib import Path
import pyarrow as pa
import pyarrow.parquet as pq

root = Path(__file__).parent / "fixtures"
root.mkdir(exist_ok=True)
schema = pa.schema([
    pa.field("id", pa.int64(), nullable=False),
    pa.field("n.a\"me", pa.string()),
    pa.field("amount", pa.decimal128(12, 2)),
    pa.field("flags", pa.list_(pa.bool_())),
    pa.field("details", pa.struct([("score", pa.float32()), ("raw", pa.binary(4))])),
])
from decimal import Decimal
table = pa.Table.from_pylist([
    {"id": 1, "n.a\"me": "hello", "amount": Decimal("12.30"), "flags": [True, None], "details": {"score": 1.5, "raw": b"abcd"}},
    {"id": 2, "n.a\"me": None, "amount": None, "flags": [], "details": None},
    {"id": 3, "n.a\"me": "雪", "amount": Decimal("-2.00"), "flags": None, "details": {"score": None, "raw": b"0000"}},
    {"id": 4, "n.a\"me": "last", "amount": Decimal("0.00"), "flags": [False], "details": {"score": -3.0, "raw": None}},
    {"id": 5, "n.a\"me": "x", "amount": Decimal("5.20"), "flags": [True], "details": {"score": 8.0, "raw": b"efgh"}},
], schema=schema)
for codec in ["NONE", "SNAPPY", "GZIP", "ZSTD"]:
    path = root / (codec.lower() + ".parquet")
    pq.write_table(table, path, compression=codec, row_group_size=2)
for name, typ in [("empty", pa.int32()), ("int96", pa.timestamp("ns"))]:
    data = pa.table({"value": pa.array([], type=typ)}) if name == "empty" else pa.table({"value": pa.array([0, 1000], type=typ)})
    pq.write_table(data, root / (name + ".parquet"), use_deprecated_int96_timestamps=name == "int96")
for path in root.glob("*.parquet"):
    m = pq.read_metadata(path)
    # Path arrays derived from fixed fixture schema, preserving literal dots.
    paths = [["id"], ['n.a"me'], ["amount"], ["flags", "list", "element"], ["details", "score"], ["details", "raw"]] if path.stem not in ("empty", "int96") else [["value"]]
    output = {"total_rows": m.num_rows, "schema": [], "row_groups": []}
    for i, p in enumerate(paths):
        c = m.schema.column(i)
        output["schema"].append({"path": p, "physical_type": c.physical_type, "max_definition_level": c.max_definition_level, "max_repetition_level": c.max_repetition_level})
    for r in range(m.num_row_groups):
        g = m.row_group(r)
        rg = {"num_rows": g.num_rows, "total_byte_size": g.total_byte_size, "columns": []}
        for i, p in enumerate(paths):
            c = g.column(i)
            rg["columns"].append({"path": p, "physical_type": c.physical_type, "codec": c.compression, "num_values": c.num_values, "total_uncompressed_size": c.total_uncompressed_size, "total_compressed_size": c.total_compressed_size, "data_page_offset": c.data_page_offset, "dictionary_page_offset": c.dictionary_page_offset})
        output["row_groups"].append(rg)
    path.with_suffix(".json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
print("PyArrow", pa.__version__, "generated", len(list(root.glob('*.parquet'))), "fixtures")
