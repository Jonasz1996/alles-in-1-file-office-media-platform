//! Nederlands of Engels (0.4.3, tweetaligheid): volgens de taal van het systeem. Het systeemvak,
//! de meldingen en de fouten die het venster toont; het venster zelf kiest in ui/index.html.

use std::sync::OnceLock;

#[cfg(not(test))]
pub fn en() -> bool {
    static EN: OnceLock<bool> = OnceLock::new();
    *EN.get_or_init(|| {
        sys_locale::get_locale()
            .map(|l| l.to_lowercase().starts_with("en"))
            .unwrap_or(false)
    })
}

/// In de tests altijd Nederlands (de verwachte teksten staan in het Nederlands).
#[cfg(test)]
pub fn en() -> bool {
    let _ = OnceLock::<bool>::new;
    false
}

/// De tekst in de taal van het systeem.
pub fn t(nl: &'static str, en_text: &'static str) -> &'static str {
    if en() {
        en_text
    } else {
        nl
    }
}
