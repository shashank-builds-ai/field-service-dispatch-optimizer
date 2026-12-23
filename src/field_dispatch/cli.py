"""Command-line interface: ``field-dispatch demo|evaluate|plan``.

JSON out by default; ``--format routesheet|csv`` renders the human
route sheets a dispatcher briefs from.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import DispatchOptimizer, nearest_technician_baseline, what_if_add_technician
from .evaluation import evaluate
from .models import Job, Technician
from .routesheet import route_sheet_csv, route_sheet_markdown
from .synthetic import extra_technician, generate_day


def _emit(payload: dict) -> None:
    print(json.dumps(payload, indent=2))


def _cmd_demo(args: argparse.Namespace) -> int:
    day = generate_day(seed=args.seed, n_jobs=args.jobs, n_technicians=args.technicians)
    plan = DispatchOptimizer().plan(day.jobs, day.technicians)
    if args.format == "routesheet":
        print(route_sheet_markdown(plan, day.jobs, day.technicians))
        return 0
    if args.format == "csv":
        print(route_sheet_csv(plan, day.jobs, day.technicians), end="")
        return 0
    baseline = nearest_technician_baseline(day.jobs, day.technicians)
    payload = {
        "synthetic": True,
        "seed": args.seed,
        "note": "Generated demo day -- not real fleet data.",
        "optimizer": plan.to_dict(),
        "nearest_technician_baseline_summary": baseline.summary(),
    }
    if args.what_if:
        payload["what_if_add_technician"] = what_if_add_technician(
            day.jobs, day.technicians, extra_technician())
    _emit(payload)
    return 0


def _cmd_evaluate(args: argparse.Namespace) -> int:
    _emit(evaluate(seeds=range(args.days), n_jobs=args.jobs,
                   n_technicians=args.technicians))
    return 0


def _cmd_plan(args: argparse.Namespace) -> int:
    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    jobs = [Job.from_dict(j) for j in data["jobs"]]
    techs = [Technician.from_dict(t) for t in data["technicians"]]
    plan = DispatchOptimizer().plan(jobs, techs)
    if args.format == "routesheet":
        print(route_sheet_markdown(plan, jobs, techs))
        return 0
    if args.format == "csv":
        print(route_sheet_csv(plan, jobs, techs), end="")
        return 0
    payload = {"synthetic": bool(data.get("synthetic", False)), "plan": plan.to_dict()}
    if args.what_if:
        payload["what_if_add_technician"] = what_if_add_technician(
            jobs, techs, extra_technician())
    _emit(payload)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="field-dispatch",
        description="Field-service technician dispatch optimiser (JSON output).")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="plan one synthetic day")
    demo.add_argument("--seed", type=int, default=7)
    demo.add_argument("--jobs", type=int, default=24)
    demo.add_argument("--technicians", type=int, default=5)
    demo.add_argument("--what-if", action="store_true",
                      help="also price adding one on-call technician")
    demo.add_argument("--format", choices=("json", "routesheet", "csv"),
                      default="json")
    demo.set_defaults(func=_cmd_demo)

    ev = sub.add_parser("evaluate", help="optimiser vs baseline over synthetic days")
    ev.add_argument("--days", type=int, default=20)
    ev.add_argument("--jobs", type=int, default=36)
    ev.add_argument("--technicians", type=int, default=6)
    ev.set_defaults(func=_cmd_evaluate)

    plan = sub.add_parser("plan", help="plan a day from a JSON input file")
    plan.add_argument("input", help="JSON with 'jobs' and 'technicians' arrays")
    plan.add_argument("--what-if", action="store_true")
    plan.add_argument("--format", choices=("json", "routesheet", "csv"),
                      default="json")
    plan.set_defaults(func=_cmd_plan)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
