// Screenshots voor de README en de documentatiesite, met demo-gegevens (nooit echte data).
// Start eerst een lege server (zie README.md in deze map), dan:
//   node tools/screenshots/maak.mjs http://127.0.0.1:18080 docs-site/docs/assets/screenshots
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";

// Playwright zoals het op de machine staat (globaal of in web/node_modules)
const { chromium } = createRequire(import.meta.url)("playwright");

const base = process.argv[2] ?? "http://127.0.0.1:18080";
const out = process.argv[3] ?? "docs-site/docs/assets/screenshots";
const EMAIL = "admin@example.com";
const PASSWORD = "demo-wachtwoord-123";
mkdirSync(out, { recursive: true });

async function api(path, init = {}, token) {
  const r = await fetch(base + path, {
    ...init,
    headers: { "content-type": "application/json", ...(token ? { authorization: `Bearer ${token}` } : {}), ...init.headers },
  });
  if (!r.ok && r.status !== 409) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.status === 204 ? null : r.json().catch(() => null);
}

// Het beheerdersaccount (eerste bezoek) of inloggen
let tokens = await fetch(base + "/api/v1/auth/setup", {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ email: EMAIL, display_name: "Demo Admin", password: PASSWORD }),
}).then((r) => (r.ok ? r.json() : null));
tokens ??= await api("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ email: EMAIL, password: PASSWORD }) });
const token = tokens.access_token;

// Demo-mappen en -bestanden
const root = await api("/api/v1/files/root", {}, token);
for (const name of ["Documents", "Photos", "Projects", "Music", "Shared with family"]) {
  await api(`/api/v1/files/${root.folder.id}/folders`, { method: "POST", body: JSON.stringify({ name }) }, token).catch(() => null);
}

const browser = await chromium.launch();
for (const locale of ["en", "nl"]) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, locale, colorScheme: "light" });
  await ctx.addInitScript(([l]) => localStorage.setItem("platform-locale", l), [locale]);
  const page = await ctx.newPage();
  await page.goto(base + "/login");
  await page.screenshot({ path: `${out}/login-${locale}.png` });
  await page.getByLabel(/e-?mail/i).fill(EMAIL);
  await page.getByLabel(/wachtwoord|password/i).first().fill(PASSWORD);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(2500);
  for (const [name, path] of [
    ["files", "/"],
    ["admin", "/beheer"],
    ["plugins", "/beheer/plugins"],
    ["updates", "/beheer/over-updates"],
  ]) {
    await page.goto(base + path);
    await page.waitForTimeout(2000);
    await page.screenshot({ path: `${out}/${name}-${locale}.png` });
  }
  await ctx.close();
}
await browser.close();
console.log("klaar:", out);
