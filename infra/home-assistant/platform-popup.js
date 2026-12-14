// Helper voor Home Assistant (optioneel, docs/inbedden.md): sluit het inlogvenster dat media opent
// (Thuis → Home Assistant → Inloggen) zodra je in Home Assistant bent ingelogd, en zegt dat aan
// media, dat dan het kader herlaadt. Zonder deze helper werkt het ook: dan sluit je het venster zelf.
//
// Laden als extra module van de frontend van Home Assistant (README.md hiernaast). Doet niets in een
// gewoon venster of tabblad: alleen in het venster dat media opende (naam platform-ha-login). Hier
// gebeurt geen login en geen SSO: het inloggen zelf blijft volledig in Home Assistant.
(() => {
  const NAME = "platform-ha-login";
  const DONE = "platform-ha-ingelogd";
  try {
    // De naam van het venster kan wegvallen onderweg (de login van SSO loopt via een andere site):
    // daarom ook onthouden in sessionStorage (per tabblad, per site)
    if (window.name === NAME) sessionStorage.setItem(NAME, "1");
    if (sessionStorage.getItem(NAME) !== "1") return;
  } catch (e) {
    return;
  }
  const loggedIn = () => {
    try {
      return !location.pathname.startsWith("/auth/") && Boolean(localStorage.getItem("hassTokens"));
    } catch (e) {
      return false;
    }
  };
  const finish = () => {
    try {
      sessionStorage.removeItem(NAME);
    } catch (e) {
      // niets
    }
    try {
      // Geen geheim in het bericht: alleen "klaar"
      if (window.opener) window.opener.postMessage({ type: DONE }, "*");
    } catch (e) {
      // niets
    }
    setTimeout(() => window.close(), 300);
  };
  if (loggedIn()) {
    finish();
    return;
  }
  let rounds = 0;
  const timer = setInterval(() => {
    if (loggedIn()) {
      clearInterval(timer);
      finish();
    } else if (++rounds > 1200) {
      clearInterval(timer); // na 10 minuten niet meer kijken
    }
  }, 500);
})();
