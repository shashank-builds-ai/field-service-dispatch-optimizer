"""Field-service dispatch optimiser.

Assigns jobs to technicians under skill, certification, van-parts, shift
and customer time-window constraints, minimising travel + priority-weighted
SLA lateness + overtime.  Pure standard library.
"""

from .engine import (
    DispatchOptimizer, diagnose_unassigned, is_statically_feasible,
    nearest_technician_baseline, parts_feasible, simulate_route,
    static_blockers, travel_minutes, what_if_add_technician,
)
from .evaluation import evaluate
from .models import (
    Job, Location, ObjectiveWeights, Plan, Priority, Route, ScheduledJob,
    Technician, UnassignedJob, UnassignedReason,
)
from .routesheet import clock, route_sheet_csv, route_sheet_markdown
from .synthetic import SyntheticDay, extra_technician, generate_day

__version__ = "0.1.0"

__all__ = [
    "DispatchOptimizer", "Job", "Location", "ObjectiveWeights", "Plan",
    "Priority", "Route", "ScheduledJob", "SyntheticDay", "Technician",
    "UnassignedJob", "UnassignedReason", "clock", "diagnose_unassigned",
    "evaluate",
    "extra_technician", "generate_day", "is_statically_feasible",
    "nearest_technician_baseline", "parts_feasible", "route_sheet_csv",
    "route_sheet_markdown", "simulate_route",
    "static_blockers", "travel_minutes", "what_if_add_technician",
    "__version__",
]
