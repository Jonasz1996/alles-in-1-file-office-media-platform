//! De lokale index (0.3.0): één SQLite-database in de map van de instellingen
//! (`index.sqlite`) in plaats van een JSON-bestand per map. Per gesynchroniseerde map (de
//! `key`: "main" of de hash van het pad) en per bestand: grootte en tijd hier, etag op het
//! platform, en of de verkenner het vinkje al kreeg (`emblem`).
//!
//! Een oude `sync-state*.json` wordt bij de eerste ronde ingelezen en daarna weggehaald.

use anyhow::Result;
use rusqlite::{params, Connection};
use std::collections::BTreeMap;
use std::path::Path;

use crate::sync::Seen;

pub type State = BTreeMap<String, Seen>;

const SCHEMA: &str = "
CREATE TABLE IF NOT EXISTS files (
    key    TEXT NOT NULL,
    path   TEXT NOT NULL,
    size   INTEGER NOT NULL,
    mtime  INTEGER NOT NULL,
    etag   TEXT NOT NULL,
    emblem INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key, path)
);
";

pub struct Index {
    db: Connection,
}

impl Index {
    /// De index in `dir` (de map van de instellingen), gemaakt als hij er nog niet is.
    pub fn open(dir: &Path) -> Result<Index> {
        std::fs::create_dir_all(dir)?;
        let db = Connection::open(dir.join("index.sqlite"))?;
        db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;")?;
        db.execute_batch(SCHEMA)?;
        Ok(Index { db })
    }

    /// In het geheugen (tests).
    #[cfg(test)]
    pub fn memory() -> Result<Index> {
        let db = Connection::open_in_memory()?;
        db.execute_batch(SCHEMA)?;
        Ok(Index { db })
    }

    /// De stand van één map. Is er nog niets en ligt er een oud JSON-bestand, dan dat
    /// (en het bestand gaat weg zodra de stand hier bewaard is).
    pub fn load(&self, key: &str, legacy: &Path) -> Result<State> {
        let mut stmt = self
            .db
            .prepare("SELECT path, size, mtime, etag FROM files WHERE key = ?1")?;
        let rows = stmt.query_map(params![key], |r| {
            Ok((
                r.get::<_, String>(0)?,
                Seen {
                    size: r.get::<_, i64>(1)? as u64,
                    mtime: r.get::<_, i64>(2)? as u64,
                    etag: r.get(3)?,
                },
            ))
        })?;
        let state: State = rows.collect::<std::result::Result<_, _>>()?;
        if !state.is_empty() {
            return Ok(state);
        }
        Ok(std::fs::read(legacy)
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default())
    }

    /// De nieuwe stand van één map, in één transactie. Wat niet veranderde, houdt zijn vinkje;
    /// wat nieuw of anders is, krijgt het opnieuw (emblem 0). Daarna mag het oude JSON weg.
    pub fn save(&mut self, key: &str, state: &State, legacy: &Path) -> Result<()> {
        let tx = self.db.transaction()?;
        {
            let mut old = tx.prepare("SELECT path, size, mtime, etag FROM files WHERE key = ?1")?;
            let before: BTreeMap<String, (i64, i64, String)> = old
                .query_map(params![key], |r| {
                    Ok((r.get(0)?, (r.get(1)?, r.get(2)?, r.get(3)?)))
                })?
                .collect::<std::result::Result<_, _>>()?;
            let mut put = tx.prepare(
                "INSERT INTO files (key, path, size, mtime, etag, emblem) VALUES (?1, ?2, ?3, ?4, ?5, 0)
                 ON CONFLICT (key, path) DO UPDATE SET size = ?3, mtime = ?4, etag = ?5, emblem = 0",
            )?;
            let mut del = tx.prepare("DELETE FROM files WHERE key = ?1 AND path = ?2")?;
            for (path, s) in state {
                let now = (s.size as i64, s.mtime as i64, s.etag.clone());
                if before.get(path) != Some(&now) {
                    put.execute(params![key, path, now.0, now.1, now.2])?;
                }
            }
            for path in before.keys().filter(|p| !state.contains_key(*p)) {
                del.execute(params![key, path])?;
            }
        }
        tx.commit()?;
        let _ = std::fs::remove_file(legacy);
        Ok(())
    }

    /// Alles van één map weg (de map werd losgemaakt of een andere gekozen).
    pub fn forget(&self, key: &str) -> Result<()> {
        self.db
            .execute("DELETE FROM files WHERE key = ?1", params![key])?;
        Ok(())
    }

    /// Bestanden die het vinkje in de verkenner nog niet kregen (hooguit `limit`).
    pub fn without_emblem(&self, key: &str, limit: usize) -> Result<Vec<String>> {
        let mut stmt = self
            .db
            .prepare("SELECT path FROM files WHERE key = ?1 AND emblem = 0 LIMIT ?2")?;
        let rows = stmt.query_map(params![key, limit as i64], |r| r.get(0))?;
        Ok(rows.collect::<std::result::Result<_, _>>()?)
    }

    pub fn mark_emblem(&mut self, key: &str, paths: &[String]) -> Result<()> {
        let tx = self.db.transaction()?;
        {
            let mut stmt =
                tx.prepare("UPDATE files SET emblem = 1 WHERE key = ?1 AND path = ?2")?;
            for p in paths {
                stmt.execute(params![key, p])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    /// Aantal bestanden en de totale grootte van één map (voor het venster).
    pub fn totals(&self, key: &str) -> Result<(u64, u64)> {
        Ok(self.db.query_row(
            "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM files WHERE key = ?1",
            params![key],
            |r| Ok((r.get::<_, i64>(0)? as u64, r.get::<_, i64>(1)? as u64)),
        )?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn seen(size: u64, etag: &str) -> Seen {
        Seen {
            size,
            mtime: 1,
            etag: etag.into(),
        }
    }

    #[test]
    fn bewaren_lezen_en_vinkjes() {
        let mut ix = Index::memory().unwrap();
        let none = Path::new("/bestaat/niet.json");
        assert!(ix.load("main", none).unwrap().is_empty());
        let mut s = State::new();
        s.insert("a.txt".into(), seen(1, "e1"));
        s.insert("map/b.txt".into(), seen(2, "e2"));
        ix.save("main", &s, none).unwrap();
        assert_eq!(ix.load("main", none).unwrap(), s);
        assert_eq!(ix.totals("main").unwrap(), (2, 3));
        assert_eq!(ix.without_emblem("main", 10).unwrap().len(), 2);
        ix.mark_emblem("main", &["a.txt".into(), "map/b.txt".into()])
            .unwrap();
        assert!(ix.without_emblem("main", 10).unwrap().is_empty());
        // b verandert, a niet, c is nieuw, a blijft; alleen b en c verliezen het vinkje
        s.insert("map/b.txt".into(), seen(5, "e3"));
        s.insert("c.txt".into(), seen(1, "e4"));
        ix.save("main", &s, none).unwrap();
        let mut todo = ix.without_emblem("main", 10).unwrap();
        todo.sort();
        assert_eq!(todo, vec!["c.txt".to_string(), "map/b.txt".to_string()]);
        // Weg uit de stand = weg uit de index; een andere map blijft los
        s.remove("a.txt");
        ix.save("main", &s, none).unwrap();
        ix.save("x", &s, none).unwrap();
        assert_eq!(ix.totals("main").unwrap().0, 2);
        ix.forget("main").unwrap();
        assert_eq!(ix.totals("main").unwrap().0, 0);
        assert_eq!(ix.totals("x").unwrap().0, 2);
    }

    #[test]
    fn oude_json_inlezen() {
        let dir = std::env::temp_dir().join(format!("platform-ix-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let legacy = dir.join("sync-state.json");
        let mut s = State::new();
        s.insert("oud.txt".into(), seen(3, "e9"));
        std::fs::write(&legacy, serde_json::to_vec(&s).unwrap()).unwrap();
        let mut ix = Index::open(&dir).unwrap();
        let got = ix.load("main", &legacy).unwrap();
        assert_eq!(got, s);
        ix.save("main", &got, &legacy).unwrap();
        assert!(!legacy.exists());
        assert_eq!(ix.load("main", &legacy).unwrap(), s);
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
