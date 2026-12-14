//! De desktop-app van het platform voor Windows en Linux (fase 11, stap 11).
//!
//! - **Het venster** toont de web-app van het platform zelf (bestanden, foto's, media met de
//!   speler, upscaling in de speler, ondertitels): wat de web-app krijgt, krijgt de app meteen.
//!   Eerst een eigen pagina (ui/index.html) om het adres te kiezen, in te loggen voor het
//!   synchroniseren en de map te kiezen.
//! - **Synchroniseren** (sync.rs) loopt op de achtergrond: elke `interval_min` minuten, en een
//!   paar seconden na een wijziging in de map. Het venster sluiten laat de app in het systeemvak
//!   doorlopen; Afsluiten in het menu daar stopt ze.
//! - **Updates** (update.rs, 0.2): het platform zegt welke versie het heeft; is die nieuwer,
//!   dan vraagt de app of ze moet bijwerken.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api;
mod autostart;
mod config;
mod emblems;
mod ignore;
mod index;
mod log;
mod popup;
mod signature;
mod sso;
mod sync;
mod taal;
mod update;
mod virtueel;

use notify::{RecursiveMode, Watcher};
use serde::Serialize;
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tauri::menu::{CheckMenuItem, Menu, MenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Emitter, Manager, State, Url, WebviewWindow};
use tauri_plugin_notification::NotificationExt;
use tokio::sync::{Mutex, Notify};

struct App {
    api: api::Api,
    wake: Notify,
    running: Mutex<bool>,
    last: Mutex<Option<sync::Counts>>,
    /// De conflicten sinds de start of het wissen, nieuwste eerst (0.2.11)
    conflicts: Mutex<Vec<sync::Conflict>>,
    now: Mutex<String>,
    watcher: std::sync::Mutex<Option<notify::RecommendedWatcher>>,
    /// De versie waarvoor de update-check al vroeg (Later: niet opnieuw tot de volgende start)
    update_asked: Mutex<Option<String>>,
}

type Shared = Arc<App>;

#[derive(Serialize)]
struct Status {
    server: Option<String>,
    user: Option<String>,
    logged_in: bool,
    folder: Option<String>,
    extra: Vec<String>,
    interval_min: u64,
    last_run: Option<u64>,
    last_error: Option<String>,
    running: bool,
    current: String,
    counts: Option<sync::Counts>,
    paused: bool,
    limit_kbps: u64,
    conflicts: Vec<sync::Conflict>,
    /// Het huidige bestand (0.2.13): procent (null als onbekend) en de grootte
    percent: Option<u8>,
    bytes_total: u64,
    /// De lokale index (0.3.0): bestanden en bytes over alle mappen
    indexed_files: u64,
    indexed_bytes: u64,
    /// Virtuele bestanden (0.4.0): de map als die aan staat, en of dit systeem het kan
    virtual_folder: Option<String>,
    virtual_supported: bool,
    /// Updatekanaal (0.4.1): ook testversies
    test_channel: bool,
}

/// Bestanden en bytes in de index, over de hoofdmap en de extra mappen (0.3.0).
fn index_totals(cfg: &config::Config) -> (u64, u64) {
    let Ok(ix) = index::Index::open(&config::dir()) else {
        return (0, 0);
    };
    let mut keys: Vec<String> = Vec::new();
    if let Some(f) = &cfg.folder {
        keys.push(sync::index_key(f, false));
    }
    keys.extend(cfg.extra.iter().map(|e| sync::index_key(&e.folder, true)));
    keys.iter()
        .filter_map(|k| ix.totals(k).ok())
        .fold((0, 0), |a, b| (a.0 + b.0, a.1 + b.1))
}

fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}

#[tauri::command]
async fn status(app: State<'_, Shared>) -> Result<Status, String> {
    let cfg = config::load();
    let indexed = index_totals(&cfg);
    Ok(Status {
        logged_in: cfg.refresh_token.is_some(),
        paused: cfg.paused,
        limit_kbps: cfg.limit_kbps,
        server: cfg.server,
        user: cfg.user,
        folder: cfg.folder.map(|p| p.display().to_string()),
        extra: cfg
            .extra
            .iter()
            .map(|e| e.folder.display().to_string())
            .collect(),
        interval_min: cfg.interval_min,
        last_run: cfg.last_run,
        last_error: cfg.last_error,
        running: *app.running.lock().await,
        current: app.now.lock().await.clone(),
        counts: app.last.lock().await.clone(),
        conflicts: app.conflicts.lock().await.clone(),
        percent: api::percent(api::transfer().0, api::transfer().1),
        bytes_total: api::transfer().1,
        indexed_files: indexed.0,
        indexed_bytes: indexed.1,
        virtual_folder: cfg.virtual_folder.map(|p| p.display().to_string()),
        virtual_supported: cfg!(windows),
        test_channel: cfg.test_channel,
    })
}

#[tauri::command]
async fn set_server(app: State<'_, Shared>, url: String) -> Result<String, String> {
    let mut base = url.trim().trim_end_matches('/').to_owned();
    if !base.starts_with("http://") && !base.starts_with("https://") {
        base = format!("https://{base}");
    }
    app.api.info(&base).await.map_err(err)?;
    let mut cfg = config::load();
    if cfg.server.as_deref() != Some(base.as_str()) {
        cfg.refresh_token = None;
        cfg.user = None;
        cfg.remote_folder = None;
        sync::forget_state();
    }
    cfg.server = Some(base.clone());
    config::save(&cfg).map_err(err)?;
    Ok(base)
}

#[tauri::command]
async fn sso_status(app: State<'_, Shared>) -> Result<Option<String>, String> {
    // Geen fout tonen als het platform (nog) geen SSO kent: dan gewoon geen knop
    Ok(app.api.oidc().await.unwrap_or(None))
}

/// Inloggen via Authentik in de standaardbrowser (sso.rs).
#[tauri::command]
async fn sso_login(app: State<'_, Shared>) -> Result<String, String> {
    let server = config::load()
        .server
        .ok_or(taal::t("Geen platform gekozen", "No platform chosen"))?;
    let (code, verifier) = sso::browser_login(&server)
        .await
        .map_err(|e| format!("{e:#}"))?;
    let name = app.api.sso_token(&code, &verifier).await.map_err(err)?;
    app.wake.notify_one();
    Ok(name)
}

#[tauri::command]
async fn login(
    app: State<'_, Shared>,
    email: String,
    password: String,
    code: Option<String>,
) -> Result<String, String> {
    let code = code.filter(|c| !c.trim().is_empty());
    match app
        .api
        .login(email.trim(), &password, code.as_deref())
        .await
    {
        Ok(name) => {
            app.wake.notify_one();
            Ok(name)
        }
        Err(e) => {
            if let Some(a) = e.downcast_ref::<api::ApiError>() {
                if a.code.as_deref() == Some("totp_required") {
                    return Err("totp_required".into());
                }
            }
            log::line(&format!("inloggen mislukte: {e}"));
            Err(err(e))
        }
    }
}

#[tauri::command]
async fn logout(app: State<'_, Shared>) -> Result<(), String> {
    app.api.logout().await.map_err(err)
}

#[tauri::command]
async fn choose_folder(
    handle: AppHandle,
    app: State<'_, Shared>,
) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;
    let picked = handle.dialog().file().blocking_pick_folder();
    let Some(picked) = picked else {
        return Ok(None);
    };
    let path = picked.into_path().map_err(err)?;
    let mut cfg = config::load();
    cfg.folder = Some(path.clone());
    cfg.remote_folder = None;
    config::save(&cfg).map_err(err)?;
    sync::forget_state();
    watch(&app);
    app.wake.notify_one();
    Ok(Some(path.display().to_string()))
}

/// Nog een map synchroniseren (0.2.8), met een eigen map op het platform.
#[tauri::command]
async fn add_folder(handle: AppHandle, app: State<'_, Shared>) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;
    let Some(picked) = handle.dialog().file().blocking_pick_folder() else {
        return Ok(None);
    };
    let path = picked.into_path().map_err(err)?;
    let cfg = config::load();
    let mut taken: Vec<&std::path::Path> = cfg.extra.iter().map(|e| e.folder.as_path()).collect();
    if let Some(main) = cfg.folder.as_deref() {
        taken.push(main);
    }
    if config::overlaps(&path, &taken) {
        return Err(taal::t(
            "Deze map (of een map erin of erboven) synchroniseert al.",
            "This folder (or a folder in it or above it) is already syncing.",
        )
        .into());
    }
    let keep = path.clone();
    config::update(|c| {
        c.extra.push(config::Extra {
            folder: keep,
            remote_folder: None,
        })
    })
    .map_err(err)?;
    sync::forget_extra(&path);
    watch(&app);
    app.wake.notify_one();
    Ok(Some(path.display().to_string()))
}

/// Een extra map niet meer synchroniseren (de bestanden blijven aan beide kanten staan).
#[tauri::command]
async fn remove_folder(app: State<'_, Shared>, folder: String) -> Result<(), String> {
    let path = std::path::PathBuf::from(&folder);
    config::update(|c| c.extra.retain(|e| e.folder != path)).map_err(err)?;
    sync::forget_extra(&path);
    watch(&app);
    Ok(())
}

#[tauri::command]
async fn clear_folder(app: State<'_, Shared>) -> Result<(), String> {
    let mut cfg = config::load();
    cfg.folder = None;
    cfg.remote_folder = None;
    config::save(&cfg).map_err(err)?;
    sync::forget_state();
    watch(&app);
    Ok(())
}

#[tauri::command]
async fn set_interval(minutes: u64) -> Result<(), String> {
    let mut cfg = config::load();
    cfg.interval_min = minutes.clamp(1, 1440);
    config::save(&cfg).map_err(err)
}

/// De grens voor uploaden en downloaden in KB/s (0.2.7); 0: geen grens.
#[tauri::command]
async fn set_limit(kbps: u64) -> Result<(), String> {
    config::update(|cfg| cfg.limit_kbps = kbps.min(1_000_000))
        .map(|_| ())
        .map_err(err)
}

/// Updatekanaal (0.4.1): ook testversies of alleen stabiele. Terug naar stabiel zet niets terug:
/// een lagere versie is nooit een update (update::newer).
#[tauri::command]
async fn set_test_channel(app: State<'_, Shared>, on: bool) -> Result<(), String> {
    config::update(|cfg| cfg.test_channel = on).map_err(err)?;
    // In het andere kanaal opnieuw mogen vragen
    *app.update_asked.lock().await = None;
    Ok(())
}

/// Virtuele bestanden aan of uit (0.4.0, alleen Windows): een eigen map (standaard
/// %USERPROFILE%\\Platform) die alles van het platform toont en pas downloadt bij openen.
#[tauri::command]
async fn set_virtual(app: State<'_, Shared>, on: bool) -> Result<(), String> {
    let shared = app.inner().clone();
    if !on {
        tauri::async_runtime::spawn_blocking(virtueel::stop)
            .await
            .map_err(err)?;
        return config::update(|c| c.virtual_folder = None)
            .map(|_| ())
            .map_err(err);
    }
    let cfg = config::load();
    if cfg.refresh_token.is_none() {
        return Err(taal::t("Eerst inloggen", "Sign in first").into());
    }
    let folder = virtueel::default_folder();
    let mut synced: Vec<&std::path::Path> = cfg.extra.iter().map(|e| e.folder.as_path()).collect();
    if let Some(f) = &cfg.folder {
        synced.push(f.as_path());
    }
    if !virtueel::folder_ok(&folder, &synced) {
        return Err(format!(
            "{} synchroniseert al gewoon; kies daar eerst een andere map",
            folder.display()
        ));
    }
    let start_folder = folder.clone();
    tauri::async_runtime::spawn_blocking(move || virtueel::start(shared, start_folder))
        .await
        .map_err(err)?
        .map_err(|e| format!("{e:#}"))?;
    config::update(|c| c.virtual_folder = Some(folder))
        .map(|_| ())
        .map_err(err)
}

#[tauri::command]
async fn sync_now(app: State<'_, Shared>) -> Result<(), String> {
    app.wake.notify_one();
    Ok(())
}

#[tauri::command]
async fn check_update(app: State<'_, Shared>) -> Result<update::Check, String> {
    update::check(&app).await.map_err(err)
}

#[tauri::command]
async fn update_now(handle: AppHandle, app: State<'_, Shared>) -> Result<(), String> {
    let shared = app.inner().clone();
    tauri::async_runtime::spawn(update::ask(handle, shared, false));
    Ok(())
}

/// Een gesynchroniseerde map openen in Verkenner, Bestanden of Finder (0.2.9). Zonder map: de
/// hoofdmap. Een bestand (bv. een conflictkopie): de map waarin het staat. Alleen binnen een
/// map die de app synchroniseert.
#[tauri::command]
fn open_folder(folder: Option<String>) -> Result<(), String> {
    let roots = config::load().folders();
    let target = match folder {
        Some(f) => std::path::PathBuf::from(f),
        None => roots
            .first()
            .cloned()
            .ok_or(taal::t("Nog geen map gekozen", "No folder chosen yet"))?,
    };
    if !config::inside(&target, &roots) {
        return Err(taal::t(
            "Deze map synchroniseert de app niet",
            "The app does not sync this folder",
        )
        .into());
    }
    let dir = if target.is_file() {
        target.parent().map(|p| p.to_path_buf()).unwrap_or(target)
    } else {
        target
    };
    reveal(&dir).map_err(err)
}

fn reveal(dir: &std::path::Path) -> anyhow::Result<()> {
    let program = if cfg!(target_os = "windows") {
        "explorer"
    } else if cfg!(target_os = "macos") {
        "open"
    } else {
        "xdg-open"
    };
    std::process::Command::new(program)
        .arg(dir)
        .spawn()
        .map_err(|e| anyhow::anyhow!("de map openen: {e}"))?;
    Ok(())
}

/// De map met het logboek openen (0.2.12)
#[tauri::command]
fn open_logs() -> Result<(), String> {
    let dir = log::dir();
    std::fs::create_dir_all(&dir).map_err(err)?;
    reveal(&dir).map_err(err)
}

#[tauri::command]
fn app_version() -> &'static str {
    update::CURRENT
}

#[tauri::command]
async fn open_platform(window: WebviewWindow) -> Result<(), String> {
    open_remote(&window)
}

fn open_remote(window: &WebviewWindow) -> Result<(), String> {
    let server = config::load()
        .server
        .ok_or(taal::t("Geen platform gekozen", "No platform chosen"))?;
    let url = Url::parse(&server).map_err(err)?;
    window.navigate(url).map_err(err)
}

/// De eigen pagina van de app (instellingen).
fn open_settings(window: &WebviewWindow) {
    let local = if cfg!(windows) {
        "http://tauri.localhost/index.html"
    } else {
        "tauri://localhost/index.html"
    };
    if let Ok(url) = Url::parse(local) {
        let _ = window.navigate(url);
    }
}

fn show(handle: &AppHandle) -> Option<WebviewWindow> {
    let w = handle.get_webview_window("main")?;
    let _ = w.show();
    let _ = w.unminimize();
    let _ = w.set_focus();
    Some(w)
}

/// De map bewaken: een wijziging maakt de ronde wakker (na een korte pauze in de lus).
fn watch(app: &Shared) {
    let mut slot = app.watcher.lock().unwrap();
    *slot = None;
    // De hoofdmap en de extra mappen (0.2.8), met één watcher
    let cfg = config::load();
    let folders: Vec<std::path::PathBuf> = cfg
        .folder
        .into_iter()
        .chain(cfg.extra.into_iter().map(|e| e.folder))
        .collect();
    if folders.is_empty() {
        return;
    }
    let me = app.clone();
    let made = notify::recommended_watcher(move |res: notify::Result<notify::Event>| {
        if let Ok(ev) = res {
            let ours = ev.paths.iter().all(|p| {
                p.file_name()
                    .and_then(|n| n.to_str())
                    .is_some_and(|n| n.ends_with(".platform-tmp"))
            });
            if !ours && !ev.kind.is_access() {
                me.wake.notify_one();
            }
        }
    });
    if let Ok(mut w) = made {
        let mut any = false;
        for folder in &folders {
            any |= w.watch(folder, RecursiveMode::Recursive).is_ok();
        }
        if any {
            *slot = Some(w);
        }
    }
}

async fn sync_loop(handle: AppHandle, app: Shared) {
    loop {
        let interval = config::load().interval_min.max(1);
        tokio::select! {
            _ = tokio::time::sleep(Duration::from_secs(interval * 60)) => {}
            _ = app.wake.notified() => {
                // Even wachten: een programma dat opslaat, schrijft vaak in stukken
                tokio::time::sleep(Duration::from_secs(4)).await;
            }
        }
        if config::load().paused {
            // Gepauzeerd in het systeemvak: deze ronde overslaan
            let _ = handle
                .tray_by_id("tray")
                .map(|t| t.set_tooltip(Some(tray_text(Tray::Paused))));
            continue;
        }
        *app.running.lock().await = true;
        let _ = handle.emit("sync", "start");
        let progress_app = app.clone();
        // Het venster rechtsonder (0.3.0): alleen bij echte overdrachten, en niet op een telefoon
        let popup_on = !config::load().hide_progress && !mobile();
        let popup_handle = handle.clone();
        let moved = std::sync::atomic::AtomicU32::new(0);
        let progress = move |step: sync::Step| {
            let (kind, p) = match step {
                sync::Step::Check(p) => ("", p),
                sync::Step::Up(p) => ("up", p),
                sync::Step::Down(p) => ("down", p),
            };
            if let Ok(mut now) = progress_app.now.try_lock() {
                *now = p.to_owned();
            }
            if popup_on && !kind.is_empty() {
                let n = moved.fetch_add(1, std::sync::atomic::Ordering::Relaxed) + 1;
                popup::show(
                    &popup_handle,
                    &popup::Progress {
                        kind,
                        path: p.to_owned(),
                        moved: n,
                        text: String::new(),
                    },
                );
            }
        };
        let _ = handle
            .tray_by_id("tray")
            .map(|t| t.set_tooltip(Some(tray_text(Tray::Running))));
        let result = sync::run(&app.api, &progress).await;
        // Virtuele bestanden (0.4.0): nieuwe bestanden van het platform erbij
        virtueel::refresh(&app).await;
        let text = match &result {
            Ok(Some(c)) => tray_text(Tray::Done(c)),
            Ok(None) => tray_text(Tray::Idle),
            Err(e) => tray_text(Tray::Failed(&e.to_string())),
        };
        let _ = handle
            .tray_by_id("tray")
            .map(|t| t.set_tooltip(Some(text.clone())));
        popup::finish(
            &handle,
            popup::Progress {
                kind: "done",
                path: String::new(),
                moved: 0,
                text,
            },
        );
        match result {
            Ok(Some(c)) => {
                // Logboek (0.2.12): alleen rondes waarin iets veranderde
                if c.up + c.down + c.conflicts + c.removed > 0 {
                    log::line(&tray_text(Tray::Done(&c)));
                }
                for x in &c.conflict_paths {
                    log::line(&format!("conflict: {} (in {})", x.path, x.dir));
                }
                // Een conflict (0.2.6): een melding van het systeem, met de naam
                let paths: Vec<String> = c.conflict_paths.iter().map(|x| x.path.clone()).collect();
                if let Some((title, body)) = conflict_note(&paths) {
                    let _ = handle
                        .notification()
                        .builder()
                        .title(title)
                        .body(body)
                        .show();
                }
                let now = SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .map(|d| d.as_secs())
                    .unwrap_or(0);
                let _ = config::update(|cfg| {
                    cfg.last_run = Some(now);
                    cfg.last_error = None;
                });
                remember(&mut *app.conflicts.lock().await, &c.conflict_paths);
                *app.last.lock().await = Some(c);
            }
            Ok(None) => {}
            Err(e) => {
                log::line(&format!("synchroniseren mislukte: {e:#}"));
                // Een melding (0.2.14), alleen bij de eerste mislukte ronde na een goede
                if let Some((title, body)) =
                    failure_note(config::load().last_error.as_deref(), &e.to_string())
                {
                    let _ = handle
                        .notification()
                        .builder()
                        .title(title)
                        .body(body)
                        .show();
                }
                let _ = config::update(|cfg| cfg.last_error = Some(e.to_string()));
            }
        }
        *app.running.lock().await = false;
        app.now.lock().await.clear();
        api::transfer_done();
        let _ = handle.emit("sync", "done");
    }
}

/// De melding bij conflicten (titel, tekst), of None zonder conflict. Beide versies blijven:
/// die van het platform staat hier, die van deze computer als kopie op het platform.
/// De melding bij een mislukte ronde: alleen als de vorige ronde goed was (geen fout bewaard),
/// anders bij een trage verbinding elke paar minuten opnieuw (0.2.14)
fn failure_note(previous: Option<&str>, error: &str) -> Option<(String, String)> {
    if previous.is_some() {
        return None;
    }
    let short: String = error
        .lines()
        .next()
        .unwrap_or("")
        .chars()
        .take(200)
        .collect();
    if taal::en() {
        return Some((
            "Platform: sync failed".to_owned(),
            format!("{short}. The app tries again in the next round."),
        ));
    }
    Some((
        "Platform: synchroniseren mislukt".to_owned(),
        format!("{short}. De app probeert het bij de volgende ronde opnieuw."),
    ))
}

/// Nieuwe conflicten vooraan in de lijst van het venster, hooguit 20
fn remember(list: &mut Vec<sync::Conflict>, new: &[sync::Conflict]) {
    for c in new.iter().rev() {
        list.insert(0, c.clone());
    }
    list.truncate(20);
}

#[tauri::command]
async fn clear_conflicts(app: State<'_, Shared>) -> Result<(), String> {
    app.conflicts.lock().await.clear();
    Ok(())
}

fn conflict_note(paths: &[String]) -> Option<(String, String)> {
    if taal::en() {
        return match paths {
            [] => None,
            [one] => Some((
                "Platform: conflict".to_owned(),
                format!(
                    "{one} changed here and on the platform. Both versions are kept: the one from this computer is on the platform as a copy (conflict)."
                ),
            )),
            many => {
                let shown: Vec<&str> = many.iter().take(3).map(String::as_str).collect();
                let more = if many.len() > 3 { ", …" } else { "" };
                Some((
                    format!("Platform: {} conflicts", many.len()),
                    format!(
                        "{}{more}: both versions were kept each time (copy with \"conflict\" on the platform).",
                        shown.join(", ")
                    ),
                ))
            }
        };
    }
    match paths {
        [] => None,
        [one] => Some((
            "Platform: conflict".to_owned(),
            format!(
                "{one} was hier en op het platform veranderd. Beide versies zijn bewaard: die van deze computer staat als kopie (conflict) op het platform."
            ),
        )),
        many => {
            let shown: Vec<&str> = many.iter().take(3).map(String::as_str).collect();
            let more = if many.len() > 3 { ", …" } else { "" };
            Some((
                format!("Platform: {} conflicten", many.len()),
                format!(
                    "{}{more}: beide versies zijn telkens bewaard (kopie met \"conflict\" op het platform).",
                    shown.join(", ")
                ),
            ))
        }
    }
}

/// Wat de tooltip van het systeemvak zegt (0.2.3).
enum Tray<'a> {
    Idle,
    Paused,
    Running,
    Done(&'a sync::Counts),
    Failed(&'a str),
}

fn tray_text(state: Tray) -> String {
    if taal::en() {
        return tray_text_en(state);
    }
    match state {
        Tray::Idle => "Platform".to_owned(),
        Tray::Paused => "Platform: synchroniseren gepauzeerd".to_owned(),
        Tray::Running => "Platform: bezig met synchroniseren…".to_owned(),
        Tray::Done(c) => {
            let mut parts = Vec::new();
            if c.up > 0 {
                parts.push(format!("{} naar het platform", c.up));
            }
            if c.down > 0 {
                parts.push(format!("{} binnengehaald", c.down));
            }
            if c.removed > 0 {
                parts.push(format!("{} weg", c.removed));
            }
            if c.conflicts > 0 {
                parts.push(format!("{} conflict(en)", c.conflicts));
            }
            if parts.is_empty() {
                "Platform: gesynchroniseerd, niets veranderd".to_owned()
            } else {
                format!("Platform: gesynchroniseerd ({})", parts.join(", "))
            }
        }
        Tray::Failed(e) => {
            // Een tooltip is kort: de eerste regel, hooguit 100 tekens
            let first: String = e.lines().next().unwrap_or("").chars().take(100).collect();
            format!("Platform: synchroniseren mislukt: {first}")
        }
    }
}

fn tray_text_en(state: Tray) -> String {
    match state {
        Tray::Idle => "Platform".to_owned(),
        Tray::Paused => "Platform: sync paused".to_owned(),
        Tray::Running => "Platform: syncing…".to_owned(),
        Tray::Done(c) => {
            let mut parts = Vec::new();
            if c.up > 0 {
                parts.push(format!("{} to the platform", c.up));
            }
            if c.down > 0 {
                parts.push(format!("{} downloaded", c.down));
            }
            if c.removed > 0 {
                parts.push(format!("{} removed", c.removed));
            }
            if c.conflicts > 0 {
                parts.push(format!("{} conflict(s)", c.conflicts));
            }
            if parts.is_empty() {
                "Platform: synced, nothing changed".to_owned()
            } else {
                format!("Platform: synced ({})", parts.join(", "))
            }
        }
        Tray::Failed(e) => {
            let first: String = e.lines().next().unwrap_or("").chars().take(100).collect();
            format!("Platform: sync failed: {first}")
        }
    }
}

/// Een telefoon met Linux (Droidian, postmarketOS: Phosh of Plasma Mobile). Daar is geen
/// systeemvak: sluiten stopt de app, en de instellingen opent een eigen snelkoppeling
/// ("Platform-instellingen", met --instellingen). PLATFORM_MOBIEL=1 forceert het.
fn mobile() -> bool {
    if std::env::var_os("PLATFORM_MOBIEL").is_some() {
        return true;
    }
    let desk = std::env::var("XDG_CURRENT_DESKTOP")
        .unwrap_or_default()
        .to_lowercase();
    desk.contains("phosh") || desk.contains("plasma-mobile") || desk.contains("lomiri")
}

fn wants_settings(args: &[String]) -> bool {
    args.iter().any(|a| a == "--instellingen")
}

fn main() {
    let shared: Shared = Arc::new(App {
        api: api::Api::new(),
        wake: Notify::new(),
        running: Mutex::new(false),
        last: Mutex::new(None),
        conflicts: Mutex::new(Vec::new()),
        now: Mutex::new(String::new()),
        watcher: std::sync::Mutex::new(None),
        update_asked: Mutex::new(None),
    });
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|handle, args, _| {
            if let Some(w) = show(handle) {
                if wants_settings(&args) {
                    open_settings(&w);
                }
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .manage(shared.clone())
        .invoke_handler(tauri::generate_handler![
            status,
            set_server,
            login,
            sso_status,
            sso_login,
            logout,
            choose_folder,
            clear_folder,
            add_folder,
            remove_folder,
            set_interval,
            set_limit,
            set_test_channel,
            sync_now,
            open_platform,
            check_update,
            update_now,
            app_version,
            open_folder,
            clear_conflicts,
            open_logs,
            set_virtual
        ])
        .setup(move |app| {
            log::line(&format!("start, versie {}", update::CURRENT));
            // Virtuele bestanden (0.4.0): weer verbinden als ze aan stonden (eigen draad: de
            // eerste vraag aan het platform mag de start niet ophouden)
            if let Some(vf) = config::load().virtual_folder {
                let app_v = shared.clone();
                std::thread::spawn(move || {
                    if let Err(e) = virtueel::start(app_v, vf) {
                        log::line(&format!("virtueel: {e:#}"));
                    }
                });
            }
            let open = MenuItem::with_id(
                app,
                "open",
                taal::t("Platform openen", "Open Platform"),
                true,
                None::<&str>,
            )?;
            let settings = MenuItem::with_id(
                app,
                "settings",
                taal::t("Instellingen", "Settings"),
                true,
                None::<&str>,
            )?;
            let now = MenuItem::with_id(
                app,
                "sync",
                taal::t("Nu synchroniseren", "Sync now"),
                true,
                None::<&str>,
            )?;
            // Map openen (0.2.9): de hoofdmap in Verkenner, Bestanden of Finder
            let folder = MenuItem::with_id(
                app,
                "folder",
                taal::t("Map openen", "Open folder"),
                true,
                None::<&str>,
            )?;
            let upd = MenuItem::with_id(
                app,
                "update",
                taal::t("Op updates controleren", "Check for updates"),
                true,
                None::<&str>,
            )?;
            // Starten bij aanmelden (0.2.2): een vinkje, zelf gebouwd in autostart.rs
            let login = CheckMenuItem::with_id(
                app,
                "autostart",
                taal::t("Starten bij aanmelden", "Start at sign-in"),
                true,
                autostart::enabled(),
                None::<&str>,
            )?;
            // Synchroniseren pauzeren (0.2.5): geen rondes tot het vinkje weer uit is
            let pause = CheckMenuItem::with_id(
                app,
                "pause",
                taal::t("Synchronisatie pauzeren", "Pause sync"),
                true,
                config::load().paused,
                None::<&str>,
            )?;
            let pause_item = pause.clone();
            // Het venster rechtsonder (0.3.0) aan of uit
            let progress = CheckMenuItem::with_id(
                app,
                "progress",
                taal::t("Voortgang tonen", "Show progress"),
                true,
                !config::load().hide_progress,
                None::<&str>,
            )?;
            let progress_item = progress.clone();
            let quit = MenuItem::with_id(
                app,
                "quit",
                taal::t("Afsluiten", "Quit"),
                true,
                None::<&str>,
            )?;
            let menu = Menu::with_items(
                app,
                &[
                    &open, &folder, &settings, &now, &pause, &progress, &upd, &login, &quit,
                ],
            )?;
            let login_item = login.clone();
            let tray_app = shared.clone();
            let tray = TrayIconBuilder::with_id("tray")
                .icon(app.default_window_icon().cloned().expect("icoon"))
                .tooltip("Platform")
                .menu(&menu)
                .on_menu_event(move |handle, event| match event.id().as_ref() {
                    "open" => {
                        if let Some(w) = show(handle) {
                            let _ = open_remote(&w);
                        }
                    }
                    "settings" => {
                        if let Some(w) = show(handle) {
                            open_settings(&w);
                        }
                    }
                    "sync" => tray_app.wake.notify_one(),
                    "folder" => {
                        // Nog geen map: het venster, om er een te kiezen
                        if open_folder(None).is_err() {
                            if let Some(w) = show(handle) {
                                open_settings(&w);
                            }
                        }
                    }
                    "update" => {
                        tauri::async_runtime::spawn(update::ask(
                            handle.clone(),
                            tray_app.clone(),
                            false,
                        ));
                    }
                    "autostart" => {
                        // Het vinkje is al omgezet; lukt het niet, dan terugzetten en melden
                        let want = !autostart::enabled();
                        if let Err(e) = autostart::set(want) {
                            log::line(&format!("starten bij aanmelden: {e:#}"));
                        }
                        let _ = login_item.set_checked(autostart::enabled());
                    }
                    "pause" => {
                        let on = !config::load().paused;
                        let _ = config::update(|c| c.paused = on);
                        let _ = pause_item.set_checked(on);
                        let text = tray_text(if on { Tray::Paused } else { Tray::Idle });
                        let _ = handle.tray_by_id("tray").map(|t| t.set_tooltip(Some(text)));
                        if !on {
                            // Weer aan: meteen een ronde
                            tray_app.wake.notify_one();
                        }
                    }
                    "progress" => {
                        let hide = !config::load().hide_progress;
                        let _ = config::update(|c| c.hide_progress = hide);
                        let _ = progress_item.set_checked(!hide);
                    }
                    "quit" => handle.exit(0),
                    _ => {}
                })
                .build(app);
            if let Err(e) = tray {
                // Zonder systeemvak (bv. op een telefoon) werkt de app gewoon verder
                log::line(&format!("geen systeemvak: {e}"));
            }
            watch(&shared);
            let handle = app.handle().clone();
            let loop_app = shared.clone();
            tauri::async_runtime::spawn(async move { sync_loop(handle, loop_app).await });
            tauri::async_runtime::spawn(update::auto(app.handle().clone(), shared.clone()));
            // Ingelogd en een adres: meteen naar het platform
            let cfg = config::load();
            let args: Vec<String> = std::env::args().collect();
            // Gestart bij het aanmelden: alleen het systeemvak, geen venster
            if args.iter().any(|a| a == autostart::HIDDEN) && !mobile() {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = w.hide();
                }
            }
            if cfg.server.is_some() && cfg.refresh_token.is_some() && !wants_settings(&args) {
                if let Some(w) = app.get_webview_window("main") {
                    let _ = open_remote(&w);
                }
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // Sluiten: naar het systeemvak; synchroniseren loopt door. Op een telefoon (geen
            // systeemvak) stopt de app gewoon.
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if mobile() {
                    return;
                }
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .build(tauri::generate_context!())
        .expect("de app kon niet starten")
        .run(|_handle, _event| {
            // macOS: een klik op het Dock-icoon toont het verborgen venster weer
            #[cfg(target_os = "macos")]
            if let tauri::RunEvent::Reopen { .. } = _event {
                show(_handle);
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tooltip_van_het_systeemvak() {
        let c = sync::Counts {
            up: 2,
            down: 0,
            conflicts: 1,
            removed: 0,
            conflict_paths: vec![],
        };
        assert_eq!(
            tray_text(Tray::Done(&c)),
            "Platform: gesynchroniseerd (2 naar het platform, 1 conflict(en))"
        );
        let none = sync::Counts {
            up: 0,
            down: 0,
            conflicts: 0,
            removed: 0,
            conflict_paths: vec![],
        };
        assert!(tray_text(Tray::Done(&none)).contains("niets veranderd"));
        let long = "x".repeat(300) + "\ntweede";
        let t = tray_text(Tray::Failed(&long));
        assert!(t.ends_with(&"x".repeat(100)));
        assert!(!t.contains("tweede"));
    }

    #[test]
    fn melding_bij_een_fout() {
        let (title, body) = failure_note(None, "Geen verbinding\ndetails").unwrap();
        assert!(title.contains("mislukt"));
        assert!(body.starts_with("Geen verbinding."));
        assert!(!body.contains("details"));
        assert!(failure_note(Some("vorige fout"), "nog een").is_none());
    }

    #[test]
    fn conflicten_onthouden() {
        let c = |n: u64| sync::Conflict {
            path: format!("p{n}"),
            dir: "/m".into(),
            at: n,
        };
        let mut list = vec![c(1)];
        remember(&mut list, &[c(2), c(3)]);
        assert_eq!(list, vec![c(2), c(3), c(1)]);
        let many: Vec<_> = (10..40).map(c).collect();
        remember(&mut list, &many);
        assert_eq!(list.len(), 20);
        assert_eq!(list[0], c(10));
    }

    #[test]
    fn tooltip_alle_tellers() {
        let c = sync::Counts {
            up: 1,
            down: 2,
            conflicts: 0,
            removed: 3,
            conflict_paths: vec![],
        };
        assert_eq!(
            tray_text(Tray::Done(&c)),
            "Platform: gesynchroniseerd (1 naar het platform, 2 binnengehaald, 3 weg)"
        );
        assert_eq!(tray_text(Tray::Idle), "Platform");
        assert!(tray_text(Tray::Paused).contains("gepauzeerd"));
        assert!(tray_text(Tray::Running).contains("bezig"));
        assert_eq!(
            tray_text(Tray::Failed("")),
            "Platform: synchroniseren mislukt: "
        );
    }

    #[test]
    fn melding_bij_conflicten() {
        assert!(conflict_note(&[]).is_none());
        let (title, body) = conflict_note(&["Docs/plan.odt".to_owned()]).unwrap();
        assert_eq!(title, "Platform: conflict");
        assert!(body.starts_with("Docs/plan.odt was hier"));
        let many: Vec<String> = (1..=5).map(|i| format!("f{i}.txt")).collect();
        let (title, body) = conflict_note(&many).unwrap();
        assert_eq!(title, "Platform: 5 conflicten");
        assert!(body.starts_with("f1.txt, f2.txt, f3.txt, …: beide"));
        assert!(!body.contains("f4.txt"));
    }
}
