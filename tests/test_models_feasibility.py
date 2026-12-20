import pytest

from field_dispatch import (
    Job, Location, ObjectiveWeights, Priority, Technician, UnassignedReason,
    diagnose_unassigned, is_statically_feasible, parts_feasible,
    simulate_route, static_blockers, travel_minutes,
)


def job(**kw):
    base = dict(job_id="J1", location=Location(3, 4), skill="hvac",
                duration_min=60, window_start=540, window_end=660)
    base.update(kw)
    return Job(**base)


def tech(**kw):
    base = dict(tech_id="T1", home=Location(0, 0), skills={"hvac", "electrical"},
                shift_start=480, shift_end=1020)
    base.update(kw)
    return Technician(**base)


def test_location_distance_pythagorean():
    assert Location(0, 0).distance_km(Location(3, 4)) == 5.0


def test_priority_parse_and_weight():
    assert Priority.parse("critical") is Priority.CRITICAL
    assert Priority.CRITICAL.weight > Priority.NORMAL.weight


def test_priority_parse_rejects_garbage():
    with pytest.raises(KeyError):
        Priority.parse("urgent-ish")


def test_job_rejects_nonpositive_duration():
    with pytest.raises(ValueError):
        job(duration_min=0)


def test_job_rejects_inverted_window():
    with pytest.raises(ValueError):
        job(window_start=700, window_end=600)


def test_job_rejects_negative_part_qty():
    with pytest.raises(ValueError):
        job(required_parts={"compressor": 0})


def test_technician_rejects_inverted_shift():
    with pytest.raises(ValueError):
        tech(shift_start=1020, shift_end=480)


def test_technician_rejects_zero_speed():
    with pytest.raises(ValueError):
        tech(speed_kmh=0)


def test_weights_reject_negative_penalty():
    with pytest.raises(ValueError):
        ObjectiveWeights(late_per_min=-1)


def test_job_dict_round_trip():
    original = job(required_certs={"epa_608"}, required_parts={"compressor": 1},
                   priority=Priority.HIGH, customer="Acme")
    assert Job.from_dict(original.to_dict()) == original


def test_technician_dict_round_trip():
    original = tech(certifications={"epa_608"}, parts={"compressor": 2}, max_jobs=6)
    assert Technician.from_dict(original.to_dict()) == original


def test_travel_minutes_uses_road_factor_and_speed():
    w = ObjectiveWeights(road_factor=1.0)
    assert travel_minutes(Location(0, 0), Location(30, 40), 50.0, w) == 60.0


def test_travel_minutes_rejects_zero_speed():
    with pytest.raises(ValueError):
        travel_minutes(Location(0, 0), Location(1, 1), 0, ObjectiveWeights())


def test_static_feasible_when_skill_cert_parts_present():
    j = job(required_certs={"epa_608"}, required_parts={"compressor": 1})
    t = tech(certifications={"epa_608"}, parts={"compressor": 2})
    assert is_statically_feasible(j, t)
    assert static_blockers(j, t) == []


def test_static_blocker_missing_skill():
    assert UnassignedReason.NO_SKILLED_TECHNICIAN in static_blockers(
        job(skill="plumbing"), tech())


def test_static_blocker_missing_cert():
    assert UnassignedReason.MISSING_CERTIFICATION in static_blockers(
        job(required_certs={"epa_608"}), tech())


def test_static_blocker_missing_parts():
    assert UnassignedReason.MISSING_PARTS in static_blockers(
        job(required_parts={"compressor": 2}), tech(parts={"compressor": 1}))


def test_parts_feasible_cumulative():
    t = tech(parts={"compressor": 2})
    jobs = [job(job_id="A", required_parts={"compressor": 1}),
            job(job_id="B", required_parts={"compressor": 1})]
    assert parts_feasible(jobs, t)
    jobs.append(job(job_id="C", required_parts={"compressor": 1}))
    assert not parts_feasible(jobs, t)


def test_simulate_waits_for_window_open():
    result = simulate_route(tech(), [job(window_start=600)], ObjectiveWeights())
    assert result.feasible
    scheduled = result.route.scheduled[0]
    assert scheduled.start == 600 and scheduled.wait_min > 0 and scheduled.on_time


def test_simulate_late_start_penalised_by_priority():
    w = ObjectiveWeights()
    late_job = job(location=Location(60, 0), window_start=480, window_end=500)
    low = simulate_route(tech(), [late_job], w).route
    critical = simulate_route(
        tech(), [job(location=Location(60, 0), window_start=480, window_end=500,
                     priority=Priority.CRITICAL)], w).route
    assert low.late_min > 0 and low.sla_breaches == 1
    assert critical.objective > low.objective


def test_simulate_rejects_route_beyond_overtime_cap():
    long_job = job(duration_min=600, window_start=480, window_end=1000)
    result = simulate_route(tech(), [long_job], ObjectiveWeights(max_overtime_min=30))
    assert not result.feasible


def test_simulate_counts_overtime_within_cap():
    long_job = job(duration_min=560, window_start=480, window_end=1000)
    result = simulate_route(tech(), [long_job], ObjectiveWeights())
    assert result.feasible and result.route.overtime_min > 0


def test_simulate_enforces_max_jobs():
    result = simulate_route(tech(max_jobs=1),
                            [job(job_id="A"), job(job_id="B")], ObjectiveWeights())
    assert not result.feasible


def test_simulate_empty_route_is_free():
    result = simulate_route(tech(), [], ObjectiveWeights())
    assert result.feasible and result.route.objective == 0
    assert result.route.monetary_cost == 0


def test_simulate_monetary_cost_includes_labour_and_distance():
    result = simulate_route(tech(hourly_cost=60), [job()], ObjectiveWeights())
    assert result.route.monetary_cost > result.route.travel_km * 0.65


def test_diagnose_no_skilled_technician():
    diag = diagnose_unassigned(job(skill="plumbing"), [tech()])
    assert diag.reason is UnassignedReason.NO_SKILLED_TECHNICIAN


def test_diagnose_missing_certification():
    diag = diagnose_unassigned(job(required_certs={"epa_608"}), [tech()])
    assert diag.reason is UnassignedReason.MISSING_CERTIFICATION


def test_diagnose_missing_parts():
    diag = diagnose_unassigned(job(required_parts={"compressor": 1}),
                               [tech(certifications=set())])
    assert diag.reason is UnassignedReason.MISSING_PARTS


def test_diagnose_no_capacity_when_qualified_but_full():
    diag = diagnose_unassigned(job(), [tech()])
    assert diag.reason is UnassignedReason.NO_CAPACITY


def test_diagnose_no_technicians_at_all():
    assert diagnose_unassigned(job(), []).reason is UnassignedReason.NO_CAPACITY
