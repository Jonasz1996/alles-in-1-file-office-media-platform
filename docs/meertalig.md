# Meertalig (13/12)

Vraag van Jonas: de app en de documentatie meertalig, eerst Nederlands en Engels; een taal per
gebruiker, een standaardtaal per installatie, Engels als standaard voor de publieke release; meer
talen later met alleen een vertaalbestand.

## Welke taal geldt (web-app)

1. de taal van het account (accountmenu → Taal; bewaard bij het account en op het apparaat);
2. de keuze op dit apparaat (`localStorage platform-locale`);
3. de **standaardtaal van de installatie**: *Beheer → Overzicht → Huisstijl → Standaardtaal*
   (setting `branding.locale`), anders `PLATFORM_DEFAULT_LOCALE`. `GET /api/v1/branding` (openbaar)
   geeft ze als `locale`; de app onthoudt ze (`platform-locale-install`) en herlaadt één keer als
   ze verandert (`applyInstallLocale`, `web/src/i18n/locale.ts`);
4. de eerste taal van de browser, als de app die kent;
5. anders **Engels**.

## Teksten

Geen tekst in de code: alles via `t("gebied.sleutel")` met woordenboeken per gebied in
`web/src/i18n/areas/<gebied>.nl.ts` (de bron, met de typen) en `<gebied>.en.ts`
(`satisfies Translation<typeof nl>`: een ontbrekende sleutel is een typefout). CI controleert met
`npm run check:i18n -- --strict` dat er geen losse teksten in de componenten staan. Foutcodes van
de API krijgen hun Engelse tekst in `web/src/i18n/errors/<gebied>.ts`.

## Een taal erbij (bv. Frans)

1. `LOCALES` in `web/src/i18n/locale.ts` en `Locale` in `web/src/i18n/types.ts`: `"fr"` erbij;
2. per gebied een `<gebied>.fr.ts` (kopie van `.en.ts`, vertaald), en `shell.language.fr`;
3. de API: `Literal` van `locale` in `api/app/routers/auth.py` en `LOCALES` in
   `api/app/routers/branding.py`;
4. de documentatie: een `languages`-regel in `docs-site/mkdocs.yml` en `<pagina>.fr.md`.

De Android-app gebruikt de gewone `values-<taal>/strings.xml`.
