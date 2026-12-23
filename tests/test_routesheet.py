"""Route sheets: Markdown + CSV renderings of a dispatch plan."""
import csv
import io
import json

from field_dispatch import (
    DispatchOptimizer, Job, Location, Priority, Technician,
    clock, route_sheet_csv, route_sheet_markdown,
)
from field_dispatch.cli import main


def job(jid, x, y, **kw):
    base = dict(job_id=jid, location=Location(x, y), skill="hvac",
                duration_min=45, window_start=480, window_end=900,
                customer=f"Customer {jid}")
    base.update(kw)
    return Job(**base)


def tech(tid, x=0, y=0, **kw):
    base = dict(tech_id=tid, home=Location(x, y), skills={"hvac"},
                shift_start=480, shift_end=1020, name="Sam")
    base.update(kw)
    return Technician(**base)


def test_clock_formats_minutes():
    assert clock(0) == "00:00"
    assert clock(480) == "08:00"
    assert clock(1025) == "17:05"
    assert clock(1500) == "25:00"  # overtime past midnight stays readable
    assert clock(-30) == "-00:30"


def test_markdown_sheet_lists_jobs_in_visit_order_with_windows():
    jobs = [job("A", 1, 0), job("B", 3, 0), job("C", 2, 0)]
    techs = [tech("T1")]
    plan = DispatchOptimizer().plan(jobs, techs)
    sheet = route_sheet_markdown(plan, jobs, techs)
    assert "## T1 (Sam)" in sheet and "shift 08:00–17:00" in sheet
    assert "Assigned 3/3 jobs" in sheet
    positions = [sheet.index(f"| {jid} |") for jid in
                 plan.routes[0].job_ids]
    assert positions == sorted(positions)
    assert "08:00–15:00" in sheet  # customer window next to planned times
    assert "Route totals: 3 jobs" in sheet
    assert "_Every job is assigned._" in sheet


def test_unassigned_jobs_appear_with_reason_in_both_formats():
    jobs = [job("A", 1, 0), job("X", 1, 0, skill="plumbing",
                                 priority=Priority.CRITICAL)]
    techs = [tech("T1")]
    plan = DispatchOptimizer().plan(jobs, techs)
    sheet = route_sheet_markdown(plan, jobs, techs)
    assert "## Unassigned" in sheet
    assert "| X | Customer X | critical | no_skilled_technician |" in sheet
    rows = list(csv.DictReader(io.StringIO(route_sheet_csv(plan, jobs, techs))))
    unassigned = [r for r in rows if r["status"] == "unassigned"]
    assert len(unassigned) == 1
    assert unassigned[0]["job_id"] == "X"
    assert unassigned[0]["unassigned_reason"] == "no_skilled_technician"
    assert unassigned[0]["technician_id"] == ""


def test_csv_rows_match_plan_schedule():
    jobs = [job("A", 1, 1), job("B", 2, 2)]
    techs = [tech("T1")]
    plan = DispatchOptimizer().plan(jobs, techs)
    rows = list(csv.DictReader(io.StringIO(route_sheet_csv(plan, jobs, techs))))
    assert [r["job_id"] for r in rows] == plan.routes[0].job_ids
    for row, scheduled in zip(rows, plan.routes[0].scheduled):
        assert row["start"] == clock(scheduled.start)
        assert row["finish"] == clock(scheduled.finish)
        assert row["status"] in ("on_time", "late")
        assert row["sequence"] in ("1", "2")


def test_late_job_is_flagged():
    # Window closes at 08:10 but the job is 60km away: cannot be on time,
    # and the optimiser still assigns it if that beats leaving it unassigned.
    jobs = [job("LATE", 60, 0, window_start=480, window_end=490)]
    techs = [tech("T1")]
    plan = DispatchOptimizer().plan(jobs, techs)
    if plan.assigned_count == 1:
        sheet = route_sheet_markdown(plan, jobs, techs)
        assert "**" in sheet and "late" in sheet.split("Route totals")[1]
        rows = list(csv.DictReader(
            io.StringIO(route_sheet_csv(plan, jobs, techs))))
        assert rows[0]["status"] == "late"
        assert float(rows[0]["late_min"]) > 0
    else:  # left unassigned: still visible with a reason, never dropped
        assert plan.unassigned[0].job_id == "LATE"


def test_empty_plan_and_idle_technician_render():
    techs = [tech("T1"), tech("T2", name="")]
    plan = DispatchOptimizer().plan([], techs)
    sheet = route_sheet_markdown(plan, [], techs)
    assert "Assigned 0/0 jobs" in sheet
    assert sheet.count("_No jobs assigned._") == 2
    rows = list(csv.DictReader(io.StringIO(route_sheet_csv(plan, [], techs))))
    assert rows == []


def test_markdown_escapes_pipes_in_customer_names():
    jobs = [job("A", 1, 0, customer="Acme | Sons\nLtd")]
    techs = [tech("T1")]
    plan = DispatchOptimizer().plan(jobs, techs)
    sheet = route_sheet_markdown(plan, jobs, techs)
    assert "Acme \\| Sons Ltd" in sheet


def test_cli_demo_and_plan_route_sheet_formats(tmp_path, capsys):
    assert main(["demo", "--seed", "7", "--jobs", "6",
                 "--technicians", "2", "--format", "routesheet"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Dispatch route sheets")
    assert "## Unassigned" in out

    payload = {"synthetic": True,
               "jobs": [job("A", 1, 0).to_dict()],
               "technicians": [tech("T1").to_dict()]}
    path = tmp_path / "day.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["plan", str(path), "--format", "csv"]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert rows[0]["job_id"] == "A" and rows[0]["technician_id"] == "T1"
    # Default JSON output is unchanged.
    assert main(["plan", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["plan"]["summary"][
        "assigned"] == 1
