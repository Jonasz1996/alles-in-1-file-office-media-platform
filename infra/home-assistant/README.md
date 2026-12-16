# Home Assistant: helper for media's sign-in window (optional)

English · [Nederlands](README.nl.md)

Under **Home → Home Assistant** (plugin `home-assistant`, `docs/inbedden.md`) the **Sign in**
button opens Home Assistant's sign-in in a separate window. That is necessary: Authentik
deliberately refuses to be embedded (`X-Frame-Options: DENY`), so the SSO button does not work
inside the frame. Window and frame are on the same domain and share Home Assistant's login.

Without anything extra you close the window yourself after signing in; media then reloads the
frame. With this helper the window closes by itself as soon as you are signed in. Let Home
Assistant remember your login: only then does the frontend store it in the browser, so frame and
helper can see it.

`platform-popup.js` only acts in the window that media opened (name `platform-ha-login`): it
checks whether Home Assistant is signed in (the frontend then stores `hassTokens`), tells media
"done" (`postMessage`, without data) and closes the window. No login, no SSO, no keys.

## Installing

1. Put `platform-popup.js` in Home Assistant's `/config/www/` (Samba or File editor add-on).
2. In `configuration.yaml`:

   ```yaml
   frontend:
     extra_module_url:
       - /local/platform-popup.js
   ```

3. Restart Home Assistant. A browser that already had Home Assistant open must reload once.

Removing: delete the line from `configuration.yaml` and the file, then restart.
