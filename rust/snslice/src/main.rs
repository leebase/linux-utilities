#![forbid(unsafe_code)]

use std::ffi::{OsStr, OsString};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;

const RECORD_CAP: u64 = 16_777_216;
const HELP: &str = "snslice [OPTIONS] [INPUT_FILE]\nSplit exact CSV or NDJSON bytes at logical record boundaries.\n  -f, --format ndjson|csv  (default ndjson)\n  -b, --bytes N           positive byte threshold, checked after each record\n  -r, --records N         positive record threshold (at least one threshold required)\n  -d, --out-dir DIR       existing output directory (default .)\n  -p, --prefix PREFIX     nonempty, no / or .. (default chunk_)\n  --                     end options; omitted input or - reads stdin\n  --help                 sole option: show usage\n  --version              sole option: show version\n";

type Result<T> = std::result::Result<T, Fault>;
#[derive(Debug)]
struct Fault(&'static str, &'static str);

#[derive(Clone, Copy, PartialEq, Debug)]
enum Format {
    Ndjson,
    Csv,
}
impl Format {
    fn extension(self) -> &'static str {
        match self {
            Self::Ndjson => "ndjson",
            Self::Csv => "csv",
        }
    }
    fn malformed(self) -> Fault {
        Fault(
            match self {
                Self::Ndjson => "MALFORMED_NDJSON",
                Self::Csv => "MALFORMED_CSV",
            },
            "invalid record framing",
        )
    }
}

struct Config {
    format: Format,
    bytes: Option<u64>,
    records: Option<u64>,
    dir: PathBuf,
    prefix: OsString,
    input: Option<OsString>,
}
fn limit(value: &OsStr) -> Result<u64> {
    let mut number = 0u64;
    let bytes = value.as_bytes();
    if bytes.is_empty() {
        return Err(Fault("INVALID_LIMIT", "expected a positive u64"));
    }
    for &byte in bytes {
        if !byte.is_ascii_digit() {
            return Err(Fault("INVALID_LIMIT", "expected a positive u64"));
        }
        number = number
            .checked_mul(10)
            .and_then(|n| n.checked_add(u64::from(byte - b'0')))
            .ok_or(Fault("INVALID_LIMIT", "limit exceeds u64"))?;
    }
    if number == 0 {
        return Err(Fault("INVALID_LIMIT", "limit must be positive"));
    }
    Ok(number)
}
fn parse(args: impl IntoIterator<Item = OsString>) -> Result<Config> {
    let mut config = Config {
        format: Format::Ndjson,
        bytes: None,
        records: None,
        dir: PathBuf::from("."),
        prefix: OsString::from("chunk_"),
        input: None,
    };
    let mut args = args.into_iter();
    let mut options = true;
    while let Some(arg) = args.next() {
        let raw = arg.as_bytes();
        if options && (raw == b"--help" || raw == b"--version") {
            return Err(Fault(
                "USAGE_ERROR",
                "information options must appear alone",
            ));
        }
        if options && raw == b"--" {
            options = false;
            continue;
        }
        if options && raw.starts_with(b"-") && raw != b"-" {
            let split = if raw.starts_with(b"--") {
                raw.iter().position(|&b| b == b'=')
            } else {
                None
            };
            let name = split.map_or(raw, |i| &raw[..i]);
            if !matches!(
                name,
                b"--format"
                    | b"-f"
                    | b"--bytes"
                    | b"-b"
                    | b"--records"
                    | b"-r"
                    | b"--out-dir"
                    | b"-d"
                    | b"--prefix"
                    | b"-p"
            ) {
                return Err(Fault("UNKNOWN_OPTION", "unknown option"));
            }
            let value = match split {
                Some(i) => OsStr::from_bytes(&raw[i + 1..]).to_os_string(),
                None => args
                    .next()
                    .ok_or(Fault("USAGE_ERROR", "missing option value"))?,
            };
            match name {
                b"--format" | b"-f" => {
                    config.format = match value.as_bytes() {
                        b"ndjson" => Format::Ndjson,
                        b"csv" => Format::Csv,
                        _ => return Err(Fault("INVALID_FORMAT", "expected ndjson or csv")),
                    }
                }
                b"--bytes" | b"-b" => config.bytes = Some(limit(&value)?),
                b"--records" | b"-r" => config.records = Some(limit(&value)?),
                b"--out-dir" | b"-d" => config.dir = value.into(),
                b"--prefix" | b"-p" => config.prefix = value,
                _ => unreachable!(),
            }
        } else if config.input.replace(arg).is_some() {
            return Err(Fault("USAGE_ERROR", "at most one input file is allowed"));
        }
    }
    let prefix = config.prefix.as_bytes();
    if prefix.is_empty() || prefix.contains(&b'/') || prefix.windows(2).any(|w| w == b"..") {
        return Err(Fault("USAGE_ERROR", "invalid output prefix"));
    }
    if config.bytes.is_none() && config.records.is_none() {
        return Err(Fault("USAGE_ERROR", "at least one threshold is required"));
    }
    Ok(config)
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum CsvState {
    Start,
    Unquoted,
    Quoted,
    Closed,
}
struct Framer {
    format: Format,
    state: CsvState,
    length: u64,
}
impl Framer {
    fn new(format: Format) -> Self {
        Self {
            format,
            state: CsvState::Start,
            length: 0,
        }
    }
    fn byte(&mut self, byte: u8) -> Result<bool> {
        if self.length == RECORD_CAP {
            return Err(Fault(
                "RECORD_LENGTH_LIMIT",
                "record exceeds 16777216 bytes",
            ));
        }
        self.length += 1;
        if byte == 0 {
            return Err(self.format.malformed());
        }
        let mut end = false;
        if self.format == Format::Ndjson {
            end = byte == b'\n';
        } else {
            self.state = match (self.state, byte) {
                (CsvState::Start, b'"') => CsvState::Quoted,
                (CsvState::Start | CsvState::Unquoted, b',') => CsvState::Start,
                (CsvState::Start | CsvState::Unquoted | CsvState::Closed, b'\n') => {
                    end = true;
                    CsvState::Start
                }
                (CsvState::Start | CsvState::Unquoted, _) => CsvState::Unquoted,
                (CsvState::Quoted, b'"') => CsvState::Closed,
                (CsvState::Quoted, _) => CsvState::Quoted,
                (CsvState::Closed, b'"') => CsvState::Quoted,
                (CsvState::Closed, b',') => CsvState::Start,
                (CsvState::Closed, b'\r') => CsvState::Closed,
                (CsvState::Closed, _) => return Err(self.format.malformed()),
            };
        }
        if end {
            self.length = 0;
        }
        Ok(end)
    }
    fn eof(&self) -> Result<bool> {
        if self.length == 0 {
            return Ok(false);
        }
        if self.format == Format::Ndjson || self.state == CsvState::Quoted {
            return Err(self.format.malformed());
        }
        Ok(true)
    }
}

// Only a successfully created file gets cleanup ownership. Completion relinquishes it.
struct Active {
    file: File,
    path: PathBuf,
    completed: bool,
}
impl Drop for Active {
    fn drop(&mut self) {
        if !self.completed {
            let _ = fs::remove_file(&self.path);
        }
    }
}
struct Chunks<'a> {
    config: &'a Config,
    active: Option<Active>,
    index: u64,
    bytes: u64,
    records: u64,
}
impl<'a> Chunks<'a> {
    fn new(config: &'a Config) -> Self {
        Self {
            config,
            active: None,
            index: 0,
            bytes: 0,
            records: 0,
        }
    }
    fn write(&mut self, data: &[u8]) -> Result<()> {
        if data.is_empty() {
            return Ok(());
        }
        if self.active.is_none() {
            self.index = self
                .index
                .checked_add(1)
                .ok_or(Fault("CHUNK_OPEN_ERROR", "chunk index exhausted"))?;
            let mut name = self.config.prefix.clone();
            name.push(format!(
                "{:05}.{}",
                self.index,
                self.config.format.extension()
            ));
            let path = self.config.dir.join(name);
            let file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o644)
                .open(&path)
                .map_err(|e| {
                    if e.kind() == io::ErrorKind::AlreadyExists {
                        Fault("OUTPUT_COLLISION", "output target already exists")
                    } else {
                        Fault("CHUNK_OPEN_ERROR", "cannot create output chunk")
                    }
                })?;
            self.active = Some(Active {
                file,
                path,
                completed: false,
            });
        }
        if let Some(active) = &mut self.active {
            active
                .file
                .write_all(data)
                .map_err(|_| Fault("CHUNK_WRITE_ERROR", "cannot write output chunk"))?;
        }
        self.bytes = self.bytes.saturating_add(data.len() as u64);
        Ok(())
    }
    fn record(&mut self) -> Result<()> {
        self.records = self.records.saturating_add(1);
        if self.config.bytes.is_some_and(|n| self.bytes >= n)
            || self.config.records.is_some_and(|n| self.records >= n)
        {
            self.finish()?;
        }
        Ok(())
    }
    fn finish(&mut self) -> Result<()> {
        if let Some(mut active) = self.active.take() {
            active
                .file
                .flush()
                .and_then(|()| active.file.sync_all())
                .map_err(|_| Fault("CHUNK_WRITE_ERROR", "cannot flush or sync output chunk"))?;
            active.completed = true;
        }
        self.bytes = 0;
        self.records = 0;
        Ok(())
    }
}
fn split(input: &mut impl Read, config: &Config) -> Result<()> {
    let mut buffer = [0u8; 65_536];
    let mut framer = Framer::new(config.format);
    let mut chunks = Chunks::new(config);
    loop {
        let count = match input.read(&mut buffer) {
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => return Err(Fault("INPUT_READ_ERROR", "cannot read input")),
        };
        if count == 0 {
            break;
        }
        let mut start = 0;
        for (i, &byte) in buffer[..count].iter().enumerate() {
            if framer.byte(byte)? {
                chunks.write(&buffer[start..=i])?;
                chunks.record()?;
                start = i + 1;
            }
        }
        chunks.write(&buffer[start..count])?;
    }
    if framer.eof()? {
        chunks.record()?;
    }
    chunks.finish()
}
fn execute(config: &Config) -> Result<()> {
    if !fs::metadata(&config.dir).is_ok_and(|m| m.is_dir()) {
        return Err(Fault(
            "OUTPUT_DIR_ERROR",
            "output directory is not accessible",
        ));
    }
    match &config.input {
        Some(path) if path != "-" => {
            let mut file = File::open(path).map_err(|e| {
                if e.kind() == io::ErrorKind::NotFound {
                    Fault("INPUT_NOT_FOUND", "input file not found")
                } else {
                    Fault("INPUT_READ_ERROR", "cannot open input")
                }
            })?;
            let metadata = file
                .metadata()
                .map_err(|_| Fault("INPUT_READ_ERROR", "cannot inspect input"))?;
            if metadata.is_dir() {
                return Err(Fault("INPUT_IS_DIRECTORY", "input is a directory"));
            }
            split(&mut file, config)
        }
        _ => split(&mut io::stdin().lock(), config),
    }
}
fn information(text: &str, output: &mut impl Write) -> Result<()> {
    output
        .write_all(text.as_bytes())
        .and_then(|()| output.flush())
        .map_err(|e| {
            if e.kind() == io::ErrorKind::BrokenPipe {
                Fault("BROKEN_PIPE", "cannot write information to stdout")
            } else {
                Fault("CHUNK_WRITE_ERROR", "cannot write information to stdout")
            }
        })
}
fn run() -> Result<()> {
    // Inspect the two possible information arguments without collecting the argv list.
    let mut args = std::env::args_os().skip(1);
    let first = args.next();
    let second = args.next();
    if second.is_none() {
        match first.as_deref().map(OsStr::as_bytes) {
            Some(b"--help") => return information(HELP, &mut io::stdout().lock()),
            Some(b"--version") => return information("snslice 0.1.0\n", &mut io::stdout().lock()),
            _ => {}
        }
    }
    let config = parse(first.into_iter().chain(second).chain(args))?;
    execute(&config)
}
fn main() -> std::process::ExitCode {
    match run() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(Fault(code, detail)) => {
            let _ = writeln!(io::stderr().lock(), "snslice: {code}: {detail}");
            std::process::ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    struct Temp(PathBuf);
    impl Temp {
        fn new() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            let path = std::env::temp_dir().join(format!(
                "snslice-unit-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir(&path).unwrap();
            Self(path)
        }
        fn config(&self) -> Config {
            let mut config = parse([OsString::from("-r"), OsString::from("1")]).unwrap();
            config.dir = self.0.clone();
            config
        }
    }
    impl Drop for Temp {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn csv_state_and_exact_cap_include_delimiter() {
        let mut framer = Framer::new(Format::Csv);
        for &byte in b"\"a\n\"\"b\"\r\r" {
            assert!(!framer.byte(byte).unwrap());
        }
        assert_eq!(framer.state, CsvState::Closed);
        assert!(framer.byte(b'\n').unwrap());
        assert_eq!(framer.length, 0);
        framer.length = RECORD_CAP - 1;
        assert!(framer.byte(b'\n').unwrap());
        framer.length = RECORD_CAP;
        assert_eq!(framer.byte(b'\n').unwrap_err().0, "RECORD_LENGTH_LIMIT");
    }

    #[test]
    fn csv_eof_and_literal_quotes() {
        for data in [b"a\"b,c".as_slice(), b"\"closed\"", b"last,"] {
            let mut framer = Framer::new(Format::Csv);
            for &byte in data {
                assert!(!framer.byte(byte).unwrap());
            }
            assert!(framer.eof().unwrap());
        }
        let mut framer = Framer::new(Format::Csv);
        framer.byte(b'"').unwrap();
        assert_eq!(framer.eof().unwrap_err().0, "MALFORMED_CSV");
        framer.byte(b'"').unwrap();
        assert_eq!(framer.byte(b'x').unwrap_err().0, "MALFORMED_CSV");
    }

    // Alternating Interrupted and one-byte reads exercise state persistence. The
    // optional terminal error occurs after a completed and an incomplete chunk.
    struct ShortReader<'a> {
        data: &'a [u8],
        interrupt: bool,
        fail: bool,
    }
    impl Read for ShortReader<'_> {
        fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
            self.interrupt = !self.interrupt;
            if self.interrupt {
                return Err(io::ErrorKind::Interrupted.into());
            }
            if self.data.is_empty() {
                return if self.fail {
                    Err(io::ErrorKind::Other.into())
                } else {
                    Ok(0)
                };
            }
            buffer[0] = self.data[0];
            self.data = &self.data[1..];
            Ok(1)
        }
    }

    #[test]
    fn short_reads_preserve_csv_bytes() {
        let temp = Temp::new();
        let mut config = temp.config();
        config.format = Format::Csv;
        let data = b"\"a\n\"\"b\",c\r\nlast,";
        split(
            &mut ShortReader {
                data,
                interrupt: false,
                fail: false,
            },
            &config,
        )
        .unwrap();
        assert_eq!(
            fs::read(temp.0.join("chunk_00001.csv")).unwrap(),
            b"\"a\n\"\"b\",c\r\n"
        );
        assert_eq!(fs::read(temp.0.join("chunk_00002.csv")).unwrap(), b"last,");
    }

    #[test]
    fn read_failure_removes_only_active_file() {
        let temp = Temp::new();
        let config = temp.config();
        let preserved = temp.0.join("unrelated");
        fs::write(&preserved, b"owner").unwrap();
        let error = split(
            &mut ShortReader {
                data: b"done\npartial",
                interrupt: false,
                fail: true,
            },
            &config,
        )
        .unwrap_err();
        assert_eq!(error.0, "INPUT_READ_ERROR");
        assert_eq!(
            fs::read(temp.0.join("chunk_00001.ndjson")).unwrap(),
            b"done\n"
        );
        assert!(!temp.0.join("chunk_00002.ndjson").exists());
        assert_eq!(fs::read(preserved).unwrap(), b"owner");
    }

    #[test]
    fn collision_does_not_acquire_cleanup_ownership() {
        let temp = Temp::new();
        let config = temp.config();
        let path = temp.0.join("chunk_00002.ndjson");
        fs::write(&path, b"preserve").unwrap();
        assert_eq!(
            split(&mut b"one\ntwo\n".as_slice(), &config).unwrap_err().0,
            "OUTPUT_COLLISION"
        );
        assert_eq!(fs::read(path).unwrap(), b"preserve");
        assert_eq!(
            fs::read(temp.0.join("chunk_00001.ndjson")).unwrap(),
            b"one\n"
        );
    }

    #[test]
    fn malformed_record_removes_earlier_records_in_active_chunk() {
        let temp = Temp::new();
        let mut config = temp.config();
        config.records = Some(2);
        let data = b"1\n2\n3\npartial";
        assert_eq!(
            split(&mut data.as_slice(), &config).unwrap_err().0,
            "MALFORMED_NDJSON"
        );
        assert_eq!(
            fs::read(temp.0.join("chunk_00001.ndjson")).unwrap(),
            b"1\n2\n"
        );
        assert!(!temp.0.join("chunk_00002.ndjson").exists());
    }

    #[test]
    fn limits_and_native_prefix_parser() {
        assert_eq!(limit(OsStr::new("18446744073709551615")).unwrap(), u64::MAX);
        for bad in ["", "0", "+1", "-1", " 1", "18446744073709551616"] {
            assert_eq!(limit(OsStr::new(bad)).unwrap_err().0, "INVALID_LIMIT");
        }
        let config = parse([
            OsString::from("--bytes=1"),
            OsString::from("--prefix"),
            OsStr::from_bytes(b"p\xff").to_os_string(),
            OsString::from("--"),
            OsString::from("--help"),
        ])
        .unwrap();
        assert_eq!(config.prefix.as_bytes(), b"p\xff");
        assert_eq!(config.input.unwrap(), "--help");
    }

    #[test]
    fn information_flush_failure_is_reported() {
        struct Broken;
        impl Write for Broken {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
                Ok(bytes.len())
            }
            fn flush(&mut self) -> io::Result<()> {
                Err(io::ErrorKind::BrokenPipe.into())
            }
        }
        assert_eq!(information(HELP, &mut Broken).unwrap_err().0, "BROKEN_PIPE");
    }
}
