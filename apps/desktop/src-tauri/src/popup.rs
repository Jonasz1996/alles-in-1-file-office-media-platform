//! Het venster rechtsonder (0.3.0): tijdens een ronde met echte overdrachten een klein venster
//! met wat er gebeurt (bestand, omhoog of omlaag, hoeveel al), daarna kort de uitkomst en dan
//! weer weg. Geen focus, niet in de taakbalk, altijd bovenop. Uit te zetten in het systeemvak
//! ("Voortgang tonen"). Op een telefoon niet (geen plek).

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, WebviewUrl, WebviewWindowBuilder};

pub const LABEL: &str = "status";
const WIDTH: f64 = 340.0;
const HEIGHT: f64 = 96.0;
/// Ruimte tot de rand (en de taakbalk onderaan)
const MARGIN: f64 = 16.0;
const TASKBAR: f64 = 56.0;

#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Progress {
    /// "up", "down" of "done"
    pub kind: &'static str,
    pub path: String,
    /// Hoeveel bestanden deze ronde al over en weer gingen
    pub moved: u32,
    /// Bij "done": de samenvatting (zoals de tooltip)
    pub text: String,
}

/// Linksboven van het venster, zodat het rechtsonder op het scherm staat (in fysieke pixels).
pub fn corner(screen_w: u32, screen_h: u32, scale: f64) -> (i32, i32) {
    let w = ((WIDTH + MARGIN) * scale) as i32;
    let h = ((HEIGHT + MARGIN + TASKBAR) * scale) as i32;
    ((screen_w as i32 - w).max(0), (screen_h as i32 - h).max(0))
}

fn window(app: &AppHandle) -> Option<tauri::WebviewWindow> {
    if let Some(w) = app.get_webview_window(LABEL) {
        return Some(w);
    }
    WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App("status.html".into()))
        .title("Platform")
        .inner_size(WIDTH, HEIGHT)
        .resizable(false)
        .decorations(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .focused(false)
        .visible(false)
        .build()
        .ok()
}

/// Tonen (rechtsonder op het hoofdscherm) en de stand doorgeven.
pub fn show(app: &AppHandle, p: &Progress) {
    let Some(w) = window(app) else { return };
    if !w.is_visible().unwrap_or(false) {
        if let Ok(Some(m)) = w.primary_monitor() {
            let size = m.size();
            let (x, y) = corner(size.width, size.height, m.scale_factor());
            let pos = m.position();
            let _ = w.set_position(PhysicalPosition::new(pos.x + x, pos.y + y));
        }
        let _ = w.show();
    }
    let _ = app.emit_to(LABEL, "voortgang", p);
}

/// De uitkomst tonen en na enkele seconden weer verbergen.
pub fn finish(app: &AppHandle, p: Progress) {
    let Some(w) = app.get_webview_window(LABEL) else {
        return;
    };
    if !w.is_visible().unwrap_or(false) {
        return;
    }
    let _ = app.emit_to(LABEL, "voortgang", &p);
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(std::time::Duration::from_secs(5)).await;
        let _ = w.hide();
    });
}

#[cfg(test)]
mod tests {
    #[test]
    fn rechtsonder() {
        // 1920x1080 op 100 %: 340+16 van rechts, 96+16+56 van onder
        assert_eq!(super::corner(1920, 1080, 1.0), (1564, 912));
        // 200 %: alles dubbel
        assert_eq!(super::corner(3840, 2160, 2.0), (3128, 1824));
        // Een piepklein scherm: nooit negatief
        assert_eq!(super::corner(100, 100, 1.0), (0, 0));
    }
}
