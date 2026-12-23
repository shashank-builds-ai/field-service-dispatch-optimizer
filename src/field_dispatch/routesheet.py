"""Human-readable route sheets: the plan a technician actually carries.

The optimiser emits JSON for systems; a dispatcher briefing a crew at
06:30 needs one page per technician -- jobs in visit order, clock
times instead of minutes-since-midnight, customer window next to the
planned start so lateness is visible at a glance, travel/wait between
stops, and the unassigned jobs with their blocking reasons on the same
sheet so nothing silently falls off the day.  Two renderings of the
same content: Markdown (paste into a ticket/wiki/chat) and CSV (one
row per scheduled job, for spreadsheet/BI import).  Pure functions of
the plan plus the job/technician records -- no re-optimisation, so a
route sheet can never disagree with the plan it was rendered from.
"""

from __future__ import annotations

import csv
import io
from typing import Mapping, Sequence

from .models import Job, Plan, Technician


def clock(minutes: float) -> str:
    """Minutes since midnight -> ``HH:MM`` (hours may exceed 23 in overtime)."""
    total = int(round(minutes))
    sign = "-" if total < 0 else ""
    total = abs(total)
    return f"{sign}{total // 60:02d}:{total % 60:02d}"


def _esc(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _index(jobs: Sequence[Job], techs: Sequence[Technician]):
    job_by_id = {j.job_id: j for j in jobs}
    tech_by_id = {t.tech_id: t for t in techs}
    return job_by_id, tech_by_id


def route_sheet_markdown(plan: Plan, jobs: Sequence[Job],
                         technicians: Sequence[Technician],
                         title: str = "Dispatch route sheets") -> str:
    """One Markdown section per technician, plus an unassigned section."""
    job_by_id, tech_by_id = _index(jobs, technicians)
    lines = [f"# {title}", "",
             f"Assigned {plan.assigned_count}/{plan.total_jobs} jobs · "
             f"SLA hit rate {plan.sla_hit_rate:.0%} · "
             f"travel {plan.travel_km:.1f} km · "
             f"late {plan.late_min:.0f} min · "
             f"overtime {plan.overtime_min:.0f} min", ""]
    for route in plan.routes:
        tech = tech_by_id.get(route.tech_id)
        name = f" ({tech.name})" if tech and tech.name else ""
        shift = (f" · shift {clock(tech.shift_start)}–{clock(tech.shift_end)}"
                 if tech else "")
        lines += [f"## {route.tech_id}{name}{shift}", ""]
        if not route.scheduled:
            lines += ["_No jobs assigned._", ""]
            continue
        lines += ["| # | Job | Customer | Skill | Window | Arrive | Start | "
                  "Finish | Travel | Wait | Late |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
        for i, sj in enumerate(route.scheduled, 1):
            job = job_by_id.get(sj.job_id)
            customer = _esc(job.customer) if job and job.customer else "—"
            skill = _esc(job.skill) if job else "—"
            window = (f"{clock(job.window_start)}–{clock(job.window_end)}"
                      if job else "—")
            late = f"**{sj.late_min:.0f}m**" if sj.late_min > 0 else "—"
            lines.append(
                f"| {i} | {_esc(sj.job_id)} | {customer} | {skill} | {window} "
                f"| {clock(sj.arrival)} | {clock(sj.start)} | {clock(sj.finish)} "
                f"| {sj.travel_min:.0f}m | {sj.wait_min:.0f}m | {late} |")
        lines += ["",
                  f"Route totals: {len(route.scheduled)} jobs · "
                  f"travel {route.travel_km:.1f} km / {route.travel_min:.0f} min · "
                  f"wait {route.wait_min:.0f} min · late {route.late_min:.0f} min · "
                  f"overtime {route.overtime_min:.0f} min"
                  + (f" · finishes {clock(route.finish_time)}"
                     if route.finish_time is not None else ""), ""]
    lines += ["## Unassigned", ""]
    if not plan.unassigned:
        lines += ["_Every job is assigned._", ""]
    else:
        lines += ["| Job | Customer | Priority | Reason | Detail |",
                  "|---|---|---|---|---|"]
        for un in plan.unassigned:
            job = job_by_id.get(un.job_id)
            customer = _esc(job.customer) if job and job.customer else "—"
            priority = job.priority.name.lower() if job else "—"
            lines.append(f"| {_esc(un.job_id)} | {customer} | {priority} "
                         f"| {_esc(un.reason.value)} | {_esc(un.detail)} |")
        lines.append("")
    return "\n".join(lines)


def route_sheet_csv(plan: Plan, jobs: Sequence[Job],
                    technicians: Sequence[Technician]) -> str:
    """One CSV row per scheduled job (visit order), then unassigned rows."""
    job_by_id, _ = _index(jobs, technicians)
    buffer = io.StringIO()
    fields = ["technician_id", "sequence", "job_id", "customer", "skill",
              "priority", "window_start", "window_end", "arrival", "start",
              "finish", "travel_min", "wait_min", "late_min", "status",
              "unassigned_reason"]
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for route in plan.routes:
        for i, sj in enumerate(route.scheduled, 1):
            job = job_by_id.get(sj.job_id)
            writer.writerow({
                "technician_id": route.tech_id, "sequence": i,
                "job_id": sj.job_id,
                "customer": job.customer if job else "",
                "skill": job.skill if job else "",
                "priority": job.priority.name.lower() if job else "",
                "window_start": clock(job.window_start) if job else "",
                "window_end": clock(job.window_end) if job else "",
                "arrival": clock(sj.arrival), "start": clock(sj.start),
                "finish": clock(sj.finish),
                "travel_min": round(sj.travel_min, 1),
                "wait_min": round(sj.wait_min, 1),
                "late_min": round(sj.late_min, 1),
                "status": "late" if sj.late_min > 0 else "on_time",
                "unassigned_reason": "",
            })
    for un in plan.unassigned:
        job = job_by_id.get(un.job_id)
        writer.writerow({
            "technician_id": "", "sequence": "", "job_id": un.job_id,
            "customer": job.customer if job else "",
            "skill": job.skill if job else "",
            "priority": job.priority.name.lower() if job else "",
            "window_start": clock(job.window_start) if job else "",
            "window_end": clock(job.window_end) if job else "",
            "arrival": "", "start": "", "finish": "", "travel_min": "",
            "wait_min": "", "late_min": "", "status": "unassigned",
            "unassigned_reason": un.reason.value,
        })
    return buffer.getvalue()
