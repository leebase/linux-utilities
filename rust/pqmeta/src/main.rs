use std::{
    env,
    fs::File,
    io::{BufWriter, Read, Seek, SeekFrom, Write},
    path::Path,
    rc::Rc,
};
type Result<T> = std::result::Result<T, String>;
fn bad<T>() -> Result<T> {
    Err("invalid Parquet metadata".into())
}
fn unsupported<T>(s: &str) -> Result<T> {
    Err(format!("unsupported: {s}"))
}
#[derive(Debug)]
enum Value {
    Bool,
    Int(i64),
    Double,
    Bytes(Vec<u8>),
    List(u8, Vec<Value>),
    Map,
    Struct(Vec<(i16, u8, Value)>),
    Deferred {
        start: usize,
        end: usize,
        depth: usize,
        context: Context,
    },
}
// Context defines structural validation and selects only physical output payloads for retention.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Context {
    Any,
    Skip,
    File,
    Schema,
    Group,
    Chunk,
    Column,
    KeyValue,
    Logical,
    Decimal,
    Time,
    Unit,
    Integer,
    Variant,
    Geometry,
    Geography,
    Sorting,
    Statistics,
    EncodingStats,
    SizeStats,
    GeoStats,
    Box,
    Order,
    Empty,
}
impl Context {
    // Wire types and required fields are checked before discarded values disappear.
    fn spec(self) -> &'static [(i16, u8, bool)] {
        use Context::*;
        match self {
            File => &[
                (1, 5, true),
                (2, 9, true),
                (3, 6, true),
                (4, 9, true),
                (5, 9, false),
                (6, 8, false),
                (7, 9, false),
                (8, 12, false),
                (9, 8, false),
            ],
            Schema => &[
                (1, 5, false),
                (2, 5, false),
                (3, 5, false),
                (4, 8, true),
                (5, 5, false),
                (6, 5, false),
                (7, 5, false),
                (8, 5, false),
                (9, 5, false),
                (10, 12, false),
            ],
            Group => &[
                (1, 9, true),
                (2, 6, true),
                (3, 6, true),
                (4, 9, false),
                (5, 6, false),
                (6, 6, false),
                (7, 4, false),
            ],
            Chunk => &[
                (1, 8, false),
                (2, 6, true),
                (3, 12, false),
                (4, 6, false),
                (5, 5, false),
                (6, 6, false),
                (7, 5, false),
                (8, 12, false),
                (9, 8, false),
            ],
            Column => &[
                (1, 5, true),
                (2, 9, true),
                (3, 9, true),
                (4, 5, true),
                (5, 6, true),
                (6, 6, true),
                (7, 6, true),
                (8, 9, false),
                (9, 6, true),
                (10, 6, false),
                (11, 6, false),
                (12, 12, false),
                (13, 9, false),
                (14, 6, false),
                (15, 5, false),
                (16, 12, false),
                (17, 12, false),
            ],
            KeyValue => &[(1, 8, true), (2, 8, false)],
            Logical => &[
                (1, 12, false),
                (2, 12, false),
                (3, 12, false),
                (4, 12, false),
                (5, 12, false),
                (6, 12, false),
                (7, 12, false),
                (8, 12, false),
                (10, 12, false),
                (11, 12, false),
                (12, 12, false),
                (13, 12, false),
                (14, 12, false),
                (15, 12, false),
                (16, 12, false),
                (17, 12, false),
                (18, 12, false),
                (19, 12, false),
            ],
            Decimal => &[(1, 5, true), (2, 5, true)],
            Time => &[(1, 1, true), (2, 12, true)],
            Unit | Order => &[(1, 12, false), (2, 12, false), (3, 12, false)],
            Integer => &[(1, 3, true), (2, 1, true)],
            Variant => &[(1, 3, false)],
            Geometry => &[(1, 8, false)],
            Geography => &[(1, 8, false), (2, 5, false)],
            Sorting => &[(1, 5, true), (2, 1, true), (3, 1, true)],
            Statistics => &[
                (1, 8, false),
                (2, 8, false),
                (3, 6, false),
                (4, 6, false),
                (5, 8, false),
                (6, 8, false),
                (7, 1, false),
                (8, 1, false),
                (9, 6, false),
            ],
            EncodingStats => &[(1, 5, true), (2, 5, true), (3, 5, true)],
            SizeStats => &[(1, 6, false), (2, 9, false), (3, 9, false)],
            GeoStats => &[(1, 12, false), (2, 9, false)],
            Box => &[
                (1, 7, true),
                (2, 7, true),
                (3, 7, true),
                (4, 7, true),
                (5, 7, false),
                (6, 7, false),
                (7, 7, false),
                (8, 7, false),
            ],
            Any | Skip | Empty => &[],
        }
    }
    fn element_type(self, id: i16) -> Option<u8> {
        use Context::*;
        match (self, id) {
            (File, 2 | 4 | 5 | 7) | (Group, 1 | 4) | (Column, 8 | 13) => Some(12),
            (Column, 2) | (GeoStats, 2) => Some(5),
            (Column, 3) => Some(8),
            (SizeStats, 2 | 3) => Some(6),
            _ => None,
        }
    }
    fn retain(self, id: i16) -> bool {
        use Context::*;
        match self {
            Any => true,
            File => matches!(id, 1..=4),
            Schema => matches!(id, 1..=5),
            Group => matches!(id, 1..=3),
            Chunk => matches!(id, 2 | 3),
            Column => matches!(id, 1 | 3..=7 | 9 | 11),
            _ => false,
        }
    }
    fn nonnegative(self, id: i16) -> bool {
        use Context::*;
        matches!(
            (self, id),
            (Group, 5..=7)
                | (Chunk, 2 | 4..=7)
                | (Column, 10 | 14 | 15)
                | (Statistics, 3 | 4 | 9)
                | (EncodingStats, 3)
                | (SizeStats, 1)
                | (Sorting, 1)
        )
    }
    fn child(self, id: i16) -> Self {
        use Context::*;
        let max = match self {
            Any => return Any,
            Skip => return Skip,
            File | Chunk | Statistics => 9,
            Schema => 10,
            Group => 7,
            Column => 17,
            KeyValue | Decimal | Time | Integer | Geography | GeoStats => 2,
            Logical => 19,
            Unit | Sorting | EncodingStats | SizeStats | Order => 3,
            Variant | Geometry => 1,
            Box => 8,
            Empty => 0,
        };
        if id < 1 || id > max || (self == Logical && id == 9) {
            return Skip;
        }
        match (self, id) {
            (File, 2) => Schema,
            (File, 4) => Group,
            (File, 5) | (Column, 8) => KeyValue,
            (File, 7) => Order,
            (Schema, 10) => Logical,
            (Group, 1) => Chunk,
            (Group, 4) => Sorting,
            (Chunk, 3) => Column,
            (Column, 12) => Statistics,
            (Column, 13) => EncodingStats,
            (Column, 16) => SizeStats,
            (Column, 17) => GeoStats,
            (GeoStats, 1) => Box,
            (Logical, 5) => Decimal,
            (Logical, 7 | 8) => Time,
            (Logical, 10) => Integer,
            (Logical, 16) => Variant,
            (Logical, 17) => Geometry,
            (Logical, 18) => Geography,
            (Logical, _) | (Unit, _) | (Order, _) => Empty,
            (Time, 2) => Unit,
            _ => Any,
        }
    }
}
struct Reader<'a> {
    bytes: &'a [u8],
    pos: usize,
}
impl Reader<'_> {
    fn byte(&mut self) -> Result<u8> {
        let b = *self
            .bytes
            .get(self.pos)
            .ok_or("truncated Compact metadata")?;
        self.pos += 1;
        Ok(b)
    }
    fn var(&mut self) -> Result<u64> {
        let mut n = 0;
        for i in 0..10 {
            let b = self.byte()?;
            if i == 9 && b > 1 {
                return bad();
            }
            n |= u64::from(b & 127) << (i * 7);
            if b < 128 {
                return Ok(n);
            }
        }
        bad()
    }
    fn int(&mut self) -> Result<i64> {
        let n = self.var()?;
        Ok(((n >> 1) as i64) ^ -((n & 1) as i64))
    }
    fn count(&mut self) -> Result<usize> {
        let n = self.var()?;
        if n > 100000 {
            return unsupported("collection exceeds 100000 elements");
        }
        Ok(n as usize)
    }
    fn take(&mut self, n: usize) -> Result<&[u8]> {
        let end = self.pos.checked_add(n).ok_or("length overflow")?;
        let b = self.bytes.get(self.pos..end).ok_or("truncated metadata")?;
        self.pos = end;
        Ok(b)
    }
    #[cfg(test)]
    fn value(&mut self, t: u8, depth: usize, field: bool) -> Result<Value> {
        self.decode(t, depth, field, Context::Any)
    }
    fn decode(&mut self, t: u8, depth: usize, field: bool, context: Context) -> Result<Value> {
        self.decode_retained(t, depth, field, context, context != Context::Skip)
    }
    fn decode_retained(
        &mut self,
        t: u8,
        depth: usize,
        field: bool,
        context: Context,
        keep: bool,
    ) -> Result<Value> {
        if depth >= 64 && matches!(t, 9..=12) {
            return unsupported("Compact nesting exceeds 64");
        }
        Ok(match t {
            1 | 2 => {
                if !field && !matches!(self.byte()?, 1 | 2) {
                    return bad();
                }
                Value::Bool
            }
            3 => Value::Int(i64::from(self.byte()? as i8)),
            4..=6 => {
                let n = self.int()?;
                if (t == 4 && i16::try_from(n).is_err()) || (t == 5 && i32::try_from(n).is_err()) {
                    return bad();
                }
                Value::Int(n)
            }
            7 => {
                self.take(8)?;
                Value::Double
            }
            8 => {
                let n = usize::try_from(self.var()?).map_err(|_| "string length overflow")?;
                let bytes = self.take(n)?;
                Value::Bytes(if keep { bytes.to_vec() } else { Vec::new() })
            }
            9 | 10 => {
                let h = self.byte()?;
                let et = h & 15;
                valid_type(et)?;
                let n = if h >> 4 == 15 {
                    self.count()?
                } else {
                    usize::from(h >> 4)
                };
                let mut v = Vec::new();
                for _ in 0..n {
                    // Validate the complete footer now, retaining only spans for the
                    // physical structs. Rendering materializes one struct at a time.
                    let deferred = keep
                        && et == 12
                        && matches!(context, Context::Schema | Context::Group | Context::Chunk);
                    let start = self.pos;
                    let item =
                        self.decode_retained(et, depth + 1, false, context, keep && !deferred)?;
                    if keep {
                        v.push(if deferred {
                            Value::Deferred {
                                start,
                                end: self.pos,
                                depth: depth + 1,
                                context,
                            }
                        } else {
                            item
                        });
                    }
                }
                Value::List(et, v)
            }
            11 => {
                let n = self.count()?;
                if n > 0 {
                    let h = self.byte()?;
                    valid_type(h >> 4)?;
                    valid_type(h & 15)?;
                    for _ in 0..n {
                        self.decode(h >> 4, depth + 1, false, Context::Skip)?;
                        self.decode(h & 15, depth + 1, false, Context::Skip)?;
                    }
                }
                Value::Map
            }
            12 => {
                let mut fields = Vec::new();
                let mut last = 0i16;
                let mut seen = 0u32;
                loop {
                    let h = self.byte()?;
                    if h == 0 {
                        break;
                    }
                    let t = h & 15;
                    valid_type(t)?;
                    let id = if h >> 4 == 0 {
                        i16::try_from(self.int()?).map_err(|_| "field id overflow")?
                    } else {
                        last.checked_add(i16::from(h >> 4))
                            .ok_or("field id overflow")?
                    };
                    last = id;
                    let child = context.child(id);
                    if !matches!(context, Context::Any | Context::Skip) && child != Context::Skip {
                        let bit = 1u32.checked_shl(id as u32).ok_or("field id overflow")?;
                        if seen & bit != 0 {
                            return bad();
                        }
                        seen |= bit;
                    }
                    let expected = context.spec().iter().find(|f| f.0 == id).map(|f| f.1);
                    let wire_matches = expected.is_none_or(|e| t == e || (e == 1 && t == 2));
                    let elements_match = context
                        .element_type(id)
                        .is_none_or(|e| self.bytes.get(self.pos).is_some_and(|h| h & 15 == e));
                    let retain = keep
                        && context.retain(id)
                        && child != Context::Skip
                        && wire_matches
                        && elements_match;
                    let value = self.decode_retained(t, depth + 1, true, child, retain)?;
                    if let Some(&(_, expected, _)) = context.spec().iter().find(|f| f.0 == id) {
                        if t != expected && !(expected == 1 && t == 2) {
                            return bad();
                        }
                    }
                    if let Some(expected) = context.element_type(id) {
                        if !matches!(&value, Value::List(et, _) if *et == expected) {
                            return bad();
                        }
                    }
                    if context.nonnegative(id) && !matches!(&value, Value::Int(n) if *n >= 0) {
                        return bad();
                    }
                    // Keep field presence/type markers for later physical metadata checks,
                    // but unused strings, lists and structs have no retained payload.
                    if keep && child != Context::Skip {
                        fields.push((id, t, value));
                    }
                }
                for &(id, _, required) in context.spec() {
                    if required && seen & (1u32 << id) == 0 {
                        return bad();
                    }
                }
                Value::Struct(fields)
            }
            _ => return bad(),
        })
    }
}
impl Value {
    fn materialize<'a>(&'a self, bytes: &[u8]) -> Result<Materialized<'a>> {
        if let Value::Deferred {
            start,
            end,
            depth,
            context,
        } = self
        {
            let mut r = Reader { bytes, pos: *start };
            let value = r.decode(12, *depth, false, *context)?;
            if r.pos != *end {
                return bad();
            }
            Ok(Materialized::Owned(value))
        } else {
            Ok(Materialized::Borrowed(self))
        }
    }
}
enum Materialized<'a> {
    Borrowed(&'a Value),
    Owned(Value),
}
impl std::ops::Deref for Materialized<'_> {
    type Target = Value;
    fn deref(&self) -> &Value {
        match self {
            Self::Borrowed(v) => v,
            Self::Owned(v) => v,
        }
    }
}
fn valid_type(t: u8) -> Result<()> {
    if (1..=12).contains(&t) {
        Ok(())
    } else {
        bad()
    }
}
struct Fields<'a>(&'a [(i16, u8, Value)]);
impl<'a> Fields<'a> {
    fn new(v: &'a Value, spec: &[(i16, u8, bool)]) -> Result<Self> {
        let Value::Struct(fields) = v else {
            return bad();
        };
        for &(id, t, required) in spec {
            let found: Vec<_> = fields.iter().filter(|f| f.0 == id).collect();
            if found.len() > 1
                || (required && found.is_empty())
                || found
                    .first()
                    .is_some_and(|f| f.1 != t && !(t == 1 && f.1 == 2))
            {
                return bad();
            }
        }
        Ok(Self(fields))
    }
    fn get(&self, id: i16) -> Option<&'a Value> {
        self.0.iter().find(|f| f.0 == id).map(|f| &f.2)
    }
    fn num(&self, id: i16) -> Result<i64> {
        match self.get(id) {
            Some(Value::Int(n)) => Ok(*n),
            _ => bad(),
        }
    }
    fn nonneg(&self, id: i16) -> Result<u64> {
        u64::try_from(self.num(id)?).map_err(|_| "negative metadata integer".into())
    }
    fn optional_num(&self, id: i16) -> Result<Option<i64>> {
        self.get(id).map(|_| self.num(id)).transpose()
    }
    fn string(&self, id: i16) -> Result<String> {
        match self.get(id) {
            Some(Value::Bytes(b)) => {
                String::from_utf8(b.clone()).map_err(|_| "invalid UTF-8 name".into())
            }
            _ => bad(),
        }
    }
    fn list(&self, id: i16, t: u8) -> Result<&'a [Value]> {
        match self.get(id) {
            Some(Value::List(et, v)) if *et == t => Ok(v),
            _ => bad(),
        }
    }
}
const TYPES: [&str; 8] = [
    "BOOLEAN",
    "INT32",
    "INT64",
    "INT96",
    "FLOAT",
    "DOUBLE",
    "BYTE_ARRAY",
    "FIXED_LEN_BYTE_ARRAY",
];
const CODECS: [&str; 8] = [
    "UNCOMPRESSED",
    "SNAPPY",
    "GZIP",
    "LZO",
    "BROTLI",
    "LZ4",
    "ZSTD",
    "LZ4_RAW",
];
fn enum_name(n: i64, names: &[&'static str]) -> Result<&'static str> {
    usize::try_from(n)
        .ok()
        .and_then(|i| names.get(i).copied())
        .ok_or("invalid enum".into())
}
// Escape directly to the bounded output buffer: a name can be almost a full footer.
fn write_quoted(out: &mut dyn Write, s: &str) -> std::io::Result<()> {
    out.write_all(b"\"")?;
    let mut start = 0;
    for (i, c) in s.char_indices() {
        let escaped = match c {
            '"' => Some(b"\\\"".as_slice()),
            '\\' => Some(b"\\\\".as_slice()),
            '\n' => Some(b"\\n".as_slice()),
            '\r' => Some(b"\\r".as_slice()),
            '\t' => Some(b"\\t".as_slice()),
            c if c < ' ' => {
                out.write_all(&s.as_bytes()[start..i])?;
                write!(out, "\\u{:04x}", c as u32)?;
                start = i + c.len_utf8();
                None
            }
            _ => None,
        };
        if let Some(escaped) = escaped {
            out.write_all(&s.as_bytes()[start..i])?;
            out.write_all(escaped)?;
            start = i + c.len_utf8();
        }
    }
    out.write_all(&s.as_bytes()[start..])?;
    out.write_all(b"\"")
}
fn write_path(out: &mut dyn Write, path: &[&str]) -> std::io::Result<()> {
    out.write_all(b"[")?;
    for (i, name) in path.iter().enumerate() {
        if i > 0 {
            out.write_all(b",")?;
        }
        write_quoted(out, name)?;
    }
    out.write_all(b"]")
}
// Each schema element owns its name once; leaves share their ancestor chain.
struct SchemaPath {
    name: String,
    parent: Option<Rc<SchemaPath>>,
}
impl SchemaPath {
    fn segments(&self) -> Vec<&str> {
        let mut segments = Vec::new();
        let mut node = Some(self);
        while let Some(path) = node {
            segments.push(path.name.as_str());
            node = path.parent.as_deref();
        }
        segments.reverse();
        segments
    }
}
struct Leaf {
    path: Rc<SchemaPath>,
    typ: &'static str,
    def: u32,
    rep: u32,
}
fn schema_node(
    items: &[Value],
    index: &mut usize,
    parent: Option<Rc<SchemaPath>>,
    def: u32,
    rep: u32,
    source: (usize, &[u8]),
    leaves: &mut Vec<Leaf>,
) -> Result<()> {
    let (depth, bytes) = source;
    if depth >= 64 {
        return unsupported("schema nesting exceeds 64");
    }
    let v = items
        .get(*index)
        .ok_or("schema child arity exceeds elements")?;
    *index += 1;
    let v = v.materialize(bytes)?;
    let f = Fields::new(
        &v,
        &[
            (1, 5, false),
            (2, 5, false),
            (3, 5, false),
            (4, 8, true),
            (5, 5, false),
            (6, 5, false),
            (7, 5, false),
            (8, 5, false),
            (9, 5, false),
            (10, 12, false),
        ],
    )?;
    let name = f.string(4)?;
    let root = depth == 0;
    let (mut d, mut r) = (def, rep);
    if !root {
        match f.num(3)? {
            0 => (),
            1 => d += 1,
            2 => {
                d += 1;
                r += 1
            }
            _ => return bad(),
        }
    } else if f.optional_num(3)?.is_some_and(|n| !(0..=2).contains(&n)) {
        return bad();
    }
    let path = if root {
        None
    } else {
        Some(Rc::new(SchemaPath { name, parent }))
    };
    if let Some(t) = f.optional_num(1)? {
        if root || f.get(5).is_some() {
            return bad();
        }
        let typ = enum_name(t, &TYPES)?;
        if t == 7 && f.optional_num(2)?.is_none_or(|n| n <= 0) {
            return bad();
        }
        if f.optional_num(2)?.is_some_and(|n| n <= 0) {
            return bad();
        }
        leaves.push(Leaf {
            path: path.ok_or("root cannot be a physical leaf")?,
            typ,
            def: d,
            rep: r,
        });
    } else {
        let n = f.nonneg(5)?;
        if n > 100000 {
            return unsupported("schema children exceed 100000");
        }
        for _ in 0..n {
            schema_node(items, index, path.clone(), d, r, (depth + 1, bytes), leaves)?
        }
    }
    Ok(())
}
// None validates every row group/column before any output. The immutable footer
// is then visited again to stream the same validated metadata without a JSON tree.
fn render(
    v: &Value,
    footer_start: u64,
    bytes: &[u8],
    mut output: Option<&mut dyn Write>,
) -> Result<()> {
    let f = Fields::new(
        v,
        &[
            (1, 5, true),
            (2, 9, true),
            (3, 6, true),
            (4, 9, true),
            (5, 9, false),
            (6, 8, false),
            (7, 9, false),
            (8, 12, false),
            (9, 8, false),
        ],
    )?;
    if f.get(8).is_some() || f.get(9).is_some() {
        return unsupported("encrypted metadata");
    }
    if !matches!(f.num(1)?, 1 | 2) {
        return unsupported("format version");
    }
    if f.get(7).is_some() {
        for v in f.list(7, 12)? {
            Fields::new(v, &[(1, 12, false), (2, 12, false), (3, 12, false)])?;
        }
    }
    let rows = f.nonneg(3)?;
    let items = f.list(2, 12)?;
    let mut leaves = Vec::new();
    let mut index = 0;
    schema_node(items, &mut index, None, 0, 0, (0, bytes), &mut leaves)?;
    if index != items.len() {
        return bad();
    }
    if let Some(out) = output.as_deref_mut() {
        write!(out, "{{\"total_rows\":{rows},\"schema\":[").map_err(|e| e.to_string())?;
        for (i, l) in leaves.iter().enumerate() {
            if i > 0 {
                out.write_all(b",").map_err(|e| e.to_string())?;
            }
            out.write_all(b"{\"path\":").map_err(|e| e.to_string())?;
            write_path(out, &l.path.segments()).map_err(|e| e.to_string())?;
            write!(out, ",\"physical_type\":\"{}\",\"max_definition_level\":{},\"max_repetition_level\":{}}}", l.typ, l.def, l.rep).map_err(|e|e.to_string())?;
        }
        out.write_all(b"],\"row_groups\":[")
            .map_err(|e| e.to_string())?;
    }
    let mut sum = 0u64;
    for (gi, g) in f.list(4, 12)?.iter().enumerate() {
        let g = g.materialize(bytes)?;
        let g = Fields::new(
            &g,
            &[
                (1, 9, true),
                (2, 6, true),
                (3, 6, true),
                (4, 9, false),
                (5, 6, false),
                (6, 6, false),
                (7, 4, false),
            ],
        )?;
        if g.get(4).is_some() {
            for v in g.list(4, 12)? {
                let f = Fields::new(v, &[(1, 5, true), (2, 1, true), (3, 1, true)])?;
                f.nonneg(1)?;
            }
        }
        let nr = g.nonneg(3)?;
        sum = sum.checked_add(nr).ok_or("row total overflow")?;
        let total = g.nonneg(2)?;
        for id in [5, 6, 7] {
            if g.get(id).is_some() {
                g.nonneg(id)?;
            }
        }
        let chunks = g.list(1, 12)?;
        if chunks.len() != leaves.len() {
            return bad();
        }
        if let Some(out) = output.as_deref_mut() {
            if gi > 0 {
                out.write_all(b",").map_err(|e| e.to_string())?;
            }
            write!(
                out,
                "{{\"num_rows\":{nr},\"total_byte_size\":{total},\"columns\":["
            )
            .map_err(|e| e.to_string())?;
        }
        for (ci, (chunk, leaf)) in chunks.iter().zip(&leaves).enumerate() {
            let chunk = chunk.materialize(bytes)?;
            let c = Fields::new(
                &chunk,
                &[
                    (1, 8, false),
                    (2, 6, true),
                    (3, 12, false),
                    (4, 6, false),
                    (5, 5, false),
                    (6, 6, false),
                    (7, 5, false),
                    (8, 12, false),
                    (9, 8, false),
                ],
            )?;
            if c.get(1).is_some() {
                return unsupported("external column file_path");
            }
            if c.get(8).is_some() || c.get(9).is_some() {
                return unsupported("encrypted column metadata");
            }
            c.nonneg(2)?;
            for id in [4, 5, 6, 7] {
                if c.get(id).is_some() {
                    c.nonneg(id)?;
                }
            }
            let m = Fields::new(
                c.get(3).ok_or("missing column metadata")?,
                &[
                    (1, 5, true),
                    (2, 9, true),
                    (3, 9, true),
                    (4, 5, true),
                    (5, 6, true),
                    (6, 6, true),
                    (7, 6, true),
                    (8, 9, false),
                    (9, 6, true),
                    (10, 6, false),
                    (11, 6, false),
                    (12, 12, false),
                    (13, 9, false),
                    (14, 6, false),
                    (15, 5, false),
                    (16, 12, false),
                    (17, 12, false),
                ],
            )?;
            let typ = enum_name(m.num(1)?, &TYPES)?;
            let codec = enum_name(m.num(4)?, &CODECS)?;
            let path: Vec<&str> = m
                .list(3, 8)?
                .iter()
                .map(|v| {
                    if let Value::Bytes(b) = v {
                        std::str::from_utf8(b).map_err(|_| "invalid UTF-8 path".into())
                    } else {
                        bad()
                    }
                })
                .collect::<Result<_>>()?;
            if path != leaf.path.segments() || typ != leaf.typ {
                return bad();
            }
            let nv = m.nonneg(5)?;
            let us = m.nonneg(6)?;
            let cs = m.nonneg(7)?;
            let data = m.nonneg(9)?;
            let dict = m
                .optional_num(11)?
                .map(|n| u64::try_from(n).map_err(|_| "negative dictionary offset"))
                .transpose()?;
            for id in [10, 14, 15] {
                if m.get(id).is_some() {
                    m.nonneg(id)?;
                }
            }
            if let Some(d) = dict {
                if d > data && !(nv == 0 && data == 0) {
                    return bad();
                }
            }
            let start = dict.unwrap_or(data);
            let end = start.checked_add(cs).ok_or("chunk extent overflow")?;
            let valid_offset = |o: u64| (o >= 4 && o <= footer_start) || (cs == 0 && o == 0);
            if !(valid_offset(data) || (nv == 0 && data == 0 && dict.is_some()))
                || !valid_offset(start)
                || end > footer_start
                || (cs > 0 && data >= end)
            {
                return bad();
            }
            if let Some(out) = output.as_deref_mut() {
                if ci > 0 {
                    out.write_all(b",").map_err(|e| e.to_string())?;
                }
                write_column(out, &path, typ, codec, [nv, us, cs, data], dict)?;
            }
        }
        if let Some(out) = output.as_deref_mut() {
            out.write_all(b"]}").map_err(|e| e.to_string())?;
        }
    }
    if sum != rows {
        return bad();
    }
    if let Some(out) = output {
        out.write_all(b"]}\n").map_err(|e| e.to_string())?;
    }
    Ok(())
}
fn write_column(
    out: &mut dyn Write,
    path: &[&str],
    typ: &str,
    codec: &str,
    numbers: [u64; 4],
    dict: Option<u64>,
) -> Result<()> {
    let [nv, us, cs, data] = numbers;
    out.write_all(b"{\"path\":").map_err(|e| e.to_string())?;
    write_path(out, path).map_err(|e| e.to_string())?;
    write!(out, ",\"physical_type\":\"{typ}\",\"codec\":\"{codec}\",\"num_values\":{nv},\"total_uncompressed_size\":{us},\"total_compressed_size\":{cs},\"data_page_offset\":{data},\"dictionary_page_offset\":{}}}", dict.map_or("null".into(), |n|n.to_string())).map_err(|e|e.to_string())
}

fn inspect(path: &Path, out: &mut dyn Write) -> Result<()> {
    let meta = std::fs::metadata(path).map_err(|e| e.to_string())?;
    if !meta.is_file() {
        return Err("input is not a regular file".into());
    }
    let mut file = File::open(path).map_err(|e| e.to_string())?;
    let len = file.metadata().map_err(|e| e.to_string())?.len();
    if len < 12 {
        return bad();
    }
    let mut head = [0; 4];
    file.read_exact(&mut head).map_err(|e| e.to_string())?;
    file.seek(SeekFrom::End(-8)).map_err(|e| e.to_string())?;
    let mut tail = [0; 8];
    file.read_exact(&mut tail).map_err(|e| e.to_string())?;
    if &head == b"PARE" || &tail[4..] == b"PARE" {
        return unsupported("encrypted Parquet");
    }
    if &head != b"PAR1" || &tail[4..] != b"PAR1" {
        return bad();
    }
    let n = u32::from_le_bytes(tail[..4].try_into().map_err(|_| "invalid trailer")?) as u64;
    if n > 16 * 1024 * 1024 {
        return unsupported("footer exceeds 16 MiB");
    }
    let start = len
        .checked_sub(8 + n)
        .filter(|s| *s >= 4)
        .ok_or("invalid footer length")?;
    file.seek(SeekFrom::Start(start))
        .map_err(|e| e.to_string())?;
    let mut bytes = vec![0; n as usize];
    file.read_exact(&mut bytes).map_err(|e| e.to_string())?;
    let mut reader = Reader {
        bytes: &bytes,
        pos: 0,
    };
    let v = reader.decode(12, 0, true, Context::File)?;
    let metadata = Fields::new(&v, &[])?;
    if metadata.get(8).is_some() || metadata.get(9).is_some() {
        return unsupported("encrypted metadata");
    }
    if reader.pos != bytes.len() {
        return bad();
    }
    render(&v, start, &bytes, None)?;
    render(&v, start, &bytes, Some(out))
}
fn execute(
    args: &[std::ffi::OsString],
    out: &mut dyn Write,
) -> std::result::Result<(), (String, i32)> {
    let (result, code) = if args.len() == 1 && args[0] == "--help" {
        (
            out.write_all(
                b"Usage: pqmeta [--] FILE\nReport local Parquet physical metadata as JSON.\n",
            )
            .map_err(|e| e.to_string()),
            1,
        )
    } else if args.len() == 1 && args[0] == "--version" {
        (
            writeln!(out, "pqmeta {}", env!("CARGO_PKG_VERSION")).map_err(|e| e.to_string()),
            1,
        )
    } else {
        let path = if args.len() == 2 && args[0] == "--" {
            Some(&args[1])
        } else if args.len() == 1 && !args[0].to_string_lossy().starts_with('-') {
            Some(&args[0])
        } else {
            None
        };
        match path {
            Some(p) => (inspect(Path::new(p), out), 1),
            None => (
                Err("expected exactly one FILE (use -- before dash-leading paths)".into()),
                2,
            ),
        }
    };
    result.map_err(|e| (e, code))?;
    out.flush().map_err(|e| (e.to_string(), 1))
}
fn main() {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let stdout = std::io::stdout();
    let mut out = BufWriter::with_capacity(64 * 1024, stdout.lock());
    if let Err((e, code)) = execute(&args, &mut out) {
        let _ = writeln!(std::io::stderr().lock(), "pqmeta: {e}");
        std::process::exit(code)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn public_command_reports_final_flush_failure() {
        struct FlushError;
        impl Write for FlushError {
            fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
                Ok(bytes.len())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Err(std::io::Error::other("destination flush failed"))
            }
        }
        let error = execute(&["--help".into()], &mut FlushError).unwrap_err();
        assert_eq!(error, ("destination flush failed".into(), 1));
    }
    fn compact_var(mut n: u64, bytes: &mut Vec<u8>) {
        while n >= 128 {
            bytes.push((n as u8 & 127) | 128);
            n >>= 7;
        }
        bytes.push(n as u8);
    }
    #[test]
    fn large_required_encoding_list_is_validated_without_retention() {
        let mut bytes = vec![0x15, 0, 0x19, 0xf5];
        compact_var(100000, &mut bytes);
        bytes.extend(std::iter::repeat_n(0, 100000));
        bytes.extend_from_slice(&[
            0x19, 0x18, 1, b'x', 0x15, 0, 0x16, 2, 0x16, 2, 0x16, 2, 0x26, 8, 0,
        ]);
        let mut r = Reader {
            bytes: &bytes,
            pos: 0,
        };
        let v = r.decode(12, 0, true, Context::Column).unwrap();
        let f = Fields::new(&v, &[]).unwrap();
        assert!(f.list(2, 5).unwrap().is_empty());
        assert_eq!(f.list(3, 8).unwrap().len(), 1);
        assert_eq!(r.pos, bytes.len());
        // The final encoding still undergoes i32 overflow validation.
        bytes.splice(100006..100007, [0x80, 0x80, 0x80, 0x80, 0x10]);
        let mut r = Reader {
            bytes: &bytes,
            pos: 0,
        };
        assert!(r.decode(12, 0, true, Context::Column).is_err());
    }
    #[test]
    fn deferred_structs_are_validated_before_retaining_spans() {
        let bytes = [0x1c, 0x48, 1, b'x', 0];
        let mut r = Reader {
            bytes: &bytes,
            pos: 0,
        };
        let Value::List(_, items) = r.decode(9, 0, true, Context::Schema).unwrap() else {
            panic!("expected list");
        };
        assert!(matches!(
            items[0],
            Value::Deferred {
                start: 1,
                end: 5,
                ..
            }
        ));
        let v = items[0].materialize(&bytes).unwrap();
        assert_eq!(Fields::new(&v, &[]).unwrap().string(4).unwrap(), "x");
        // Even a struct whose payload would be deferred must have its required fields.
        let mut r = Reader {
            bytes: &[0x1c, 0],
            pos: 0,
        };
        assert!(r.decode(9, 0, true, Context::Schema).is_err());
    }
    #[test]
    fn discarded_optional_structs_still_validate_fields() {
        // Key/value list: valid key, absent required key, duplicate key, wrong key type.
        for (bytes, valid) in [
            (&[0x1c, 0x18, 1, 255, 0][..], true),
            (&[0x1c, 0][..], false),
            (&[0x1c, 0x18, 0, 0x08, 2, 0, 0][..], false),
            (&[0x1c, 0x15, 0, 0][..], false),
        ] {
            let mut r = Reader { bytes, pos: 0 };
            let result = r.decode_retained(9, 0, true, Context::KeyValue, false);
            assert_eq!(result.is_ok(), valid);
            if let Ok(Value::List(_, items)) = result {
                assert!(items.is_empty());
                assert_eq!(r.pos, bytes.len());
            }
        }
        // Statistics counts must remain nonnegative even when unused.
        let mut r = Reader {
            bytes: &[0x36, 1, 0],
            pos: 0,
        };
        assert!(r
            .decode_retained(12, 0, true, Context::Statistics, false)
            .is_err());
        // Optional histogram lists still enforce their element wire type.
        let mut r = Reader {
            bytes: &[0x29, 0x15, 0, 0],
            pos: 0,
        };
        assert!(r
            .decode_retained(12, 0, true, Context::SizeStats, false)
            .is_err());
    }
    #[test]
    fn integer_overflow_and_truncation() {
        for bytes in [
            &[0x80][..],
            &[0xff; 10][..],
            &[0x80, 0x80, 0x80, 0x80, 0x10][..],
        ] {
            let mut r = Reader { bytes, pos: 0 };
            assert!(r.value(5, 0, true).is_err());
        }
    }
    #[test]
    fn unknown_binary_is_not_text_and_double_has_eight_bytes() {
        let mut r = Reader {
            bytes: &[2, 255, 0],
            pos: 0,
        };
        assert!(matches!(r.value(8, 0, true), Ok(Value::Bytes(_))));
        let mut r = Reader {
            bytes: &[0; 7],
            pos: 0,
        };
        assert!(r.value(7, 0, true).is_err());
    }
    #[test]
    fn known_boolean_accepts_false_wire_type_and_rejects_integer() {
        let mut r = Reader {
            bytes: &[0x12, 0],
            pos: 0,
        };
        let v = r.value(12, 0, true).unwrap();
        assert!(Fields::new(&v, &[(1, 1, true)]).is_ok());
        assert!(Fields::new(&v, &[(1, 5, true)]).is_err());
    }
    #[test]
    fn collection_and_nesting_bounds_precede_payload() {
        let mut r = Reader {
            bytes: &[0xfc, 0xa1, 0x8d, 6],
            pos: 0,
        };
        assert!(r.value(9, 0, true).unwrap_err().starts_with("unsupported:"));
        let bytes = [0x1c; 65];
        let mut r = Reader {
            bytes: &bytes,
            pos: 0,
        };
        assert!(r
            .value(12, 0, true)
            .unwrap_err()
            .starts_with("unsupported:"));
    }
}
