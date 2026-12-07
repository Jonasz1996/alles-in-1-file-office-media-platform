//! De stand in de verkenner (0.3.0). Linux: een embleem via de metadata van GIO
//! (`gio set … metadata::emblems`), dat Bestanden (Nautilus), Nemo en Caja tonen: een vinkje
//! (`emblem-default`) voor een gesynchroniseerd bestand, een uitroepteken
//! (`emblem-important`) bij een conflict. Hooguit `PER_ROUND` bestanden per ronde, zodat de
//! eerste ronde van een grote map niet blijft hangen; de index onthoudt wat al een vinkje heeft.
//!
//! Windows en macOS: nog niets hier. Daar komt de stand met de bestanden op aanvraag
//! (Cloud Files API op Windows), die de verkenner zelf als wolk en vinkje toont.

use std::path::Path;

use crate::index::Index;
use crate::sync::Conflict;

pub const PER_ROUND: usize = 500;

/// Het embleem voor een pad: een conflict wint.
pub fn emblem_for(path: &str, conflicts: &[Conflict]) -> &'static str {
    if conflicts.iter().any(|c| c.path == path) {
        "emblem-important"
    } else {
        "emblem-default"
    }
}

#[cfg(target_os = "linux")]
fn set(file: &Path, emblem: &str) -> bool {
    std::process::Command::new("gio")
        .args(["set", "-t", "stringv"])
        .arg(file)
        .args(["metadata::emblems", emblem])
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

#[cfg(target_os = "linux")]
fn available() -> bool {
    use std::sync::OnceLock;
    static GIO: OnceLock<bool> = OnceLock::new();
    *GIO.get_or_init(|| {
        std::process::Command::new("gio")
            .arg("help")
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
    })
}

/// Na een ronde: emblemen zetten voor wat nieuw of veranderd is. Fouten zijn niet erg (geen
/// GIO, een bestandssysteem zonder metadata): dan blijft het bij geen embleem.
pub fn apply(ix: &mut Index, key: &str, folder: &Path, conflicts: &[Conflict]) {
    #[cfg(target_os = "linux")]
    {
        if !available() {
            return;
        }
        let Ok(todo) = ix.without_emblem(key, PER_ROUND) else {
            return;
        };
        let mut done = Vec::with_capacity(todo.len());
        for path in todo {
            let file = folder.join(&path);
            if !file.exists() || set(&file, emblem_for(&path, conflicts)) {
                done.push(path);
            }
        }
        let _ = ix.mark_emblem(key, &done);
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (ix, key, folder, conflicts);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn conflict_wint() {
        let c = vec![Conflict {
            path: "a/b.txt".into(),
            dir: "/x".into(),
            at: 0,
        }];
        assert_eq!(emblem_for("a/b.txt", &c), "emblem-important");
        assert_eq!(emblem_for("a/c.txt", &c), "emblem-default");
    }
}
