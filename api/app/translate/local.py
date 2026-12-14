"""Eigen vertaalmotor (plugin `vertalen-lokaal`): OPUS-MT-modellen op de processor, zonder
LibreTranslate. Zie docs/vertalen-lokaal.md.

- De rekenkern (ctranslate2 + sentencepiece, met numpy en pyyaml) zit niet in het image: de taak
  van de plugin (app/translate/local_fetch.py) haalt vaste wheels van PyPI, elk met een sha256
  hieronder, en pakt ze uit in data_dir/plugins/vertalen-lokaal/runtime-<cp>/.
- De modellen komen uit de index van Argos Translate (OPUS-MT, al omgezet voor ctranslate2), per
  taal twee: <taal>→en en en→<taal>, in data_dir/plugins/vertalen-lokaal/models/<van>_<naar>/.
  Andere paren gaan via het Engels (nl→fr = nl→en→fr).
- Het vertalen zelf draait in een apart proces (local_worker.py, `python -I`), één tegelijk: de
  rekenkern komt zo nooit in het proces van de API en een crash raakt de server niet.

Zelfde vorm als engine.Libre: languages() en translate(texts, source, target, fmt).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import anyio

from app import plugins
from app.config import Settings
from app.translate.engine import EngineError

PLUGIN = "vertalen-lokaal"
PIVOT = "en"
INDEX = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
# Eén vertaling mag zo lang duren (een groot ondertitelbestand op een trage processor)
TIMEOUT_S = 900

# Vaste wheels per Python-versie (het image draait 3.12; 3.13 voor ontwikkelen). Een andere
# versie is een bewuste wijziging hier: adres en sha256 samen. Alleen x86_64 (Linux).
_PY = "https://files.pythonhosted.org/packages"
WHEELS: dict[str, tuple[tuple[str, str], ...]] = {
    "cp312": (
        (
            f"{_PY}/2d/5c/62a25fc213679137a4ae8471c823f1c1643a7c79221d0d8f51a579e9ed34/"
            "ctranslate2-4.9.1-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
            "18fe1f6a241265b1269ad087f613d7b0fc0d8aac44b3e6eeb36285339918e336",
        ),
        (
            f"{_PY}/51/72/42952e5b9f254aa2952c04360b38ed614ca4f5600ee2b0cf8e1c0f6661c5/"
            "sentencepiece-0.2.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
            "cc3189b79c1ffda767f71b04238c27ac746f3b7abc263eab9a41c4cf46aee49e",
        ),
        (
            f"{_PY}/8c/3d/1e1db36cfd41f895d266b103df00ca5b3cbe965184df824dec5c08c6b803/"
            "numpy-2.2.6-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
            "fd83c01228a688733f1ded5201c678f0c53ecc1006ffbc404db9f7a899ac6249",
        ),
        (
            f"{_PY}/b9/2b/614b4752f2e127db5cc206abc23a8c19678e92b23c3db30fc86ab731d3bd/"
            "PyYAML-6.0.2-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
            "80bab7bfc629882493af4aa31a4cfa43a4c57c83813253626916b8c7ada83476",
        ),
    ),
    "cp313": (
        (
            f"{_PY}/da/e5/7297a7cbfa55cacb0499b916fd538bd62828fe2bda3b18d59874c4f1aca9/"
            "ctranslate2-4.9.1-cp313-cp313-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
            "a336bd1731d0470c0eb40dc37659cec10ff6029d48cfb4fe51f55ef4f0c22c44",
        ),
        (
            f"{_PY}/8f/7e/78634050dcac5c3a6aedd6c315b83ce6bd466ccebf68f31a57d8d5655900/"
            "sentencepiece-0.2.3-cp313-cp313-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl",
            "4d82f2a0f704f5d0cf027bc8cc5ad49e23c11a9cc0b5bd08ca51985917963bf5",
        ),
        (
            f"{_PY}/19/49/4df9123aafa7b539317bf6d342cb6d227e49f7a35b99c287a6109b13dd93/"
            "numpy-2.2.6-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
            "1bc23a79bfabc5d056d106f9befb8d50c31ced2fbc70eedb8155aec74a45798f",
        ),
        (
            f"{_PY}/04/24/b7721e4845c2f162d26f50521b825fb061bc0a5afcf9a386840f23ea19fa/"
            "PyYAML-6.0.2-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl",
            "70b189594dbe54f75ab3a1acec5f1e3faa7e8cf2f1e08d9b561cb41b845f69d5",
        ),
    ),
}

# Namen voor de keuzelijst (de rest toont de code)
NAMES = {
    "en": "English",
    "nl": "Dutch",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "pl": "Polish",
    "sv": "Swedish",
    "da": "Danish",
    "tr": "Turkish",
    "ar": "Arabic",
    "ru": "Russian",
    "uk": "Ukrainian",
}

# Eenvoudige taalherkenning voor "auto": de meest voorkomende woordjes per taal
_STOP = {
    "en": "the and is of to in that it you for with this was are on not be have",
    "nl": "de het een en van is dat niet ik je op te met voor zijn er maar ook",
    "fr": "le la les et est un une des que pas pour dans ce il je vous sur avec",
    "de": "der die das und ist nicht ich ein eine zu den mit sie es auf für auch",
    "es": "el la los las y es que de no un una por con para se lo su como",
    "it": "il la e che di non un una per sono con mi si del della è anche",
    "pt": "o a os as e que de não um uma para com se do da é por",
}
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def py_tag() -> str:
    return f"cp{sys.version_info.major}{sys.version_info.minor}"


def base_dir(settings: Settings) -> Path:
    return plugins.plugins_dir(settings) / PLUGIN


def runtime_dir(settings: Settings) -> Path:
    return base_dir(settings) / f"runtime-{py_tag()}"


def models_dir(settings: Settings) -> Path:
    return base_dir(settings) / "models"


def wanted_languages(raw: str) -> list[str]:
    """De optie "Talen" ("nl, fr, de") als lijst codes, zonder dubbels; Engels hoort er altijd
    bij (de spil)."""
    out: list[str] = []
    for part in re.split(r"[\s,;]+", raw.lower()):
        if re.fullmatch(r"[a-z]{2,3}", part) and part not in out and part != PIVOT:
            out.append(part)
    return out


def wanted_pairs(langs: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for lang in langs:
        pairs += [(lang, PIVOT), (PIVOT, lang)]
    return pairs


def model_ok(path: Path) -> bool:
    return (path / "model" / "model.bin").is_file() and (path / "sentencepiece.model").is_file()


def installed_pairs(settings: Settings) -> set[tuple[str, str]]:
    root = models_dir(settings)
    out: set[tuple[str, str]] = set()
    if root.is_dir():
        for path in root.iterdir():
            src, _, dst = path.name.partition("_")
            if src and dst and model_ok(path):
                out.add((src, dst))
    return out


def runtime_ok(settings: Settings) -> bool:
    return (runtime_dir(settings) / ".klaar").is_file()


def ready(settings: Settings) -> bool:
    return runtime_ok(settings) and bool(installed_pairs(settings))


def route(pairs: set[tuple[str, str]], source: str, target: str) -> list[tuple[str, str]] | None:
    """De modellen na elkaar voor source→target: direct, of via het Engels."""
    if source == target:
        return []
    if (source, target) in pairs:
        return [(source, target)]
    if (source, PIVOT) in pairs and (PIVOT, target) in pairs:
        return [(source, PIVOT), (PIVOT, target)]
    return None


def detect(texts: list[str], candidates: set[str]) -> str | None:
    """De taal met de meeste veelgebruikte woordjes, alleen uit talen die we kunnen vertalen."""
    words: list[str] = []
    for t in texts:
        words += _WORD.findall(t.lower())
        if len(words) > 2000:
            break
    best, score = None, 0
    for lang in sorted(candidates):
        stop = set(_STOP.get(lang, "").split())
        hits = sum(1 for w in words if w in stop)
        if hits > score:
            best, score = lang, hits
    return best


class Local:
    """De eigen motor. Eén vertaling tegelijk (de processor is gedeeld met de rest)."""

    lock = anyio.Lock()

    def __init__(self, settings: Settings):
        if not runtime_ok(settings):
            raise EngineError("translate_off")
        self.settings = settings
        self.pairs = installed_pairs(settings)
        if not self.pairs:
            raise EngineError("translate_off")

    def _langs(self) -> set[str]:
        return {a for a, _ in self.pairs} | {b for _, b in self.pairs}

    async def languages(self) -> list[dict[str, Any]]:
        langs = sorted(self._langs())
        out = []
        for code in langs:
            targets = [t for t in langs if t != code and route(self.pairs, code, t) is not None]
            out.append({"code": code, "name": NAMES.get(code, code), "targets": targets})
        return out

    async def translate(
        self, texts: list[str], source: str, target: str, fmt: str = "text"
    ) -> tuple[list[str], str | None]:
        detected = None
        if source == "auto":
            sources = {a for a, _ in self.pairs} | {PIVOT}
            detected = detect(texts, sources) or PIVOT
            source = detected
        steps = route(self.pairs, source, target)
        if steps is None:
            raise EngineError("translate_failed", f"{source}→{target} is niet geïnstalleerd")
        out = list(texts)
        for src, dst in steps:
            out = await self._run(models_dir(self.settings) / f"{src}_{dst}", out)
        return out, detected

    async def _run(self, model: Path, texts: list[str]) -> list[str]:
        worker = Path(__file__).with_name("local_worker.py")
        cmd = [sys.executable, "-I", str(worker), str(runtime_dir(self.settings)), str(model)]
        payload = json.dumps({"texts": texts}).encode()
        async with self.lock:
            try:
                with anyio.fail_after(TIMEOUT_S):
                    done = await anyio.run_process(cmd, input=payload, check=False)
            except TimeoutError:
                raise EngineError("translate_failed", "duurde te lang") from None
        if done.returncode != 0:
            raise EngineError("translate_failed", done.stderr.decode(errors="replace")[-200:])
        try:
            got = json.loads(done.stdout)["texts"]
        except (ValueError, KeyError, TypeError):
            raise EngineError("translate_failed") from None
        if not isinstance(got, list) or len(got) != len(texts):
            raise EngineError("translate_failed")
        return [str(x) for x in got]
