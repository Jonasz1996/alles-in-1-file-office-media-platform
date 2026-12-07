# Mail (plugin `mail`)

Stand: 7-12-2026, feature "Meldingscentrum + mailclient" van Jonas' planning (6/12). Een eigen,
eenvoudige mailclient in de web-app voor je **bestaande** mailbox. Het platform is geen
mailserver: de mails blijven op je eigen server; het platform praat er IMAP (lezen) en SMTP
(versturen) mee. Geen container, geen extra pakket (Python `imaplib`, `smtplib`, `email`).

## Gebruik

Accountmenu → **Mail** (alleen als de plugin aan staat; niet voor gasten). Account toevoegen met
de gegevens van je provider: IMAP-server en -poort (993 = TLS, 143 = STARTTLS), SMTP-server en
-poort (465 = TLS, 587 = STARTTLS), gebruikersnaam en wachtwoord (bij Gmail en Outlook een
app-wachtwoord). Opslaan test eerst de login; lukt die niet, dan wordt niets bewaard.

## Hoe

- Accounts in setting `mail_accounts` (`{user_id: [account]}`), geen migratie. Het wachtwoord
  AES-GCM-versleuteld met een sleutel uit het app-geheim (zoals de TMDB-sleutel), de id van het
  account als associated data; het gaat nooit terug naar de browser.
- Elke vraag opent een eigen IMAP- of SMTP-verbinding in een thread en sluit ze weer. Geen taak
  op de achtergrond: uit of ongebruikt kost het niets.
- Een mail is **tekst**: HTML-mails worden server-side tekst (tags, scripts en stijlen weg, links
  als "tekst (adres)"). Geen HTML, afbeeldingen of trackers van buiten in de web-app. Bijlagen
  alleen als download (`application/octet-stream`, `attachment`).
- Verwijderen verplaatst naar de map met `\Trash` (of wist als je al in de prullenbak zit).
  Versturen legt een kopie in de map met `\Sent`.
- Fouten van de mailserver worden vaste codes (`mail_auth`, `mail_unreachable`, …), nooit de
  tekst van de server.
- Uit = geen routes (404), de pagina en het menu-item weg, de chunk nooit geladen. Accounts blijven.

## Later (niet in deze versie)

HTML-weergave in een afgeschermd frame, bijlagen meesturen of in Bestanden bewaren, zoeken,
meldingen bij nieuwe mail (via het belletje en ntfy).

## Met het relaycluster van ClusterForge (Postfix)

/beheer → Plugins → Mail → Instellingen: **Mailrelay** = het VIP van het relaycluster, poort 25.

- In Mail → account toevoegen of wijzigen verschijnt de knop **Versturen via de relay**: die zet
  de SMTP-server op de relay, zonder versleuteling en zonder login (de relay vertrouwt je
  netwerk; het platform moet in "Netwerken die mogen relayen" staan). Lezen blijft via IMAP van
  je mailbox. De relay zet zijn eigen afzender op elke mail.
- **Meldingen ook per mail** (standaard uit): elke melding van het belletje gaat dan ook als
  mail naar de gebruiker, via de relay (haakpunt `notification_added`, op de achtergrond).
- Per account kies je nu ook de versleuteling bij versturen (automatisch, TLS, STARTTLS, geen)
  en of er ingelogd wordt.
