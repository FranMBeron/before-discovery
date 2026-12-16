//! Closed JSON value domain for the offline protocol. Keys are ordered by
//! Unicode code point and non-ASCII characters use Python's ASCII escapes.
use std::collections::BTreeMap;
use std::fmt::{self, Display, Formatter};
use std::ops::{Index, IndexMut};

mod hash;
pub use hash::sha256;

#[derive(Clone, Debug, PartialEq)]
pub enum Value {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    String(String),
    Array(Vec<Value>),
    Object(BTreeMap<String, Value>),
}

use Value as V;
pub fn digest(value: &V) -> String {
    sha256(value.to_string().as_bytes())
}

pub fn obj<const N: usize>(items: [(&str, V); N]) -> V {
    V::Object(items.into_iter().map(|(k,v)| (k.to_owned(),v)).collect())
}

pub fn arr(items: impl IntoIterator<Item = V>) -> V {
    V::Array(items.into_iter().collect())
}

macro_rules! ints {
    ($($ty:ty),*) => {$(
        impl From<$ty> for V {
            fn from(value: $ty) -> Self {
                Self::Int(i64::try_from(value).expect("integer outside protocol range"))
            }
        }
    )*};
}
ints!(i8, i16, i32, i64, isize, u8, u16, u32, u64, usize);
impl From<&str> for V {
    fn from(s: &str) -> V { V::String(s.to_owned()) }
}

macro_rules! variant {
    ($name:ident, $ty:ty, $get:ident, $get_mut:ident) => {
        impl From<$ty> for V {
            fn from(value: $ty) -> V { Self::$name(value) }
        }
        impl V {
            pub fn $get(&self) -> Option<&$ty> {
                if let Self::$name(v) = self { Some(v) } else { None }
            }
            pub fn $get_mut(&mut self) -> Option<&mut $ty> {
                if let Self::$name(v) = self { Some(v) } else { None }
            }
        }
    };
}
variant!(String, String, as_string, as_string_mut);
variant!(Array, Vec<V>, as_array, as_array_mut);
variant!(Object, BTreeMap<String, V>, as_object, as_object_mut);
variant!(Bool, bool, boolean, boolean_mut);
variant!(Float, f64, float, float_mut);

impl V {
    pub fn get(&self, key: &str) -> Option<&V> { self.as_object()?.get(key) }
    pub fn is_null(&self) -> bool { matches!(self, Self::Null) }
    pub fn as_str(&self) -> Option<&str> { self.as_string().map(String::as_str) }
    pub fn as_bool(&self) -> Option<bool> { self.boolean().copied() }
    pub fn as_i64(&self) -> Option<i64> {
        if let Self::Int(i) = self { Some(*i) } else { None }
    }
    pub fn as_u64(&self) -> Option<u64> { self.as_i64()?.try_into().ok() }
    pub fn as_f64(&self) -> Option<f64> {
        match self {
            Self::Int(i) => Some(*i as f64),
            Self::Float(f) if f.is_finite() => Some(*f),
            _ => None,
        }
    }
}
impl Index<&str> for V {
    type Output = V;
    fn index(&self, key: &str) -> &V { self.get(key).unwrap_or(&V::Null) }
}
impl Index<usize> for V {
    type Output = V;
    fn index(&self, i: usize) -> &V {
        self.as_array().and_then(|a| a.get(i)).unwrap_or(&V::Null)
    }
}
impl IndexMut<&str> for V {
    fn index_mut(&mut self, key: &str) -> &mut V {
        self.as_object_mut().expect("object").entry(key.to_owned()).or_insert(V::Null)
    }
}

fn quote(s: &str, out: &mut Formatter<'_>) -> fmt::Result {
    out.write_str("\"")?;
    for c in s.chars() {
        match c {
            '"' => out.write_str("\\\"")?,
            '\\' => out.write_str("\\\\")?,
            '\n' => out.write_str("\\n")?,
            '\r' => out.write_str("\\r")?,
            '\t' => out.write_str("\\t")?,
            '\u{8}' => out.write_str("\\b")?,
            '\u{c}' => out.write_str("\\f")?,
            ' '..='~' => write!(out, "{c}")?,
            _ => for unit in c.encode_utf16(&mut [0; 2]) {
                write!(out, "\\u{:04x}", *unit)?;
            }
        }
    }
    out.write_str("\"")
}

// Explicit precision rounds halfway cases to even. Pick the smallest
// significant digit count that makes a round trip, as Python repr does.
fn number(x: f64, out: &mut Formatter<'_>) -> fmt::Result {
    if !x.is_finite() { return Err(fmt::Error); }
    if x.is_sign_negative() { out.write_str("-")?; }
    let n = x.abs();
    if n == 0.0 { return out.write_str("0.0"); }
    let mut exp = format!("{n:e}");
    let digits = exp.split('e').next().unwrap().chars().filter(char::is_ascii_digit).count();
    let nearest = format!("{:.*e}", digits - 1, n);
    // At powers of two, the interval on the lower side can be shorter.
    if nearest.parse::<f64>() == Ok(n) { exp = nearest; }
    let (mantissa, exponent) = exp.split_once('e').unwrap();
    let e = exponent.parse::<i32>().map_err(|_| fmt::Error)?;
    if !(-4..16).contains(&e) {
        return write!(out, "{mantissa}e{e:+03}");
    }
    let decimals = (digits as i32 - 1 - e).max(1) as usize;
    write!(out, "{n:.decimals$}")
}

impl Display for V {
    fn fmt(&self, f: &mut Formatter<'_>) -> fmt::Result {
        match self {
            Self::Null => f.write_str("null"),
            Self::Bool(b) => write!(f, "{b}"),
            Self::Int(i) => write!(f, "{i}"),
            Self::Float(x) => number(*x, f),
            Self::String(s) => quote(s, f),
            Self::Array(a) => {
                f.write_str("[")?;
                for (i, item) in a.iter().enumerate() {
                    if i > 0 { f.write_str(",")?; }
                    item.fmt(f)?;
                }
                f.write_str("]")
            }
            Self::Object(o) => {
                f.write_str("{")?;
                for (i, (k, v)) in o.iter().enumerate() {
                    if i > 0 { f.write_str(",")?; }
                    quote(k, f)?;
                    f.write_str(":")?;
                    v.fmt(f)?;
                }
                f.write_str("}")
            }
        }
    }
}

type Result<T> = std::result::Result<T, String>;
struct Reader<'a>(&'a str);

pub fn parse(s: &str) -> Result<V> {
    if s.len() > 64 << 20 { return Err("oversized JSON".into()); }
    let mut reader = Reader(s);
    let value = reader.value(0)?;
    reader.space();
    if !reader.0.is_empty() { return Err("trailing JSON".into()); }
    Ok(value)
}

impl Reader<'_> {
    fn space(&mut self) { self.0 = self.0.trim_start_matches([' ', '\r', '\n', '\t']); }
    fn eat(&mut self, prefix: &str) -> bool {
        if let Some(tail) = self.0.strip_prefix(prefix) {
            self.0 = tail;
            true
        } else { false }
    }
    fn pop(&mut self) -> Result<char> {
        let c = self.0.chars().next().ok_or("truncated JSON")?;
        self.0 = &self.0[c.len_utf8()..];
        Ok(c)
    }
    fn hex(&mut self) -> Result<u32> {
        let mut n = 0;
        for _ in 0..4 {
            n = 16 * n + self.pop()?.to_digit(16).ok_or("bad Unicode escape")?;
        }
        Ok(n)
    }
    fn string(&mut self) -> Result<String> {
        if !self.eat("\"") { return Err("expected string".into()); }
        let mut s = String::new();
        loop {
            s.push(match self.pop()? {
                '"' => return Ok(s),
                '\\' => match self.pop()? {
                    c @ ('"' | '/' | '\\') => c,
                    'n' => '\n', 'r' => '\r', 't' => '\t', 'f' => '\u{c}', 'b' => '\u{8}',
                    'u' => {
                        let mut n = self.hex()?;
                        if (0xd800..=0xdbff).contains(&n) && self.eat("\\u") {
                            let low = self.hex()?;
                            if !(0xdc00..=0xdfff).contains(&low) { return Err("bad surrogate".into()); }
                            n = 0x10000 + (n - 0xd800) * 1024 + low - 0xdc00;
                        }
                        char::from_u32(n).ok_or("bad codepoint")?
                    }
                    _ => return Err("bad escape".into()),
                },
                c if c < ' ' => return Err("control character".into()),
                c => c,
            });
        }
    }
    fn digits(&mut self) -> Result<()> {
        let n = self.0.bytes().take_while(u8::is_ascii_digit).count();
        if n == 0 { return Err("missing digit".into()); }
        self.0 = &self.0[n..];
        Ok(())
    }
    fn numeric(&mut self) -> Result<V> {
        let start = self.0;
        self.eat("-");
        if !self.eat("0") { self.digits()?; }
        let decimal = self.eat(".");
        if decimal { self.digits()?; }
        let exponent = self.eat("e") || self.eat("E");
        if exponent {
            if !self.eat("+") { self.eat("-"); }
            self.digits()?;
        }
        let s = &start[..start.len()-self.0.len()];
        if s.len() > 128 { return Err("oversized number".into()); }
        if decimal || exponent {
            let f = s.parse::<f64>().map_err(|_| "bad float")?;
            if f.is_finite() { return Ok(V::Float(f)); }
            Err("nonfinite number".into())
        } else {
            s.parse::<i64>().map(V::Int).map_err(|_| "bad integer".into())
        }
    }
    fn value(&mut self, depth: usize) -> Result<V> {
        if depth > 64 { return Err("deep JSON".into()); }
        self.space();
        if depth == 64 && self.0.starts_with(['[', '{']) { return Err("deep container".into()); }
        if self.eat("null") { return Ok(V::Null); }
        if self.eat("true") { return Ok(true.into()); }
        if self.eat("false") { return Ok(false.into()); }
        if self.0.starts_with('"') { return self.string().map(V::String); }
        if self.eat("[") {
            let mut a = Vec::new();
            self.space();
            if self.eat("]") { return Ok(V::Array(a)); }
            loop {
                a.push(self.value(depth+1)?);
                self.space();
                if self.eat("]") { return Ok(V::Array(a)); }
                if !self.eat(",") { return Err("expected comma".into()); }
            }
        }
        if self.eat("{") {
            let mut o = BTreeMap::new();
            self.space();
            if self.eat("}") { return Ok(V::Object(o)); }
            loop {
                self.space();
                let key = self.string()?;
                self.space();
                if !self.eat(":") { return Err("expected colon".into()); }
                if o.insert(key, self.value(depth+1)?).is_some() { return Err("duplicate key".into()); }
                self.space();
                if self.eat("}") { return Ok(V::Object(o)); }
                if !self.eat(",") { return Err("expected comma".into()); }
            }
        }
        self.numeric()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wire_matches_python() {
        let s = r#"[1.0,0.0001,1e-05,1e+16,5.960464477539063e-08,-0.0,{"a":"\ud83d\ude00","b":false}]"#;
        assert_eq!(parse(s).unwrap().to_string(), s);
        assert_eq!(digest(&obj([])), "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a");
    }

    #[test]
    fn reject_ambiguous_data() {
        for s in ["00", "-.1", "1e309", "[2,]", "true null", "NaN", r#""\udc00""#,
                  r#"{"a":1,"\u0061":2}"#, r#"{"x":false,}"#] {
            assert!(parse(s).is_err(), "{s}");
        }
    }
}
