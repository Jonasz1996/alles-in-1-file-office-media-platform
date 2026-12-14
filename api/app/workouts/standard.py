"""De standaardoefeningen van Workouts: voor iedereen, met vaste id's (uuid5 op de naam), zodat
ze in elke database hetzelfde zijn. `ensure` zet ze er de eerste keer in (en wat er later bij
komt); een standaardoefening aanpassen of weghalen kan niemand, een eigen oefening wel."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WorkoutExercise

CATEGORIES = ("borst", "rug", "benen", "schouders", "armen", "buik", "cardio", "overig")
EQUIPMENT = ("stang", "dumbbell", "machine", "kabel", "lichaam", "kettlebell", "band", "")
KINDS = ("weight", "reps", "time", "distance")
# De spieren (migratie 0063), voor de spierkaart en het volume per spiergroep
MUSCLES = (
    "borst", "voorste-schouder", "zijschouder", "achterste-schouder", "biceps", "triceps",
    "onderarm", "buik", "schuine-buik", "lats", "trapezius", "onderrug", "bilspieren",
    "quadriceps", "hamstrings", "kuiten", "adductoren",
)  # fmt: skip

_NS = uuid.UUID("5d9c3a52-7f0e-4b8e-9a51-6f0c2f7d4e10")

# (naam, Engelse naam, categorie, materiaal, soort)
STANDARD: tuple[tuple[str, str, str, str, str], ...] = (
    ("Bankdrukken", "Bench press", "borst", "stang", "weight"),
    ("Schuin bankdrukken", "Incline bench press", "borst", "stang", "weight"),
    ("Dumbbell press", "Dumbbell press", "borst", "dumbbell", "weight"),
    ("Schuine dumbbell press", "Incline dumbbell press", "borst", "dumbbell", "weight"),
    ("Dumbbell flyes", "Dumbbell flyes", "borst", "dumbbell", "weight"),
    ("Cable crossover", "Cable crossover", "borst", "kabel", "weight"),
    ("Chest press (machine)", "Chest press (machine)", "borst", "machine", "weight"),
    ("Opdrukken", "Push-up", "borst", "lichaam", "reps"),
    ("Dips", "Dips", "borst", "lichaam", "reps"),
    ("Deadlift", "Deadlift", "rug", "stang", "weight"),
    ("Roeien met stang", "Barbell row", "rug", "stang", "weight"),
    ("Dumbbell row", "Dumbbell row", "rug", "dumbbell", "weight"),
    ("Lat pulldown", "Lat pulldown", "rug", "kabel", "weight"),
    ("Seated cable row", "Seated cable row", "rug", "kabel", "weight"),
    ("Optrekken", "Pull-up", "rug", "lichaam", "reps"),
    ("Chin-up", "Chin-up", "rug", "lichaam", "reps"),
    ("Hyperextensions", "Back extension", "rug", "lichaam", "reps"),
    ("Face pull", "Face pull", "schouders", "kabel", "weight"),
    ("Squat", "Squat", "benen", "stang", "weight"),
    ("Front squat", "Front squat", "benen", "stang", "weight"),
    ("Goblet squat", "Goblet squat", "benen", "dumbbell", "weight"),
    ("Leg press", "Leg press", "benen", "machine", "weight"),
    ("Lunges", "Lunges", "benen", "dumbbell", "weight"),
    ("Bulgarian split squat", "Bulgarian split squat", "benen", "dumbbell", "weight"),
    ("Roemeense deadlift", "Romanian deadlift", "benen", "stang", "weight"),
    ("Leg extension", "Leg extension", "benen", "machine", "weight"),
    ("Leg curl", "Leg curl", "benen", "machine", "weight"),
    ("Hip thrust", "Hip thrust", "benen", "stang", "weight"),
    ("Kuitheffen", "Calf raise", "benen", "machine", "weight"),
    ("Overhead press", "Overhead press", "schouders", "stang", "weight"),
    ("Dumbbell shoulder press", "Dumbbell shoulder press", "schouders", "dumbbell", "weight"),
    ("Zijwaarts heffen", "Lateral raise", "schouders", "dumbbell", "weight"),
    ("Voorwaarts heffen", "Front raise", "schouders", "dumbbell", "weight"),
    ("Reverse flyes", "Reverse flyes", "schouders", "dumbbell", "weight"),
    ("Shrugs", "Shrugs", "schouders", "dumbbell", "weight"),
    ("Biceps curl (stang)", "Barbell curl", "armen", "stang", "weight"),
    ("Biceps curl (dumbbell)", "Dumbbell curl", "armen", "dumbbell", "weight"),
    ("Hammer curl", "Hammer curl", "armen", "dumbbell", "weight"),
    ("Triceps pushdown", "Triceps pushdown", "armen", "kabel", "weight"),
    ("Skull crushers", "Skull crushers", "armen", "stang", "weight"),
    (
        "Triceps extension boven het hoofd",
        "Overhead triceps extension",
        "armen",
        "dumbbell",
        "weight",
    ),
    ("Close-grip bankdrukken", "Close-grip bench press", "armen", "stang", "weight"),
    ("Plank", "Plank", "buik", "lichaam", "time"),
    ("Crunches", "Crunches", "buik", "lichaam", "reps"),
    ("Hanging leg raise", "Hanging leg raise", "buik", "lichaam", "reps"),
    ("Russian twist", "Russian twist", "buik", "lichaam", "reps"),
    ("Cable crunch", "Cable crunch", "buik", "kabel", "weight"),
    ("Ab wheel", "Ab wheel rollout", "buik", "lichaam", "reps"),
    ("Kettlebell swing", "Kettlebell swing", "overig", "kettlebell", "weight"),
    ("Farmer's walk", "Farmer's walk", "overig", "dumbbell", "weight"),
    ("Burpees", "Burpees", "cardio", "lichaam", "reps"),
    ("Touwtjespringen", "Jump rope", "cardio", "lichaam", "time"),
    ("Roeimachine", "Rowing machine", "cardio", "machine", "distance"),
    ("Hometrainer", "Stationary bike", "cardio", "machine", "time"),
    ("Loopband", "Treadmill", "cardio", "machine", "distance"),
    ("Crosstrainer", "Elliptical", "cardio", "machine", "time"),
)


# Naam → (primaire spieren, secundaire spieren)
_M: dict[str, tuple[str, str]] = {
    "Bankdrukken": ("borst", "voorste-schouder triceps"),
    "Schuin bankdrukken": ("borst voorste-schouder", "triceps"),
    "Dumbbell press": ("borst", "voorste-schouder triceps"),
    "Schuine dumbbell press": ("borst voorste-schouder", "triceps"),
    "Dumbbell flyes": ("borst", "voorste-schouder"),
    "Cable crossover": ("borst", "voorste-schouder"),
    "Chest press (machine)": ("borst", "voorste-schouder triceps"),
    "Opdrukken": ("borst", "triceps voorste-schouder buik"),
    "Dips": ("borst triceps", "voorste-schouder"),
    "Deadlift": ("onderrug bilspieren hamstrings", "trapezius quadriceps onderarm lats"),
    "Roeien met stang": ("lats", "trapezius achterste-schouder biceps onderrug"),
    "Dumbbell row": ("lats", "trapezius achterste-schouder biceps"),
    "Lat pulldown": ("lats", "biceps trapezius"),
    "Seated cable row": ("lats trapezius", "biceps achterste-schouder"),
    "Optrekken": ("lats", "biceps trapezius onderarm"),
    "Chin-up": ("lats biceps", "trapezius onderarm"),
    "Hyperextensions": ("onderrug", "bilspieren hamstrings"),
    "Face pull": ("achterste-schouder", "trapezius"),
    "Squat": ("quadriceps bilspieren", "hamstrings onderrug adductoren"),
    "Front squat": ("quadriceps", "bilspieren buik"),
    "Goblet squat": ("quadriceps bilspieren", "buik"),
    "Leg press": ("quadriceps", "bilspieren hamstrings"),
    "Lunges": ("quadriceps bilspieren", "hamstrings"),
    "Bulgarian split squat": ("quadriceps bilspieren", "hamstrings adductoren"),
    "Roemeense deadlift": ("hamstrings bilspieren", "onderrug"),
    "Leg extension": ("quadriceps", ""),
    "Leg curl": ("hamstrings", "kuiten"),
    "Hip thrust": ("bilspieren", "hamstrings"),
    "Kuitheffen": ("kuiten", ""),
    "Overhead press": ("voorste-schouder", "zijschouder triceps trapezius"),
    "Dumbbell shoulder press": ("voorste-schouder", "zijschouder triceps"),
    "Zijwaarts heffen": ("zijschouder", "trapezius"),
    "Voorwaarts heffen": ("voorste-schouder", ""),
    "Reverse flyes": ("achterste-schouder", "trapezius"),
    "Shrugs": ("trapezius", "onderarm"),
    "Biceps curl (stang)": ("biceps", "onderarm"),
    "Biceps curl (dumbbell)": ("biceps", "onderarm"),
    "Hammer curl": ("biceps onderarm", ""),
    "Triceps pushdown": ("triceps", ""),
    "Skull crushers": ("triceps", ""),
    "Triceps extension boven het hoofd": ("triceps", ""),
    "Close-grip bankdrukken": ("triceps", "borst voorste-schouder"),
    "Plank": ("buik", "schuine-buik onderrug"),
    "Crunches": ("buik", ""),
    "Hanging leg raise": ("buik", "schuine-buik onderarm"),
    "Russian twist": ("schuine-buik", "buik"),
    "Cable crunch": ("buik", ""),
    "Ab wheel": ("buik", "lats schuine-buik"),
    "Kettlebell swing": ("bilspieren hamstrings", "onderrug voorste-schouder"),
    "Farmer's walk": ("onderarm trapezius", "buik"),
    "Burpees": ("quadriceps borst", "buik"),
    "Touwtjespringen": ("kuiten", ""),
    "Roeimachine": ("lats quadriceps", "biceps hamstrings"),
    "Hometrainer": ("quadriceps", "hamstrings kuiten"),
    "Loopband": ("quadriceps hamstrings", "kuiten bilspieren"),
    "Crosstrainer": ("quadriceps", "bilspieren"),
}


def muscles_of(name: str) -> tuple[list[str], list[str]]:
    a, b = _M.get(name, ("", ""))
    return a.split(), b.split()


# Kant-en-klare schema's (de sjablonen van wger): (naam, Engelse naam, uitleg, items) met per
# item (dag, oefening, sets, herhalingen, progressie)
_LIN = {"mode": "linear", "weight_step": 2.5}
_DBL = {"mode": "double", "weight_step": 2.5}
TEMPLATES: tuple[tuple[str, str, str, tuple[tuple[str, str, int, str, dict | None], ...]], ...] = (
    (
        "5×5 (kracht)",
        "5×5 (strength)",
        "Drie keer per week, A en B om de beurt. Lukt het, dan elke keer 2,5 kg erbij.",
        (
            ("A", "Squat", 5, "5", _LIN),
            ("A", "Bankdrukken", 5, "5", _LIN),
            ("A", "Roeien met stang", 5, "5", _LIN),
            ("B", "Squat", 5, "5", _LIN),
            ("B", "Overhead press", 5, "5", _LIN),
            ("B", "Deadlift", 1, "5", {"mode": "linear", "weight_step": 5}),
        ),
    ),
    (
        "Volledig lichaam (3× per week)",
        "Full body (3× a week)",
        "Voor beginners: elke training het hele lichaam, met herhalingen in een bereik.",
        (
            ("Dag 1", "Goblet squat", 3, "8-12", _DBL),
            ("Dag 1", "Dumbbell press", 3, "8-12", _DBL),
            ("Dag 1", "Lat pulldown", 3, "8-12", _DBL),
            ("Dag 1", "Roemeense deadlift", 3, "8-12", _DBL),
            ("Dag 1", "Zijwaarts heffen", 2, "12-15", _DBL),
            ("Dag 1", "Plank", 3, "", None),
        ),
    ),
    (
        "Push / Pull / Benen",
        "Push / Pull / Legs",
        "Drie dagen (of zes, twee rondes per week), elke spiergroep zwaar.",
        (
            ("Push", "Bankdrukken", 4, "6-10", _DBL),
            ("Push", "Schuine dumbbell press", 3, "8-12", _DBL),
            ("Push", "Overhead press", 3, "8-10", _DBL),
            ("Push", "Zijwaarts heffen", 3, "12-15", _DBL),
            ("Push", "Triceps pushdown", 3, "10-12", _DBL),
            ("Pull", "Deadlift", 3, "5", _LIN),
            ("Pull", "Lat pulldown", 3, "8-12", _DBL),
            ("Pull", "Seated cable row", 3, "8-12", _DBL),
            ("Pull", "Face pull", 3, "15", None),
            ("Pull", "Biceps curl (dumbbell)", 3, "10-12", _DBL),
            ("Benen", "Squat", 4, "6-8", _DBL),
            ("Benen", "Roemeense deadlift", 3, "8-10", _DBL),
            ("Benen", "Leg press", 3, "10-12", _DBL),
            ("Benen", "Leg curl", 3, "10-12", _DBL),
            ("Benen", "Kuitheffen", 4, "12-15", _DBL),
        ),
    ),
    (
        "Boven / onder (4× per week)",
        "Upper / lower (4× a week)",
        "Twee dagen bovenlichaam en twee dagen benen per week.",
        (
            ("Boven", "Bankdrukken", 4, "6-8", _DBL),
            ("Boven", "Roeien met stang", 4, "6-8", _DBL),
            ("Boven", "Dumbbell shoulder press", 3, "8-10", _DBL),
            ("Boven", "Lat pulldown", 3, "10-12", _DBL),
            ("Boven", "Biceps curl (stang)", 2, "10-12", _DBL),
            ("Boven", "Triceps pushdown", 2, "10-12", _DBL),
            ("Onder", "Squat", 4, "6-8", _DBL),
            ("Onder", "Roemeense deadlift", 3, "8-10", _DBL),
            ("Onder", "Bulgarian split squat", 3, "10", _DBL),
            ("Onder", "Leg curl", 3, "12", _DBL),
            ("Onder", "Kuitheffen", 4, "12-15", _DBL),
        ),
    ),
    (
        "Thuis zonder materiaal",
        "At home, no equipment",
        "Alleen je eigen lichaam; meer herhalingen als het makkelijk wordt.",
        (
            ("Dag 1", "Opdrukken", 3, "10-20", None),
            ("Dag 1", "Lunges", 3, "10-15", None),
            ("Dag 1", "Hyperextensions", 3, "12-15", None),
            ("Dag 1", "Dips", 3, "8-12", None),
            ("Dag 1", "Plank", 3, "", None),
            ("Dag 1", "Burpees", 3, "10", None),
        ),
    ),
)


def standard_id(name: str) -> uuid.UUID:
    return uuid.uuid5(_NS, name)


async def ensure(session: AsyncSession) -> None:
    """Zet ontbrekende standaardoefeningen in de database (een kleine query als ze er al zijn),
    en de spieren van 0063 bij standaardoefeningen die ze nog niet hebben."""
    n = await session.scalar(
        select(func.count()).select_from(WorkoutExercise).where(WorkoutExercise.owner_id.is_(None))
    )
    probe = await session.get(WorkoutExercise, standard_id("Bankdrukken"))
    if (n or 0) >= len(STANDARD) and probe is not None and probe.muscles:
        return
    rows = {
        e.id: e
        for e in (
            await session.scalars(select(WorkoutExercise).where(WorkoutExercise.owner_id.is_(None)))
        ).all()
    }
    changed = False
    for name, name_en, cat, eq, kind in STANDARD:
        sid = standard_id(name)
        prim, sec = muscles_of(name)
        row = rows.get(sid)
        if row is None:
            session.add(
                WorkoutExercise(
                    id=sid,
                    owner_id=None,
                    name=name,
                    name_en=name_en,
                    category=cat,
                    equipment=eq,
                    kind=kind,
                    notes="",
                    muscles=prim,
                    muscles2=sec,
                    aliases=name_en if name_en != name else "",
                )
            )
            changed = True
        elif not row.muscles and prim:
            row.muscles = prim
            row.muscles2 = sec
            changed = True
    if changed:
        await session.commit()
