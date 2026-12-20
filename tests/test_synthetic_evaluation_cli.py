import json

from field_dispatch import evaluate, extra_technician, generate_day
from field_dispatch.cli import main


def test_generate_day_is_deterministic():
    a = generate_day(seed=42, n_jobs=10, n_technicians=3)
    b = generate_day(seed=42, n_jobs=10, n_technicians=3)
    assert a.to_dict() == b.to_dict()


def test_generate_day_differs_by_seed():
    a = generate_day(seed=1, n_jobs=10, n_technicians=3)
    b = generate_day(seed=2, n_jobs=10, n_technicians=3)
    assert a.to_dict() != b.to_dict()


def test_generate_day_labels_synthetic():
    day = generate_day(seed=1)
    assert day.synthetic and day.to_dict()["synthetic"] is True


def test_generate_day_sizes():
    day = generate_day(seed=1, n_jobs=17, n_technicians=4)
    assert len(day.jobs) == 17 and len(day.technicians) == 4


def test_extra_technician_covers_all_skills():
    extra = extra_technician()
    assert len(extra.skills) == 5 and extra.certifications


def test_evaluate_shape_and_improvement():
    result = evaluate(seeds=range(4), n_jobs=24, n_technicians=5)
    assert result["synthetic"] is True and result["days"] == 4
    assert result["optimizer"]["objective_per_day"] < \
        result["nearest_technician_baseline"]["objective_per_day"]
    assert result["improvement_pct"]["objective"] < 0


def test_evaluate_rates_within_bounds():
    result = evaluate(seeds=range(3), n_jobs=18, n_technicians=4)
    for block in (result["optimizer"], result["nearest_technician_baseline"]):
        assert 0.0 <= block["sla_hit_rate"] <= 1.0
        assert 0.0 <= block["assigned_rate"] <= 1.0


def test_cli_demo_json(capsys):
    assert main(["demo", "--seed", "2", "--jobs", "12", "--technicians", "3"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["synthetic"] is True
    assert payload["optimizer"]["summary"]["total_jobs"] == 12


def test_cli_demo_what_if(capsys):
    assert main(["demo", "--jobs", "12", "--technicians", "3", "--what-if"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "what_if_add_technician" in payload


def test_cli_evaluate_json(capsys):
    assert main(["evaluate", "--days", "2", "--jobs", "18",
                 "--technicians", "4"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["days"] == 2 and "improvement_pct" in payload


def test_cli_plan_from_file(tmp_path, capsys):
    day = generate_day(seed=9, n_jobs=8, n_technicians=3)
    input_path = tmp_path / "day.json"
    input_path.write_text(json.dumps(day.to_dict()), encoding="utf-8")
    assert main(["plan", str(input_path)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["plan"]["summary"]["total_jobs"] == 8


def test_cli_plan_missing_file_errors(capsys):
    assert main(["plan", "/nonexistent/day.json"]) == 2
    assert "error" in capsys.readouterr().err
