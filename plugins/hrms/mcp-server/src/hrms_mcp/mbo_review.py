"""The mentor review of a person's MBOs: sending, reviewing and confirming.

The HRMS holds the review and decides who may do what in it; these tools only
carry the request as the person asking. Two rules shape them:

- **A mentee is named, never identified.** The HRMS looks the name up among the
  caller's own mentees, so no argument reaches anyone else's plan.
- **A decision names the revision it was made on.** The HRMS refuses one made on
  goals that have changed since, so nothing is approved unseen.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from hrms_mcp.hrms import Hrms
from hrms_mcp.tools import READ_ONLY, _ask

#: A step in the review: a write, and safe to repeat.
STEPS = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
#: A mentor's corrected set replaces the mentee's.
REPLACES = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
)

DECISIONS = {"approve", "request_changes"}


def review_lines(plan: Any) -> list[str]:
    """Where a plan stands with the mentor, as lines; none when the HRMS says
    nothing about it."""
    review = plan.get("mentor_review") if isinstance(plan, dict) else None
    if not isinstance(review, dict):
        return []
    status, revision = review.get("status", "unknown"), review.get("revision", 0)
    line = f"Mentor review: {status} (revision {revision})."
    if review.get("overdue"):
        line += " Approval is overdue; HR can approve or move the date."
    lines = [line]
    if review.get("mentor_comment"):
        by = f" from {review['reviewed_by']}" if review.get("reviewed_by") else ""
        lines.append(f"Comment{by}: {review['mentor_comment']}")
    if review.get("mentor_must_approve_by"):
        lines.append(f"The mentor must approve by {review['mentor_must_approve_by']}.")
    if review.get("goals_locked"):
        lines.append("The goals are locked; HR can unlock them.")
    elif review.get("goals_editable_until"):
        lines.append(f"The goals can be changed until {review['goals_editable_until']}.")
    return lines


def period(fiscal_year: str, quarter: int) -> dict[str, Any]:
    if not 1 <= quarter <= 4:
        raise ToolError("quarter must be 1-4")
    return {"fiscal_year": fiscal_year.strip(), "quarter": quarter}


def named(mentee: str) -> str:
    if not mentee.strip():
        raise ToolError("Say which mentee: their name is needed.")
    return mentee.strip()


def register(server: MCPServer, hrms: Hrms) -> None:
    from hrms_mcp.mbo import agreed_set, late_kpi, period_dates, plan_lines

    def mentee_lines(result: Any) -> list[str]:
        if not isinstance(result, dict):
            return ["The plan is not available."]
        return plan_lines(result.get("plan"), f"{result.get('mentee', 'Mentee')}'s plan")

    @server.tool(annotations=STEPS, structured_output=False)
    async def send_my_mbo_for_review(fiscal_year: str, quarter: int, ctx: Context) -> str:
        """Sends the person's saved MBOs to their mentor, who is notified.

        Use it for goals already saved: after correcting what the mentor asked
        for, or when they saved without sending. Sending twice does nothing.
        """
        plan = await _ask(hrms, ctx, "send_my_mbo_for_review", period(fiscal_year, quarter))
        return "\n".join(["Sent to your mentor."] + plan_lines(plan, "Plan"))

    @server.tool(annotations=STEPS, structured_output=False)
    async def confirm_my_mbo_plan(fiscal_year: str, quarter: int, ctx: Context) -> str:
        """Confirms the person's mentor-approved MBOs.

        Only when they ask to confirm. Show the approved goals first, with
        get_my_mbo_plan, since the mentor may have edited them. For seven days
        after the first confirmation the goals can still be changed (a change
        needs the mentor again); then they are locked.
        """
        plan = await _ask(hrms, ctx, "confirm_my_mbo_plan", period(fiscal_year, quarter))
        return "\n".join(["Confirmed."] + plan_lines(plan, "Plan"))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def get_mentee_mbo_plans(
        ctx: Context, mentee: str = "", fiscal_year: str = "", quarter: int = 0
    ) -> str:
        """For a mentor. Without mentee: their mentees and where each one's MBO
        review stands. With a mentee's name: that mentee's MBOs, review status
        and revision. Read it before reviewing or editing, and show the goals.

        Leave fiscal_year and quarter out for the current quarter.
        """
        if not 0 <= quarter <= 4:
            raise ToolError("quarter must be 1-4, or 0 for the current one")
        arguments: dict[str, Any] = {}
        if fiscal_year.strip():
            arguments["fiscal_year"] = fiscal_year.strip()
        if quarter:
            arguments["quarter"] = quarter
        if mentee.strip():
            arguments["mentee"] = mentee.strip()
        result = await _ask(hrms, ctx, "get_mentee_mbo_plans", arguments)
        if mentee.strip():
            return "\n".join(mentee_lines(result))
        rows = (result.get("mentees") or []) if isinstance(result, dict) else []
        if not rows:
            return "You have no mentees."
        lines = [f"Your mentees, Q{result.get('quarter')} {result.get('fiscal_year')}:"]
        for row in rows:
            review = row.get("mentor_review") or {}
            status = review.get("status") or "No plan yet"
            overdue = " (overdue)" if review.get("overdue") else ""
            lines.append(f"- {row.get('mentee', '')}: {status}{overdue}")
        return "\n".join(lines)

    @server.tool(annotations=STEPS, structured_output=False)
    async def review_mentee_mbo(
        fiscal_year: str,
        quarter: int,
        mentee: str,
        decision: str,
        revision: int,
        ctx: Context,
        comment: str = "",
    ) -> str:
        """For a mentor: approves a mentee's MBOs, or sends them back.

        decision is "approve" or "request_changes"; a request needs a comment
        saying what to change, in the mentor's own words. revision is the one
        get_mentee_mbo_plans showed with the goals the mentor decided on. Only
        on the mentor's clear decision.
        """
        if decision not in DECISIONS:
            raise ToolError('decision must be "approve" or "request_changes"')
        if decision == "request_changes" and not comment.strip():
            raise ToolError("Say what should change.")
        result = await _ask(hrms, ctx, "review_mentee_mbo", {
            **period(fiscal_year, quarter), "mentee": named(mentee),
            "decision": decision, "revision": revision, "comment": comment.strip(),
        })
        done = "Approved." if decision == "approve" else "Sent back with your comment."
        return "\n".join([done] + mentee_lines(result))

    @server.tool(annotations=REPLACES, structured_output=False)
    async def save_mentee_mbo_plan(
        fiscal_year: str,
        quarter: int,
        mentee: str,
        revision: int,
        objective_1: str,
        kpi_1: str,
        weight_1: float,
        ctx: Context,
        objective_2: str = "",
        kpi_2: str = "",
        weight_2: float = 0,
        objective_3: str = "",
        kpi_3: str = "",
        weight_3: float = 0,
        objective_4: str = "",
        kpi_4: str = "",
        weight_4: float = 0,
        objective_5: str = "",
        kpi_5: str = "",
        weight_5: float = 0,
    ) -> str:
        """For a mentor: replaces the MBOs a mentee sent with a corrected set.

        Give the whole set, numbered from 1, weightages totalling 100, keeping
        unchanged goals as they are. revision is the one get_mentee_mbo_plans
        showed. It does not approve: that is review_mentee_mbo.
        """
        arguments = period(fiscal_year, quarter)
        rows = agreed_set([
            (objective_1, kpi_1, weight_1),
            (objective_2, kpi_2, weight_2),
            (objective_3, kpi_3, weight_3),
            (objective_4, kpi_4, weight_4),
            (objective_5, kpi_5, weight_5),
        ])
        window = period_dates(arguments)
        if window and (why := late_kpi(rows, window[1])):
            raise ToolError(why)
        result = await _ask(hrms, ctx, "save_mentee_mbo_plan", {
            **arguments, "mentee": named(mentee), "revision": revision,
            "mbos": json.dumps(rows),
        })
        return "\n".join(["Saved the corrected goals. Not yet approved."] + mentee_lines(result))
