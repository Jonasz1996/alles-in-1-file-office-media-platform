//! De instellingen van de app, in een JSON-bestand in de map voor instellingen van deze
//! gebruiker (Windows: %APPDATA%\org.platform.desktop, Linux: ~/.config/org.platform.desktop),
//! alleen leesbaar voor de gebruiker zelf. Het refresh-token staat erin: wie dat heeft, is
//! ingelogd. Uitloggen wist het (en trekt het op het platform in).

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct Config {
    pub server: Option<String>,
    pub refresh_token: Option<String>,
    pub user: Option<String>,
    /// De map van deze computer die met het platform gelijk blijft
    pub folder: Option<PathBuf>,
    /// De map op het platform (id); leeg: de app maakt "<naam van de map>" in de hoofdmap
    pub remote_folder: Option<String>,
    /// Elke zoveel minuten een ronde (en meteen na een wijziging in de map)
    #[serde(default = "default_interval")]
    pub interval_min: u64,
    pub last_run: Option<u64>,
    pub last_error: Option<String>,
    /// Synchroniseren gepauzeerd (0.2.5, systeemvak): geen rondes tot het weer aan staat
    #[serde(default)]
    pub paused: bool,
    /// Hooguit zoveel KB/s per richting (0.2.7); 0: geen grens
    #[serde(default)]
    pub limit_kbps: u64,
    /// Meer mappen (0.2.8): elk met hun eigen map op het platform en hun eigen stand
    #[serde(default)]
    pub extra: Vec<Extra>,
    /// Het venster rechtsonder tijdens een ronde (0.3.0); standaard aan
    #[serde(default)]
    pub hide_progress: bool,
    /// Virtuele bestanden (0.4.0, alleen Windows): deze map toont alles van het platform, maar
    /// een bestand komt pas binnen als je het opent (wolkje → vinkje). Leeg: uit
    #[serde(default)]
    pub virtual_folder: Option<PathBuf>,
    /// Updatekanaal (0.4.1): ook testversies (elke build van de hoofdlijn) in plaats van alleen
    /// stabiele (tags clients-v*). Standaard uit
    #[serde(default)]
    pub test_channel: bool,
}

impl Config {
    /// "stabiel" of "test", voor `?kanaal=` op /api/v1/apps
    pub fn channel(&self) -> &'static str {
        if self.test_channel {
            "test"
        } else {
            "stabiel"
        }
    }
}

/// Een extra map van deze computer en zijn map op het platform (id; leeg: nog te maken).
#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Extra {
    pub folder: PathBuf,
    pub remote_folder: Option<String>,
}

fn default_interval() -> u64 {
    15
}

pub fn dir() -> PathBuf {
    dirs::config_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join("org.platform.desktop")
}

fn path() -> PathBuf {
    dir().join("config.json")
}

pub fn state_path() -> PathBuf {
    dir().join("sync-state.json")
}

/// De stand van een extra map: een eigen bestand per map (de hash van het pad).
pub fn extra_state_path(folder: &Path) -> PathBuf {
    dir().join(format!("sync-state-{}.json", path_key(folder)))
}

/// 16 hex-tekens uit het pad (puur, getest).
pub fn path_key(folder: &Path) -> String {
    let digest = Sha256::digest(folder.to_string_lossy().as_bytes());
    digest.iter().take(8).map(|b| format!("{b:02x}")).collect()
}

/// Mag deze map erbij? Niet dezelfde als of binnen/boven een map die al synchroniseert.
pub fn overlaps(new: &Path, existing: &[&Path]) -> bool {
    existing
        .iter()
        .any(|e| new == *e || new.starts_with(e) || e.starts_with(new))
}

impl Config {
    /// Alle mappen die de app synchroniseert: de hoofdmap eerst, dan de extra mappen
    pub fn folders(&self) -> Vec<PathBuf> {
        self.folder
            .iter()
            .cloned()
            .chain(self.extra.iter().map(|e| e.folder.clone()))
            .collect()
    }
}

/// Ligt `path` in (of is het) een van deze mappen, zonder ".." om eruit te klimmen? Het venster
/// mag alleen zo'n map laten openen, geen willekeurig pad (0.2.9).
pub fn inside(path: &Path, roots: &[PathBuf]) -> bool {
    !path
        .components()
        .any(|c| matches!(c, std::path::Component::ParentDir))
        && roots.iter().any(|r| path.starts_with(r))
}

pub fn load() -> Config {
    std::fs::read(path())
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or_default()
}

pub fn save(cfg: &Config) -> anyhow::Result<()> {
    std::fs::create_dir_all(dir())?;
    let tmp = path().with_extension("tmp");
    std::fs::write(&tmp, serde_json::to_vec_pretty(cfg)?)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o600))?;
    }
    std::fs::rename(tmp, path())?;
    Ok(())
}

/// Lezen, aanpassen en meteen bewaren: altijd op de nieuwste stand van het bestand. Nooit een
/// eerder geladen Config bewaren: het refresh-token kan intussen vervangen zijn (dan zou het
/// oude, al gebruikte token terugkomen en trekt het platform de hele login in).
pub fn update(change: impl FnOnce(&mut Config)) -> anyhow::Result<Config> {
    let mut cfg = load();
    change(&mut cfg);
    save(&cfg)?;
    Ok(cfg)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kanaal_standaard_stabiel() {
        // Een config van voor 0.4.1 (zonder test_channel): stabiel
        let old: Config =
            serde_json::from_str(r#"{"server":"https://x","interval_min":15}"#).unwrap();
        assert_eq!(old.channel(), "stabiel");
        let mut test = old.clone();
        test.test_channel = true;
        assert_eq!(test.channel(), "test");
    }

    #[test]
    fn sleutel_en_overlap() {
        let a = Path::new("/home/jonas/Documenten");
        assert_eq!(path_key(a).len(), 16);
        assert_eq!(path_key(a), path_key(Path::new("/home/jonas/Documenten")));
        assert_ne!(path_key(a), path_key(Path::new("/home/jonas/Foto's")));
        let b = Path::new("/home/jonas/Foto's");
        assert!(!overlaps(b, &[a]));
        assert!(overlaps(a, &[a]));
        assert!(overlaps(Path::new("/home/jonas/Documenten/Werk"), &[a]));
        assert!(overlaps(Path::new("/home/jonas"), &[a]));
        // Een oude instelling zonder extra mappen leest nog
        let cfg: Config = serde_json::from_str(r#"{"server":null,"refresh_token":null,"user":null,"folder":null,"remote_folder":null,"last_run":null,"last_error":null}"#).unwrap();
        assert!(cfg.extra.is_empty());
    }

    #[test]
    fn alleen_binnen_een_map() {
        let roots = vec![PathBuf::from("/home/jonas/Documenten")];
        assert!(inside(Path::new("/home/jonas/Documenten"), &roots));
        assert!(inside(
            Path::new("/home/jonas/Documenten/Werk/a (conflict).txt"),
            &roots
        ));
        assert!(!inside(Path::new("/home/jonas/Documenten/../.ssh"), &roots));
        assert!(!inside(Path::new("/home/jonas/Documenten2"), &roots));
        assert!(!inside(Path::new("/etc"), &roots));
        assert!(!inside(Path::new("/home/jonas/Documenten"), &[]));
        let cfg = Config {
            folder: Some(PathBuf::from("/a")),
            extra: vec![Extra {
                folder: PathBuf::from("/b"),
                remote_folder: None,
            }],
            ..Default::default()
        };
        assert_eq!(
            cfg.folders(),
            vec![PathBuf::from("/a"), PathBuf::from("/b")]
        );
    }
}
