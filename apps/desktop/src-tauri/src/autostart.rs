//! Starten bij aanmelden (desktop 0.2.2), zonder extra crate: per systeem het gewone mechanisme.
//!
//! - **Windows**: de waarde `Platform` onder `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`
//!   (met `reg.exe`, zonder consolevenster).
//! - **Linux**: `~/.config/autostart/platform.desktop` (XDG autostart; GNOME, KDE, Xfce, …).
//! - **macOS**: `~/Library/LaunchAgents/org.platform.desktop.plist` met RunAtLoad.
//!
//! De app start dan met `--verborgen`: alleen in het systeemvak, het synchroniseren loopt.

use anyhow::{bail, Context, Result};
use std::path::{Path, PathBuf};

/// Het argument waarmee de app bij het aanmelden start: geen venster, alleen het systeemvak.
pub const HIDDEN: &str = "--verborgen";

#[cfg(target_os = "windows")]
const RUN_KEY: &str = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run";

/// De inhoud van het .desktop-bestand voor XDG autostart.
pub fn desktop_entry(exe: &Path) -> String {
    // Exec: aanhalingstekens rond het pad; \ " ` $ krijgen een backslash (Desktop Entry spec)
    let mut quoted = String::new();
    for c in exe.to_string_lossy().chars() {
        if matches!(c, '\\' | '"' | '`' | '$') {
            quoted.push('\\');
        }
        quoted.push(c);
    }
    format!(
        "[Desktop Entry]\nType=Application\nName=Platform\nComment=Synchroniseren met het platform\n\
         Exec=\"{quoted}\" {HIDDEN}\nX-GNOME-Autostart-enabled=true\nTerminal=false\n"
    )
}

/// De LaunchAgent voor macOS.
pub fn launch_agent(exe: &Path) -> String {
    let path = xml_escape(&exe.to_string_lossy());
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
         <!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n\
         <plist version=\"1.0\">\n<dict>\n\
         \t<key>Label</key>\n\t<string>org.platform.desktop</string>\n\
         \t<key>ProgramArguments</key>\n\t<array>\n\t\t<string>{path}</string>\n\t\t<string>{HIDDEN}</string>\n\t</array>\n\
         \t<key>RunAtLoad</key>\n\t<true/>\n\
         </dict>\n</plist>\n"
    )
}

fn xml_escape(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

/// Het bestand dat het aanmelden start (Linux en macOS), of None (Windows: het register).
fn file() -> Option<PathBuf> {
    if cfg!(target_os = "macos") {
        Some(dirs::home_dir()?.join("Library/LaunchAgents/org.platform.desktop.plist"))
    } else if cfg!(target_os = "windows") {
        None
    } else {
        Some(dirs::config_dir()?.join("autostart/platform.desktop"))
    }
}

#[cfg(target_os = "windows")]
fn reg(args: &[&str]) -> Result<bool> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let status = std::process::Command::new("reg")
        .args(args)
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
        .context("reg.exe")?;
    Ok(status.success())
}

/// Start de app nu bij het aanmelden?
pub fn enabled() -> bool {
    #[cfg(target_os = "windows")]
    {
        reg(&["query", RUN_KEY, "/v", "Platform"]).unwrap_or(false)
    }
    #[cfg(not(target_os = "windows"))]
    {
        file().map(|f| f.is_file()).unwrap_or(false)
    }
}

/// Aan- of uitzetten.
pub fn set(on: bool) -> Result<()> {
    let exe = std::env::current_exe().context("waar staat de app")?;
    #[cfg(target_os = "windows")]
    {
        let _ = file();
        let ok = if on {
            let value = format!("\"{}\" {HIDDEN}", exe.display());
            reg(&[
                "add", RUN_KEY, "/v", "Platform", "/t", "REG_SZ", "/d", &value, "/f",
            ])?
        } else {
            reg(&["delete", RUN_KEY, "/v", "Platform", "/f"])? || !enabled()
        };
        if !ok {
            bail!("het register kon niet aangepast worden");
        }
        Ok(())
    }
    #[cfg(not(target_os = "windows"))]
    {
        let Some(path) = file() else {
            bail!("geen map voor autostart");
        };
        if on {
            if let Some(dir) = path.parent() {
                std::fs::create_dir_all(dir).context("map voor autostart")?;
            }
            let text = if cfg!(target_os = "macos") {
                launch_agent(&exe)
            } else {
                desktop_entry(&exe)
            };
            std::fs::write(&path, text).context("autostart schrijven")?;
        } else if path.exists() {
            std::fs::remove_file(&path).context("autostart weghalen")?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn desktop_entry_met_aanhalingstekens() {
        let text = desktop_entry(Path::new("/opt/Platform \"x\"/platform"));
        assert!(text.contains("Exec=\"/opt/Platform \\\"x\\\"/platform\" --verborgen\n"));
        assert!(text.starts_with("[Desktop Entry]\n"));
    }

    #[test]
    fn launch_agent_ontsnapt_xml() {
        let text = launch_agent(Path::new("/Applications/A&B.app/Contents/MacOS/platform"));
        assert!(text.contains("<string>/Applications/A&amp;B.app/Contents/MacOS/platform</string>"));
        assert!(text.contains("<string>--verborgen</string>"));
        assert!(text.contains("<key>RunAtLoad</key>"));
    }
}
