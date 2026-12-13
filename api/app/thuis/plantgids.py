# ruff: noqa: E501
"""De plantengids van Thuis → Planten (docs/thuis.md): de gewone kamer-, balkon- en tuinplanten
met hun verzorging, ingebouwd (geen internet, geen API-sleutel; Plant-it vraagt daarvoor Trefle
of FloraCodex).

Per soort: wetenschappelijke naam, Nederlandse en Engelse naam, familie, water om de zoveel
dagen (in de groei), bemesten om de zoveel dagen (in de groei), licht (zon, helder, halfschaduw,
schaduw), luchtvochtigheid (%), temperatuur (min/max °C), giftig voor katten en honden (ja,
licht, nee), winterrust (in de winter minder water en niet bemesten) en een korte tip (NL/EN).

Richtwaarden: elke plant, pot en kamer is anders. De gids vult alleen lege velden in.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Soort:
    latijn: str
    nl: str
    en: str
    familie: str
    water: int
    bemest: int
    licht: str
    vochtigheid: int
    temp_min: int
    temp_max: int
    giftig: str
    winterrust: bool
    tip_nl: str
    tip_en: str
    synoniemen: tuple[str, ...] = ()

    def out(self) -> dict[str, Any]:
        d = asdict(self)
        d["synoniemen"] = list(self.synoniemen)
        d["id"] = slug(self.latijn)
        return d

    def fields(self) -> dict[str, Any]:
        """De velden van een plant (kinds.py) die de gids invult."""
        return {
            "latijn": self.latijn,
            "familie": self.familie,
            "geslacht": self.latijn.split()[0],
            "synoniemen": list(self.synoniemen),
            "water_dagen": self.water,
            "bemest_dagen": self.bemest,
            "licht": self.licht,
            "vochtigheid": self.vochtigheid,
            "temp_min": self.temp_min,
            "temp_max": self.temp_max,
            "giftig": self.giftig,
            "winterrust": self.winterrust,
            "gids": slug(self.latijn),
        }


S = Soort
# fmt: off
GIDS: tuple[Soort, ...] = (
    S("Monstera deliciosa", "Gatenplant", "Swiss cheese plant", "Araceae", 7, 14, "helder", 60, 15, 30, "ja", True,
      "Laat de bovenste 3 cm droog worden; luchtwortels niet afknippen.",
      "Let the top 3 cm dry out; don't cut the aerial roots."),
    S("Ficus lyrata", "Vioolbladplant", "Fiddle-leaf fig", "Moraceae", 7, 14, "helder", 50, 15, 30, "ja", True,
      "Niet verplaatsen: hij laat bladeren vallen bij tocht of een nieuwe plek.",
      "Don't move it around: it drops leaves after drafts or a new spot."),
    S("Ficus elastica", "Rubberplant", "Rubber plant", "Moraceae", 10, 21, "helder", 50, 13, 30, "ja", True,
      "Bladeren afstoffen met een vochtige doek.", "Wipe the leaves with a damp cloth."),
    S("Ficus benjamina", "Treurvijg", "Weeping fig", "Moraceae", 7, 21, "helder", 50, 15, 28, "ja", True,
      "Bladval bij tocht of te weinig licht.", "Drops leaves in drafts or low light."),
    S("Epipremnum aureum", "Scindapsus", "Pothos", "Araceae", 7, 21, "halfschaduw", 50, 15, 30, "ja", True,
      "Hangende bladeren = dorst.", "Drooping leaves mean it's thirsty.", ("Scindapsus aureus",)),
    S("Philodendron hederaceum", "Klimphilodendron", "Heartleaf philodendron", "Araceae", 7, 21, "halfschaduw", 60, 15, 30, "ja", True,
      "Stekken wortelen makkelijk in water.", "Cuttings root easily in water.", ("Philodendron scandens",)),
    S("Dracaena trifasciata", "Vrouwentong", "Snake plant", "Asparagaceae", 21, 42, "halfschaduw", 40, 10, 32, "licht", True,
      "Te veel water is de grootste fout; in de winter bijna droog houden.",
      "Overwatering is the main killer; keep almost dry in winter.", ("Sansevieria trifasciata",)),
    S("Zamioculcas zamiifolia", "ZZ-plant", "ZZ plant", "Araceae", 21, 42, "schaduw", 40, 12, 30, "ja", True,
      "Verdraagt donker en vergeten worden; nooit nat laten staan.",
      "Tolerates low light and neglect; never leave it soggy."),
    S("Spathiphyllum wallisii", "Lepelplant", "Peace lily", "Araceae", 5, 21, "halfschaduw", 60, 16, 30, "ja", True,
      "Laat zelf zien wanneer hij water wil: de bladeren hangen.",
      "Tells you when it wants water: the leaves droop."),
    S("Chlorophytum comosum", "Graslelie", "Spider plant", "Asparagaceae", 7, 21, "helder", 50, 10, 30, "nee", True,
      "Bruine puntjes: kalk of te droge lucht; regenwater helpt.",
      "Brown tips: hard water or dry air; rainwater helps."),
    S("Aloe vera", "Aloë vera", "Aloe vera", "Asphodelaceae", 21, 60, "zon", 30, 10, 35, "ja", True,
      "Cactusgrond; pas water geven als de grond helemaal droog is.",
      "Cactus soil; water only when completely dry."),
    S("Crassula ovata", "Jadeplant", "Jade plant", "Crassulaceae", 21, 60, "zon", 30, 7, 32, "ja", True,
      "In de winter koel en droog: dan bloeit hij soms.", "Cool and dry in winter: that can make it flower."),
    S("Calathea orbifolia", "Pauwenplant", "Prayer plant", "Marantaceae", 5, 21, "halfschaduw", 70, 18, 28, "nee", False,
      "Kalkarm water en hoge luchtvochtigheid; krullende bladeren = te droog.",
      "Soft water and high humidity; curling leaves mean too dry.", ("Goeppertia orbifolia",)),
    S("Maranta leuconeura", "Gebedsplant", "Maranta", "Marantaceae", 5, 21, "halfschaduw", 65, 16, 28, "nee", False,
      "Bladeren vouwen 's avonds dicht.", "Leaves fold up at night."),
    S("Strelitzia nicolai", "Paradijsvogelbloem", "Bird of paradise", "Strelitziaceae", 7, 14, "zon", 50, 12, 30, "licht", True,
      "Veel licht; gescheurde bladeren zijn normaal.", "Lots of light; split leaves are normal.", ("Strelitzia reginae",)),
    S("Alocasia × amazonica", "Olifantsoor", "Elephant ear", "Araceae", 5, 14, "helder", 70, 18, 30, "ja", True,
      "Kan in de winter blad verliezen; de knol leeft door.", "May lose leaves in winter; the corm lives on."),
    S("Anthurium andraeanum", "Flamingoplant", "Flamingo flower", "Araceae", 7, 14, "helder", 60, 16, 28, "ja", True,
      "Luchtige grond; bloeit het hele jaar bij genoeg licht.", "Airy soil; flowers year-round in good light."),
    S("Phalaenopsis", "Vlinderorchidee", "Moth orchid", "Orchidaceae", 7, 14, "helder", 60, 16, 28, "nee", False,
      "Wekelijks 10 minuten dompelen en goed laten uitlekken.", "Soak for 10 minutes weekly and drain well."),
    S("Hedera helix", "Klimop", "English ivy", "Araliaceae", 5, 21, "halfschaduw", 50, 5, 25, "ja", True,
      "Houdt van koel; spint bij droge warme lucht.", "Likes it cool; spider mites in dry warm air."),
    S("Pilea peperomioides", "Pannenkoekplant", "Chinese money plant", "Urticaceae", 7, 21, "helder", 50, 10, 28, "nee", True,
      "Draai hem wekelijks: hij groeit naar het licht.", "Turn it weekly: it grows toward the light."),
    S("Peperomia obtusifolia", "Peperomia", "Baby rubber plant", "Piperaceae", 10, 30, "halfschaduw", 50, 15, 28, "nee", True,
      "Vlezige bladeren: liever te droog dan te nat.", "Fleshy leaves: better too dry than too wet."),
    S("Dracaena marginata", "Drakenbloedboom", "Dragon tree", "Asparagaceae", 10, 30, "helder", 50, 15, 30, "ja", True,
      "Gevoelig voor fluor en kalk.", "Sensitive to fluoride and hard water."),
    S("Dracaena fragrans", "Geluksboom", "Corn plant", "Asparagaceae", 10, 30, "halfschaduw", 50, 15, 30, "ja", True,
      "Bruine randen: te droge lucht of te veel kalk.", "Brown edges: dry air or hard water."),
    S("Yucca elephantipes", "Yucca", "Spineless yucca", "Asparagaceae", 14, 30, "zon", 40, 7, 32, "licht", True,
      "Mag 's zomers buiten.", "Can go outside in summer.", ("Yucca gigantea",)),
    S("Schefflera arboricola", "Vingersboom", "Umbrella tree", "Araliaceae", 7, 21, "helder", 50, 12, 28, "ja", True,
      "Snoeien houdt hem compact.", "Pruning keeps it compact."),
    S("Dieffenbachia seguine", "Dieffenbachia", "Dumb cane", "Araceae", 7, 21, "halfschaduw", 60, 16, 28, "ja", True,
      "Giftig sap: handschoenen bij snoeien.", "Toxic sap: wear gloves when pruning."),
    S("Aglaonema commutatum", "Chinese groenblijver", "Chinese evergreen", "Araceae", 10, 30, "schaduw", 50, 16, 28, "ja", True,
      "Verdraagt weinig licht.", "Tolerates low light."),
    S("Nephrolepis exaltata", "Zwaardvaren", "Boston fern", "Nephrolepidaceae", 3, 30, "halfschaduw", 70, 12, 25, "nee", False,
      "Nooit laten uitdrogen; dagelijks sproeien.", "Never let it dry out; mist daily."),
    S("Asplenium nidus", "Vogelnestvaren", "Bird's nest fern", "Aspleniaceae", 5, 30, "schaduw", 60, 15, 27, "nee", False,
      "Water op de grond, niet in het hart.", "Water the soil, not the centre."),
    S("Tradescantia zebrina", "Vaderplant", "Inch plant", "Commelinaceae", 7, 21, "helder", 50, 12, 28, "licht", True,
      "Toppen knijpen voor een vollere plant.", "Pinch the tips for a bushier plant."),
    S("Begonia maculata", "Polkadotbegonia", "Polka dot begonia", "Begoniaceae", 7, 14, "helder", 60, 16, 26, "ja", True,
      "Niet op de bladeren sproeien (schimmel); wel vochtige lucht.",
      "Don't mist the leaves (mildew); humid air is fine."),
    S("Hoya carnosa", "Wasbloem", "Wax plant", "Apocynaceae", 14, 30, "helder", 50, 12, 28, "nee", True,
      "Bloemsteeltjes niet afknippen: daar komen nieuwe bloemen.",
      "Don't cut the flower spurs: new flowers grow there."),
    S("Ceropegia woodii", "Chinees lantaarntje", "String of hearts", "Apocynaceae", 14, 30, "helder", 40, 10, 30, "nee", True,
      "Laat helemaal opdrogen tussen twee beurten.", "Let it dry out completely between waterings."),
    S("Curio rowleyanus", "Erwtenplant", "String of pearls", "Asteraceae", 14, 30, "helder", 40, 10, 30, "ja", True,
      "Geschrompelde parels = dorst.", "Wrinkled pearls mean it's thirsty.", ("Senecio rowleyanus",)),
    S("Echeveria elegans", "Echeveria", "Mexican snowball", "Crassulaceae", 14, 60, "zon", 30, 5, 35, "nee", True,
      "Geen water op de rozet.", "Keep water off the rosette."),
    S("Haworthiopsis attenuata", "Zebracactus", "Zebra haworthia", "Asphodelaceae", 21, 60, "helder", 30, 10, 32, "nee", True,
      "Geen volle middagzon.", "No full midday sun.", ("Haworthia attenuata",)),
    S("Opuntia microdasys", "Schijfcactus", "Bunny ears cactus", "Cactaceae", 21, 60, "zon", 30, 7, 35, "nee", True,
      "Koel en droog overwinteren voor bloei.", "Overwinter cool and dry for flowers."),
    S("Schlumbergera truncata", "Kerstcactus", "Christmas cactus", "Cactaceae", 7, 21, "halfschaduw", 50, 12, 26, "nee", False,
      "Bloeit na een paar koele, donkere weken in de herfst.", "Flowers after a few cool, dark weeks in autumn."),
    S("Euphorbia pulcherrima", "Kerstster", "Poinsettia", "Euphorbiaceae", 5, 21, "helder", 50, 15, 25, "licht", False,
      "Geen tocht en geen koude voeten.", "No drafts and no cold feet."),
    S("Saintpaulia ionantha", "Kaaps viooltje", "African violet", "Gesneriaceae", 5, 14, "helder", 50, 16, 26, "nee", False,
      "Water van onderen; lauw water.", "Water from below; use lukewarm water."),
    S("Kalanchoe blossfeldiana", "Kalanchoë", "Flaming Katy", "Crassulaceae", 14, 30, "zon", 40, 10, 30, "ja", True,
      "Korte dagen in de herfst laten hem opnieuw bloeien.", "Short autumn days make it flower again."),
    S("Musa", "Bananenplant", "Banana plant", "Musaceae", 4, 14, "zon", 60, 12, 32, "nee", True,
      "Grote drinker in de zomer.", "Thirsty in summer."),
    S("Howea forsteriana", "Kentiapalm", "Kentia palm", "Arecaceae", 7, 30, "halfschaduw", 50, 12, 28, "nee", True,
      "Verdraagt weinig licht; grond licht vochtig.", "Tolerates low light; keep soil slightly moist."),
    S("Dypsis lutescens", "Goudpalm", "Areca palm", "Arecaceae", 5, 21, "helder", 60, 15, 30, "nee", True,
      "Kalkarm water tegen bruine punten.", "Soft water against brown tips.", ("Chrysalidocarpus lutescens",)),
    S("Chamaedorea elegans", "Dwergpalm", "Parlour palm", "Arecaceae", 7, 30, "schaduw", 50, 12, 28, "nee", True,
      "Goed voor een donkere hoek.", "Good for a dark corner."),
    S("Beaucarnea recurvata", "Olifantspoot", "Ponytail palm", "Asparagaceae", 21, 60, "zon", 30, 8, 32, "nee", True,
      "Bewaart water in zijn stam.", "Stores water in its trunk."),
    S("Fittonia albivenis", "Mozaïekplant", "Nerve plant", "Acanthaceae", 4, 21, "halfschaduw", 70, 16, 28, "nee", False,
      "Valt flauw bij dorst, herstelt snel na water.", "Faints when thirsty, recovers fast after water."),
    S("Syngonium podophyllum", "Pijlpuntplant", "Arrowhead plant", "Araceae", 7, 21, "halfschaduw", 60, 15, 28, "ja", True,
      "Wordt een klimmer: geef een mosstok.", "Becomes a climber: give it a moss pole."),
    S("Codiaeum variegatum", "Croton", "Croton", "Euphorbiaceae", 5, 14, "zon", 60, 16, 30, "ja", True,
      "Veel licht voor de kleuren.", "Lots of light for the colours."),
    S("Rhaphidophora tetrasperma", "Mini monstera", "Mini monstera", "Araceae", 7, 14, "helder", 60, 15, 30, "ja", True,
      "Groeit snel bij een mosstok.", "Grows fast on a moss pole."),
    S("Ocimum basilicum", "Basilicum", "Basil", "Lamiaceae", 2, 14, "zon", 50, 12, 30, "nee", False,
      "Toppen plukken, niet de onderste bladeren.", "Pick the tips, not the bottom leaves."),
    S("Mentha", "Munt", "Mint", "Lamiaceae", 3, 30, "halfschaduw", 50, -15, 30, "licht", True,
      "Woekert: liefst in een eigen pot.", "Spreads: best in its own pot."),
    S("Salvia rosmarinus", "Rozemarijn", "Rosemary", "Lamiaceae", 7, 42, "zon", 40, -10, 35, "nee", True,
      "Natte voeten in de winter zijn erger dan vorst.", "Wet roots in winter are worse than frost.", ("Rosmarinus officinalis",)),
    S("Thymus vulgaris", "Tijm", "Thyme", "Lamiaceae", 7, 60, "zon", 40, -15, 35, "nee", True,
      "Arme, droge grond.", "Poor, dry soil."),
    S("Solanum lycopersicum", "Tomaat", "Tomato", "Solanaceae", 2, 10, "zon", 60, 10, 32, "licht", False,
      "Elke dag water in de zomer; dieven uitknijpen.", "Water daily in summer; pinch out side shoots."),
    S("Capsicum annuum", "Paprika / peper", "Pepper", "Solanaceae", 3, 14, "zon", 60, 12, 32, "licht", False,
      "Warm en zonnig; regelmatig bemesten in de bloei.", "Warm and sunny; feed during flowering."),
    S("Fragaria × ananassa", "Aardbei", "Strawberry", "Rosaceae", 3, 14, "zon", 60, -10, 30, "nee", True,
      "Uitlopers wegknippen voor grotere vruchten.", "Cut runners for bigger fruit."),
    S("Lavandula angustifolia", "Lavendel", "Lavender", "Lamiaceae", 10, 60, "zon", 40, -15, 35, "licht", True,
      "Na de bloei terugsnoeien, niet in het oude hout.", "Trim after flowering, not into old wood."),
    S("Hydrangea macrophylla", "Hortensia", "Hydrangea", "Hydrangeaceae", 3, 21, "halfschaduw", 60, -15, 30, "ja", True,
      "Pas in het voorjaar snoeien; kalkarm water voor blauw.", "Prune in spring; soft water keeps it blue."),
    S("Rosa", "Roos", "Rose", "Rosaceae", 4, 21, "zon", 50, -15, 32, "nee", True,
      "Snoeien als de forsythia bloeit.", "Prune when the forsythia flowers."),
    S("Pelargonium", "Geranium", "Geranium", "Geraniaceae", 4, 14, "zon", 40, 5, 32, "ja", True,
      "Vorstvrij overwinteren, droog en koel.", "Overwinter frost-free, cool and dry."),
    S("Buxus sempervirens", "Buxus", "Boxwood", "Buxaceae", 7, 42, "halfschaduw", 50, -20, 30, "ja", True,
      "Let op de buxusmot van april tot oktober.", "Watch for box moth from April to October."),
    S("Olea europaea", "Olijfboom", "Olive tree", "Oleaceae", 10, 30, "zon", 40, -8, 38, "nee", True,
      "Bij strenge vorst inpakken of binnen zetten.", "Wrap up or bring inside in hard frost."),
    S("Citrus × limon", "Citroenboom", "Lemon tree", "Rutaceae", 5, 14, "zon", 50, 5, 32, "licht", True,
      "Lichte, koele plek binnen in de winter.", "Bright, cool spot indoors in winter."),
    S("Bonsai Ficus microcarpa", "Bonsai (ficus)", "Bonsai (ficus)", "Moraceae", 3, 14, "helder", 50, 15, 28, "ja", True,
      "Kleine pot droogt snel uit: dagelijks voelen.", "Small pot dries fast: check daily.", ("Ficus microcarpa",)),
)
# fmt: on


def slug(text: str) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


BY_ID = {slug(s.latijn): s for s in GIDS}


def _norm(text: str) -> str:
    return " ".join(slug(text).split("-"))


def search(q: str, limit: int = 20) -> list[Soort]:
    """Zoeken op Latijnse, Nederlandse of Engelse naam of synoniem; wie ermee begint eerst."""
    q = _norm(q or "")
    if not q:
        return list(GIDS[:limit])
    first, rest = [], []
    for s in GIDS:
        names = [_norm(x) for x in (s.latijn, s.nl, s.en, *s.synoniemen)]
        if any(n.startswith(q) for n in names):
            first.append(s)
        elif any(q in n for n in names):
            rest.append(s)
    return (first + rest)[:limit]


def match(*names: Any) -> Soort | None:
    """De soort voor een naam uit een import (bv. "Ficus lyrata" of "Monstera"): eerst exact, dan
    het geslacht als de gids er maar één van kent."""
    for raw in names:
        n = _norm(str(raw or ""))
        if not n:
            continue
        for s in GIDS:
            if n in (_norm(x) for x in (s.latijn, s.nl, s.en, *s.synoniemen)):
                return s
    for raw in names:
        n = _norm(str(raw or ""))
        if not n:
            continue
        genus = n.split()[0]
        hits = [s for s in GIDS if _norm(s.latijn).split()[0] == genus]
        if len(hits) == 1:
            return hits[0]
    return None


def fill(data: dict[str, Any], s: Soort) -> dict[str, Any]:
    """De velden van de gids, alleen waar de plant nog niets heeft."""
    out = dict(data)
    for k, v in s.fields().items():
        if out.get(k) in (None, "", []):
            out[k] = v
    return out
