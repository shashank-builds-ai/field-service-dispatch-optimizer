import pytest

from field_dispatch import (
    DispatchOptimizer, Job, Location, ObjectiveWeights, Priority, Technician,
    extra_technician, generate_day, nearest_technician_baseline,
    what_if_add_technician,
)


def job(jid, x, y, **kw):
    base = dict(job_id=jid, location=Location(x, y), skill="hvac",
                duration_min=45, window_start=480, window_end=900)
    base.update(kw)
    return Job(**base)


def tech(tid, x, y, **kw):
    base = dict(tech_id=tid, home=Location(x, y), skills={"hvac"},
                shift_start=480, shift_end=1020)
    base.update(kw)
    return Technician(**base)


def test_assigns_simple_day_fully():
    plan = DispatchOptimizer().plan(
        [job("A", 1, 1), job("B", 2, 2)], [tech("T1", 0, 0)])
    assert plan.assigned_count == 2 and not plan.unassigned
    assert plan.sla_hit_rate == 1.0


def test_empty_day_plan():
    plan = DispatchOptimizer().plan([], [tech("T1", 0, 0)])
    assert plan.total_jobs == 0 and plan.sla_hit_rate == 1.0


def test_duplicate_job_ids_rejected():
    with pytest.raises(ValueError):
        DispatchOptimizer().plan([job("A", 0, 0), job("A", 1, 1)], [tech("T1", 0, 0)])


def test_duplicate_tech_ids_rejected():
    with pytest.raises(ValueError):
        DispatchOptimizer().plan([], [tech("T1", 0, 0), tech("T1", 1, 1)])


def test_skill_constraint_respected():
    plan = DispatchOptimizer().plan(
        [job("A", 1, 1, skill="plumbing")], [tech("T1", 0, 0)])
    assert plan.assigned_count == 0
    assert plan.unassigned[0].reason.value == "no_skilled_technician"


def test_certification_constraint_respected():
    jobs = [job("A", 1, 1, required_certs={"epa_608"})]
    techs = [tech("T1", 0, 0), tech("T2", 9, 9, certifications={"epa_608"})]
    plan = DispatchOptimizer().plan(jobs, techs)
    assert plan.assignment_of("A") == "T2"


def test_parts_stock_limits_assignment():
    jobs = [job("A", 1, 1, required_parts={"compressor": 1}),
            job("B", 1, 2, required_parts={"compressor": 1})]
    plan = DispatchOptimizer().plan(jobs, [tech("T1", 0, 0, parts={"compressor": 1})])
    assert plan.assigned_count == 1 and len(plan.unassigned) == 1


def test_critical_job_wins_scarce_capacity():
    # One slot before the overtime cap: the critical job must get it.
    jobs = [job("LOW", 1, 1, duration_min=500, priority=Priority.LOW),
            job("CRIT", 1, 1, duration_min=500, priority=Priority.CRITICAL)]
    plan = DispatchOptimizer().plan(jobs, [tech("T1", 0, 0)])
    assert plan.assignment_of("CRIT") == "T1"
    assert plan.assignment_of("LOW") is None


def test_route_ordering_respects_windows():
    early = job("EARLY", 10, 0, window_start=480, window_end=540)
    late = job("LATE", 1, 0, window_start=840, window_end=900)
    plan = DispatchOptimizer().plan([late, early], [tech("T1", 0, 0)])
    assert plan.routes[0].job_ids == ["EARLY", "LATE"]
    assert plan.on_time_count == 2


def test_optimizer_beats_baseline_objective_on_synthetic_day():
    day = generate_day(seed=3, n_jobs=30, n_technicians=5)
    opt = DispatchOptimizer().plan(day.jobs, day.technicians)
    base = nearest_technician_baseline(day.jobs, day.technicians)
    assert opt.objective < base.objective
    assert opt.sla_hit_rate >= base.sla_hit_rate


def test_optimizer_never_assigns_job_twice():
    day = generate_day(seed=11, n_jobs=36, n_technicians=6)
    plan = DispatchOptimizer().plan(day.jobs, day.technicians)
    assigned = [jid for route in plan.routes for jid in route.job_ids]
    assert len(assigned) == len(set(assigned))
    assert plan.assigned_count + len(plan.unassigned) == plan.total_jobs


def test_optimizer_is_deterministic():
    day = generate_day(seed=5, n_jobs=24, n_technicians=5)
    first = DispatchOptimizer().plan(day.jobs, day.technicians).to_dict()
    second = DispatchOptimizer().plan(day.jobs, day.technicians).to_dict()
    assert first == second


def test_baseline_assigns_nearest_technician():
    jobs = [job("A", 1, 0)]
    techs = [tech("FAR", 50, 0), tech("NEAR", 2, 0)]
    plan = nearest_technician_baseline(jobs, techs)
    assert plan.assignment_of("A") == "NEAR"


def test_baseline_respects_skill():
    plan = nearest_technician_baseline(
        [job("A", 1, 1, skill="plumbing")], [tech("T1", 0, 0)])
    assert plan.assigned_count == 0


def test_what_if_extra_technician_never_hurts_objective():
    day = generate_day(seed=8, n_jobs=36, n_technicians=5)
    result = what_if_add_technician(day.jobs, day.technicians, extra_technician())
    assert result["delta"]["objective"] <= 0
    assert result["after"]["assigned"] >= result["before"]["assigned"] - 2


def test_what_if_reports_delta_keys():
    result = what_if_add_technician([job("A", 1, 1)], [tech("T1", 0, 0)],
                                    extra_technician())
    assert set(result["delta"]) == {"assigned", "sla_hit_rate", "travel_min",
                                     "monetary_cost", "objective"}


def test_higher_late_penalty_reduces_lateness():
    day = generate_day(seed=4, n_jobs=30, n_technicians=5)
    relaxed = DispatchOptimizer(ObjectiveWeights(late_per_min=0.5)).plan(
        day.jobs, day.technicians)
    strict = DispatchOptimizer(ObjectiveWeights(late_per_min=30)).plan(
        day.jobs, day.technicians)
    assert strict.late_min <= relaxed.late_min


def test_plan_summary_and_dict_shape():
    plan = DispatchOptimizer().plan([job("A", 1, 1)], [tech("T1", 0, 0)])
    payload = plan.to_dict()
    assert payload["summary"]["assigned"] == 1
    assert payload["routes"][0]["jobs"][0]["job_id"] == "A"
    assert plan.route_for("T1") is not None and plan.route_for("NOPE") is None
