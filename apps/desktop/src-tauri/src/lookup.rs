//! Read-only metadata. Web content never chooses a URL, method, header or body.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::sync::Mutex;
use std::time::{Duration, Instant};
use ureq::http::{HeaderValue, Request};

const ARXIV: &str = "https://export.arxiv.org/api/query";
const INVITATIONS: &str = "https://api2.openreview.net/invitations";
const NOTES: &str = "https://api2.openreview.net/notes";
const CAP: usize = 512 * 1024;
const INVALID: &str = "Check the identifier or title words.";
const BAD: &str = "Unexpected metadata response.";
const LARGE: &str = "Response too large or incomplete. Narrow the lookup.";
const AUTH: &str = "Provide a valid OpenReview access token for this request.";
type Result<T> = std::result::Result<T, &'static str>;

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
pub enum Lookup {
    Arxiv { key: String },
    Title { key: String },
    Invitation { key: String, token: String },
    Forum { key: String, token: String },
}

#[derive(Serialize)]
pub struct Record {
    id: String,
    title: String,
    detail: String,
    summary: String,
    due_ms: Option<u64>,
}

#[derive(Serialize)]
pub struct Page {
    items: Vec<Record>,
    more: bool,
}

fn digits(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit())
}

fn base_id(key: &str) -> &str {
    match key.rsplit_once('v') {
        Some((base, v)) if digits(v) && !v.starts_with('0') && v.len() <= 4 => base,
        _ => key,
    }
}

fn arxiv_id(key: &str) -> bool {
    if key.len() > 40 { return false; }
    let base = base_id(key);
    let month = |ym: &str| ym.len() == 4 && digits(ym) && ("01"..="12").contains(&&ym[2..]);
    if let Some((archive, num)) = base.split_once('/') {
        return !archive.is_empty() && archive.starts_with(|c: char| c.is_ascii_lowercase())
            && archive.bytes().all(|b| b.is_ascii_lowercase() || b == b'-')
            && digits(num) && num.len() == 7 && month(&num[..4]);
    }
    let Some((ym, num)) = base.split_once('.') else { return false };
    month(ym) && matches!(num.len(), 4 | 5) && digits(num)
}

fn invitation_id(key: &str) -> bool {
    let Some((venue, name)) = key.split_once("/-/") else {return false};
    let segment = |s: &str| !s.is_empty() && s != "." && s != ".." &&
        s.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b));
    key.len() <= 240 && venue.split('/').all(segment) && segment(name)
}

impl Lookup {
    fn arxiv(&self) -> bool {
        matches!(self, Self::Arxiv{..} | Self::Title{..})
    }

    fn request(&self) -> Result<Request<()>> {
        let (endpoint, parameter, value, token) = match self {
            Self::Arxiv{key} if arxiv_id(key) => (ARXIV, "id_list", key.clone(), None),
            Self::Title{key} if (2..=96).contains(&key.len()) && key.trim() == key
                && key.chars().any(char::is_alphanumeric)
                && key.chars().all(|c| c.is_alphanumeric() || " -.".contains(c)) =>
                (ARXIV, "search_query", format!("ti:\"{key}\""), None),
            Self::Invitation{key,token} if invitation_id(key) =>
                (INVITATIONS, "id", key.clone(), Some(token)),
            Self::Forum{key,token} if (1..=64).contains(&key.len())
                && key.bytes().all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b)) =>
                (NOTES, "forum", key.clone(), Some(token)),
            _ => return Err(INVALID),
        };
        let mut url = url::Url::parse(endpoint).map_err(|_| INVALID)?;
        url.query_pairs_mut().append_pair(parameter, &value);
        if self.arxiv() {
            url.query_pairs_mut().append_pair("max_results", "5");
        } else if endpoint == NOTES {
            url.query_pairs_mut().append_pair("limit", "20");
        }
        let mut builder = Request::get(url.as_str())
            .header("Accept", if self.arxiv() {"application/atom+xml"} else {"application/json"})
            .header("Cache-Control", "no-store")
            .header("User-Agent", concat!("Before-Discovery/", env!("CARGO_PKG_VERSION"),
                " (+https://github.com/FranMBeron/Before-Discovery)"));
        if let Some(token) = token {
            if !(16..=8192).contains(&token.len()) ||
                !token.bytes().all(|b| b.is_ascii_alphanumeric() || b"-._~+/=".contains(&b)) {
                return Err(AUTH);
            }
            let mut auth = HeaderValue::from_str(&format!("Bearer {token}")).map_err(|_| AUTH)?;
            auth.set_sensitive(true);
            builder = builder.header("Authorization", auth);
        }
        builder.body(()).map_err(|_| INVALID)
    }

    fn decode(&self, bytes: &[u8]) -> Result<Page> {
        if bytes.len() > CAP {return Err(LARGE)}
        if self.arxiv() {return atom(self, bytes)}
        let data: Value = serde_json::from_slice(bytes).map_err(|_| BAD)?;
        let mut items = Vec::new();
        match self {
            Self::Invitation{key,..} => {
                let list = data["invitations"].as_array().ok_or(BAD)?;
                if list.len() > 1 {return Err(BAD)}
                for item in list {
                    if item["id"].as_str() != Some(key) {return Err(BAD)}
                    let names = item.pointer("/edit/note/content").and_then(Value::as_object)
                        .map(|m| m.keys().cloned().collect::<Vec<_>>().join(", ")).unwrap_or_default();
                    let due_ms = item["duedate"].as_u64().filter(|n| (1..=8_640_000_000_000_000).contains(n));
                    items.push(Record{id:key.clone(),title:"Submission invitation".into(),
                        detail:if due_ms.is_some() {"Listed due date"} else {"No due date listed"}.into(),
                        summary:if names.is_empty() {"Field list unavailable.".into()}
                            else {clip(&format!("Form fields · {names}"), 600)},due_ms});
                }
            }
            Self::Forum{key,..} => {
                let list = data["notes"].as_array().ok_or(BAD)?;
                if list.len() > 20 {return Err(BAD)}
                for note in list {
                    if note["forum"].as_str() != Some(key) {return Err(BAD)}
                    let id = note["id"].as_str().filter(|s| !s.is_empty()).ok_or(BAD)?;
                    let field = |name: &str| note["content"][name]["value"].as_str().unwrap_or_default();
                    let summary = ["decision","review","comment","abstract","summary","main_review"].iter()
                        .map(|name|field(name)).find(|s| !s.is_empty()).unwrap_or("");
                    let kind = note["invitations"][0].as_str().and_then(|s|s.rsplit('/').next())
                        .unwrap_or("Note");
                    items.push(Record{id:clip(id,64), title:clip(if field("title").is_empty() {kind}
                        else {field("title")}, 300), detail:clip(kind,120),
                        summary:clip(summary,1800), due_ms:None});
                }
            }
            _ => return Err(BAD),
        }
        let more = data["count"].as_u64().is_some_and(|n| n > items.len() as u64);
        Ok(Page{items,more})
    }
}

fn clip(s: &str, limit:usize) -> String {
    let mut chars = s.trim().chars();
    let mut result: String = chars.by_ref().take(limit).collect();
    if chars.next().is_some(){result.push('…')}
    result
}

#[derive(Deserialize)]
#[serde(rename="feed")]
struct Feed {
    #[serde(default,rename="entry")]
    entries: Vec<Entry>,
    #[serde(rename="totalResults")]
    total: Option<u64>,
}
#[derive(Deserialize)]
struct Entry {
    id:String, title:String, summary:String, published:String,
    #[serde(rename="author")]
    authors: Vec<Author>,
}
#[derive(Deserialize)]
struct Author {name:String}

fn atom(lookup:&Lookup, bytes:&[u8]) -> Result<Page> {
    use quick_xml::events::Event;
    let mut reader = quick_xml::Reader::from_reader(bytes);
    let (mut depth,mut roots) = (0usize,0usize);
    loop {
        let event = reader.read_event().map_err(|_|BAD)?;
        match event {
            Event::Start(ref tag) | Event::Empty(ref tag) => {
                if depth == 0 {
                    roots+=1;
                    if tag.local_name().as_ref()!="feed" || roots>1 {return Err(BAD)}
                }
                if matches!(event,Event::Start(_)) {depth+=1}
                if depth>16 {return Err(BAD)}
            }
            Event::End(_) => depth=depth.checked_sub(1).ok_or(BAD)?,
            Event::DocType(_) => return Err(BAD),
            Event::Eof if depth==0 && roots==1 => break,
            Event::Eof => return Err(BAD),
            _ => {}
        }
    }
    let feed:Feed=quick_xml::de::from_reader(bytes).map_err(|_|BAD)?;
    if feed.entries.len()>5 {return Err(BAD)}
    let mut items = Vec::new();
    for entry in feed.entries {
        let id=entry.id.strip_prefix("http://arxiv.org/abs/").or_else(||
            entry.id.strip_prefix("https://arxiv.org/abs/")).filter(|v|arxiv_id(v)).ok_or(BAD)?;
        if let Lookup::Arxiv{key} = lookup {
            if !items.is_empty() || (key!=id && key!=base_id(id)) {
                return Err(BAD)
            }
        }
        if entry.title.trim().is_empty() || entry.authors.is_empty() {return Err(BAD)}
        let names=entry.authors.iter().take(4).map(|a|a.name.as_str()).collect::<Vec<_>>().join(", ");
        let extra=if entry.authors.len()>4 {" et al."} else {""};
        items.push(Record{id:id.into(),title:clip(&entry.title,300),
            summary:clip(&entry.summary,1800), due_ms:None,
            detail:format!("{}{} · {}",clip(&names,240), extra, clip(&entry.published,10).trim_end_matches('…'))});
    }
    Ok(Page{more:feed.total.is_some_and(|n|n>items.len() as u64),items})
}

#[derive(Default)]
pub struct Gate(Mutex<Option<Instant>>);

impl Gate {
    fn run(&self, query:Lookup, transport:impl FnOnce(Request<()>) -> Result<Vec<u8>>) -> Result<Page> {
        let request=query.request()?;
        let mut last=self.0.try_lock().map_err(|_|"Another lookup is running.")?;
        if query.arxiv() && last.is_some_and(|time|time.elapsed()<Duration::from_secs(3)) {
            return Err("Wait three seconds between arXiv lookups.")
        }
        let bytes = transport(request);
        // Also throttle failures and timeouts, from completion rather than dispatch.
        if query.arxiv(){*last=Some(Instant::now())}
        query.decode(&bytes?)
    }
}

#[cfg(any(test, not(feature="smoke")))]
fn check_status(code:u16) -> Result<()> {
    match code {
        200=>Ok(()),
        401|403=>Err("Access denied. Check the token or venue permissions."),
        404=>Err("No matching record found."),
        429=>Err("Rate limited by the service. Try again later."),
        300..=399=>Err("Redirect refused. Verify the service endpoint."),
        _=>Err("The service could not complete the request."),
    }
}

#[cfg(any(test, not(feature="smoke")))]
fn client() -> ureq::Agent {
    ureq::Agent::config_builder()
        .https_only(true).proxy(None).max_redirects(0).max_redirects_will_error(false)
        .http_status_as_error(false)
        .timeout_connect(Some(Duration::from_secs(6)))
        .timeout_global(Some(Duration::from_secs(18))).build().into()
}

#[cfg(not(any(test,feature="smoke")))]
fn fetch(request:Request<()>) -> Result<Vec<u8>> {
    let mut response=client().run(request).map_err(|_|"Lookup failed. Check your connection and try again.")?;
    check_status(response.status().as_u16())?;
    response.body_mut().with_config().limit(CAP as u64).read_to_vec().map_err(|_|LARGE)
}

// Test and smoke binaries contain no live dispatch path.
#[cfg(any(test,feature="smoke"))]
fn fetch(request:Request<()>) -> Result<Vec<u8>> {
    match (request.uri().host(), request.uri().path(),request.uri().query()) {
        (Some("export.arxiv.org"),"/api/query",Some("id_list=9912.99999&max_results=5")) =>
            Ok(b"<feed><entry><id>http://arxiv.org/abs/9912.99999v1</id><title>Fixture</title><summary>Offline</summary><author><name>Test</name></author><published>2099-12-01</published></entry></feed>".to_vec()),
        (Some("api2.openreview.net"),"/notes",Some("forum=FakeForum&limit=20")) =>
            Ok(br#"{"notes":[{"id":"FakeNote","forum":"FakeForum","content":{"title":{"value":"Fixture"}}}]}"#.to_vec()),
        _=>Err("Unexpected fixture request."),
    }
}

#[tauri::command]
pub async fn lookup_papers(query:Lookup, gate:tauri::State<'_,std::sync::Arc<Gate>>) -> std::result::Result<Page,&'static str> {
    let gate=gate.inner().clone();
    tauri::async_runtime::spawn_blocking(move || gate.run(query,fetch))
        .await.map_err(|_|"Lookup interrupted.")?
}

#[cfg(test)]
mod tests {
    use super::*;
    const TOKEN: &str = "fake-token-for-tests";
    fn exact() -> Lookup { Lookup::Arxiv { key: "9912.99999".into() } }
    fn forum() -> Lookup { Lookup::Forum { key: "FakeForum".into(), token: TOKEN.into() } }

    #[test]
    fn typed_get_only_and_no_cross_service_credentials() {
        assert!(arxiv_id("astro-ph/9912999v2"));
        assert!(!arxiv_id("astro-ph/9913999"));
        let req = exact().request().unwrap();
        assert_eq!(req.method(), "GET");
        assert_eq!(req.uri(), "https://export.arxiv.org/api/query?id_list=9912.99999&max_results=5");
        assert!(!req.headers().contains_key("Authorization"));
        let title = Lookup::Title { key: "Two words".into() }.request().unwrap();
        assert_eq!(title.uri().query().unwrap(), "search_query=ti%3A%22Two+words%22&max_results=5");
        let req = forum().request().unwrap();
        assert_eq!(req.method(), "GET");
        assert_eq!(req.uri(), "https://api2.openreview.net/notes?forum=FakeForum&limit=20");
        assert!(req.headers()["authorization"].is_sensitive());
        assert!(!format!("{req:?}").contains(TOKEN));
        assert_eq!(req.headers()["authorization"], format!("Bearer {TOKEN}"));
        let agent = client();
        assert!(agent.config().https_only());
        assert_eq!(agent.config().max_redirects(), 0);
        assert!(agent.config().proxy().is_none());
    }

    #[test]
    fn rejects_private_or_forged_arguments_before_dispatch() {
        for value in [
            r#"{"kind":"arxiv","key":"9912.99999","token":"bad"}"#,
            r#"{"kind":"forum","key":"id","token":"bad","manuscript":"draft"}"#,
            r#"{"kind":"submit","key":"id"}"#,
            r#"{"kind":"title","key":"words","url":"https://example.org"}"#,
        ] {
            assert!(serde_json::from_str::<Lookup>(value).is_err());
        }
        for key in ["", "1234.5678", "9901.12345&other=x", "9912.99999v0", "12é.3333", "12/3333"] {
            assert!(Lookup::Arxiv{key:key.into()}.request().is_err());
        }
        for key in ["", "../-/Test", "X/-/Test?extra", "X/-/Y/-/Z", "https://evil"] {
            assert!(Lookup::Invitation{key:key.into(),token:TOKEN.into()}.request().is_err());
        }
        for token in ["", "hello", "token\r\nInjected: secret"] {
            assert!(Lookup::Forum{key:"123".into(),token:token.into()}.request().is_err());
        }
        assert!(Lookup::Title{key:"x&y".into()}.request().is_err());
    }

    #[test]
    fn parses_atom_namespaces_escapes_and_exact_versions() {
        let body = br#"<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/">
          <o:totalResults>6</o:totalResults><title>Test</title>
          <entry><id>http://arxiv.org/abs/9912.99999v2</id><title>A &amp; B</title>
          <published>2099-12-01T12:10:00Z</published><summary>Example</summary>
          <author><name>One</name></author><author><name>Two</name></author></entry></feed>"#;
        let page = Lookup::Title{key:"Example".into()}.decode(body).unwrap();
        assert_eq!(page.items[0].title,"A & B");
        assert_eq!(page.items[0].detail,"One, Two · 2099-12-01");
        assert!(page.more);
        assert!(exact().decode(body).is_ok());
        for key in ["9912.99999v1","9912.99998"] {
            assert!(Lookup::Arxiv{key:key.into()}.decode(body).is_err());
        }
        assert!(exact().decode(b"<feed/>").unwrap().items.is_empty());
    }

    #[test]
    fn rejects_oversized_malformed_and_foreign_replies() {
        for xml in ["<html/>","<feed>", "<feed/><feed/>","<feed><entry/></feed>",
                    "<!DOCTYPE feed><feed/>",&"<feed>".repeat(20)] {
            assert!(exact().decode(xml.as_bytes()).is_err());
        }
        assert!(forum().decode(&vec![0;CAP+1]).is_err());
        for json in [r#"{"notes":[{"id":"A","forum":"Other"}]}"#, "{}", "not JSON"] {
            assert!(forum().decode(json.as_bytes()).is_err());
        }
        for code in [302,307,401,403,404,429,503] { assert!(check_status(code).is_err()); }
    }

    #[test]
    fn invitation_requires_correct_id_and_exposes_field_names_only() {
        let invitation = Lookup::Invitation{key:"Example.org/2026/-/Submission".into(),token:TOKEN.into()};
        let req = invitation.request().unwrap();
        assert_eq!(req.uri().query().unwrap(),"id=Example.org%2F2026%2F-%2FSubmission");
        assert!(invitation.decode(br#"{"invitations":[{"id":"Other"}]}"#).is_err());
        let data = br#"{"invitations":[{"id":"Example.org/2026/-/Submission","duedate":999999999999,
          "edit":{"note":{"content":{"title":{"value":"omitted"},"abstract":{}}}}}]}"#;
        let page = invitation.decode(data).unwrap();
        assert_eq!(page.items[0].due_ms, Some(999999999999));
        assert_eq!(page.items[0].summary, "Form fields · abstract, title");
        assert!(!serde_json::to_string(&page).unwrap().contains("omitted"));
    }

    #[test]
    fn forum_displays_visible_decision_and_limits_fields() {
        let data=br#"{"count":2,"notes":[{"id":"abc","forum":"FakeForum","signatures":["private"],
          "invitations":["Fake/-/Decision"],"content":{"decision":{"value":"Synthetic only"}}}]}"#;
        let page=forum().decode(data).unwrap();
        assert!(page.more);
        assert_eq!(page.items[0].title,"Decision");
        assert_eq!(page.items[0].summary,"Synthetic only");
        assert!(!serde_json::to_string(&page).unwrap().contains("private"));
    }

    #[test]
    fn gate_serializes_and_throttles_even_failures() {
        let gate = Gate::default();
        let failure = gate.run(exact(), |_| {
            assert!(gate.run(forum(), |_| panic!("concurrent request")).is_err());
            Err("Timeout")
        });
        assert!(failure.is_err());
        assert!(gate.run(exact(), |_| panic!("early retry")).is_err());
        assert!(gate.run(forum(), fetch).is_ok());
        *gate.0.lock().unwrap() = Some(Instant::now() - Duration::from_secs(4));
        assert_eq!(gate.run(exact(),fetch).unwrap().items[0].title,"Fixture");
    }
}
