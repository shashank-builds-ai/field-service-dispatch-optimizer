"""Dispatch optimisation engine.

Pipeline: feasibility screening -> greedy cheapest-insertion construction ->
local-search improvement (relocate / swap / 2-opt) until no move improves
the objective.  A nearest-technician append-only baseline is included so
evaluation can quantify what the optimiser actually buys over the rule of
thumb a dispatcher would apply by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from .models import (
    Job, Location, ObjectiveWeights, Plan, Route, ScheduledJob, Technician,
    UnassignedJob, UnassignedReason,
)

_EPS = 1e-9


# --------------------------------------------------------------------------
# Travel + feasibility primitives
# --------------------------------------------------------------------------

def travel_km(a: Location, b: Location, weights: ObjectiveWeights) -> float:
    return a.distance_km(b) * weights.road_factor


def travel_minutes(a: Location, b: Location, speed_kmh: float,
                   weights: ObjectiveWeights) -> float:
    if speed_kmh <= 0:
        raise ValueError("speed_kmh must be positive")
    return travel_km(a, b, weights) / speed_kmh * 60.0


def static_blockers(job: Job, tech: Technician) -> list[UnassignedReason]:
    """Reasons a technician can never take this job, ignoring schedule."""
    reasons: list[UnassignedReason] = []
    if job.skill not in tech.skills:
        reasons.append(UnassignedReason.NO_SKILLED_TECHNICIAN)
    if not job.required_certs.issubset(tech.certifications):
        reasons.append(UnassignedReason.MISSING_CERTIFICATION)
    if any(tech.parts.get(part, 0) < qty for part, qty in job.required_parts.items()):
        reasons.append(UnassignedReason.MISSING_PARTS)
    return reasons


def is_statically_feasible(job: Job, tech: Technician) -> bool:
    return not static_blockers(job, tech)


def parts_feasible(jobs: Iterable[Job], tech: Technician) -> bool:
    """Cumulative van-stock check for a whole route."""
    used: dict[str, int] = {}
    for job in jobs:
        for part, qty in job.required_parts.items():
            used[part] = used.get(part, 0) + qty
            if used[part] > tech.parts.get(part, 0):
                return False
    return True


# --------------------------------------------------------------------------
# Route simulation
# --------------------------------------------------------------------------

@dataclass
class RouteEvaluation:
    route: Route
    feasible: bool
    infeasible_reason: str = ""


def simulate_route(tech: Technician, jobs: Sequence[Job],
                   weights: ObjectiveWeights) -> RouteEvaluation:
    """Walk an ordered route, pricing travel/wait/lateness/overtime.

    Hard constraints: static feasibility, cumulative parts, ``max_jobs`` and
    finishing by ``shift_end + max_overtime_min``.  Lateness against the
    customer window is a soft, priority-weighted penalty.
    """
    route = Route(tech_id=tech.tech_id)
    if tech.max_jobs is not None and len(jobs) > tech.max_jobs:
        return RouteEvaluation(route, False, "max_jobs exceeded")
    for job in jobs:
        blockers = static_blockers(job, tech)
        if blockers:
            return RouteEvaluation(route, False, f"{job.job_id}: {blockers[0].value}")
    if not parts_feasible(jobs, tech):
        return RouteEvaluation(route, False, "insufficient van parts for route")

    clock = float(tech.shift_start)
    position = tech.home
    objective = 0.0
    for job in jobs:
        leg_km = travel_km(position, job.location, weights)
        leg_min = leg_km / tech.speed_kmh * 60.0
        arrival = clock + leg_min
        start = max(arrival, float(job.window_start))
        wait = start - arrival
        late = max(0.0, start - job.window_end)
        finish = start + job.duration_min
        route.scheduled.append(ScheduledJob(
            job_id=job.job_id, arrival=round(arrival), start=round(start),
            finish=round(finish), travel_min=leg_min, wait_min=wait, late_min=late))
        route.travel_min += leg_min
        route.travel_km += leg_km
        route.wait_min += wait
        route.late_min += late
        objective += (leg_min * weights.travel_per_min
                      + wait * weights.wait_per_min
                      + late * weights.late_per_min * job.priority.weight)
        clock = finish
        position = job.location

    route.finish_time = round(clock) if jobs else tech.shift_start
    route.overtime_min = max(0.0, clock - tech.shift_end)
    if clock > tech.shift_end + weights.max_overtime_min + _EPS:
        return RouteEvaluation(route, False, "finishes beyond overtime cap")
    objective += route.overtime_min * weights.overtime_per_min
    route.objective = objective
    worked_hours = max(0.0, clock - tech.shift_start) / 60.0 if jobs else 0.0
    route.monetary_cost = (worked_hours * tech.hourly_cost
                           + route.travel_km * weights.cost_per_km)
    return RouteEvaluation(route, True)


def route_objective(tech: Technician, jobs: Sequence[Job],
                    weights: ObjectiveWeights) -> float | None:
    """Objective of an ordered route, or ``None`` when infeasible."""
    result = simulate_route(tech, jobs, weights)
    return result.route.objective if result.feasible else None


# --------------------------------------------------------------------------
# Optimiser: greedy insertion + local search
# --------------------------------------------------------------------------

class DispatchOptimizer:
    def __init__(self, weights: ObjectiveWeights | None = None,
                 max_local_search_rounds: int = 60) -> None:
        self.weights = weights or ObjectiveWeights()
        self.max_local_search_rounds = max_local_search_rounds

    # -- construction ------------------------------------------------------
    def _greedy_insert(self, jobs: list[Job], techs: list[Technician],
                       routes: dict[str, list[Job]]) -> list[Job]:
        """Cheapest-insertion construction; returns jobs left unassigned."""
        ordered = sorted(jobs, key=lambda j: (-j.priority.weight, j.window_end,
                                              j.window_start, j.job_id))
        unassigned: list[Job] = []
        current = {t.tech_id: route_objective(t, routes[t.tech_id], self.weights) or 0.0
                   for t in techs}
        for job in ordered:
            penalty = self.weights.unassigned_base * job.priority.weight
            best: tuple[float, str, int] | None = None
            for tech in techs:
                if not is_statically_feasible(job, tech):
                    continue
                route = routes[tech.tech_id]
                for pos in range(len(route) + 1):
                    candidate = route[:pos] + [job] + route[pos:]
                    obj = route_objective(tech, candidate, self.weights)
                    if obj is None:
                        continue
                    delta = obj - current[tech.tech_id] - penalty
                    key = (delta, tech.tech_id, pos)
                    if best is None or key < best:
                        best = key
            if best is None or best[0] >= 0:
                # No feasible slot, or inserting costs more than leaving the
                # job unassigned (only possible for very low priority jobs
                # under extreme weights).
                unassigned.append(job)
                continue
            _, tech_id, pos = best
            routes[tech_id].insert(pos, job)
            tech = next(t for t in techs if t.tech_id == tech_id)
            current[tech_id] = route_objective(tech, routes[tech_id], self.weights) or 0.0
        return unassigned

    # -- local search --------------------------------------------------------
    def _total(self, techs: list[Technician], routes: dict[str, list[Job]]) -> float:
        total = 0.0
        for tech in techs:
            obj = route_objective(tech, routes[tech.tech_id], self.weights)
            if obj is None:
                return float("inf")
            total += obj
        return total

    def _local_search(self, techs: list[Technician],
                      routes: dict[str, list[Job]]) -> None:
        """Relocate, swap and intra-route 2-opt moves, best-improvement."""
        by_id = {t.tech_id: t for t in techs}
        for _ in range(self.max_local_search_rounds):
            base = self._total(techs, routes)
            best_total = base
            best_move: tuple | None = None

            def consider(candidate: dict[str, list[Job]], move: tuple) -> None:
                nonlocal best_total, best_move
                total = self._total(techs, candidate)
                if total < best_total - _EPS:
                    best_total, best_move = total, move

            ids = [t.tech_id for t in techs]
            # Relocate one job to any position in any route.
            for src in ids:
                for i, job in enumerate(routes[src]):
                    rest = routes[src][:i] + routes[src][i + 1:]
                    for dst in ids:
                        if not is_statically_feasible(job, by_id[dst]):
                            continue
                        target = rest if dst == src else routes[dst]
                        for pos in range(len(target) + 1):
                            if dst == src and pos == i:
                                continue
                            candidate = {k: list(v) for k, v in routes.items()}
                            candidate[src] = rest
                            candidate[dst] = target[:pos] + [job] + target[pos:]
                            consider(candidate, ("relocate", src, i, dst, pos))
            # Swap a pair of jobs between two routes.
            for a_idx, a in enumerate(ids):
                for b in ids[a_idx + 1:]:
                    for i, job_a in enumerate(routes[a]):
                        if not is_statically_feasible(job_a, by_id[b]):
                            continue
                        for j, job_b in enumerate(routes[b]):
                            if not is_statically_feasible(job_b, by_id[a]):
                                continue
                            candidate = {k: list(v) for k, v in routes.items()}
                            candidate[a][i], candidate[b][j] = job_b, job_a
                            consider(candidate, ("swap", a, i, b, j))
            # 2-opt reversal inside each route.
            for tid in ids:
                route = routes[tid]
                for i in range(len(route)):
                    for j in range(i + 2, len(route) + 1):
                        candidate = {k: list(v) for k, v in routes.items()}
                        candidate[tid] = route[:i] + route[i:j][::-1] + route[j:]
                        consider(candidate, ("2opt", tid, i, j))

            if best_move is None:
                return
            kind = best_move[0]
            if kind == "relocate":
                _, src, i, dst, pos = best_move
                job = routes[src].pop(i)
                routes[dst].insert(pos, job)
            elif kind == "swap":
                _, a, i, b, j = best_move
                routes[a][i], routes[b][j] = routes[b][j], routes[a][i]
            else:
                _, tid, i, j = best_move
                routes[tid] = routes[tid][:i] + routes[tid][i:j][::-1] + routes[tid][j:]

    # -- public API ----------------------------------------------------------
    def plan(self, jobs: Sequence[Job], techs: Sequence[Technician]) -> Plan:
        _validate_inputs(jobs, techs)
        routes: dict[str, list[Job]] = {t.tech_id: [] for t in techs}
        unassigned = self._greedy_insert(list(jobs), list(techs), routes)
        self._local_search(list(techs), routes)
        # A second insertion pass: local search may have freed capacity.
        if unassigned:
            still = self._greedy_insert(unassigned, list(techs), routes)
            if len(still) < len(unassigned):
                self._local_search(list(techs), routes)
            unassigned = still
        return _build_plan(jobs, techs, routes, unassigned, self.weights)


def _validate_inputs(jobs: Sequence[Job], techs: Sequence[Technician]) -> None:
    job_ids = [j.job_id for j in jobs]
    if len(set(job_ids)) != len(job_ids):
        raise ValueError("duplicate job_id in input")
    tech_ids = [t.tech_id for t in techs]
    if len(set(tech_ids)) != len(tech_ids):
        raise ValueError("duplicate tech_id in input")


def _build_plan(jobs: Sequence[Job], techs: Sequence[Technician],
                routes: Mapping[str, list[Job]], unassigned: Sequence[Job],
                weights: ObjectiveWeights) -> Plan:
    plan_routes = []
    for tech in techs:
        result = simulate_route(tech, routes[tech.tech_id], weights)
        plan_routes.append(result.route)
    plan = Plan(routes=plan_routes,
                unassigned=[diagnose_unassigned(job, techs) for job in unassigned],
                total_jobs=len(jobs), weights=weights)
    plan.unassigned_penalty = sum(weights.unassigned_base * j.priority.weight
                                  for j in unassigned)
    return plan


def diagnose_unassigned(job: Job, techs: Sequence[Technician]) -> UnassignedJob:
    """Explain, in dispatcher language, why a job could not be placed."""
    if not techs:
        return UnassignedJob(job.job_id, UnassignedReason.NO_CAPACITY,
                             "no technicians on shift")
    skilled = [t for t in techs if job.skill in t.skills]
    if not skilled:
        return UnassignedJob(job.job_id, UnassignedReason.NO_SKILLED_TECHNICIAN,
                             f"no technician has skill {job.skill!r}")
    certified = [t for t in skilled if job.required_certs.issubset(t.certifications)]
    if not certified:
        missing = sorted(job.required_certs)
        return UnassignedJob(job.job_id, UnassignedReason.MISSING_CERTIFICATION,
                             f"skilled technicians lack certification(s) {missing}")
    stocked = [t for t in certified
               if all(t.parts.get(p, 0) >= q for p, q in job.required_parts.items())]
    if not stocked:
        return UnassignedJob(job.job_id, UnassignedReason.MISSING_PARTS,
                             f"no qualified van carries parts {dict(job.required_parts)}")
    return UnassignedJob(job.job_id, UnassignedReason.NO_CAPACITY,
                         "qualified technicians exist but every route is full "
                         "within shift/overtime limits")


# --------------------------------------------------------------------------
# Baseline + what-if
# --------------------------------------------------------------------------

def nearest_technician_baseline(jobs: Sequence[Job], techs: Sequence[Technician],
                                weights: ObjectiveWeights | None = None) -> Plan:
    """Hand-dispatch rule of thumb: earliest window first, nearest qualified
    technician, appended to the end of their route (no re-sequencing)."""
    weights = weights or ObjectiveWeights()
    _validate_inputs(jobs, techs)
    routes: dict[str, list[Job]] = {t.tech_id: [] for t in techs}
    last_position: dict[str, Location] = {t.tech_id: t.home for t in techs}
    unassigned: list[Job] = []
    for job in sorted(jobs, key=lambda j: (j.window_start, j.window_end, j.job_id)):
        candidates = [t for t in techs if is_statically_feasible(job, t)]
        candidates.sort(key=lambda t: (last_position[t.tech_id].distance_km(job.location),
                                       t.tech_id))
        placed = False
        for tech in candidates:
            candidate = routes[tech.tech_id] + [job]
            if simulate_route(tech, candidate, weights).feasible:
                routes[tech.tech_id] = candidate
                last_position[tech.tech_id] = job.location
                placed = True
                break
        if not placed:
            unassigned.append(job)
    return _build_plan(jobs, techs, routes, unassigned, weights)


def what_if_add_technician(jobs: Sequence[Job], techs: Sequence[Technician],
                           extra: Technician,
                           weights: ObjectiveWeights | None = None) -> dict:
    """Plan with and without one extra technician; return the delta.

    This is the question an FDE actually gets asked on site: "is it worth
    calling in another tech today?"
    """
    optimizer = DispatchOptimizer(weights)
    before = optimizer.plan(jobs, techs)
    after = optimizer.plan(jobs, list(techs) + [extra])
    return {
        "extra_technician": extra.tech_id,
        "before": before.summary(),
        "after": after.summary(),
        "delta": {
            "assigned": after.assigned_count - before.assigned_count,
            "sla_hit_rate": round(after.sla_hit_rate - before.sla_hit_rate, 4),
            "travel_min": round(after.travel_min - before.travel_min, 2),
            "monetary_cost": round(after.monetary_cost - before.monetary_cost, 2),
            "objective": round(after.objective - before.objective, 2),
        },
        "plan_after": after.to_dict(),
    }
