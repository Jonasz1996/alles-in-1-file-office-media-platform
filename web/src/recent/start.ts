// De eerste pagina na het inloggen (BACKLOG punt 46): / (Bestanden) of /vandaag, in deze browser.
// Klein en zonder imports: App.tsx gebruikt het in de eerste lading.

const KEY = "startpagina";

export function startPage(): "/vandaag" | null {
  try {
    return localStorage.getItem(KEY) === "/vandaag" ? "/vandaag" : null;
  } catch {
    return null;
  }
}

export function setStartPage(page: "/vandaag" | null): void {
  try {
    if (page) localStorage.setItem(KEY, page);
    else localStorage.removeItem(KEY);
  } catch {
    // privévenster of geen opslag: dan alleen niet onthouden
  }
}
