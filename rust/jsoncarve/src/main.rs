use std::collections::VecDeque;
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::AsFd;

const INPUT: usize = 64 * 1024 * 1024;
const CANDIDATE: usize = 1024 * 1024;
const DEPTH: usize = 256;
const READ: usize = 8192;

#[derive(Clone, Copy, Debug)]
enum Fault {
    Malformed(usize),
    Truncated(usize),
    Limit(&'static str, usize),
    Read,
    Write,
}
type Result<T> = std::result::Result<T, Fault>;

// One slot per buffered input byte, including an uncomputed slot for noise.
// Tags: 0 unknown, 1 accepted, 2 malformed, 3 truncated at final EOF.
#[derive(Clone, Copy, Default)]
struct Memo {
    end: u32,
    height: u16,
    tag: u8,
}

struct Carver<R, W, E> {
    input: R,
    output: W,
    errors: E,
    bytes: VecDeque<u8>,
    memo: VecDeque<Memo>,
    base: usize,
    eof: bool,
    root: Option<usize>,
    peak: usize,
    diagnostics: usize,
    emitted: bool,
}

impl<R: Read, W: Write, E: Write> Carver<R, W, E> {
    fn new(input: R, output: W, errors: E) -> Self {
        Self {
            input,
            output,
            errors,
            bytes: VecDeque::with_capacity(CANDIDATE + READ),
            memo: VecDeque::with_capacity(CANDIDATE + READ),
            base: 0,
            eof: false,
            root: None,
            peak: 0,
            diagnostics: 0,
            emitted: false,
        }
    }

    fn byte(&mut self, at: usize) -> Result<Option<u8>> {
        while at >= self.base + self.bytes.len() && !self.eof {
            let mut block = [0; READ];
            match self.input.read(&mut block) {
                Ok(0) => self.eof = true,
                Ok(n) => {
                    self.bytes.extend(&block[..n]);
                    self.memo.extend(std::iter::repeat_n(Memo::default(), n));
                }
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => return Err(Fault::Read),
            }
        }
        let b = self.bytes.get(at - self.base).copied();
        if b.is_some() {
            if at >= INPUT {
                return Err(Fault::Limit("INPUT_BYTES_LIMIT", at));
            }
            if self.root.is_some_and(|root| at - root >= CANDIDATE) {
                return Err(Fault::Limit("CANDIDATE_BYTES_LIMIT", at));
            }
        }
        Ok(b)
    }

    fn required(&mut self, at: usize) -> Result<u8> {
        self.byte(at)?.ok_or(Fault::Truncated(at))
    }

    fn whitespace(&mut self, at: &mut usize) -> Result<()> {
        while matches!(self.byte(*at)?, Some(b' ' | b'\n' | b'\r' | b'\t')) {
            *at += 1;
        }
        Ok(())
    }

    fn expect(&mut self, at: &mut usize, wanted: u8) -> Result<()> {
        if self.required(*at)? != wanted {
            return Err(Fault::Malformed(*at));
        }
        *at += 1;
        Ok(())
    }

    // Packrat entries include the maximum relative container height reached,
    // even on failure. Reuse therefore cannot hide a depth-limit violation.
    fn value(&mut self, start: usize, depth: usize) -> Result<usize> {
        self.required(start)?;
        let cached = self.memo[start - self.base];
        if cached.tag != 0 {
            self.peak = self.peak.max(depth + usize::from(cached.height));
            if depth + usize::from(cached.height) > DEPTH {
                return Err(Fault::Limit("DEPTH_LIMIT", start));
            }
            return match cached.tag {
                1 => Ok(cached.end as usize),
                2 => Err(Fault::Malformed(cached.end as usize)),
                _ => Err(Fault::Truncated(cached.end as usize)),
            };
        }
        let old_peak = self.peak;
        self.peak = depth;
        let result = self.value_body(start, depth);
        let height = self.peak - depth;
        self.peak = old_peak.max(self.peak);
        let (tag, end) = match result {
            Ok(end) => (1, end),
            Err(Fault::Malformed(at)) => (2, at),
            Err(Fault::Truncated(at)) => (3, at),
            _ => (0, 0),
        };
        self.memo[start - self.base] = Memo {
            end: end as u32,
            height: height as u16,
            tag,
        };
        result
    }

    fn value_body(&mut self, start: usize, depth: usize) -> Result<usize> {
        match self.required(start)? {
            b'{' | b'[' => self.container(start, depth),
            b'"' => self.string(start),
            b'-' | b'0'..=b'9' => self.number(start),
            b't' => self.literal(start, b"true"),
            b'f' => self.literal(start, b"false"),
            b'n' => self.literal(start, b"null"),
            _ => Err(Fault::Malformed(start)),
        }
    }

    fn container(&mut self, start: usize, depth: usize) -> Result<usize> {
        let depth = depth + 1;
        self.peak = self.peak.max(depth);
        if depth > DEPTH {
            return Err(Fault::Limit("DEPTH_LIMIT", start));
        }
        let object = self.required(start)? == b'{';
        let close = if object { b'}' } else { b']' };
        let mut at = start + 1;
        self.whitespace(&mut at)?;
        if self.required(at)? == close {
            return Ok(at + 1);
        }
        loop {
            if object {
                if self.required(at)? != b'"' {
                    return Err(Fault::Malformed(at));
                }
                at = self.value(at, depth)?;
                self.whitespace(&mut at)?;
                self.expect(&mut at, b':')?;
                self.whitespace(&mut at)?;
            }
            at = self.value(at, depth)?;
            self.whitespace(&mut at)?;
            match self.required(at)? {
                b if b == close => return Ok(at + 1),
                b',' => {
                    at += 1;
                    self.whitespace(&mut at)?;
                }
                _ => return Err(Fault::Malformed(at)),
            }
        }
    }

    fn literal(&mut self, start: usize, word: &[u8]) -> Result<usize> {
        let mut at = start;
        for &b in word {
            self.expect(&mut at, b)?;
        }
        Ok(at)
    }

    fn number(&mut self, start: usize) -> Result<usize> {
        let mut at = start;
        if self.required(at)? == b'-' {
            at += 1;
        }
        match self.required(at)? {
            b'0' => at += 1,
            b'1'..=b'9' => {
                at += 1;
                while matches!(self.byte(at)?, Some(b'0'..=b'9')) {
                    at += 1;
                }
            }
            _ => return Err(Fault::Malformed(at)),
        }
        if self.byte(at)? == Some(b'.') {
            at += 1;
            if !self.required(at)?.is_ascii_digit() {
                return Err(Fault::Malformed(at));
            }
            while matches!(self.byte(at)?, Some(b'0'..=b'9')) {
                at += 1;
            }
        }
        if matches!(self.byte(at)?, Some(b'e' | b'E')) {
            at += 1;
            if matches!(self.byte(at)?, Some(b'+' | b'-')) {
                at += 1;
            }
            if !self.required(at)?.is_ascii_digit() {
                return Err(Fault::Malformed(at));
            }
            while matches!(self.byte(at)?, Some(b'0'..=b'9')) {
                at += 1;
            }
        }
        Ok(at)
    }

    fn hex4(&mut self, at: &mut usize) -> Result<u16> {
        let mut n = 0;
        for _ in 0..4 {
            let b = self.required(*at)?;
            let digit = match b {
                b'0'..=b'9' => b - b'0',
                b'a'..=b'f' => b - b'a' + 10,
                b'A'..=b'F' => b - b'A' + 10,
                _ => return Err(Fault::Malformed(*at)),
            };
            n = n * 16 + u16::from(digit);
            *at += 1;
        }
        Ok(n)
    }

    fn string(&mut self, start: usize) -> Result<usize> {
        let mut at = start + 1;
        loop {
            match self.required(at)? {
                b'"' => return Ok(at + 1),
                b'\\' => {
                    at += 1;
                    match self.required(at)? {
                        b'"' | b'\\' | b'/' | b'b' | b'f' | b'n' | b'r' | b't' => at += 1,
                        b'u' => {
                            at += 1;
                            let n = self.hex4(&mut at)?;
                            if (0xd800..=0xdbff).contains(&n) {
                                self.expect(&mut at, b'\\')?;
                                self.expect(&mut at, b'u')?;
                                let low = self.hex4(&mut at)?;
                                if !(0xdc00..=0xdfff).contains(&low) {
                                    return Err(Fault::Malformed(at - 4));
                                }
                            } else if (0xdc00..=0xdfff).contains(&n) {
                                return Err(Fault::Malformed(at - 4));
                            }
                        }
                        _ => return Err(Fault::Malformed(at)),
                    }
                }
                0..=0x1f => return Err(Fault::Malformed(at)),
                0x20..=0x7f => at += 1,
                lead => {
                    let (count, low, high) = match lead {
                        0xc2..=0xdf => (1, 0x80, 0xbf),
                        0xe0 => (2, 0xa0, 0xbf),
                        0xe1..=0xec | 0xee..=0xef => (2, 0x80, 0xbf),
                        0xed => (2, 0x80, 0x9f),
                        0xf0 => (3, 0x90, 0xbf),
                        0xf1..=0xf3 => (3, 0x80, 0xbf),
                        0xf4 => (3, 0x80, 0x8f),
                        _ => return Err(Fault::Malformed(at)),
                    };
                    at += 1;
                    let b = self.required(at)?;
                    if !(low..=high).contains(&b) {
                        return Err(Fault::Malformed(at));
                    }
                    at += 1;
                    for _ in 1..count {
                        if !(0x80..=0xbf).contains(&self.required(at)?) {
                            return Err(Fault::Malformed(at));
                        }
                        at += 1;
                    }
                }
            }
        }
    }

    fn diagnostic(&mut self, fault: Fault) {
        let (code, offset, message) = match fault {
            Fault::Malformed(at) => ("MALFORMED_CANDIDATE", Some(at), "invalid JSON"),
            Fault::Truncated(at) => ("TRUNCATED_CANDIDATE", Some(at), "incomplete JSON"),
            Fault::Limit(code, at) => (code, Some(at), "inclusive limit exceeded"),
            Fault::Read => ("INPUT_READ_ERROR", None, "stdin read failed"),
            Fault::Write => ("OUTPUT_WRITE_ERROR", None, "stdout write or flush failed"),
        };
        if matches!(fault, Fault::Malformed(_) | Fault::Truncated(_)) {
            self.diagnostics += 1;
            if self.diagnostics == 33 {
                let _ = writeln!(
                    self.errors,
                    "jsoncarve: MALFORMED_CANDIDATE: further candidate diagnostics suppressed"
                );
            }
            if self.diagnostics > 32 {
                return;
            }
        }
        if let Some(at) = offset {
            let _ = writeln!(
                self.errors,
                "jsoncarve: {code}: {message} at offset {}",
                at + 1
            );
        } else {
            let _ = writeln!(self.errors, "jsoncarve: {code}: {message}");
        }
    }

    fn discard(&mut self, until: usize) {
        let n = until - self.base;
        self.bytes.drain(..n);
        self.memo.drain(..n);
        self.base = until;
    }

    fn record(&mut self, end: usize) -> Result<()> {
        self.output.write_all(b"\x1e").map_err(|_| Fault::Write)?;
        let (a, b) = self.bytes.as_slices();
        let n = end - self.base;
        let first = n.min(a.len());
        self.output
            .write_all(&a[..first])
            .map_err(|_| Fault::Write)?;
        self.output
            .write_all(&b[..n - first])
            .map_err(|_| Fault::Write)?;
        self.output.write_all(b"\n").map_err(|_| Fault::Write)?;
        self.emitted = true;
        Ok(())
    }

    fn scan(&mut self) -> Result<()> {
        loop {
            self.root = None;
            let Some(b) = self.byte(self.base)? else {
                return Ok(());
            };
            let start = self.base;
            if b == b'{' || b == b'[' {
                self.root = Some(start);
                match self.value(start, 0) {
                    Ok(end) => {
                        self.record(end)?;
                        self.discard(end);
                    }
                    Err(e @ (Fault::Malformed(_) | Fault::Truncated(_))) => {
                        self.diagnostic(e);
                        self.discard(start + 1);
                    }
                    Err(e) => return Err(e),
                }
            } else {
                self.discard(start + 1);
            }
        }
    }

    fn run(&mut self) -> i32 {
        let mut status = match self.scan() {
            Ok(()) => i32::from(!self.emitted),
            Err(e) => {
                self.diagnostic(e);
                if matches!(e, Fault::Limit(_, _)) {
                    3
                } else {
                    4
                }
            }
        };
        // Always flush, including after a limit or input failure: an observed
        // output failure takes precedence over the earlier status.
        if self.output.flush().is_err() {
            self.diagnostic(Fault::Write);
            status = 4;
        }
        status
    }
}

fn main() {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if !args.is_empty() {
        let info = if args.len() == 1 && args[0] == "--help" {
            Some("Usage: jsoncarve\nRead stdin; emit strict JSON objects/arrays as RS + original bytes + LF.\nLimits: input 64 MiB, candidate 1 MiB, depth 256 (inclusive).\nStatuses: 0 records/info, 1 none, 2 usage, 3 limit, 4 I/O.\nSole options: --help, --version. Check final status before using output.")
        } else if args.len() == 1 && args[0] == "--version" {
            Some("jsoncarve 0.1.0 (local candidate)")
        } else {
            None
        };
        if let Some(info) = info {
            let result = io::stdout()
                .as_fd()
                .try_clone_to_owned()
                .map(File::from)
                .and_then(|mut out| writeln!(out, "{info}").and_then(|_| out.flush()));
            if result.is_err() {
                let _ = writeln!(
                    io::stderr().lock(),
                    "jsoncarve: OUTPUT_WRITE_ERROR: stdout write or flush failed"
                );
                std::process::exit(4);
            }
            return;
        }
        let _ = writeln!(
            io::stderr().lock(),
            "jsoncarve: USAGE_ERROR: expected no arguments, --help or --version"
        );
        std::process::exit(2);
    }
    let input = match io::stdin().as_fd().try_clone_to_owned() {
        Ok(fd) => File::from(fd),
        Err(_) => {
            let _ = writeln!(
                io::stderr().lock(),
                "jsoncarve: INPUT_READ_ERROR: stdin read failed"
            );
            std::process::exit(4);
        }
    };
    let output = match io::stdout().as_fd().try_clone_to_owned() {
        Ok(fd) => File::from(fd),
        Err(_) => {
            let _ = writeln!(
                io::stderr().lock(),
                "jsoncarve: OUTPUT_WRITE_ERROR: stdout write or flush failed"
            );
            std::process::exit(4);
        }
    };
    let status = Carver::new(input, io::BufWriter::new(output), io::stderr().lock()).run();
    std::process::exit(status);
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Feed {
        data: io::Cursor<Vec<u8>>,
        fail_at_end: bool,
        chunk: usize,
    }
    impl Read for Feed {
        fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
            let n = out.len().min(self.chunk);
            let read = self.data.read(&mut out[..n])?;
            if read == 0 && self.fail_at_end {
                Err(io::Error::other("injected read error"))
            } else {
                Ok(read)
            }
        }
    }

    #[derive(Default)]
    struct Sink {
        data: Vec<u8>,
        fail_after: Option<usize>,
        flush_fails: bool,
        flushes: usize,
    }
    impl Write for Sink {
        fn write(&mut self, data: &[u8]) -> io::Result<usize> {
            let left = self.fail_after.unwrap_or(usize::MAX) - self.data.len();
            if left == 0 {
                return Err(io::Error::other("injected write error"));
            }
            let n = left.min(data.len());
            self.data.extend_from_slice(&data[..n]);
            Ok(n)
        }
        fn flush(&mut self) -> io::Result<()> {
            self.flushes += 1;
            if self.flush_fails {
                Err(io::Error::other("injected final flush error"))
            } else {
                Ok(())
            }
        }
    }

    fn carver(data: &[u8], chunk: usize) -> Carver<Feed, Sink, Vec<u8>> {
        Carver::new(
            Feed {
                data: io::Cursor::new(data.to_vec()),
                fail_at_end: false,
                chunk,
            },
            Sink::default(),
            Vec::new(),
        )
    }

    #[test]
    fn observed_read_error_after_output_is_fatal() {
        let mut c = carver(b"{}", 1);
        c.input.fail_at_end = true;
        assert_eq!(c.run(), 4);
        assert_eq!(c.output.data, b"\x1e{}\n");
        assert!(String::from_utf8(c.errors)
            .unwrap()
            .contains("INPUT_READ_ERROR"));
    }

    #[test]
    fn write_error_preserves_prior_complete_record() {
        let mut c = carver(b"{}[]", READ);
        c.output.fail_after = Some(4);
        assert_eq!(c.run(), 4);
        assert_eq!(c.output.data, b"\x1e{}\n");
        assert!(String::from_utf8(c.errors)
            .unwrap()
            .contains("OUTPUT_WRITE_ERROR"));
    }

    #[test]
    fn final_flush_error_changes_success_to_four() {
        let mut c = carver(b"[]", READ);
        c.output.flush_fails = true;
        assert_eq!(c.run(), 4);
        assert_eq!(c.output.data, b"\x1e[]\n");
        assert_eq!(c.output.flushes, 1);
    }

    #[test]
    fn flush_error_overrides_limit_and_keeps_both_diagnostics() {
        let mut data = b"{}".to_vec();
        data.extend(std::iter::repeat_n(b'[', DEPTH + 1));
        let mut c = carver(&data, 7);
        c.output.flush_fails = true;
        assert_eq!(c.run(), 4);
        assert_eq!(c.output.data, b"\x1e{}\n");
        let errors = String::from_utf8(c.errors).unwrap();
        assert!(errors.contains("DEPTH_LIMIT"));
        assert!(errors.contains("OUTPUT_WRITE_ERROR"));
    }

    #[test]
    fn fragmented_utf8_surrogates_and_exact_bytes() {
        let input = "x{\n\"u\":\"𝄞\\uD834\\uDD1e\",\"n\":-0.00E+0003}y";
        let expected = format!("\x1e{}\n", &input[1..input.len() - 1]);
        for chunk in 1..=13 {
            let mut c = carver(input.as_bytes(), chunk);
            assert_eq!(c.run(), 0);
            assert_eq!(c.output.data, expected.as_bytes());
            assert!(c.errors.is_empty());
        }
    }

    #[test]
    fn recovery_scans_inside_rejected_strings_and_truncated_parents() {
        for input in [b"[\"{}\" BAD".as_slice(), b"[\"{}\"", b"[{}"] {
            let mut c = carver(input, 1);
            assert_eq!(c.run(), 0);
            assert_eq!(c.output.data, b"\x1e{}\n");
        }
        let mut c = carver(b"[\"{}\"]", 1);
        assert_eq!(c.run(), 0);
        assert_eq!(c.output.data, b"\x1e[\"{}\"]\n");
    }

    #[test]
    fn cached_results_retain_relative_depth_requirements() {
        let mut c = carver(b"[[] BAD]", READ);
        c.root = Some(0);
        assert!(matches!(c.value(0, 0), Err(Fault::Malformed(_))));
        assert!(matches!(
            c.value(0, DEPTH - 1),
            Err(Fault::Limit("DEPTH_LIMIT", _))
        ));
        assert_eq!(c.value(1, DEPTH - 1).unwrap(), 3);
        assert!(matches!(
            c.value(1, DEPTH),
            Err(Fault::Limit("DEPTH_LIMIT", _))
        ));
    }

    #[test]
    fn ring_storage_stays_bounded_during_recovery() {
        let mut data = b"[".to_vec();
        for _ in 0..40000 {
            data.extend_from_slice(b"{\"n\":0},");
        }
        data.extend_from_slice(b"BAD] []");
        let mut c = carver(&data, READ);
        assert_eq!(c.run(), 0);
        assert_eq!(c.output.data.len(), 40000 * 9 + 4);
        assert!(c.bytes.capacity() <= CANDIDATE + READ);
        assert!(c.memo.capacity() <= CANDIDATE + READ);
    }
}
