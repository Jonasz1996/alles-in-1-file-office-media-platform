//! Een map van deze computer in twee richtingen gelijk houden met een map op het platform,
//! zoals de Nextcloud-client (en precies zoals de Android-app, apps/android/.../FolderSync.kt).
//! Per bestand onthoudt de app de stand na de vorige ronde (grootte en tijd hier, etag op het
//! platform); daarmee ziet ze wat aan welke kant veranderde:
//!
//! - alleen hier veranderd of nieuw: uploaden (vervangen; het platform houdt de oude versie);
//! - alleen op het platform veranderd of nieuw: downloaden;
//! - aan beide kanten veranderd: conflict. Het bestand van hier gaat als
//!   "naam (conflict <datum> <computer>).ext" naar het platform; dat van het platform komt hier
//!   onder de gewone naam. Er gaat niets verloren;
//! - hier weg (op het platform onveranderd): naar de prullenbak van het platform;
//! - op het platform weg (hier onveranderd): hier ook weg. Hier veranderd: opnieuw uploaden.
//!
//! Verborgen bestanden (die met een punt beginnen) en tijdelijke bestanden van
//! kantoorprogramma's (~$…, .~lock…) gaan niet mee.

use crate::ignore::Ignore;
use anyhow::Result;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::api::{Api, Node};
use crate::config;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Seen {
    pub size: u64,
    pub mtime: u64,
    pub etag: String,
}

#[derive(Default, Debug, Clone, Serialize)]
pub struct Counts {
    pub up: u32,
    pub down: u32,
    pub conflicts: u32,
    pub removed: u32,
    /// De conflicten van deze ronde (voor de melding, 0.2.6, en de lijst in het venster, 0.2.11)
    #[serde(skip)]
    pub conflict_paths: Vec<Conflict>,
}

/// Een conflict: het pad vanaf de map, en de map op deze computer waar het bestand staat (de
/// kopie van deze computer komt er bij de volgende ronde naast, met "conflict" in de naam)
#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct Conflict {
    pub path: String,
    pub dir: String,
    pub at: u64,
}

use crate::index::{Index, State};

/// Wat de ronde nu doet (0.3.0): het venster rechtsonder toont alleen echte overdrachten.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Step<'a> {
    /// Een bestand vergelijken (niets te doen of nog niet bekend)
    Check(&'a str),
    Up(&'a str),
    Down(&'a str),
}

/// De sleutel van een map in de index: "main" voor de hoofdmap, anders de hash van het pad.
pub fn index_key(folder: &Path, extra: bool) -> String {
    if extra {
        config::path_key(folder)
    } else {
        "main".into()
    }
}

/// De stand van de hoofdmap vergeten (een andere map gekozen).
pub fn forget_state() {
    let _ = std::fs::remove_file(config::state_path());
    if let Ok(ix) = Index::open(&config::dir()) {
        let _ = ix.forget("main");
    }
}

/// De stand van een extra map vergeten (weggehaald).
pub fn forget_extra(folder: &Path) {
    let _ = std::fs::remove_file(config::extra_state_path(folder));
    if let Ok(ix) = Index::open(&config::dir()) {
        let _ = ix.forget(&config::path_key(folder));
    }
}

fn skip(name: &str) -> bool {
    name.starts_with('.')
        || name.starts_with("~$")
        || name.ends_with(".platform-tmp")
        || name == "desktop.ini"
        || name == "Thumbs.db"
}

fn now_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn mtime_ms(meta: &std::fs::Metadata) -> u64 {
    meta.modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

fn local_seen(path: &Path, etag: &str) -> Result<Seen> {
    let meta = std::fs::metadata(path)?;
    Ok(Seen {
        size: meta.len(),
        mtime: mtime_ms(&meta),
        etag: etag.to_owned(),
    })
}

fn same(path: &Path, seen: &Seen) -> bool {
    std::fs::metadata(path)
        .map(|m| m.len() == seen.size && mtime_ms(&m) == seen.mtime)
        .unwrap_or(false)
}

/// "2026-11-23 1910" (UTC) uit de seconden sinds 1970, zonder extra crate.
pub(crate) fn stamp(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rest = secs % 86_400;
    // De kalender van Howard Hinnant (civil_from_days)
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + if m <= 2 { 1 } else { 0 };
    format!(
        "{y:04}-{m:02}-{d:02} {:02}{:02}",
        rest / 3600,
        rest % 3600 / 60
    )
}

fn host() -> String {
    std::env::var("COMPUTERNAME")
        .ok()
        .or_else(|| {
            std::fs::read_to_string("/etc/hostname")
                .ok()
                .map(|h| h.trim().to_owned())
        })
        .filter(|h| !h.is_empty())
        .or_else(|| {
            // macOS heeft geen /etc/hostname
            std::process::Command::new("hostname")
                .output()
                .ok()
                .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_owned())
        })
        .filter(|h| !h.is_empty())
        .unwrap_or_else(|| "computer".into())
}

fn conflict_name(name: &str) -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let tag = format!("conflict {} {}", stamp(secs), host());
    match name.rfind('.') {
        Some(dot) if dot > 0 => format!("{} ({tag}){}", &name[..dot], &name[dot..]),
        _ => format!("{name} ({tag})"),
    }
}

/// Eén ronde over alle mappen (de hoofdmap en de extra mappen, 0.2.8). `progress`: het pad dat
/// nu aan de beurt is.
pub async fn run(api: &Api, progress: &(dyn Fn(Step) + Sync)) -> Result<Option<Counts>> {
    let cfg = config::load();
    if cfg.refresh_token.is_none() {
        return Ok(None);
    }
    // (map hier, map op het platform, standbestand, extra map of niet)
    let mut pairs: Vec<(PathBuf, Option<String>, PathBuf, bool)> = Vec::new();
    if let Some(folder) = cfg.folder.clone() {
        pairs.push((
            folder,
            cfg.remote_folder.clone(),
            config::state_path(),
            false,
        ));
    }
    for e in &cfg.extra {
        let state = config::extra_state_path(&e.folder);
        pairs.push((e.folder.clone(), e.remote_folder.clone(), state, true));
    }
    if pairs.is_empty() {
        return Ok(None);
    }
    let mut counts = Counts::default();
    for (folder, remote, state, extra) in pairs {
        one(api, &folder, remote, &state, extra, &mut counts, progress).await?;
    }
    Ok(Some(counts))
}

/// Eén map: de map op het platform zo nodig maken (en onthouden), dan vergelijken.
async fn one(
    api: &Api,
    folder: &Path,
    remote: Option<String>,
    state: &Path,
    extra: bool,
    counts: &mut Counts,
    progress: &(dyn Fn(Step) + Sync),
) -> Result<()> {
    std::fs::create_dir_all(folder)?;
    let remote = match remote {
        Some(id) => id,
        None => {
            let name = folder
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("Computer")
                .to_owned();
            let root = api.root().await?;
            let id = api.folder(&root.folder.id, &name).await?.id;
            let keep = id.clone();
            let here = folder.to_owned();
            config::update(|c| {
                if !extra {
                    c.remote_folder = Some(keep);
                } else if let Some(e) = c.extra.iter_mut().find(|e| e.folder == here) {
                    e.remote_folder = Some(keep);
                }
            })?;
            id
        }
    };
    let key = index_key(folder, extra);
    // De index niet over een await vasthouden (een SQLite-verbinding is niet Sync)
    let old = Index::open(&config::dir())?.load(&key, state)?;
    let mut next = State::new();
    let ignore = Ignore::load(folder);
    walk(
        api, folder, &remote, "", &old, &mut next, &ignore, counts, progress,
    )
    .await?;
    let mut ix = Index::open(&config::dir())?;
    ix.save(&key, &next, state)?;
    // Het vinkje in de verkenner (Linux: emblemen van GIO), bij hooguit 500 per ronde
    crate::emblems::apply(&mut ix, &key, folder, &counts.conflict_paths);
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn walk<'a>(
    api: &'a Api,
    dir: &'a Path,
    remote: &'a str,
    prefix: &'a str,
    old: &'a State,
    next: &'a mut State,
    ignore: &'a Ignore,
    counts: &'a mut Counts,
    progress: &'a (dyn Fn(Step) + Sync),
) -> std::pin::Pin<Box<dyn std::future::Future<Output = Result<()>> + Send + 'a>> {
    Box::pin(async move {
        let mut locals: HashMap<String, PathBuf> = HashMap::new();
        for entry in std::fs::read_dir(dir)? {
            let entry = entry?;
            if let Some(name) = entry.file_name().to_str() {
                let is_dir = entry.file_type().map(|t| t.is_dir()).unwrap_or(false);
                if !skip(name) && !ignore.skips(&format!("{prefix}{name}"), name, is_dir) {
                    locals.insert(name.to_owned(), entry.path());
                }
            }
        }
        let remotes: HashMap<String, Node> = api
            .children(remote)
            .await?
            .into_iter()
            .filter(|n| {
                !skip(&n.name)
                    && !ignore.skips(&format!("{prefix}{}", n.name), &n.name, n.kind == "dir")
            })
            .map(|n| (n.name.clone(), n))
            .collect();
        let names: BTreeSet<String> = locals.keys().chain(remotes.keys()).cloned().collect();
        for name in names {
            let path = format!("{prefix}{name}");
            let l = locals.get(&name);
            let r = remotes.get(&name);
            let l_dir = l.map(|p| p.is_dir()).unwrap_or(false);
            let r_dir = r.map(|n| n.kind == "dir").unwrap_or(false);
            if l_dir || r_dir {
                // Een map en een bestand met dezelfde naam: overslaan
                if (l.is_some() && !l_dir) || (r.is_some() && !r_dir) {
                    continue;
                }
                let local_dir = match l {
                    Some(p) => p.clone(),
                    None => {
                        let p = dir.join(&name);
                        std::fs::create_dir_all(&p)?;
                        p
                    }
                };
                let remote_dir = match r {
                    Some(n) => n.id.clone(),
                    None => api.folder(remote, &name).await?.id,
                };
                let sub = format!("{path}/");
                walk(
                    api,
                    &local_dir,
                    &remote_dir,
                    &sub,
                    old,
                    next,
                    ignore,
                    counts,
                    progress,
                )
                .await?;
                continue;
            }
            progress(Step::Check(&path));
            let seen = old.get(&path);
            match (l, r) {
                (Some(lp), None) => {
                    if seen.is_some_and(|s| same(lp, s)) {
                        std::fs::remove_file(lp)?;
                        counts.removed += 1;
                    } else {
                        progress(Step::Up(&path));
                        let up = api
                            .upload(
                                remote,
                                &name,
                                lp,
                                "replace",
                                Some(local_seen(lp, "")?.mtime),
                            )
                            .await?;
                        next.insert(path, local_seen(lp, &up.etag)?);
                        counts.up += 1;
                    }
                }
                (None, Some(rn)) => {
                    if seen.is_some_and(|s| s.etag == rn.etag) {
                        api.trash(&rn.id).await?;
                        counts.removed += 1;
                    } else {
                        progress(Step::Down(&path));
                        let target = dir.join(&name);
                        api.download(&rn.id, &target).await?;
                        next.insert(path, local_seen(&target, &rn.etag)?);
                        counts.down += 1;
                    }
                }
                (Some(lp), Some(rn)) => {
                    let here = seen.map(|s| !same(lp, s)).unwrap_or(true);
                    let there = seen.map(|s| s.etag != rn.etag).unwrap_or(true);
                    let size = std::fs::metadata(lp)?.len();
                    if seen.is_none() && size == rn.size {
                        next.insert(path, local_seen(lp, &rn.etag)?);
                    } else if here && there {
                        let mtime = local_seen(lp, "")?.mtime;
                        api.upload(remote, &conflict_name(&name), lp, "rename", Some(mtime))
                            .await?;
                        api.download(&rn.id, lp).await?;
                        counts.conflict_paths.push(Conflict {
                            path: path.clone(),
                            dir: dir.display().to_string(),
                            at: now_secs(),
                        });
                        next.insert(path, local_seen(lp, &rn.etag)?);
                        counts.conflicts += 1;
                    } else if here {
                        progress(Step::Up(&path));
                        let mtime = local_seen(lp, "")?.mtime;
                        let up = api
                            .upload(remote, &name, lp, "replace", Some(mtime))
                            .await?;
                        next.insert(path, local_seen(lp, &up.etag)?);
                        counts.up += 1;
                    } else if there {
                        progress(Step::Down(&path));
                        api.download(&rn.id, lp).await?;
                        next.insert(path, local_seen(lp, &rn.etag)?);
                        counts.down += 1;
                    } else if let Some(s) = seen {
                        next.insert(path, s.clone());
                    }
                }
                (None, None) => {}
            }
        }
        Ok(())
    })
}

#[cfg(test)]
mod tests {
    #[test]
    fn stamp() {
        assert_eq!(super::stamp(0), "1970-01-01 0000");
        assert_eq!(super::stamp(1_795_457_440), "2026-11-23 1810");
        assert_eq!(super::stamp(951_782_400), "2000-02-29 0000");
    }

    #[test]
    fn overslaan() {
        for name in [
            ".git",
            ".DS_Store",
            "~$rapport.docx",
            "x.platform-tmp",
            "desktop.ini",
            "Thumbs.db",
        ] {
            assert!(super::skip(name), "{name} moet overgeslagen worden");
        }
        for name in ["rapport.docx", "foto.jpg", "Map", "a~$b"] {
            assert!(!super::skip(name), "{name} hoort erbij");
        }
    }

    #[test]
    fn naam_bij_een_conflict() {
        let n = super::conflict_name("plan.odt");
        assert!(n.starts_with("plan (conflict "), "{n}");
        assert!(n.ends_with(").odt"), "{n}");
        // Zonder extensie, en een naam die met een punt begint: achteraan
        assert!(super::conflict_name("LEESMIJ").starts_with("LEESMIJ (conflict "));
        assert!(super::conflict_name(".env").starts_with(".env (conflict "));
        // Alleen de laatste extensie blijft achteraan
        assert!(super::conflict_name("archief.tar.gz").ends_with(").gz"));
        // De kopie wordt nooit zelf overgeslagen
        assert!(!super::skip(&super::conflict_name("plan.odt")));
    }

    #[test]
    fn zelfde_bestand() {
        let dir = std::env::temp_dir().join(format!("platform-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let f = dir.join("a.txt");
        std::fs::write(&f, b"hallo").unwrap();
        let seen = super::local_seen(&f, "e1").unwrap();
        assert_eq!(seen.size, 5);
        assert!(super::same(&f, &seen));
        std::fs::write(&f, b"hallo wereld").unwrap();
        assert!(!super::same(&f, &seen));
        assert!(!super::same(&dir.join("weg.txt"), &seen));
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
