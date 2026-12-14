//! De REST-API van het platform (dezelfde als de web-app en de Android-app gebruiken). Het
//! access-token leeft alleen in het geheugen; na een 401 één keer verversen met het
//! refresh-token (dat werkt één keer: het nieuwe gaat meteen naar de instellingen).

use anyhow::{anyhow, bail, Result};
use futures_util::StreamExt;
use reqwest::{Body, Client, Method, Response, StatusCode};
use serde::{Deserialize, Serialize};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};
use tokio::io::AsyncWriteExt;
use tokio::sync::Mutex;

use crate::config;

#[derive(Debug)]
pub struct ApiError {
    #[allow(dead_code)]
    pub status: u16,
    pub code: Option<String>,
    pub message: String,
}

impl std::fmt::Display for ApiError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.message)
    }
}

impl std::error::Error for ApiError {}

#[derive(Clone, Debug, Deserialize)]
pub struct UserOut {
    #[serde(default)]
    pub display_name: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Tokens {
    pub access_token: String,
    pub refresh_token: String,
    pub user: UserOut,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Node {
    pub id: String,
    pub name: String,
    pub kind: String,
    #[serde(default)]
    pub size: u64,
    #[serde(default)]
    pub etag: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Listing {
    pub folder: Node,
    #[serde(default)]
    pub children: Vec<Node>,
}

#[derive(Serialize)]
struct LoginIn<'a> {
    email: &'a str,
    password: &'a str,
    code: Option<&'a str>,
    device: &'a str,
}

pub struct Api {
    http: Client,
    access: Mutex<Option<String>>,
}

fn device() -> String {
    format!("Desktop-app ({})", std::env::consts::OS)
}

async fn error_of(res: Response) -> anyhow::Error {
    let status = res.status().as_u16();
    let body: serde_json::Value = res.json().await.unwrap_or(serde_json::Value::Null);
    let detail = &body["detail"];
    let (code, message) = if detail.is_object() {
        (
            detail["code"].as_str().map(str::to_owned),
            detail["message"].as_str().unwrap_or("").to_owned(),
        )
    } else {
        (None, detail.as_str().unwrap_or("").to_owned())
    };
    let message = if message.is_empty() {
        format!("HTTP {status}")
    } else {
        message
    };
    ApiError {
        status,
        code,
        message,
    }
    .into()
}

impl Api {
    pub fn new() -> Self {
        let http = Client::builder()
            .connect_timeout(Duration::from_secs(15))
            .user_agent(concat!("platform-desktop/", env!("CARGO_PKG_VERSION")))
            .build()
            .expect("http-client");
        Api {
            http,
            access: Mutex::new(None),
        }
    }

    fn base() -> Result<String> {
        config::load()
            .server
            .map(|s| s.trim_end_matches('/').to_owned())
            .ok_or_else(|| {
                anyhow!(crate::taal::t(
                    "Geen platform gekozen",
                    "No platform chosen"
                ))
            })
    }

    pub async fn info(&self, base: &str) -> Result<()> {
        let res = self
            .http
            .get(format!("{}/api/v1/info", base.trim_end_matches('/')))
            .send()
            .await?;
        if !res.status().is_success() {
            bail!(
                "{} (HTTP {})",
                crate::taal::t("Geen platform op dit adres", "No platform at this address"),
                res.status().as_u16()
            );
        }
        Ok(())
    }

    /// De versie van elke app op het platform (zonder login), voor de update-check.
    pub async fn versions(&self) -> Result<std::collections::HashMap<String, String>> {
        let res = self
            .http
            .get(format!(
                "{}/api/v1/apps/versions?kanaal={}",
                Self::base()?,
                crate::config::load().channel()
            ))
            .timeout(Duration::from_secs(30))
            .send()
            .await?;
        if !res.status().is_success() {
            return Err(error_of(res).await);
        }
        Ok(res.json().await?)
    }

    /// De sha256 van de gebouwde apps (`GET /api/v1/apps/sha256`, zonder login).
    pub async fn sums(&self) -> Result<std::collections::HashMap<String, String>> {
        let res = self
            .http
            .get(format!(
                "{}/api/v1/apps/sha256?kanaal={}",
                Self::base()?,
                crate::config::load().channel()
            ))
            .timeout(Duration::from_secs(120))
            .send()
            .await?;
        if !res.status().is_success() {
            return Err(error_of(res).await);
        }
        Ok(res.json().await?)
    }

    pub async fn login(&self, email: &str, password: &str, code: Option<&str>) -> Result<String> {
        let dev = device();
        let res = self
            .http
            .post(format!("{}/api/v1/auth/login", Self::base()?))
            .json(&LoginIn {
                email,
                password,
                code,
                device: &dev,
            })
            .send()
            .await?;
        if !res.status().is_success() {
            return Err(error_of(res).await);
        }
        let t: Tokens = res.json().await?;
        self.keep(&t)?;
        Ok(t.user.display_name)
    }

    /// Staat inloggen via Authentik aan? Het label voor de knop, of None.
    pub async fn oidc(&self) -> Result<Option<String>> {
        #[derive(Deserialize)]
        struct Status {
            enabled: bool,
            #[serde(default)]
            label: String,
        }
        let res = self
            .http
            .get(format!("{}/api/v1/auth/oidc", Self::base()?))
            .send()
            .await?;
        if !res.status().is_success() {
            return Ok(None);
        }
        let s: Status = res.json().await?;
        Ok(s.enabled.then_some(s.label))
    }

    /// De eenmalige app-code van de browser inwisselen (SSO, desktop 0.2.4).
    pub async fn sso_token(&self, code: &str, verifier: &str) -> Result<String> {
        let dev = device();
        let res = self
            .http
            .post(format!("{}/api/v1/auth/oidc/app-token", Self::base()?))
            .json(&serde_json::json!({"code": code, "verifier": verifier, "device": dev}))
            .send()
            .await?;
        if !res.status().is_success() {
            return Err(error_of(res).await);
        }
        let t: Tokens = res.json().await?;
        self.keep(&t)?;
        Ok(t.user.display_name)
    }

    fn keep(&self, t: &Tokens) -> Result<()> {
        config::update(|c| {
            c.refresh_token = Some(t.refresh_token.clone());
            c.user = Some(t.user.display_name.clone());
        })?;
        if let Ok(mut a) = self.access.try_lock() {
            *a = Some(t.access_token.clone());
        }
        Ok(())
    }

    pub async fn logout(&self) -> Result<()> {
        let cfg = config::load();
        if let (Some(server), Some(rt)) = (cfg.server.clone(), cfg.refresh_token.clone()) {
            let _ = self
                .http
                .post(format!(
                    "{}/api/v1/auth/logout",
                    server.trim_end_matches('/')
                ))
                .json(&serde_json::json!({ "refresh_token": rt }))
                .send()
                .await;
        }
        config::update(|c| {
            c.refresh_token = None;
            c.user = None;
        })?;
        *self.access.lock().await = None;
        Ok(())
    }

    /// Nieuwe tokens; `old`: het access-token waarmee het verzoek mislukte (heeft een ander
    /// intussen al ververst, dan niet nog eens).
    async fn refresh(&self, old: Option<String>) -> Result<()> {
        let mut access = self.access.lock().await;
        if access.is_some() && *access != old {
            return Ok(());
        }
        let rt = config::load()
            .refresh_token
            .ok_or_else(|| anyhow!(crate::taal::t("Niet ingelogd", "Not signed in")))?;
        let res = self
            .http
            .post(format!("{}/api/v1/auth/refresh", Self::base()?))
            .json(&serde_json::json!({ "refresh_token": rt }))
            .send()
            .await?;
        if res.status() == StatusCode::UNAUTHORIZED || res.status() == StatusCode::FORBIDDEN {
            config::update(|c| c.refresh_token = None)?;
            return Err(error_of(res).await);
        }
        if !res.status().is_success() {
            return Err(error_of(res).await);
        }
        let t: Tokens = res.json().await?;
        config::update(|c| c.refresh_token = Some(t.refresh_token.clone()))?;
        *access = Some(t.access_token);
        Ok(())
    }

    /// Een verzoek met het token. `body`: maakt de body (opnieuw, voor de tweede poging).
    async fn call<F>(&self, method: Method, path: &str, body: F) -> Result<Response>
    where
        F: Fn() -> Option<Body>,
    {
        let url = format!("{}{}", Self::base()?, path);
        for attempt in 0..2 {
            let token = self.access.lock().await.clone();
            if token.is_none() || attempt == 1 {
                self.refresh(token.clone()).await?;
            }
            let token = self.access.lock().await.clone();
            let mut req = self.http.request(method.clone(), &url);
            if let Some(t) = &token {
                req = req.bearer_auth(t);
            }
            if let Some(b) = body() {
                req = req.body(b);
            }
            let res = req.send().await?;
            if res.status() == StatusCode::UNAUTHORIZED && attempt == 0 {
                continue;
            }
            if !res.status().is_success() {
                return Err(error_of(res).await);
            }
            return Ok(res);
        }
        bail!(crate::taal::t("Niet ingelogd", "Not signed in"))
    }

    pub async fn root(&self) -> Result<Listing> {
        Ok(self
            .call(Method::GET, "/api/v1/files/root", || None)
            .await?
            .json()
            .await?)
    }

    pub async fn children(&self, id: &str) -> Result<Vec<Node>> {
        let l: Listing = self
            .call(Method::GET, &format!("/api/v1/files/{id}/children"), || {
                None
            })
            .await?
            .json()
            .await?;
        Ok(l.children)
    }

    /// De map `name` in `parent` (bestaat hij al, dan die).
    pub async fn folder(&self, parent: &str, name: &str) -> Result<Node> {
        if let Some(n) = self
            .children(parent)
            .await?
            .into_iter()
            .find(|n| n.kind == "dir" && n.name == name)
        {
            return Ok(n);
        }
        let body = serde_json::to_vec(&serde_json::json!({ "name": name }))?;
        let res = self
            .http_json(
                Method::POST,
                &format!("/api/v1/files/{parent}/folders"),
                body,
            )
            .await;
        match res {
            Ok(r) => Ok(r.json().await?),
            Err(e) => {
                if e.downcast_ref::<ApiError>().and_then(|a| a.code.as_deref())
                    == Some("name_taken")
                {
                    self.children(parent)
                        .await?
                        .into_iter()
                        .find(|n| n.kind == "dir" && n.name == name)
                        .ok_or(e)
                } else {
                    Err(e)
                }
            }
        }
    }

    async fn http_json(&self, method: Method, path: &str, body: Vec<u8>) -> Result<Response> {
        // Content-Type zetten kan niet via Body; daarom hier een eigen pad met de header
        let url = format!("{}{}", Self::base()?, path);
        for attempt in 0..2 {
            let token = self.access.lock().await.clone();
            if token.is_none() || attempt == 1 {
                self.refresh(token.clone()).await?;
            }
            let token = self.access.lock().await.clone().unwrap_or_default();
            let res = self
                .http
                .request(method.clone(), &url)
                .bearer_auth(token)
                .header("Content-Type", "application/json")
                .body(body.clone())
                .send()
                .await?;
            if res.status() == StatusCode::UNAUTHORIZED && attempt == 0 {
                continue;
            }
            if !res.status().is_success() {
                return Err(error_of(res).await);
            }
            return Ok(res);
        }
        bail!(crate::taal::t("Niet ingelogd", "Not signed in"))
    }

    /// Een bestand van deze computer uploaden in map `folder` als `name`.
    pub async fn upload(
        &self,
        folder: &str,
        name: &str,
        file: &Path,
        conflict: &str,
        mtime_ms: Option<u64>,
    ) -> Result<Node> {
        let mut path = format!(
            "/api/v1/files/{folder}/upload?name={}&conflict={conflict}",
            urlencoding::encode(name)
        );
        if let Some(m) = mtime_ms {
            path.push_str(&format!("&mtime={m}"));
        }
        let file = file.to_owned();
        let limit = config::load().limit_kbps * 1024;
        // De body wordt per poging opnieuw geopend (een stream kan maar één keer)
        let open = || -> Option<Body> {
            let f = std::fs::File::open(&file).ok()?;
            started(f.metadata().map(|m| m.len()).unwrap_or(0));
            let stream = tokio_util::io::ReaderStream::new(tokio::fs::File::from_std(f));
            // Elk stuk telt mee voor de voortgang (0.2.13); met een grens (0.2.7) daarna even
            // wachten als het te snel gaat
            let counted = futures_util::stream::unfold(
                (stream, Instant::now(), 0u64),
                move |(mut stream, start, sent)| async move {
                    let chunk = stream.next().await?;
                    let sent = sent + chunk.as_ref().map(|c| c.len() as u64).unwrap_or(0);
                    DONE.store(sent, Ordering::Relaxed);
                    if limit > 0 {
                        tokio::time::sleep(pace(sent, start.elapsed(), limit)).await;
                    }
                    Some((chunk, (stream, start, sent)))
                },
            );
            Some(Body::wrap_stream(counted))
        };
        Ok(self.call(Method::PUT, &path, open).await?.json().await?)
    }

    /// De inhoud van een bestand van het platform naar `target` (eerst naar een tijdelijk
    /// bestand ernaast, dan in één keer op zijn plaats).
    pub async fn download(&self, id: &str, target: &Path) -> Result<()> {
        self.download_path(&format!("/api/v1/files/{id}/content"), target)
            .await
    }

    /// Een GET met login naar `target` (zoals download), bv. een app van /api/v1/apps/file/.
    pub async fn download_path(&self, path: &str, target: &Path) -> Result<()> {
        let res = self.call(Method::GET, path, || None).await?;
        let tmp = target.with_file_name(format!(
            ".{}.platform-tmp",
            target
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("download")
        ));
        let mut out = tokio::fs::File::create(&tmp).await?;
        started(res.content_length().unwrap_or(0));
        let mut stream = res.bytes_stream();
        let limit = config::load().limit_kbps * 1024;
        let start = Instant::now();
        let mut got = 0u64;
        while let Some(chunk) = stream.next().await {
            let chunk = chunk?;
            got += chunk.len() as u64;
            DONE.store(got, Ordering::Relaxed);
            out.write_all(&chunk).await?;
            if limit > 0 {
                tokio::time::sleep(pace(got, start.elapsed(), limit)).await;
            }
        }
        out.flush().await?;
        drop(out);
        tokio::fs::rename(&tmp, target).await?;
        Ok(())
    }

    /// De inhoud van een bestand als stroom (virtuele bestanden op Windows, 0.4.0).
    #[cfg_attr(not(windows), allow(dead_code))]
    pub async fn content(&self, id: &str) -> Result<Response> {
        self.call(Method::GET, &format!("/api/v1/files/{id}/content"), || None)
            .await
    }

    /// Naar de prullenbak van het platform (terug te zetten).
    pub async fn trash(&self, id: &str) -> Result<()> {
        self.call(Method::DELETE, &format!("/api/v1/files/{id}"), || None)
            .await?;
        Ok(())
    }
}

// Voortgang van het bestand dat nu over en weer gaat (0.2.13): één tegelijk (de ronde loopt na
// elkaar), het venster leest het via status
static DONE: AtomicU64 = AtomicU64::new(0);
static TOTAL: AtomicU64 = AtomicU64::new(0);

fn started(total: u64) {
    TOTAL.store(total, Ordering::Relaxed);
    DONE.store(0, Ordering::Relaxed);
}

/// (gedaan, totaal) in bytes; (0, 0) als er niets loopt
pub fn transfer() -> (u64, u64) {
    (DONE.load(Ordering::Relaxed), TOTAL.load(Ordering::Relaxed))
}

/// Na de ronde: niets meer om te tonen
pub fn transfer_done() {
    started(0);
}

/// Hoe ver, in procent (puur, getest hieronder); onbekende grootte: None
pub fn percent(done: u64, total: u64) -> Option<u8> {
    (total > 0).then(|| (done.min(total) as u128 * 100 / total as u128) as u8)
}

/// Hoe lang wachten zodat `bytes` na `elapsed` niet sneller ging dan `limit` bytes/s (0.2.7).
/// Puur: getest hieronder. Zonder grens (0) nooit.
pub fn pace(bytes: u64, elapsed: Duration, limit: u64) -> Duration {
    if limit == 0 {
        return Duration::ZERO;
    }
    let should = Duration::from_secs_f64(bytes as f64 / limit as f64);
    should.saturating_sub(elapsed)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tempo_met_een_grens() {
        let s = Duration::from_secs;
        assert_eq!(pace(1_000_000, s(0), 0), Duration::ZERO);
        // 1 MB aan 100 KB/s duurt 10 s: na 4 s nog 6 s wachten
        let w = pace(1_024_000, s(4), 102_400);
        assert!((w.as_secs_f64() - 6.0).abs() < 0.001, "{w:?}");
        // Al trager dan de grens: niet wachten
        assert_eq!(pace(100, s(10), 102_400), Duration::ZERO);
        assert_eq!(percent(0, 0), None);
        assert_eq!(percent(50, 200), Some(25));
        assert_eq!(percent(300, 200), Some(100));
        assert_eq!(percent(u64::MAX / 200, u64::MAX / 100), Some(50));
    }

    // De JSON komt van de modellen van de server (apps/android/tools/contract_fixtures.py);
    // api/tests/test_app_contract.py controleert dat de server ze nog zo geeft
    #[test]
    fn inloggen_lezen() {
        let t: Tokens = serde_json::from_str(include_str!("../contract/tokens.json")).unwrap();
        assert_eq!(t.access_token, "a.b.c");
        assert_eq!(t.user.display_name, "Test");
    }

    #[test]
    fn map_lezen() {
        let l: Listing = serde_json::from_str(include_str!("../contract/listing.json")).unwrap();
        assert_eq!(l.folder.name, "Thuis");
        assert_eq!(l.children.len(), 2);
        assert_eq!(l.children[0].kind, "dir");
        assert_eq!(l.children[1].size, 12);
        assert_eq!(l.children[1].etag, "e4");
    }
}
