"""Boodschappen (plugin boodschappen, docs/boodschappen.md): de afdelingen van de winkel, een
eerste gok van de afdeling uit de naam, en "2 kg appels" → ("2 kg", "appels").

Puur: geen database. De router (routers/boodschappen.py) onthoudt per lijst wat iemand zelf
kiest (shop_known); die keuze gaat altijd voor de gok hier.
"""

from __future__ import annotations

import re
import unicodedata

# De volgorde is die van een gemiddelde Belgische supermarkt: zo staat de lijst in de volgorde
# waarin je door de winkel loopt.
CATEGORIES: tuple[str, ...] = (
    "groenten-fruit",
    "brood",
    "vlees-vis",
    "kaas-beleg",
    "zuivel",
    "ontbijt",
    "droge-voeding",
    "conserven-sauzen",
    "snoep-koek",
    "dranken",
    "diepvries",
    "baby",
    "verzorging",
    "huishouden",
    "dieren",
    "overig",
)

# Woorden (of het begin of einde van een woord) per afdeling. Kleine letters, zonder accenten.
# Het langste woord dat past, wint: "kippenbouillon" is conserven (bouillon), niet vlees (kip).
# fmt: off
_WORDS: dict[str, tuple[str, ...]] = {
    "groenten-fruit": (
        "appel", "peer", "peren", "banaan", "bananen", "sinaas", "mandarijn", "citroen",
        "limoen", "druif", "druiven", "aardbei", "framboos", "frambozen", "bosbes", "kiwi",
        "ananas", "mango", "meloen", "perzik", "pruim", "kers", "kersen", "avocado", "tomaat",
        "tomaten", "komkommer", "sla", "spinazie", "wortel", "wortelen", "ui", "uien", "sjalot",
        "look", "knoflook", "prei", "selder", "paprika", "courgette", "aubergine", "broccoli",
        "bloemkool", "spruit", "spruitjes", "kool", "witloof", "champignon", "paddenstoel",
        "aardappel", "patat", "patatten", "boon", "bonen", "erwt", "erwten", "mais", "radijs",
        "rucola", "veldsla", "kruiden", "peterselie", "basilicum", "bieslook", "munt", "gember",
        "pompoen", "biet", "rode biet", "venkel", "asperge", "groente", "fruit",
    ),
    "brood": (
        "brood", "boterham", "stokbrood", "baguette", "pistolet", "pistolets", "croissant",
        "koffiekoek", "sandwich", "beschuit", "toast", "wrap", "wraps", "pita", "naan",
        "ciabatta", "piccolo",
    ),
    "vlees-vis": (
        "vlees", "kip", "kipfilet", "kippen", "gehakt", "worst", "worsten", "spek", "spekjes",
        "lardons", "ham", "biefstuk", "steak", "varken", "rund", "kalkoen", "lam", "konijn",
        "hamburger", "braadworst", "schnitzel", "cordon", "vis", "zalm", "kabeljauw", "tonijn",
        "garnaal", "garnalen", "scampi", "mosselen", "tilapia", "pangasius", "forel", "makreel",
    ),
    "kaas-beleg": (
        "kaas", "gouda", "brie", "camembert", "mozzarella", "parmezaan", "feta", "emmentaler",
        "salami", "boulogne", "pate", "beleg", "hummus", "salade", "vleessalade", "filet",
        "americain",
    ),
    "zuivel": (
        "melk", "boter", "yoghurt", "yogurt", "room", "slagroom", "kookroom", "platte kaas",
        "skyr", "kwark", "pudding", "margarine", "ei", "eieren", "eitjes", "creme fraiche",
        "mascarpone", "ricotta",
    ),
    "ontbijt": (
        "choco", "confituur", "jam", "honing", "pindakaas", "speculoospasta", "hagelslag",
        "muesli", "granola", "cornflakes", "ontbijtgranen", "havermout", "cruesli",
    ),
    "droge-voeding": (
        "pasta", "spaghetti", "macaroni", "penne", "lasagne", "noedels", "rijst", "couscous",
        "quinoa", "bloem", "suiker", "zout", "peper", "kruidenmix", "bakpoeder", "gist", "olie",
        "olijfolie", "azijn", "linzen", "kikkererwten", "noten", "rozijnen", "paneermeel",
        "chips", "nootjes",
    ),
    "conserven-sauzen": (
        "saus", "ketchup", "mayonaise", "mayo", "mosterd", "pesto", "bouillon",
        "bouillonblokjes", "tomatenpuree", "passata", "soep", "blik", "conserven", "olijven",
        "augurk", "augurken", "sojasaus", "curry", "pickles", "tapenade",
    ),
    "snoep-koek": (
        "koek", "koeken", "koekjes", "chocolade", "snoep", "speculoos", "wafel", "wafels",
        "gebak", "taart", "cake", "ijs", "praline", "pralines", "drop", "kauwgom", "reep",
    ),
    "dranken": (
        "water", "spuitwater", "bier", "wijn", "cava", "champagne", "cola", "frisdrank", "sap",
        "fruitsap", "limonade", "ice tea", "icetea", "koffie", "thee", "capsules", "pads",
        "tonic", "siroop", "energiedrank", "jenever", "whisky", "rum", "vodka", "gin",
    ),
    "diepvries": (
        "diepvries", "frieten", "kroketten", "pizza", "ijsblokjes", "vissticks", "diepgevroren",
    ),
    "baby": (
        "luier", "luiers", "babyvoeding", "flesvoeding", "doekjes", "billendoekjes",
    ),
    "verzorging": (
        "shampoo", "conditioner", "zeep", "douchegel", "tandpasta", "tandenborstel",
        "deodorant", "deo", "scheermesje", "scheerschuim", "maandverband", "tampons", "watten",
        "wattenstaafjes", "zakdoek", "zakdoeken", "pleister", "pleisters", "creme",
        "zonnecreme", "bodylotion", "dagcreme", "make-up", "mascara", "parfum",
    ),
    "huishouden": (
        "wc-papier", "toiletpapier", "keukenrol", "keukenpapier", "afwasmiddel", "vaatwas",
        "vaatwastabletten", "wasmiddel", "wasverzachter", "allesreiniger", "bleek", "javel",
        "vuilniszak", "vuilniszakken", "pmd-zak", "pmd", "spons", "sponsen", "aluminiumfolie",
        "bakpapier", "vershoudfolie", "diepvrieszakjes", "batterij", "batterijen", "lamp",
        "kaars", "kaarsen", "lucifers", "ontkalker", "glasreiniger",
    ),
    "dieren": (
        "kattenvoer", "hondenvoer", "kattenbak", "kattenbakvulling", "brokjes", "dierenvoer",
        "kattensnoep", "hondensnoep", "vogelzaad",
    ),
}
# fmt: on

# Hoeveelheden: "2", "2,5 kg", "500 g", "1/2 l", "3x", "2 stuks", "1 pak", "6 blikjes", ...
_UNITS = (
    r"(?:kg|kilo|g|gr|gram|mg|l|liter|cl|dl|ml|st|stuk|stuks|x|pak|pakken|pakje|pakjes|zak|"
    r"zakken|zakje|zakjes|fles|flessen|flesje|flesjes|blik|blikken|blikje|blikjes|doos|dozen|"
    r"bak|bakje|bakjes|pot|potten|potje|potjes|bos|bosje|tros|rol|rollen|brik|brikken|net|"
    r"netje|plak|plakken|plakjes|sneden|teen|teentjes|el|tl|eetlepel|eetlepels|theelepel|"
    r"theelepels|snuifje|blok|blokje|blokjes|tube|tubes|bak|krat|kratten|six-pack|tray)"
)
_AMOUNT = re.compile(
    r"^\s*(?P<a>(?:\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?|[½¼¾⅓⅔])\s*"
    + _UNITS
    + r"?\.?)(?=\s|$)\s*(?P<n>.*)$",
    re.I,
)
# Of erachter: "appels 2 kg", "melk x3"
_AMOUNT_END = re.compile(
    r"^(?P<n>.*?)\s+(?P<a>(?:x\s*)?\d+(?:[.,]\d+)?\s*" + _UNITS + r"?\.?)\s*$", re.I
)


def key_of(name: str) -> str:
    """De sleutel van een naam: kleine letters, zonder accenten en dubbele spaties."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()[:200]


def split_amount(line: str) -> tuple[str, str]:
    """("2 kg", "appels") uit "2 kg appels" of "appels 2 kg"; zonder hoeveelheid ("", naam)."""
    s = line.strip(" \t-*•·").strip()
    m = _AMOUNT.match(s)
    if m and m.group("n").strip():
        return m.group("a").strip(), m.group("n").strip()
    m = _AMOUNT_END.match(s)
    if m and m.group("n").strip():
        return m.group("a").strip(), m.group("n").strip()
    return "", s


def guess(name: str) -> str:
    """De afdeling uit de naam. Een woord uit _WORDS dat er helemaal staat, wint (het langste);
    anders het einde van een samengesteld woord (de kern: "appelsap" → sap, dranken), anders het
    begin. Niets gevonden: "overig"."""
    k = key_of(name)
    if not k:
        return "overig"
    words = re.findall(r"[a-z0-9-]+", k)
    best: tuple[int, int, str] = (0, 0, "overig")
    for cat, options in _WORDS.items():
        for w in options:
            if " " in w:
                score = (2, len(w)) if w in k else (0, 0)
            elif w in words:
                score = (2, len(w))
            elif any(x.endswith(w) and len(w) >= 3 for x in words):
                # Samengesteld: de kern staat achteraan ("appelsap" is sap)
                score = (1, len(w) + 4)
            elif any(x.startswith(w) and len(w) >= 4 for x in words):
                score = (1, len(w))
            else:
                continue
            if (score[0], score[1]) > (best[0], best[1]):
                best = (score[0], score[1], cat)
    return best[2]
