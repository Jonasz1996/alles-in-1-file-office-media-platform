//! De update-check (desktop-app 0.2). Het platform weet welke versie van elke app het heeft
//! (`GET /api/v1/apps/versions`, zonder login: de versie komt uit het label van de asset in de
//! GitHub-release `clients`). Is die nieuwer dan deze app, dan vraagt de app of ze moet bijwerken:
//!
//! - **Windows:** het installatieprogramma (.exe) van het platform downloaden en starten; de app
//!   sluit, het installatieprogramma zet de nieuwe versie over de oude (per gebruiker, zonder
//!   beheerdersrechten) en start haar weer.
//! - **Linux (.deb) en macOS (.dmg):** het pakket downloaden en openen met het systeem
//!   (Software-installatie, of de schijfkopie in Finder); installeren vraagt daar zelf.
//! - **Niet ingelogd** voor het synchroniseren (downloaden vraagt een login): het venster gaat
//!   naar de pagina `/apps` van het platform, waar je ingelogd bent.
//!
//! Voor het installeren controleert de app de sha256 van de download tegen die van het platform
//! (`GET /api/v1/apps/sha256`, 0.2.1); klopt ze niet, dan gaat het bestand weg en zegt de app
//! het. Een ouder platform zonder die route: geen controle.
//!
//! Een minuut na de start en daarna elke 6 uur; per versie één keer vragen (Later = tot de
//! volgende start). Met de hand: "Op updates controleren" in het systeemvak of de instellingen.

use anyhow::{anyhow, Result};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::time::Duration;
use tauri::{AppHandle, Url};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};

use crate::{config, Shared};

pub const CURRENT: &str = env!("CARGO_PKG_VERSION");

/// De id van deze app op /apps en de naam van haar bestand.
pub fn this_app() -> Option<(&'static str, &'static str)> {
    if cfg!(target_os = "windows") {
        Some(("windows", "platform-windows.exe"))
    } else if cfg!(target_os = "macos") {
        Some(("macos", "platform-macos.dmg"))
    } else if cfg!(all(target_os = "linux", target_arch = "aarch64")) {
        Some(("linuxarm", "platform-linux-arm64.deb"))
    } else if cfg!(target_os = "linux") {
        Some(("linux", "platform-linux.deb"))
    } else {
        None
    }
}

/// "0.10.1" > "0.9.3": per deel als getal; wat geen getal is (bv. "-rc1"), telt als 0.
pub fn newer(latest: &str, current: &str) -> bool {
    fn parts(v: &str) -> Vec<u64> {
        v.trim_start_matches('v')
            .split(['.', '-', '+'])
            .take(3)
            .map(|p| p.parse().unwrap_or(0))
            .collect()
    }
    let (a, b) = (parts(latest), parts(current));
    for i in 0..3 {
        let (x, y) = (
            a.get(i).copied().unwrap_or(0),
            b.get(i).copied().unwrap_or(0),
        );
        if x != y {
            return x > y;
        }
    }
    false
}

#[derive(Clone, Serialize)]
pub struct Check {
    pub current: String,
    pub latest: Option<String>,
    pub newer: bool,
}

pub async fn check(app: &Shared) -> Result<Check> {
    let (id, _) = this_app().ok_or_else(|| {
        anyhow!(crate::taal::t(
            "Geen update voor dit systeem",
            "No update for this system"
        ))
    })?;
    let versions = app.api.versions().await?;
    let latest = versions.get(id).cloned();
    let newer = latest.as_deref().is_some_and(|l| newer(l, CURRENT));
    Ok(Check {
        current: CURRENT.to_owned(),
        latest,
        newer,
    })
}

/// Vragen of de app moet bijwerken (`quiet`: niets zeggen als er niets nieuws is).
pub async fn ask(handle: AppHandle, app: Shared, quiet: bool) {
    let found = match check(&app).await {
        Ok(c) => c,
        Err(e) => {
            crate::log::line(&format!("update-check mislukte: {e:#}"));
            if !quiet {
                handle
                    .dialog()
                    .message(if crate::taal::en() {
                        format!("Could not check for an update: {e}")
                    } else {
                        format!("Kon niet nakijken of er een update is: {e}")
                    })
                    .title("Platform")
                    .kind(MessageDialogKind::Warning)
                    .show(|_| {});
            }
            return;
        }
    };
    let latest = match (&found.latest, found.newer) {
        (Some(l), true) => l.clone(),
        _ => {
            if !quiet {
                handle
                    .dialog()
                    .message(if crate::taal::en() {
                        format!("You have the latest version ({CURRENT}).")
                    } else {
                        format!("Je hebt de nieuwste versie ({CURRENT}).")
                    })
                    .title("Platform")
                    .kind(MessageDialogKind::Info)
                    .show(|_| {});
            }
            return;
        }
    };
    {
        let mut asked = app.update_asked.lock().await;
        if quiet && asked.as_deref() == Some(latest.as_str()) {
            return;
        }
        *asked = Some(latest.clone());
    }
    let h = handle.clone();
    handle
        .dialog()
        .message(if crate::taal::en() {
            format!("Version {latest} of Platform is available (you have {CURRENT}). Update now?")
        } else {
            format!("Versie {latest} van Platform is er (je hebt {CURRENT}). Nu bijwerken?")
        })
        .title("Update")
        .kind(MessageDialogKind::Info)
        .buttons(MessageDialogButtons::OkCancelCustom(
            crate::taal::t("Bijwerken", "Update").into(),
            crate::taal::t("Later", "Later").into(),
        ))
        .show(move |yes| {
            if yes {
                tauri::async_runtime::spawn(async move {
                    if let Err(e) = install(&h, &app).await {
                        crate::log::line(&format!("bijwerken mislukte: {e:#}"));
                        h.dialog()
                            .message(if crate::taal::en() {
                                format!("Updating failed: {e}")
                            } else {
                                format!("Bijwerken mislukte: {e}")
                            })
                            .title("Update")
                            .kind(MessageDialogKind::Error)
                            .show(|_| {});
                    }
                });
            }
        });
}

async fn install(handle: &AppHandle, app: &Shared) -> Result<()> {
    let (id, name) = this_app().ok_or_else(|| {
        anyhow!(crate::taal::t(
            "Geen update voor dit systeem",
            "No update for this system"
        ))
    })?;
    if config::load().refresh_token.is_none() {
        // Zonder login voor het synchroniseren: de downloadpagina in het venster
        let server = config::load().server.ok_or_else(|| {
            anyhow!(crate::taal::t(
                "Geen platform gekozen",
                "No platform chosen"
            ))
        })?;
        let url = Url::parse(&format!("{}/apps", server.trim_end_matches('/')))?;
        if let Some(w) = crate::show(handle) {
            w.navigate(url)?;
        }
        return Ok(());
    }
    let dir = std::env::temp_dir().join("platform-update");
    tokio::fs::create_dir_all(&dir).await?;
    let target = dir.join(name);
    // De som vóór de download vragen: zo hoort ze bij dezelfde versie als het bestand
    let expected = app.api.sums().await.ok().and_then(|s| s.get(id).cloned());
    app.api
        .download_path(
            &format!(
                "/api/v1/apps/file/{name}?kanaal={}",
                config::load().channel()
            ),
            &target,
        )
        .await?;
    if let Some(want) = expected {
        let got = sha256_file(&target).await?;
        if !same_sum(&got, &want) {
            let _ = tokio::fs::remove_file(&target).await;
            return Err(anyhow!(
                "de download klopt niet (sha256 {got}, het platform zegt {want}); probeer het opnieuw"
            ));
        }
    }
    // De handtekening (0.4.2): met een sleutel in deze build moet ze er zijn en kloppen
    if let Some(key) = crate::signature::pubkey() {
        if let Err(e) = check_signature(app, key, name, &target).await {
            let _ = tokio::fs::remove_file(&target).await;
            crate::log::line(&format!("update geweigerd: {e:#}"));
            return Err(anyhow!(
                "de update is niet geïnstalleerd: {e}. Download de app zelf van /apps als dit blijft"
            ));
        }
    } else {
        crate::log::line("update zonder handtekeningcontrole: deze build heeft geen sleutel");
    }
    open(&target)?;
    if cfg!(target_os = "windows") {
        // Het installatieprogramma vervangt de bestanden van de app: eerst weg
        tokio::time::sleep(Duration::from_millis(500)).await;
        handle.exit(0);
    }
    Ok(())
}

/// `<naam>.sig` van het platform halen en de download ermee nakijken (minisign).
async fn check_signature(
    app: &Shared,
    key: &str,
    name: &str,
    target: &std::path::Path,
) -> Result<()> {
    let sig_path = target.with_file_name(format!("{name}.sig"));
    app.api
        .download_path(
            &format!(
                "/api/v1/apps/file/{name}.sig?kanaal={}",
                config::load().channel()
            ),
            &sig_path,
        )
        .await
        .map_err(|e| anyhow!("geen handtekening op het platform ({e})"))?;
    let sig = tokio::fs::read_to_string(&sig_path).await?;
    let _ = tokio::fs::remove_file(&sig_path).await;
    let data = tokio::fs::read(target).await?;
    let key = key.to_owned();
    tokio::task::spawn_blocking(move || crate::signature::verify(&key, &sig, &data)).await?
}

/// De sha256 van een bestand, als hex (klein).
async fn sha256_file(path: &std::path::Path) -> Result<String> {
    let path = path.to_owned();
    tokio::task::spawn_blocking(move || -> Result<String> {
        use std::io::Read;
        let mut file = std::fs::File::open(&path)?;
        let mut hasher = Sha256::new();
        let mut buf = vec![0u8; 1 << 20];
        loop {
            let n = file.read(&mut buf)?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
        }
        Ok(hex(&hasher.finalize()))
    })
    .await?
}

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// Twee sommen gelijk, los van hoofdletters en spaties.
pub fn same_sum(a: &str, b: &str) -> bool {
    a.trim().eq_ignore_ascii_case(b.trim())
}

/// Een bestand openen zoals een dubbelklik (het .exe start; .deb en .dmg openen met het systeem).
fn open(path: &std::path::Path) -> Result<()> {
    let mut cmd = if cfg!(target_os = "windows") {
        std::process::Command::new(path)
    } else if cfg!(target_os = "macos") {
        let mut c = std::process::Command::new("open");
        c.arg(path);
        c
    } else {
        let mut c = std::process::Command::new("xdg-open");
        c.arg(path);
        c
    };
    cmd.spawn()?;
    Ok(())
}

/// Een minuut na de start, daarna elke 6 uur.
pub async fn auto(handle: AppHandle, app: Shared) {
    tokio::time::sleep(Duration::from_secs(60)).await;
    loop {
        if config::load().server.is_some() {
            ask(handle.clone(), app.clone(), true).await;
        }
        tokio::time::sleep(Duration::from_secs(6 * 3600)).await;
    }
}

#[cfg(test)]
mod tests {
    use super::{hex, newer, same_sum, sha256_file};

    #[test]
    fn versies_vergelijken() {
        assert!(newer("0.2.0", "0.1.0"));
        assert!(newer("0.10.0", "0.9.9"));
        assert!(newer("v1.0.0", "0.9.0"));
        assert!(!newer("0.2.0", "0.2.0"));
        assert!(!newer("0.1.9", "0.2.0"));
        assert!(!newer("0.2.0-rc1", "0.2.0"));
    }

    #[test]
    fn sommen_vergelijken() {
        assert!(same_sum("ABcd12", "abcd12 "));
        assert!(!same_sum("abcd12", "abcd13"));
        assert_eq!(hex(&[0x00, 0xff, 0x1a]), "00ff1a");
    }

    #[tokio::test]
    async fn som_van_een_bestand() {
        let path = std::env::temp_dir().join("platform-update-test-som.bin");
        tokio::fs::write(&path, b"abc").await.unwrap();
        let got = sha256_file(&path).await.unwrap();
        let _ = tokio::fs::remove_file(&path).await;
        // sha256("abc"), de bekende testvector
        assert_eq!(
            got,
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }
}
