"""Domain models for field-service dispatch.

Times are integer minutes after midnight (e.g. 540 == 09:00).  Locations are
planar kilometres in a local grid -- a deliberate simplification that keeps
the optimiser self-contained; a production deployment would swap
:func:`field_dispatch.engine.travel_minutes` for a road-network matrix.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class Priority(Enum):
    LOW = 1
    NORMAL = 2
    HIGH = 4
    CRITICAL = 8

    @property
    def weight(self) -> float:
        return float(self.value)

    @classmethod
    def parse(cls, value: "Priority | str | int") -> "Priority":
        if isinstance(value, cls):
            return value
        if isinstance(value, int):
            return cls(value)
        return cls[str(value).strip().upper()]


class UnassignedReason(Enum):
    NO_SKILLED_TECHNICIAN = "no_skilled_technician"
    MISSING_CERTIFICATION = "missing_certification"
    MISSING_PARTS = "missing_parts"
    NO_CAPACITY = "no_capacity_in_shift"
    WINDOW_UNREACHABLE = "window_unreachable"


@dataclass(frozen=True)
class Location:
    x_km: float
    y_km: float

    def distance_km(self, other: "Location") -> float:
        return math.hypot(self.x_km - other.x_km, self.y_km - other.y_km)

    def to_dict(self) -> dict[str, float]:
        return {"x_km": self.x_km, "y_km": self.y_km}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Location":
        return cls(float(data["x_km"]), float(data["y_km"]))


@dataclass(frozen=True)
class Job:
    """A single field-service job.

    ``window_end`` is the latest acceptable *start* time (the SLA promise
    made to the customer); starting later accrues a lateness penalty rather
    than making the job impossible.
    """

    job_id: str
    location: Location
    skill: str
    duration_min: int
    window_start: int
    window_end: int
    required_certs: frozenset[str] = frozenset()
    required_parts: Mapping[str, int] = field(default_factory=dict)
    priority: Priority = Priority.NORMAL
    customer: str = ""

    def __post_init__(self) -> None:
        if not self.job_id:
            raise ValueError("job_id must not be empty")
        if self.duration_min <= 0:
            raise ValueError(f"job {self.job_id}: duration_min must be positive")
        if self.window_end < self.window_start:
            raise ValueError(f"job {self.job_id}: window_end before window_start")
        if not (0 <= self.window_start <= 24 * 60 and 0 <= self.window_end <= 24 * 60):
            raise ValueError(f"job {self.job_id}: window outside a single day")
        for part, qty in self.required_parts.items():
            if qty <= 0:
                raise ValueError(f"job {self.job_id}: part {part!r} qty must be positive")
        object.__setattr__(self, "required_certs", frozenset(self.required_certs))
        object.__setattr__(self, "required_parts", dict(self.required_parts))
        object.__setattr__(self, "priority", Priority.parse(self.priority))

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "customer": self.customer,
            "location": self.location.to_dict(),
            "skill": self.skill,
            "required_certs": sorted(self.required_certs),
            "required_parts": dict(self.required_parts),
            "duration_min": self.duration_min,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "priority": self.priority.name.lower(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Job":
        return cls(
            job_id=str(data["job_id"]),
            location=Location.from_dict(data["location"]),
            skill=str(data["skill"]),
            duration_min=int(data["duration_min"]),
            window_start=int(data["window_start"]),
            window_end=int(data["window_end"]),
            required_certs=frozenset(data.get("required_certs", [])),
            required_parts={str(k): int(v) for k, v in data.get("required_parts", {}).items()},
            priority=Priority.parse(data.get("priority", "normal")),
            customer=str(data.get("customer", "")),
        )


@dataclass(frozen=True)
class Technician:
    tech_id: str
    home: Location
    skills: frozenset[str]
    shift_start: int
    shift_end: int
    certifications: frozenset[str] = frozenset()
    parts: Mapping[str, int] = field(default_factory=dict)
    speed_kmh: float = 40.0
    hourly_cost: float = 65.0
    max_jobs: int | None = None
    name: str = ""

    def __post_init__(self) -> None:
        if not self.tech_id:
            raise ValueError("tech_id must not be empty")
        if self.shift_end <= self.shift_start:
            raise ValueError(f"technician {self.tech_id}: shift_end must exceed shift_start")
        if self.speed_kmh <= 0:
            raise ValueError(f"technician {self.tech_id}: speed_kmh must be positive")
        if self.hourly_cost < 0:
            raise ValueError(f"technician {self.tech_id}: hourly_cost must be >= 0")
        if self.max_jobs is not None and self.max_jobs <= 0:
            raise ValueError(f"technician {self.tech_id}: max_jobs must be positive")
        for part, qty in self.parts.items():
            if qty < 0:
                raise ValueError(f"technician {self.tech_id}: part {part!r} qty negative")
        object.__setattr__(self, "skills", frozenset(self.skills))
        object.__setattr__(self, "certifications", frozenset(self.certifications))
        object.__setattr__(self, "parts", dict(self.parts))

    @property
    def shift_minutes(self) -> int:
        return self.shift_end - self.shift_start

    def to_dict(self) -> dict[str, Any]:
        return {
            "tech_id": self.tech_id,
            "name": self.name,
            "home": self.home.to_dict(),
            "skills": sorted(self.skills),
            "certifications": sorted(self.certifications),
            "parts": dict(self.parts),
            "shift_start": self.shift_start,
            "shift_end": self.shift_end,
            "speed_kmh": self.speed_kmh,
            "hourly_cost": self.hourly_cost,
            "max_jobs": self.max_jobs,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Technician":
        return cls(
            tech_id=str(data["tech_id"]),
            home=Location.from_dict(data["home"]),
            skills=frozenset(data["skills"]),
            shift_start=int(data["shift_start"]),
            shift_end=int(data["shift_end"]),
            certifications=frozenset(data.get("certifications", [])),
            parts={str(k): int(v) for k, v in data.get("parts", {}).items()},
            speed_kmh=float(data.get("speed_kmh", 40.0)),
            hourly_cost=float(data.get("hourly_cost", 65.0)),
            max_jobs=data.get("max_jobs"),
            name=str(data.get("name", "")),
        )


@dataclass(frozen=True)
class ObjectiveWeights:
    """Trade-off knobs for the dispatch objective (lower is better).

    The objective is expressed in "penalty minutes" so travel, lateness and
    overtime stay commensurable and easy to explain to an operations team.
    """

    travel_per_min: float = 1.0
    late_per_min: float = 6.0        # multiplied by job priority weight
    overtime_per_min: float = 2.5
    wait_per_min: float = 0.15
    unassigned_base: float = 900.0   # multiplied by job priority weight
    max_overtime_min: int = 120      # hard cap beyond shift_end
    road_factor: float = 1.25        # straight-line -> road distance fudge
    cost_per_km: float = 0.65        # monetary reporting only

    def __post_init__(self) -> None:
        for name in ("travel_per_min", "late_per_min", "overtime_per_min",
                     "wait_per_min", "unassigned_base", "road_factor", "cost_per_km"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if self.max_overtime_min < 0:
            raise ValueError("max_overtime_min must be >= 0")


@dataclass
class ScheduledJob:
    job_id: str
    arrival: int
    start: int
    finish: int
    travel_min: float
    wait_min: float
    late_min: float

    @property
    def on_time(self) -> bool:
        return self.late_min <= 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id, "arrival": self.arrival, "start": self.start,
            "finish": self.finish, "travel_min": round(self.travel_min, 2),
            "wait_min": round(self.wait_min, 2), "late_min": round(self.late_min, 2),
            "on_time": self.on_time,
        }


@dataclass
class Route:
    tech_id: str
    scheduled: list[ScheduledJob] = field(default_factory=list)
    travel_min: float = 0.0
    travel_km: float = 0.0
    wait_min: float = 0.0
    late_min: float = 0.0
    overtime_min: float = 0.0
    objective: float = 0.0
    monetary_cost: float = 0.0
    finish_time: int | None = None

    @property
    def job_ids(self) -> list[str]:
        return [s.job_id for s in self.scheduled]

    @property
    def sla_breaches(self) -> int:
        return sum(1 for s in self.scheduled if not s.on_time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tech_id": self.tech_id,
            "jobs": [s.to_dict() for s in self.scheduled],
            "travel_min": round(self.travel_min, 2),
            "travel_km": round(self.travel_km, 2),
            "wait_min": round(self.wait_min, 2),
            "late_min": round(self.late_min, 2),
            "overtime_min": round(self.overtime_min, 2),
            "sla_breaches": self.sla_breaches,
            "objective": round(self.objective, 2),
            "monetary_cost": round(self.monetary_cost, 2),
            "finish_time": self.finish_time,
        }


@dataclass
class UnassignedJob:
    job_id: str
    reason: UnassignedReason
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"job_id": self.job_id, "reason": self.reason.value, "detail": self.detail}


@dataclass
class Plan:
    routes: list[Route]
    unassigned: list[UnassignedJob]
    total_jobs: int
    weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)

    @property
    def assigned_count(self) -> int:
        return sum(len(r.scheduled) for r in self.routes)

    @property
    def on_time_count(self) -> int:
        return sum(1 for r in self.routes for s in r.scheduled if s.on_time)

    @property
    def sla_hit_rate(self) -> float:
        """Share of *all* jobs started inside their promised window."""
        return self.on_time_count / self.total_jobs if self.total_jobs else 1.0

    @property
    def assigned_rate(self) -> float:
        return self.assigned_count / self.total_jobs if self.total_jobs else 1.0

    @property
    def travel_min(self) -> float:
        return sum(r.travel_min for r in self.routes)

    @property
    def travel_km(self) -> float:
        return sum(r.travel_km for r in self.routes)

    @property
    def late_min(self) -> float:
        return sum(r.late_min for r in self.routes)

    @property
    def overtime_min(self) -> float:
        return sum(r.overtime_min for r in self.routes)

    @property
    def monetary_cost(self) -> float:
        return sum(r.monetary_cost for r in self.routes)

    @property
    def objective(self) -> float:
        # Route objectives cover travel/lateness/overtime/wait; unassigned
        # jobs are charged here so plans with different coverage compare.
        return sum(r.objective for r in self.routes) + self.unassigned_penalty

    @property
    def unassigned_penalty(self) -> float:
        return getattr(self, "_unassigned_penalty", 0.0)

    @unassigned_penalty.setter
    def unassigned_penalty(self, value: float) -> None:
        self._unassigned_penalty = value

    def route_for(self, tech_id: str) -> Route | None:
        for route in self.routes:
            if route.tech_id == tech_id:
                return route
        return None

    def assignment_of(self, job_id: str) -> str | None:
        for route in self.routes:
            if job_id in route.job_ids:
                return route.tech_id
        return None

    def summary(self) -> dict[str, Any]:
        return {
            "total_jobs": self.total_jobs,
            "assigned": self.assigned_count,
            "unassigned": len(self.unassigned),
            "assigned_rate": round(self.assigned_rate, 4),
            "on_time": self.on_time_count,
            "sla_hit_rate": round(self.sla_hit_rate, 4),
            "travel_min": round(self.travel_min, 2),
            "travel_km": round(self.travel_km, 2),
            "late_min": round(self.late_min, 2),
            "overtime_min": round(self.overtime_min, 2),
            "monetary_cost": round(self.monetary_cost, 2),
            "objective": round(self.objective, 2),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "routes": [r.to_dict() for r in self.routes],
            "unassigned": [u.to_dict() for u in self.unassigned],
        }
