# Field Service Dispatch Optimizer

Assigns field-service jobs to technicians under the constraints that
actually break a dispatcher's day — **skills, certifications, van parts,
shift limits, and customer SLA time windows** — and minimises travel plus
priority-weighted lateness plus overtime. Pure Python standard library,
zero runtime dependencies.

This is the kind of system a Forward Deployed Engineer builds on site when
a customer's dispatch board is run on gut feel: the nearest technician gets
the job, routes cross each other all day, and SLA breaches are discovered
when the customer calls.

## The business problem

A field-service operation (HVAC, utilities, telecoms, equipment repair)
promises customers an arrival window, then has to sequence dozens of jobs
across a handful of technicians who differ in skills, certifications
(e.g. EPA 608, licensed electrician), the parts stocked on their van, shift
times, and home location. Hand dispatch typically uses a nearest-technician
rule, which ignores what a job does to the *rest* of a route: inserting a
job early can push three later jobs past their windows.

This project models that decision properly:

- **Feasibility first** — skill, certification, cumulative van-parts stock,
  `max_jobs`, and a hard overtime cap are never violated.
- **SLA-aware objective** — lateness is charged per minute × job priority,
  so a critical job's window is worth more than a low-priority one; leaving
  a job unassigned is charged explicitly, so coverage trades off against
  lateness instead of being silently dropped.
- **Explainable output** — every unassigned job carries a dispatcher-ready
  reason (`no_skilled_technician`, `missing_certification`,
  `missing_parts`, `no_capacity_in_shift`), and a what-if mode prices
  calling in one extra technician before you commit to it.

## Architecture

```mermaid
flowchart LR
    A[Jobs + technicians<br/>JSON or Python API] --> B[Feasibility screening<br/>skill / cert / parts]
    B --> C[Greedy cheapest-insertion<br/>priority-ordered]
    C --> D[Local search<br/>relocate / swap / 2-opt]
    D --> E[Route simulation<br/>travel, wait, lateness,<br/>overtime, cost]
    E -->|improving move| D
    E --> F[Plan: routes, SLA rate,<br/>unassigned reasons]
    F --> G[What-if: +1 technician<br/>delta report]
    H[Seeded synthetic days] --> I[Evaluation vs<br/>nearest-tech baseline]
```

Route simulation is the single source of truth: construction, local search
and the baseline all price routes through the same simulator, so the
comparison is apples-to-apples.

## Measured results (synthetic data)

> **Honest data note:** all evaluation data is *generated* by the seeded
> synthetic-day generator in `synthetic.py` (clustered customer locations,
> scarce certifications, finite van stock). It mimics the shape of a
> dispatch day; it is not real fleet data, and the numbers below describe
> behaviour on that generator, not a production claim.

20 synthetic days, 36 jobs / 6 technicians per day
(`field-dispatch evaluate --days 20`):

| Metric (mean/day) | Optimizer | Nearest-tech baseline | Change |
|---|---|---|---|
| SLA hit rate (assigned **and** on time) | **74.6%** | 57.6% | **+16.9 pts** |
| Assigned rate | 87.4% | 88.2% | −0.8 pts |
| Travel minutes | 635 | 641 | −1.0% |
| Late minutes | **154** | 952 | −84% |
| Overtime minutes | **52** | 183 | −71% |
| Monetary cost (labour + mileage) | $3,418 | $3,537 | −3.4% |
| Objective (penalty minutes) | **9,065** | 25,048 | −63.8% |

The assigned-rate dip is a deliberate, visible trade-off: the optimizer
refuses to cram a low-priority job into a route when doing so makes
several promised windows late. The weights (`ObjectiveWeights`) make that
trade-off tunable per customer — raise `unassigned_base` and coverage wins
over punctuality.

## Quickstart

```bash
pip install -e ".[dev]"
field-dispatch demo                     # plan one synthetic day (JSON)
field-dispatch demo --what-if           # + price an extra on-call technician
field-dispatch evaluate --days 20       # optimizer vs baseline
field-dispatch plan examples/sample_day.json
pytest                                  # 68 tests
```

Python API:

```python
from field_dispatch import DispatchOptimizer, generate_day, what_if_add_technician
from field_dispatch import extra_technician

day = generate_day(seed=7, n_jobs=36, n_technicians=6)   # synthetic
plan = DispatchOptimizer().plan(day.jobs, day.technicians)
print(plan.summary())          # SLA rate, travel, cost, objective
print(plan.unassigned)         # reasons, in dispatcher language
print(what_if_add_technician(day.jobs, day.technicians, extra_technician())["delta"])
```

Input JSON for `plan` is `{"jobs": [...], "technicians": [...]}` — see
`examples/sample_day.json`. Times are minutes after midnight; locations are
planar kilometres.

## Route sheets

JSON is for systems; a dispatcher briefing a crew needs one page per
technician. `--format routesheet` renders the plan as Markdown —
jobs in visit order with clock times, the customer window next to the
planned start so lateness is visible at a glance, travel/wait between
stops, route totals, and an unassigned section with blocking reasons
so nothing silently falls off the day. `--format csv` emits one row
per scheduled job (plus unassigned rows) for spreadsheet/BI import.
Both are pure renderings of the plan — no re-optimisation — so a
route sheet can never disagree with the plan it came from.

```bash
field-dispatch demo --seed 7 --jobs 24 --technicians 5 --format routesheet
field-dispatch plan examples/sample_day.json --format csv
```

```python
from field_dispatch import DispatchOptimizer, route_sheet_markdown
plan = DispatchOptimizer().plan(jobs, technicians)
print(route_sheet_markdown(plan, jobs, technicians))
```

## Design choices

- **Cheapest insertion + local search** instead of an exact solver: no
  OR-Tools dependency, deterministic output (same input → same plan, which
  matters when a dispatcher asks "why did this change?"), and fast enough
  to re-plan interactively. Relocate/swap/2-opt moves run to a local
  optimum; a second insertion pass runs after local search frees capacity.
- **Objective in penalty minutes**, not dollars: travel, lateness and
  overtime stay commensurable and explainable; monetary cost (labour hours
  × rate + mileage) is reported alongside, not optimised directly.
- **Lateness is soft, feasibility is hard.** A job *can* start after its
  window at a priority-weighted price — real dispatchers make that call
  daily — but a technician without the certification or the part can never
  take the job.
- **Straight-line distance × road factor** keeps the project
  self-contained; swapping `travel_minutes` for a road-network matrix is
  the one-line production upgrade, and nothing else changes.
- **Baseline included on purpose.** The nearest-technician append-only rule
  is what the optimizer has to beat, measured on identical days.

## Layout

```
src/field_dispatch/
  models.py      Job / Technician / Plan / objective weights
  engine.py      feasibility, route simulation, optimizer, baseline, what-if
  synthetic.py   seeded synthetic day generator (labelled synthetic)
  evaluation.py  optimizer vs baseline over synthetic days
  routesheet.py  per-technician route sheets (Markdown + CSV)
  cli.py         field-dispatch demo|evaluate|plan (JSON/routesheet/CSV)
tests/           68 tests: models/feasibility, optimizer, synthetic/eval/CLI, route sheets
examples/        sample_day.json
```

## License

MIT — see [LICENSE](LICENSE).
