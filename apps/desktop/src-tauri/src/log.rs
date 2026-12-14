//! Logboek (desktop 0.2.12): een tekstbestand per dag in `<instellingen>/logs`, de laatste 7.
//!
//! Op Windows is er geen console, dus `eprintln!` ziet niemand. Hier komen de start, de rondes
//! waarin iets veranderde, conflicten en fouten; nooit tokens of wachtwoorden (alleen wat de
//! app zelf als tekst maakt). *Logboek openen* in het venster opent de map.

use std::io::Write;
use std::path::{Path, PathBuf};

const KEEP: usize = 7;
const MAX_LINE: usize = 500;

pub fn dir() -> PathBuf {
    crate::config::dir().join("logs")
}

/// Eén regel in het logboek van vandaag (en op de console); een fout bij het schrijven negeren
pub fn line(text: &str) {
    eprintln!("{text}");
    let secs = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let _ = write(&dir(), secs, text);
}

/// "2026-11-30 20:15:03Z tekst" (UTC), op één regel en hooguit MAX_LINE tekens
fn format(secs: u64, text: &str) -> String {
    let day = &crate::sync::stamp(secs)[..10];
    let rest = secs % 86_400;
    let one: String = text
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(MAX_LINE)
        .collect();
    format!(
        "{day} {:02}:{:02}:{:02}Z {one}",
        rest / 3600,
        rest % 3600 / 60,
        rest % 60
    )
}

fn write(dir: &Path, secs: u64, text: &str) -> std::io::Result<()> {
    std::fs::create_dir_all(dir)?;
    let path = dir.join(format!("{}.log", &crate::sync::stamp(secs)[..10]));
    let new = !path.exists();
    let mut f = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)?;
    writeln!(f, "{}", format(secs, text))?;
    if new {
        prune(dir)?;
    }
    Ok(())
}

/// Alleen de laatste KEEP dagen bewaren (de namen sorteren op datum)
fn prune(dir: &Path) -> std::io::Result<()> {
    let mut logs: Vec<PathBuf> = std::fs::read_dir(dir)?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| p.extension().is_some_and(|x| x == "log"))
        .collect();
    logs.sort();
    let extra = logs.len().saturating_sub(KEEP);
    for old in &logs[..extra] {
        let _ = std::fs::remove_file(old);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn regel_en_opruimen() {
        // 2026-11-30 20:15:03 UTC
        let t = 1_796_069_703;
        assert_eq!(
            format(t, "ronde\nklaar"),
            "2026-11-30 20:15:03Z ronde klaar"
        );
        assert_eq!(format(t, &"x".repeat(900)).len(), 21 + MAX_LINE);
        let dir = std::env::temp_dir().join(format!("platform-log-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        for day in 0..10u64 {
            write(&dir, t + day * 86_400, "regel").unwrap();
        }
        write(&dir, t + 9 * 86_400 + 60, "nog een").unwrap();
        let mut names: Vec<String> = std::fs::read_dir(&dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        names.sort();
        assert_eq!(names.len(), KEEP);
        assert_eq!(names.first().unwrap(), "2026-12-03.log");
        let last = std::fs::read_to_string(dir.join("2026-12-09.log")).unwrap();
        assert_eq!(last.lines().count(), 2);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
