# Vertalen met de eigen motor (plugin `vertalen-lokaal`)

Vertalen (Tools → Vertalen, en rechtsklik → Vertalen in Bestanden voor .txt, .md, .srt en .vtt)
kan zonder LibreTranslate-server: de plugin "Vertalen (eigen motor)" draait open vertaalmodellen
(OPUS-MT) op de processor van de server zelf.

## Aanzetten

1. Beheer → Plugins → "Vertalen (eigen motor)" aanzetten (staat standaard uit).
2. Bij de instelling **Talen** de codes invullen, bv. `nl, fr, de` (standaard `nl`). Engels zit
   er altijd bij; andere paren gaan via het Engels (nl → fr = nl → en → fr).
3. De plugin haalt binnen een paar minuten op (en daarna elk uur wat er nog ontbreekt):
   - de rekenkern (ctranslate2 4.9.1, sentencepiece 0.2.3, numpy 2.2.6, PyYAML 6.0.2): vaste
     wheels van PyPI, elk gecontroleerd met sha256 (`app/translate/local.py`), samen ~50 MB;
   - per taal twee modellen (taal → en en en → taal) uit de index van Argos Translate
     (`argospm-index`, OPUS-MT al omgezet), elk ~100 tot 300 MB.

Alles staat in `<DATA_ROOT>/plugins/vertalen-lokaal/`. De stand ("klaar", "bezig" of de fout)
ziet een beheerder op de pagina Vertalen en in het venster Instellingen.

## Hoe het werkt

- Staat de plugin aan en is er minstens één model, dan gebruikt Vertalen de eigen motor;
  anders (of als de plugin uit staat) de LibreTranslate-server uit Instellingen, als die er is.
- Het vertalen gebeurt in een apart proces (`app/translate/local_worker.py`, `python -I`), één
  tegelijk, per zin; de rekenkern komt nooit in het proces van de API.
- "Automatisch herkennen" kijkt naar veelgebruikte woordjes van de geïnstalleerde talen.
- Alleen x86_64-servers (de wheels zijn voor Linux x86_64).

## Problemen

- "Downloaden lukte niet": de server kan `files.pythonhosted.org`, `raw.githubusercontent.com`
  of `argos-net.com` niet bereiken. Na tien minuten probeert de plugin opnieuw.
- "Geen model voor xx→en": die taal staat niet in de index van Argos.
