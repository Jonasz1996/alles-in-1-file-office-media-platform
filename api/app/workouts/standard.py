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


def standard_id(name: str) -> uuid.UUID:
    return uuid.uuid5(_NS, name)


async def ensure(session: AsyncSession) -> None:
    """Zet ontbrekende standaardoefeningen in de database (een kleine query als ze er al zijn)."""
    n = await session.scalar(
        select(func.count()).select_from(WorkoutExercise).where(WorkoutExercise.owner_id.is_(None))
    )
    if (n or 0) >= len(STANDARD):
        return
    have = set(
        (
            await session.scalars(
                select(WorkoutExercise.id).where(WorkoutExercise.owner_id.is_(None))
            )
        ).all()
    )
    added = False
    for name, name_en, cat, eq, kind in STANDARD:
        sid = standard_id(name)
        if sid not in have:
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
                )
            )
            added = True
    if added:
        await session.commit()
