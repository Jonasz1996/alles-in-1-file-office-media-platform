//! Inloggen via Authentik (desktop 0.2.4), zoals docs/fase-11/sso-apps.md.
//!
//! De app opent de standaardbrowser op `/api/v1/auth/oidc/start?app=desktop&…&port=<p>` en
//! luistert even (5 min) op `127.0.0.1:<p>` (RFC 8252, loopback). Na het inloggen stuurt het
//! platform de browser naar `http://127.0.0.1:<p>/auth?code=…&state=…`; de app controleert de
//! state en wisselt de code in met haar PKCE-verifier (`POST /api/v1/auth/oidc/app-token`).
//! Het wachtwoord, passkeys en 2FA blijven in de browser.

use anyhow::{bail, Context, Result};
use sha2::{Digest, Sha256};
use std::time::Duration;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpListener;

const WAIT: Duration = Duration::from_secs(300);

/// base64url zonder opvulling (RFC 4648 §5).
pub fn b64url(data: &[u8]) -> String {
    const ABC: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let b = [
            chunk[0],
            *chunk.get(1).unwrap_or(&0),
            *chunk.get(2).unwrap_or(&0),
        ];
        let n = (u32::from(b[0]) << 16) | (u32::from(b[1]) << 8) | u32::from(b[2]);
        let chars = chunk.len() + 1;
        for i in 0..chars {
            out.push(ABC[((n >> (18 - 6 * i)) & 63) as usize] as char);
        }
    }
    out
}

/// S256 (RFC 7636): base64url(sha256(verifier)).
pub fn challenge_of(verifier: &str) -> String {
    b64url(&Sha256::digest(verifier.as_bytes()))
}

fn random_token(bytes: usize) -> Result<String> {
    let mut buf = vec![0u8; bytes];
    getrandom::getrandom(&mut buf).map_err(|e| anyhow::anyhow!("willekeur: {e}"))?;
    Ok(b64url(&buf))
}

/// Een leesbare melding bij de foutcode die het platform na SSO teruggeeft.
pub(crate) fn reason(code: &str) -> String {
    match code {
        "sso_not_linked" => "Er is al een account met dit e-mailadres. Log in met je wachtwoord \
            en koppel Authentik onder Account op het platform."
            .to_owned(),
        "sso_unknown" => {
            "Er is geen account bij dit e-mailadres. Vraag de beheerder om er een te maken."
                .to_owned()
        }
        "sso_disabled" => "Dit account is geblokkeerd.".to_owned(),
        "sso_group" => "Dit account mag niet inloggen via SSO.".to_owned(),
        "sso_expired" | "sso_app" => "Het inloggen duurde te lang. Probeer het opnieuw.".to_owned(),
        other => format!("inloggen via de browser lukte niet ({other})"),
    }
}

/// De parameters `code`, `state` en `error` uit de eerste regel van een HTTP-verzoek
/// (`GET /auth?code=…&state=… HTTP/1.1`), of None als het niet /auth is.
pub fn parse_return(request_line: &str) -> Option<Vec<(String, String)>> {
    let target = request_line.split_whitespace().nth(1)?;
    let (path, query) = target.split_once('?').unwrap_or((target, ""));
    if path != "/auth" {
        return None;
    }
    Some(
        query
            .split('&')
            .filter_map(|p| p.split_once('='))
            .map(|(k, v)| {
                let v = urlencoding::decode(&v.replace('+', " "))
                    .map(|c| c.into_owned())
                    .unwrap_or_default();
                (k.to_owned(), v)
            })
            .collect(),
    )
}

fn open_browser(url: &str) -> Result<()> {
    let mut cmd = if cfg!(target_os = "windows") {
        // rundll32 en niet cmd /c start: de & in het adres zou cmd splitsen
        let mut c = std::process::Command::new("rundll32");
        c.args(["url.dll,FileProtocolHandler", url]);
        c
    } else if cfg!(target_os = "macos") {
        let mut c = std::process::Command::new("open");
        c.arg(url);
        c
    } else {
        let mut c = std::process::Command::new("xdg-open");
        c.arg(url);
        c
    };
    cmd.spawn().context("de browser openen")?;
    Ok(())
}

const PAGE_OK: &str = "<!doctype html><meta charset=utf-8><title>Platform</title>\
<body style=\"font-family:sans-serif;padding:2em\"><h2>Ingelogd</h2>\
<p>Je kunt dit venster sluiten en teruggaan naar de app.</p>";
const PAGE_FAIL: &str = "<!doctype html><meta charset=utf-8><title>Platform</title>\
<body style=\"font-family:sans-serif;padding:2em\"><h2>Inloggen lukte niet</h2>\
<p>Ga terug naar de app en probeer opnieuw.</p>";

/// Inloggen in de browser; geeft (code, verifier) terug om in te wisselen.
pub async fn browser_login(server: &str) -> Result<(String, String)> {
    let verifier = random_token(48)?;
    let state = random_token(24)?;
    let listener = TcpListener::bind("127.0.0.1:0")
        .await
        .context("luisteren op 127.0.0.1")?;
    let port = listener.local_addr()?.port();
    let url = format!(
        "{}/api/v1/auth/oidc/start?app=desktop&challenge={}&state={}&port={}",
        server.trim_end_matches('/'),
        challenge_of(&verifier),
        state,
        port
    );
    open_browser(&url)?;
    let wait = async {
        loop {
            let (mut sock, _) = listener.accept().await?;
            let mut buf = vec![0u8; 8192];
            let n = sock.read(&mut buf).await.unwrap_or(0);
            let text = String::from_utf8_lossy(&buf[..n]).into_owned();
            let line = text.lines().next().unwrap_or("");
            let Some(params) = parse_return(line) else {
                // favicon en dergelijke
                let _ = sock
                    .write_all(
                        b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                    )
                    .await;
                continue;
            };
            let get = |k: &str| params.iter().find(|(n, _)| n == k).map(|(_, v)| v.clone());
            let ok = get("state").as_deref() == Some(state.as_str()) && get("code").is_some();
            let page = if ok { PAGE_OK } else { PAGE_FAIL };
            let head = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                page.len()
            );
            let _ = sock.write_all(head.as_bytes()).await;
            let _ = sock.write_all(page.as_bytes()).await;
            if get("state").as_deref() != Some(state.as_str()) {
                bail!("het antwoord van de browser hoort niet bij deze poging");
            }
            if let Some(e) = get("error") {
                bail!("{}", reason(&e));
            }
            return match get("code") {
                Some(code) => Ok(code),
                None => Err(anyhow::anyhow!("geen code van het platform")),
            };
        }
    };
    let code = tokio::time::timeout(WAIT, wait)
        .await
        .map_err(|_| anyhow::anyhow!("geen antwoord van de browser binnen 5 minuten"))??;
    Ok((code, verifier))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pkce_zoals_rfc_7636() {
        assert_eq!(
            challenge_of("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
        );
        assert_eq!(b64url(b"f"), "Zg");
        assert_eq!(b64url(b"fo"), "Zm8");
        assert_eq!(b64url(b"foo"), "Zm9v");
        assert_eq!(b64url(&[0xfb, 0xff]), "-_8");
        assert_eq!(random_token(48).unwrap().len(), 64);
    }

    #[test]
    fn terugkeer_lezen() {
        let p = parse_return("GET /auth?code=ab%2Bc&state=xyz HTTP/1.1").unwrap();
        assert_eq!(p[0], ("code".to_owned(), "ab+c".to_owned()));
        assert_eq!(p[1], ("state".to_owned(), "xyz".to_owned()));
        assert!(parse_return("GET /favicon.ico HTTP/1.1").is_none());
        let e = parse_return("GET /auth?error=sso_email&state=s HTTP/1.1").unwrap();
        assert_eq!(e[0].1, "sso_email");
    }

    #[test]
    fn meldingen_bij_foutcodes() {
        assert!(reason("sso_not_linked").contains("koppel Authentik"));
        assert_eq!(
            reason("sso_raar"),
            "inloggen via de browser lukte niet (sso_raar)"
        );
    }
}
