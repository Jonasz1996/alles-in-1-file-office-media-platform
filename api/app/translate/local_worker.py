"""Vertaalt in een eigen proces (app/translate/local.py): `python -I local_worker.py <runtime>
<model>`, stdin {"texts": [...]}, stdout {"texts": [...]} in dezelfde volgorde.

Staat los van de app (geen import van app.*): alleen de standaardbibliotheek, plus ctranslate2 en
sentencepiece uit de map <runtime>. Elke tekst wordt per zin vertaald; witruimte tussen de zinnen
en aan begin en eind blijft zoals ze was.
"""

from __future__ import annotations

import json
import os
import re
import sys

# Zinsgrens: na . ! ? … (eventueel gevolgd door aanhalingstekens of haakjes) en witruimte
SENTENCE = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+")
BATCH = 16


def split(text: str) -> list[str]:
    """De tekst in stukken: zinnen en de witruimte ertussen, om en om (samen = de tekst)."""
    parts: list[str] = []
    pos = 0
    for m in SENTENCE.finditer(text):
        parts += [text[pos : m.start()], m.group(0)]
        pos = m.end()
    parts.append(text[pos:])
    return parts


def main() -> int:
    runtime, model = sys.argv[1], sys.argv[2]
    sys.path.insert(0, runtime)
    import ctranslate2  # noqa: PLC0415 - pas na sys.path
    import sentencepiece  # noqa: PLC0415

    texts = json.load(sys.stdin)["texts"]
    sp = sentencepiece.SentencePieceProcessor(model_file=os.path.join(model, "sentencepiece.model"))
    threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    tr = ctranslate2.Translator(
        os.path.join(model, "model"), device="cpu", compute_type="int8", intra_threads=threads
    )
    # Alle zinnen van alle teksten in één lijst; daarna terug op hun plaats
    pieces = [split(t) for t in texts]
    todo: list[tuple[int, int, str]] = []
    for i, parts in enumerate(pieces):
        for j in range(0, len(parts), 2):
            core = parts[j].strip()
            if core:
                todo.append((i, j, parts[j]))
    for k in range(0, len(todo), BATCH):
        chunk = todo[k : k + BATCH]
        tokens = [sp.encode(s.strip(), out_type=str) for _, _, s in chunk]
        results = tr.translate_batch(tokens, beam_size=2, max_decoding_length=512)
        for (i, j, s), res in zip(chunk, results, strict=True):
            out = sp.decode(res.hypotheses[0]).replace("▁", " ").strip()
            lead = s[: len(s) - len(s.lstrip())]
            trail = s[len(s.rstrip()) :]
            pieces[i][j] = f"{lead}{out}{trail}"
    json.dump({"texts": ["".join(p) for p in pieces]}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
