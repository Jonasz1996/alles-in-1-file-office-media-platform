// Aanvulling van het platform op Moonlight Web (plugin gaming, docs/gaming.md, Jonas 8-12).
// start.sh zet dit script in index.html en stream.html van Moonlight Web, vóór de app zelf. Het
// doet drie dingen en raakt verder niets:
// 1. Standaardinstellingen, één keer per browser: muis "Relative" (vast in het beeld, zoals in
//    een spel), volledig scherm bij de eerste klik in de stream (in Relative zet Moonlight Web dan
//    ook de muis vast) en H.265 als de browser dat via WebRTC kan afspelen. Wat je daarna in de
//    instellingen van Moonlight Web zelf kiest, blijft staan.
// 2. Ingebed in media (iframe): een spel opent in hetzelfde kader in plaats van in een nieuw
//    tabblad (Moonlight Web opent de stream anders met window.open). Afsluiten brengt je terug
//    naar de lijst, ook in het kader (Moonlight Web zelf: location.replace("/")).
// 3. Ingebed: media laten weten dat de aanvulling er is ({type: "platform-moonlight"}), zodat de
//    tab Gaming niet vraagt om de container bij te werken. Er gaat niets anders mee.
// Toetsen als Esc en Alt+Tab naar het spel sturen (Keyboard Lock) kan alleen het bovenste venster:
// Moonlight Web vraagt dat ingebed zelf aan media (bericht REQUEST_KEYBOARD_LOCK).
(function () {
  "use strict";

  var MARK = "platformDefaults";
  var VERSION = "1";

  var framed;
  try {
    framed = window.self !== window.top;
  } catch (e) {
    framed = true;
  }

  /** Kan de browser H.265 ontvangen via WebRTC (de standaardweg van Moonlight Web)? */
  function h265() {
    try {
      var caps = window.RTCRtpReceiver && RTCRtpReceiver.getCapabilities("video");
      return Boolean(caps) && caps.codecs.some(function (c) {
        return /^video\/(h265|hevc)$/i.test(c.mimeType);
      });
    } catch (e) {
      return false;
    }
  }

  try {
    if (localStorage.getItem(MARK) !== VERSION) {
      var raw = localStorage.getItem("mlSettings");
      var settings = raw ? JSON.parse(raw) : {};
      if (!settings || typeof settings !== "object" || Array.isArray(settings)) settings = {};
      settings.mouseMode = "relative";
      settings.enterFullscreenOnStreamStart = true;
      // Alleen in plaats van de standaard H.264: wie zelf AV1 of Auto koos, houdt dat
      if (h265() && (!settings.videoCodec || settings.videoCodec === "h264")) {
        settings.videoCodec = "h265";
      }
      localStorage.setItem("mlSettings", JSON.stringify(settings));
      localStorage.setItem(MARK, VERSION);
    }
  } catch (e) {
    // Geen opslag (of onleesbare instellingen): Moonlight Web gebruikt zijn eigen standaard
  }

  if (!framed) return;

  var STREAM = /\/stream\.html$/;
  var open = window.open;
  window.open = function (url) {
    try {
      var target = new URL(String(url), location.href);
      if (target.origin === location.origin && STREAM.test(target.pathname)) {
        location.assign(target.href);
        return window;
      }
    } catch (e) {
      // Gewoon openen zoals Moonlight Web het vroeg
    }
    return open.apply(window, arguments);
  };

  try {
    var page = STREAM.test(location.pathname) ? "stream" : "index";
    window.parent.postMessage({ type: "platform-moonlight", version: 1, page: page }, "*");
  } catch (e) {
    // Geen ouder om het te zeggen
  }
})();
