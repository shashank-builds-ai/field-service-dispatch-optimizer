"""Seeded synthetic dispatch days.

SYNTHETIC DATA: every job and technician here is generated, not observed.
The generator mimics the *shape* of a field-service day (clustered customer
locations, a few scarce certifications, van parts that run out) so the
optimiser can be evaluated honestly without pretending to be a real fleet.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from .models import Job, Location, Priority, Technician

SKILLS = ["hvac", "electrical", "plumbing", "appliance", "network"]
CERTS = {"hvac": "epa_608", "electrical": "licensed_electrician",
         "plumbing": "backflow", "appliance": "gas_safe", "network": "fiber_splice"}
PARTS = {
    "hvac": ["compressor", "refrigerant", "thermostat"],
    "electrical": ["breaker", "panel", "wire_spool"],
    "plumbing": ["valve", "pump", "seal_kit"],
    "appliance": ["motor", "control_board", "heating_element"],
    "network": ["router", "fiber_patch", "switch"],
}
ALL_PARTS = sorted({p for parts in PARTS.values() for p in parts})


@dataclass
class SyntheticDay:
    jobs: list[Job]
    technicians: list[Technician]
    seed: int
    synthetic: bool = True

    def to_dict(self) -> dict:
        return {
            "synthetic": True,
            "seed": self.seed,
            "jobs": [j.to_dict() for j in self.jobs],
            "technicians": [t.to_dict() for t in self.technicians],
        }


def generate_day(seed: int = 7, n_jobs: int = 36, n_technicians: int = 6,
                 city_km: float = 30.0) -> SyntheticDay:
    """Generate one deterministic synthetic day.

    Technicians specialise in two skills (so assignment is a real decision),
    about two thirds hold the certification for their primary skill, and van
    stock is finite.  Jobs cluster around a few neighbourhood centres.
    """
    if n_jobs < 0 or n_technicians <= 0:
        raise ValueError("n_jobs must be >= 0 and n_technicians > 0")
    rng = random.Random(seed)
    centres = [Location(rng.uniform(0, city_km), rng.uniform(0, city_km))
               for _ in range(5)]

    technicians: list[Technician] = []
    for i in range(n_technicians):
        primary = SKILLS[i % len(SKILLS)]
        secondary = rng.choice([s for s in SKILLS if s != primary])
        skills = frozenset({primary, secondary})
        certs = {CERTS[primary]} if rng.random() < 0.75 else set()
        if rng.random() < 0.35:
            certs.add(CERTS[secondary])
        parts: dict[str, int] = {}
        for skill in sorted(skills):  # sorted: set order varies across processes
            for part in PARTS[skill]:
                parts[part] = rng.randint(1, 4)
        home = centres[i % len(centres)]
        technicians.append(Technician(
            tech_id=f"T{i + 1:02d}", name=f"Tech {i + 1}",
            home=Location(home.x_km + rng.uniform(-2, 2), home.y_km + rng.uniform(-2, 2)),
            skills=skills, certifications=frozenset(certs), parts=parts,
            shift_start=480, shift_end=1020,  # 08:00-17:00
            speed_kmh=rng.choice([32.0, 38.0, 44.0]),
            hourly_cost=rng.choice([55.0, 65.0, 75.0]),
        ))

    jobs: list[Job] = []
    for i in range(n_jobs):
        skill = rng.choice(SKILLS)
        centre = rng.choice(centres)
        location = Location(
            min(max(centre.x_km + rng.gauss(0, 3.5), 0.0), city_km),
            min(max(centre.y_km + rng.gauss(0, 3.5), 0.0), city_km))
        window_start = rng.choice([480, 540, 600, 660, 720, 780, 840])
        window_len = rng.choice([60, 90, 120, 180])
        required_parts: dict[str, int] = {}
        if rng.random() < 0.7:
            required_parts[rng.choice(PARTS[skill])] = 1
        jobs.append(Job(
            job_id=f"J{i + 1:03d}", customer=f"Customer {i + 1}",
            location=location, skill=skill,
            required_certs=frozenset({CERTS[skill]}) if rng.random() < 0.3 else frozenset(),
            required_parts=required_parts,
            duration_min=rng.choice([30, 45, 60, 75, 90]),
            window_start=window_start,
            window_end=min(window_start + window_len, 1020),
            priority=rng.choices(
                [Priority.LOW, Priority.NORMAL, Priority.HIGH, Priority.CRITICAL],
                weights=[2, 6, 3, 1])[0],
        ))
    return SyntheticDay(jobs=jobs, technicians=technicians, seed=seed)


def extra_technician(seed: int = 99) -> Technician:
    """A plausible on-call technician for what-if analysis."""
    rng = random.Random(seed)
    parts = {part: rng.randint(2, 4) for part in ALL_PARTS}
    return Technician(
        tech_id="T-EXTRA", name="On-call Tech", home=Location(15.0, 15.0),
        skills=frozenset(SKILLS), certifications=frozenset(CERTS.values()),
        parts=parts, shift_start=480, shift_end=1020,
        speed_kmh=40.0, hourly_cost=85.0)
