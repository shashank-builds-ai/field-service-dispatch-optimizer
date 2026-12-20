"""Evaluation: optimiser vs nearest-technician baseline on synthetic days."""

from __future__ import annotations

from statistics import mean
from typing import Sequence

from .engine import DispatchOptimizer, nearest_technician_baseline
from .models import ObjectiveWeights
from .synthetic import generate_day


def _aggregate(rows: list[dict], key: str) -> float:
    return round(mean(r[key] for r in rows), 4) if rows else 0.0


def evaluate(seeds: Sequence[int] = range(20), n_jobs: int = 36,
             n_technicians: int = 6,
             weights: ObjectiveWeights | None = None) -> dict:
    """Run both planners over seeded synthetic days and compare.

    Metrics are means across days.  ``sla_hit_rate`` counts a job only when
    it is both assigned and started inside its promised window, so leaving
    hard jobs unassigned cannot inflate the score.
    """
    weights = weights or ObjectiveWeights()
    optimizer = DispatchOptimizer(weights)
    opt_rows: list[dict] = []
    base_rows: list[dict] = []
    for seed in seeds:
        day = generate_day(seed=seed, n_jobs=n_jobs, n_technicians=n_technicians)
        opt_rows.append(optimizer.plan(day.jobs, day.technicians).summary())
        base_rows.append(
            nearest_technician_baseline(day.jobs, day.technicians, weights).summary())

    def block(rows: list[dict]) -> dict:
        return {
            "assigned_rate": _aggregate(rows, "assigned_rate"),
            "sla_hit_rate": _aggregate(rows, "sla_hit_rate"),
            "travel_min_per_day": _aggregate(rows, "travel_min"),
            "late_min_per_day": _aggregate(rows, "late_min"),
            "overtime_min_per_day": _aggregate(rows, "overtime_min"),
            "monetary_cost_per_day": _aggregate(rows, "monetary_cost"),
            "objective_per_day": _aggregate(rows, "objective"),
        }

    opt, base = block(opt_rows), block(base_rows)

    def pct_change(new: float, old: float) -> float:
        return round((new - old) / old * 100, 2) if old else 0.0

    return {
        "synthetic": True,
        "days": len(opt_rows),
        "jobs_per_day": n_jobs,
        "technicians_per_day": n_technicians,
        "optimizer": opt,
        "nearest_technician_baseline": base,
        "improvement_pct": {
            "sla_hit_rate_points": round(
                (opt["sla_hit_rate"] - base["sla_hit_rate"]) * 100, 2),
            "travel_min": pct_change(opt["travel_min_per_day"],
                                     base["travel_min_per_day"]),
            "monetary_cost": pct_change(opt["monetary_cost_per_day"],
                                        base["monetary_cost_per_day"]),
            "objective": pct_change(opt["objective_per_day"],
                                    base["objective_per_day"]),
        },
    }
