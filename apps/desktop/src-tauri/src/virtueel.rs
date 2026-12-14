//! Virtuele bestanden (0.4.0): een map die alles van het platform toont zonder het te downloaden,
//! zoals OneDrive "bestanden op aanvraag". Alleen op Windows, met de Cloud Files API (crate
//! cloud-filter). Een aparte keuze naast de gewone sync, in een eigen map (standaard
//! %USERPROFILE%\\Platform):
//!
//! - Verkenner toont elk bestand met een wolkje; openen haalt het binnen (vinkje). "Altijd op dit
//!   apparaat houden" en "Ruimte vrijmaken" werken zoals bij OneDrive.
//! - Een map vraagt zijn inhoud pas aan het platform als je hem opent; elke ronde van de sync
//!   komen nieuwe bestanden van het platform erbij in de mappen die al open waren.
//! - Alleen lezen in deze eerste versie: verwijderen en hernoemen weigert Windows (de filter
//!   keurt het niet goed), en wat je er zelf in zet, gaat niet naar het platform. Daarvoor is de
//!   gewone sync.
//!
//! Het pure deel (namen, stukken) staat hieronder en is overal getest; het Windows-deel in `win`.

use std::path::{Path, PathBuf};

/// De standaardmap: <home>\\Platform.
pub fn default_folder() -> PathBuf {
    dirs::home_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join("Platform")
}

#[cfg_attr(not(windows), allow(dead_code))]
/// Mag deze naam als bestand op Windows? (geen \\ / : * ? " < > |, geen . of .. of leeg, geen
/// spatie of punt op het eind, geen gereserveerde naam als CON of LPT1)
pub fn windows_name_ok(name: &str) -> bool {
    if name.is_empty() || name == "." || name == ".." || name.ends_with(['.', ' ']) {
        return false;
    }
    if name.chars().any(|c| {
        (c as u32) < 32 || matches!(c, '\\' | '/' | ':' | '*' | '?' | '"' | '<' | '>' | '|')
    }) {
        return false;
    }
    let stem = name.split('.').next().unwrap_or("").to_ascii_uppercase();
    let reserved = ["CON", "PRN", "AUX", "NUL"];
    if reserved.contains(&stem.as_str()) {
        return false;
    }
    if (stem.starts_with("COM") || stem.starts_with("LPT"))
        && stem.len() == 4
        && stem.as_bytes()[3].is_ascii_digit()
    {
        return false;
    }
    true
}

#[cfg_attr(not(windows), allow(dead_code))]
/// Hoeveel van een buffer nu naar Windows mag: een veelvoud van 4096 bytes, of alles als het
/// het einde van het bestand is (de Cloud Files API eist dat).
pub fn ready_len(buffered: usize, at_end: bool) -> usize {
    if at_end {
        buffered
    } else {
        buffered / 4096 * 4096
    }
}

/// Mag de virtuele map hier? Niet in, boven of gelijk aan een map die al synchroniseert.
pub fn folder_ok(folder: &Path, synced: &[&Path]) -> bool {
    !crate::config::overlaps(folder, synced)
}

#[cfg(windows)]
pub use win::{refresh, start, stop};

/// Op andere systemen bestaat dit niet.
#[cfg(not(windows))]
pub fn start(_app: crate::Shared, _folder: PathBuf) -> anyhow::Result<()> {
    anyhow::bail!(crate::taal::t(
        "Virtuele bestanden kunnen alleen op Windows",
        "Virtual files only work on Windows"
    ))
}

#[cfg(not(windows))]
pub fn stop() {}

#[cfg(not(windows))]
pub async fn refresh(_app: &crate::Shared) {}

#[cfg(windows)]
mod win {
    use super::{ready_len, windows_name_ok};
    use crate::{log, Shared};
    use anyhow::{anyhow, Context, Result};
    use cloud_filter::{
        error::{CResult, CloudErrorKind},
        filter::{info, ticket, Request, SyncFilter},
        metadata::Metadata,
        placeholder_file::PlaceholderFile,
        root::{
            HydrationType, PopulationType, SecurityId, Session, SyncRootIdBuilder, SyncRootInfo,
        },
        utility::WriteAt,
    };
    use futures_util::StreamExt;
    use nt_time::FileTime;
    use std::collections::HashMap;
    use std::path::{Path, PathBuf};
    use std::sync::{mpsc, Mutex, OnceLock};

    /// De mappen die Windows al vulde: pad → id op het platform (voor refresh).
    fn known() -> &'static Mutex<HashMap<PathBuf, String>> {
        static K: OnceLock<Mutex<HashMap<PathBuf, String>>> = OnceLock::new();
        K.get_or_init(|| Mutex::new(HashMap::new()))
    }

    /// De draad die de verbinding met Windows openhoudt; een bericht sluit hem.
    fn running() -> &'static Mutex<Option<mpsc::Sender<()>>> {
        static R: OnceLock<Mutex<Option<mpsc::Sender<()>>>> = OnceLock::new();
        R.get_or_init(|| Mutex::new(None))
    }

    struct Filter {
        app: Shared,
        rt: tokio::runtime::Handle,
        root: PathBuf,
        root_id: String,
    }

    fn placeholder(n: &crate::api::Node) -> PlaceholderFile {
        let now = FileTime::now();
        let p = PlaceholderFile::new(&n.name)
            .mark_in_sync()
            .blob(n.id.as_bytes().to_vec());
        if n.kind == "dir" {
            p.metadata(Metadata::directory().created(now).written(now).size(0))
        } else {
            p.has_no_children()
                .metadata(Metadata::file().created(now).written(now).size(n.size))
        }
    }

    impl Filter {
        fn id_of(&self, request: &Request) -> String {
            let blob = request.file_blob();
            if blob.is_empty() {
                self.root_id.clone()
            } else {
                String::from_utf8_lossy(blob).into_owned()
            }
        }
    }

    impl SyncFilter for Filter {
        fn fetch_placeholders(
            &self,
            request: Request,
            ticket: ticket::FetchPlaceholders,
            _info: info::FetchPlaceholders,
        ) -> CResult<()> {
            let dir = request.path();
            let id = if dir == self.root {
                self.root_id.clone()
            } else {
                self.id_of(&request)
            };
            let nodes = self.rt.block_on(self.app.api.children(&id)).map_err(|e| {
                log::line(&format!("virtueel: {}: {e:#}", dir.display()));
                CloudErrorKind::NetworkUnavailable
            })?;
            if let Ok(mut k) = known().lock() {
                k.insert(dir.clone(), id);
            }
            let mut list: Vec<PlaceholderFile> = nodes
                .iter()
                .filter(|n| windows_name_ok(&n.name) && !dir.join(&n.name).exists())
                .map(placeholder)
                .collect();
            ticket
                .pass_with_placeholder(&mut list)
                .map_err(|_| CloudErrorKind::Unsuccessful)
        }

        fn fetch_data(
            &self,
            request: Request,
            ticket: ticket::FetchData,
            info: info::FetchData,
        ) -> CResult<()> {
            let id = self.id_of(&request);
            let wanted = info.required_file_range();
            let result: Result<()> = self.rt.block_on(async {
                let res = self.app.api.content(&id).await?;
                let mut stream = res.bytes_stream();
                let mut buf: Vec<u8> = Vec::with_capacity(1 << 20);
                let mut at = 0u64;
                while let Some(chunk) = stream.next().await {
                    buf.extend_from_slice(&chunk?);
                    let n = ready_len(buf.len(), false);
                    if n >= (1 << 20) {
                        ticket
                            .write_at(&buf[..n], at)
                            .map_err(|e| anyhow!("schrijven: {e}"))?;
                        at += n as u64;
                        buf.drain(..n);
                        let _ = ticket.report_progress(wanted.end, at);
                    }
                }
                if !buf.is_empty() {
                    ticket
                        .write_at(&buf, at)
                        .map_err(|e| anyhow!("schrijven: {e}"))?;
                }
                Ok(())
            });
            result.map_err(|e| {
                log::line(&format!("virtueel: {}: {e:#}", request.path().display()));
                CloudErrorKind::NetworkUnavailable
            })
        }
    }

    /// Zet de virtuele map aan (registreren bij Windows, verbinden). Eén keer per start van de
    /// app; nog eens aanroepen doet niets.
    pub fn start(app: Shared, folder: PathBuf) -> Result<()> {
        let mut slot = running().lock().map_err(|_| anyhow!("slot"))?;
        if slot.is_some() {
            return Ok(());
        }
        if !cloud_filter::root::is_supported().unwrap_or(false) {
            anyhow::bail!(crate::taal::t(
                "Deze versie van Windows kent geen virtuele bestanden",
                "This version of Windows has no virtual files"
            ));
        }
        std::fs::create_dir_all(&folder).context("map maken")?;
        let rt = tauri::async_runtime::handle().inner().clone();
        let root_id = rt
            .block_on(app.api.root())
            .context("hoofdmap van het platform")?
            .folder
            .id;
        let account = crate::config::load()
            .user
            .unwrap_or_else(|| "platform".into());
        let id = SyncRootIdBuilder::new("Platform")
            .user_security_id(SecurityId::current_user().context("gebruiker")?)
            .account_name(crate::config::path_key(Path::new(&account)))
            .build();
        if !id.is_registered().unwrap_or(false) {
            let icon = std::env::current_exe()
                .map(|p| format!("{},0", p.display()))
                .unwrap_or_default();
            let info = SyncRootInfo::default()
                .with_display_name("Platform")
                .with_hydration_type(HydrationType::Full)
                .with_population_type(PopulationType::Full)
                .with_allow_pinning(true)
                .with_icon(icon)
                .with_version(env!("CARGO_PKG_VERSION"))
                .with_path(&folder)
                .map_err(|e| anyhow!("pad: {e:?}"))?;
            id.register(info).context("registreren bij Windows")?;
        }
        let (tx, rx) = mpsc::channel::<()>();
        let (ready_tx, ready_rx) = mpsc::channel::<Result<()>>();
        let filter = Filter {
            app,
            rt,
            root: folder.clone(),
            root_id,
        };
        std::thread::Builder::new()
            .name("virtueel".into())
            .spawn(move || {
                match Session::new().connect(&folder, filter) {
                    Ok(conn) => {
                        let _ = ready_tx.send(Ok(()));
                        let _ = rx.recv(); // tot stop()
                        drop(conn);
                    }
                    Err(e) => {
                        let _ = ready_tx.send(Err(anyhow!("verbinden: {e}")));
                    }
                }
            })
            .context("draad")?;
        ready_rx.recv().map_err(|_| anyhow!("verbinden"))??;
        *slot = Some(tx);
        log::line("virtueel: aan");
        Ok(())
    }

    /// Verbinding dicht en de registratie bij Windows weg (de map zelf blijft staan).
    pub fn stop() {
        if let Ok(mut slot) = running().lock() {
            if let Some(tx) = slot.take() {
                let _ = tx.send(());
            }
        }
        if let Ok(mut k) = known().lock() {
            k.clear();
        }
        let account = crate::config::load()
            .user
            .unwrap_or_else(|| "platform".into());
        if let Ok(sid) = SecurityId::current_user() {
            let id = SyncRootIdBuilder::new("Platform")
                .user_security_id(sid)
                .account_name(crate::config::path_key(Path::new(&account)))
                .build();
            if id.is_registered().unwrap_or(false) {
                let _ = id.unregister();
            }
        }
        log::line("virtueel: uit");
    }

    /// Nieuwe bestanden van het platform erbij in de mappen die Windows al vulde (na elke
    /// ronde van de sync). Wat op het platform verdween of veranderde, blijft in deze versie.
    pub async fn refresh(app: &Shared) {
        if running().lock().map(|s| s.is_none()).unwrap_or(true) {
            return;
        }
        let dirs: Vec<(PathBuf, String)> = match known().lock() {
            Ok(k) => k.iter().map(|(p, i)| (p.clone(), i.clone())).collect(),
            Err(_) => return,
        };
        for (dir, id) in dirs {
            if !dir.is_dir() {
                continue;
            }
            let Ok(nodes) = app.api.children(&id).await else {
                continue;
            };
            for n in nodes
                .iter()
                .filter(|n| windows_name_ok(&n.name) && !dir.join(&n.name).exists())
            {
                if let Err(e) = placeholder(n).create::<&Path>(&dir) {
                    log::line(&format!("virtueel: {}: {e}", dir.join(&n.name).display()));
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn namen_op_windows() {
        assert!(windows_name_ok("film.mkv"));
        assert!(windows_name_ok("Foto's 2024"));
        for bad in [
            "", ".", "..", "a:b", "x?", "con", "CON.txt", "lpt1", "eind.", "eind ",
        ] {
            assert!(!windows_name_ok(bad), "{bad}");
        }
        assert!(windows_name_ok("COM10"));
        assert!(windows_name_ok("console.log"));
    }

    #[test]
    fn stukken_van_4096() {
        assert_eq!(ready_len(10_000, false), 8192);
        assert_eq!(ready_len(4095, false), 0);
        assert_eq!(ready_len(10_000, true), 10_000);
    }

    #[test]
    fn niet_in_een_sync_map() {
        let a = PathBuf::from("/home/x/Platform");
        let b = PathBuf::from("/home/x/Sync");
        assert!(folder_ok(&a, &[&b]));
        assert!(!folder_ok(&a, &[&a]));
        assert!(!folder_ok(&a.join("sub"), &[&a]));
    }
}
