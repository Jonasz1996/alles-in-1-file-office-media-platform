//! Bestanden overslaan met `.platformignore` bovenaan een gesynchroniseerde map (desktop 0.2.10).
//!
//! Eén patroon per regel, `#` is commentaar. `*` is om het even wat (behalve `/`), `?` één teken.
//! Een patroon zonder `/` geldt voor de naam, waar ook in de map (`*.tmp`, `Thumbs.db`); met een
//! `/` erin geldt het voor het pad vanaf de map (`Werk/oud/*`). Eindigt het op `/`, dan alleen
//! voor mappen (`node_modules/`). Wat overgeslagen wordt, blijft aan beide kanten gewoon staan:
//! de app uploadt, downloadt en verwijdert het niet. Het bestand zelf begint met een punt en gaat
//! dus ook niet mee: het geldt alleen op deze computer.

use std::path::Path;

pub const FILE: &str = ".platformignore";
const MAX_LINES: usize = 1000;
const MAX_LEN: usize = 500;

#[derive(Debug, Default)]
pub struct Ignore {
    rules: Vec<Rule>,
}

#[derive(Debug)]
struct Rule {
    pattern: String,
    dir_only: bool,
    path: bool,
}

impl Ignore {
    pub fn parse(text: &str) -> Ignore {
        let rules = text
            .lines()
            .map(str::trim)
            .filter(|l| !l.is_empty() && !l.starts_with('#') && l.len() <= MAX_LEN)
            .take(MAX_LINES)
            .filter_map(|l| {
                let dir_only = l.ends_with('/');
                let l = l.trim_end_matches('/').trim_start_matches('/');
                (!l.is_empty()).then(|| Rule {
                    pattern: l.to_owned(),
                    dir_only,
                    path: l.contains('/'),
                })
            })
            .collect();
        Ignore { rules }
    }

    /// Het bestand van deze map; geen bestand (of onleesbaar): niets extra overslaan
    pub fn load(folder: &Path) -> Ignore {
        std::fs::read_to_string(folder.join(FILE))
            .map(|t| Ignore::parse(&t))
            .unwrap_or_default()
    }

    /// `path` is het pad vanaf de map met `/` ("Werk/plan.odt"), `name` het laatste stuk
    pub fn skips(&self, path: &str, name: &str, is_dir: bool) -> bool {
        self.rules
            .iter()
            .any(|r| (!r.dir_only || is_dir) && glob(&r.pattern, if r.path { path } else { name }))
    }
}

/// `*` (niet over een `/`) en `?`, de rest letterlijk
fn glob(pattern: &str, text: &str) -> bool {
    let p: Vec<char> = pattern.chars().collect();
    let t: Vec<char> = text.chars().collect();
    let (mut pi, mut ti) = (0, 0);
    let mut star: Option<(usize, usize)> = None;
    while ti < t.len() {
        if pi < p.len() && (p[pi] == '?' && t[ti] != '/' || p[pi] == t[ti] && p[pi] != '*') {
            pi += 1;
            ti += 1;
        } else if pi < p.len() && p[pi] == '*' {
            star = Some((pi, ti));
            pi += 1;
        } else if let Some((sp, st)) = star.filter(|&(_, st)| t[st] != '/') {
            pi = sp + 1;
            ti = st + 1;
            star = Some((sp, st + 1));
        } else {
            return false;
        }
    }
    p[pi..].iter().all(|&c| c == '*')
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn patronen() {
        assert!(glob("*.tmp", "a.tmp"));
        assert!(glob("*", "x"));
        assert!(!glob("*.tmp", "a.tmp.txt"));
        assert!(glob("plan-?.odt", "plan-1.odt"));
        assert!(!glob("plan-?.odt", "plan-10.odt"));
        assert!(glob("Werk/oud/*", "Werk/oud/a.txt"));
        assert!(!glob("Werk/*", "Werk/oud/a.txt"));
        assert!(glob("a*b*c", "aXXbYYc"));
        assert!(!glob("a*b*c", "aXXbYY"));
    }

    #[test]
    fn regels() {
        let i = Ignore::parse("# commentaar\n\n*.tmp\nnode_modules/\nWerk/oud/*\n /Privé/ \n");
        assert!(i.skips("a.tmp", "a.tmp", false));
        assert!(i.skips("Diep/in/b.tmp", "b.tmp", false));
        assert!(i.skips("app/node_modules", "node_modules", true));
        assert!(!i.skips("node_modules", "node_modules", false)); // een bestand met die naam
        assert!(i.skips("Werk/oud/x.odt", "x.odt", false));
        assert!(!i.skips("Werk/x.odt", "x.odt", false));
        assert!(i.skips("Privé", "Privé", true));
        assert!(!i.skips("plan.odt", "plan.odt", false));
        assert!(!Ignore::parse("").skips("a", "a", false));
        assert!(!Ignore::parse("/\n#x\n").skips("a", "a", true));
    }
}
