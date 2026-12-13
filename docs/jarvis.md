# Jarvis: de AI-assistent met spraak

Jonas 13-12: "de AI-assistent uitbreiden tot Jarvis met geluidherkenning", "als nieuw
hoofdtabblad, met integratie op de eigen apps". OpenJarvis was de inspiratie; alles is zelf
gebouwd, behalve de twee motoren voor spraak (whisper.cpp, die de ondertitelaar al gebruikt, en
Piper).

## Wat het doet

- **Hoofdtabblad Jarvis** (`/jarvis`): een bol die toont wat Jarvis doet, wat je zei en wat hij
  antwoordde, de knop *Spreek*, handsfree aan/uit en voorlezen aan/uit.
- **Microfoonknop in de balk** (links van de assistent): handsfree aan/uit, op elke pagina. De ring
  toont of Jarvis slaapt, luistert, nadenkt of praat.
- **Wekwoord**: zeg "Jarvis" (of "Hé Jarvis, ...") en stel je vraag, ook in één adem. Na een
  antwoord luistert Jarvis nog `opvolgen_s` seconden zonder naam. "Stop", "bedankt" of "dat is
  alles" laat hem slapen.
- **Bevestigen met je stem**: vraagt het model een wijziging (een map maken, een taak afvinken),
  dan leest Jarvis voor wat hij gaat doen en vraagt "Zal ik dat doen?". "Ja"/"doe maar"/"yes" of
  "nee"/"niet doen"/"cancel". Twee keer niet verstaan: de knoppen in het paneel blijven staan.
- **Nederlands en Engels**: whisper hoort de taal; het model antwoordt in die taal en de stem
  past zich aan (standaard `nl_BE-nathalie-medium` en `en_GB-alan-medium`).
- **Android-app (0.8.0)**: tabblad Jarvis (microfoon alleen voor de eigen pagina's), snelkoppeling,
  tegel in *Media auto*, en de assistent-knop of de spraakknop van een headset opent Jarvis die
  meteen luistert (als de app als assistent gekozen is).

## Hoe het werkt

```
browser: microfoon ─ VAD (vad.ts) ─ stukjes WAV ─▶ POST /api/v1/jarvis/stt ─▶ spraakdienst (whisper.cpp)
                                                         ◀── tekst + taal ──┘
         wekwoord (words.ts) ─▶ assistent (bridge.ts) ─▶ POST /api/v1/assistent/chat {stem: "nl"}
                                                         ─▶ Ollama (CT 151, hetzelfde model)
         zin per zin ─▶ POST /api/v1/jarvis/tts ─▶ spraakdienst (Piper) ─▶ afspelen
                       (geen stem: speechSynthesis van de browser of de telefoon)
```

- **Wekwoord zonder model**: de browser zoekt spraak met een eigen VAD (energie boven een
  ruisvloer die zich aanpast; een tv op de achtergrond wordt na één afgeknipt stuk de vloer) en
  stuurt alleen stukjes van hoogstens 4 s naar de spraakdienst, met de naam als hint. De naam moet
  vooraan staan (na hoogstens een groet), met een paar bekende verschrijvingen (Jervis, Charvis).
  Bezet: het stukje valt weg (429), het volgende komt.
- **Het gesprek is dat van de assistent** (docs/assistent.md): dezelfde tools, dezelfde
  bevestigingen, hetzelfde model. Met `stem` krijgt het model één extra regel: kort, spreektaal,
  geen opmaak, in de taal van de vraag. Jarvis laadt nooit een ander model, stuurt geen `options`
  en verandert niets aan keep_alive.
- **Geen grafische kaart**: de spraakdienst draait op de processor. De RTX 3060 Ti blijft van de
  ondertitelaar, de upscaler en het AI-verslag (vensters); de UHD 630 en de 3080 Ti nooit.
- **Niets bewaard**: geen tabellen, geen audio of tekst op schijf, en de log noemt niet wat er
  gezegd werd. Alleen de app praat met de spraakdienst (token); de browser nooit rechtstreeks.
- **Uit = nul kost**: geen routes, geen JavaScript (eigen chunk), geen knop, en
  `Permissions-Policy: microphone=()` (aan: `microphone=(self)`, de camera blijft dicht).

## Instellen

1. De spraakdienst starten: infra/spraak/README.md (één container, ±1 GB geheugen, 4 kernen).
2. Beheer → Plugins: *AI-assistent* aan (Jarvis bouwt erop), dan *Jarvis (spraak)* aan, met het
   adres en het token van de spraakdienst.
3. Het tabblad Jarvis: *Luisteren naar "Jarvis"* aanvinken (de browser vraagt de microfoon).

| Optie | Standaard | Wat |
|---|---|---|
| `url`, `token` | | De spraakdienst |
| `naam` | Jarvis | Naam en wekwoord (ook twee woorden) |
| `talen` | nl,en | De eerste is de standaard bij twijfel |
| `stem_server` | aan | Uit: de stem van de browser of telefoon |
| `stem_nl`, `stem_en` | nathalie, alan | Piper-stemmen |
| `opvolgen_s` | 8 | Na een antwoord zonder naam verder praten |

## Grenzen

- Handsfree luistert alleen in een open tabblad (of de app op de voorgrond); een browser laat een
  pagina op de achtergrond niet altijd de microfoon houden.
- Tijdens het voorlezen luistert Jarvis niet (anders hoort hij zichzelf); tik op de bol of de knop
  om hem te onderbreken.
- Het wekwoord kost per stukje spraak ±0,5-1 s processortijd op de spraakdienst; in een luidruchtige
  ruimte zet je handsfree beter uit en gebruik je *Spreek*.
