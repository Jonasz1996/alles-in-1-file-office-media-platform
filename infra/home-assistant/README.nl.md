# Home Assistant: helper voor het inlogvenster van media (optioneel)

[English](README.md) · Nederlands

Bij **Thuis → Home Assistant** (plugin `home-assistant`, `docs/inbedden.md`) opent de knop
**Inloggen** de login van Home Assistant in een apart venster. Dat moet: Authentik weigert bewust
ingebed te worden (`X-Frame-Options: DENY`), dus de SSO-knop werkt niet binnen het kader. Venster
en kader zitten op hetzelfde domein en delen de login van Home Assistant.

Zonder iets extra sluit je het venster zelf na het inloggen; media herlaadt dan het kader. Met deze
helper sluit het venster vanzelf zodra je ingelogd bent. Laat Home Assistant je login onthouden:
alleen dan bewaart de frontend ze in de browser en zien kader en helper ze.

`platform-popup.js` doet alleen iets in het venster dat media opende (naam `platform-ha-login`):
het kijkt of Home Assistant ingelogd is (de frontend bewaart dan `hassTokens`), zegt "klaar" aan
media (`postMessage`, zonder gegevens) en sluit het venster. Geen login, geen SSO, geen sleutels.

## Installeren

1. Zet `platform-popup.js` in `/config/www/` van Home Assistant (Samba- of File editor-add-on).
2. In `configuration.yaml`:

   ```yaml
   frontend:
     extra_module_url:
       - /local/platform-popup.js
   ```

3. Home Assistant herstarten. Een browser die Home Assistant al open had, moet één keer herladen.

Weghalen: de regel uit `configuration.yaml` en het bestand weg, herstarten.
