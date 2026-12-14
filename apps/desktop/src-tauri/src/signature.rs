//! De handtekening van een update (0.4.2): minisign, zoals de updater van Tauri.
//!
//! De workflow ondertekent elk installatiebestand met de geheime sleutel uit de geheimen van het
//! repo (`TAURI_SIGNING_PRIVATE_KEY`, `npx @tauri-apps/cli signer sign`) en zet `<bestand>.sig`
//! ernaast in de release. De publieke sleutel zit in de app zelf: bij het bouwen uit de variabele
//! `PLATFORM_UPDATE_PUBKEY` van het repo (`option_env!`). Een update met een ontbrekende of
//! verkeerde handtekening installeert de app dan niet: ook wie het platform of de release kan
//! aanpassen, krijgt zo geen eigen programma op je computer.
//!
//! Een build zonder sleutel (bv. een eigen build) kijkt alleen de sha256 na, zoals voor 0.4.2.

use anyhow::{anyhow, Context, Result};
use base64::Engine;
use minisign_verify::{PublicKey, Signature};

/// De publieke sleutel van deze build (base64 van het .pub-bestand van `tauri signer generate`).
pub fn pubkey() -> Option<&'static str> {
    option_env!("PLATFORM_UPDATE_PUBKEY")
        .map(str::trim)
        .filter(|k| !k.is_empty())
}

fn text(b64: &str) -> Result<String> {
    let raw = base64::engine::general_purpose::STANDARD
        .decode(b64.trim())
        .context("geen geldige base64")?;
    String::from_utf8(raw).context("geen tekst")
}

/// Klopt de handtekening (`.sig` zoals Tauri: base64 van de minisign-handtekening) van `data`
/// met deze publieke sleutel (base64 van het minisign-.pub-bestand)?
pub fn verify(pubkey_b64: &str, sig_b64: &str, data: &[u8]) -> Result<()> {
    let key = PublicKey::decode(&text(pubkey_b64)?)
        .map_err(|e| anyhow!("de sleutel van de app is ongeldig: {e}"))?;
    let sig = Signature::decode(&text(sig_b64)?)
        .map_err(|e| anyhow!("de handtekening is ongeldig: {e}"))?;
    key.verify(data, &sig, false)
        .map_err(|_| anyhow!("de handtekening klopt niet"))
}

#[cfg(test)]
mod tests {
    use super::*;

    // Een sleutel alleen voor deze test (`tauri signer generate`); de geheime sleutel is weg
    const PUB: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IDI5MjVFRjMyNzJDNEUyMzIKUldReTRzUnlNdThsS2VkWi9nL0ROZzNrNFF3anFGYU15Rmk2T0xSVmVrbzJoVE1NN2NVTFNYbCsK";
    const SIG: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IHNpZ25hdHVyZSBmcm9tIHRhdXJpIHNlY3JldCBrZXkKUlVReTRzUnlNdThsS1o4MEVpSEViTlk0aXU5dHRBekx6RDQ3RzRhWWZSSFQ2Sk9teldXWWJBZEFYSm1xVUFxS1F0Q01TWmczOGZ2Rm1ZbmhENVk5Zk5RU3JRMlNpdnRWb1FFPQp0cnVzdGVkIGNvbW1lbnQ6IHRpbWVzdGFtcDoxNzk3MjA3MDg1CWZpbGU6ZGF0YS5iaW4KMk5sU2JEZVhpdEp2S3NldElBcnV0TEpqSjNGOW41cHlDbTVEZDNEQkwyazA1bGdQQ3FIMDNUWG04TmNnWUtMbDgwck5vQVhmMGo4Q1JhWGNXckxnQ0E9PQo=";
    const DATA: &[u8] = b"platform-update-test\n";

    #[test]
    fn goede_handtekening() {
        verify(PUB, SIG, DATA).unwrap();
    }

    #[test]
    fn andere_inhoud_of_rommel_wordt_geweigerd() {
        assert!(verify(PUB, SIG, b"iets anders\n").is_err());
        assert!(verify(PUB, "rommel", DATA).is_err());
        assert!(verify("rommel", SIG, DATA).is_err());
    }
}
