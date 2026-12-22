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

DECISIONS = {
    "approve": "Approved.",
    "request_changes": "Sent back with your comment.",
    "allow_change": "Allowed. They can change their goals and weekly plan now.",
    "decline_change": "Declined. Their goals and weekly plan stay as they are.",
}


def review_lines(plan: Any) -> list[str]:
    """Where a plan stands with the mentor, as lines; none when the HRMS says
    nothing about it."""
    review = plan.get("mentor_review") if isinstance(plan, dict) else None
    if not isinstance(review, dict):
        return []
    status, revision = review.get("status", "unknown"), review.get("revision", 0)
    lines = [f"Mentor review: {status} (revision {revision})."]
    if review.get("mentor_comment"):
        by = f" from {review['reviewed_by']}" if review.get("reviewed_by") else ""
        lines.append(f"Comment{by}: {review['mentor_comment']}")
    last_day = review.get("last_day_to_set_goals_and_weekly_plan")
    if last_day:
        lines.append(f"Last day to set the goals and weekly plan: {last_day}.")
    if review.get("last_day_to_submit_for_evaluation"):
        lines.append(
            f"Last day to submit for evaluation: {review['last_day_to_submit_for_evaluation']}."
        )
    if review.get("change_request"):
        reason = review.get("change_reason", "")
        lines.append(f"Change request: {review['change_request']}. Reason: {reason}")
    if review.get("goals_and_weekly_plan_locked"):
        lines.append(
            "The goals and weekly plan are locked. To change them, the person asks "
            "their mentor with request_my_mbo_change. Weeks can still be marked done."
        )
    if review.get("locked_after_last_day_to_submit"):
        lines.append(
            "The last day to submit for evaluation has passed, so this MBO is locked for the "
            "person and their mentor, who can change nothing, not even mark a week done. "
            "Only HR can unlock it."
        )
    return lines + final_lines(review)


def final_lines(review: dict[str, Any]) -> list[str]:
    """Where the end-of-quarter review stands, as lines; none from an HRMS that
    has no final review yet."""
    if not review.get("final_review"):
        return []
    revision = review.get("final_review_revision", 0)
    lines = [f"Final review: {review['final_review']} (revision {revision})."]
    if review.get("final_review_comment"):
        lines.append(f"Final review comment: {review['final_review_comment']}")
    return lines


def period(fiscal_year: str, quarter: int) -> dict[str, Any]:
    if not 1 <= quarter <= 4:
        raise ToolError("quarter must be 1-4")
    return {"fiscal_year": fiscal_year.strip(), "quarter": quarter}


def named(mentee: str) -> str:
    if not mentee.strip():
        raise ToolError("Say which mentee: their name is needed.")
    return mentee.strip()


def _ratings(text: str) -> list[dict[str, float]]:
    """The mentor's ratings, checked before they leave: a percentage from 0 to 100 per goal."""
    if not text.strip():
        return []
    try:
        rows = json.loads(text)
        out = [{"mbo_number": int(r["mbo_number"]), "rating": float(r["rating"])} for r in rows]
    except (ValueError, TypeError, KeyError):
        raise ToolError('ratings must look like [{"mbo_number": 1, "rating": 80}]') from None
    if any(r["mbo_number"] < 1 or not 0 <= r["rating"] <= 100 for r in out):
        raise ToolError("A rating is a percentage from 0 to 100.")
    return out


def register(server: MCPServer, hrms: Hrms) -> None:
    from hrms_mcp.mbo import agreed_set, kpi_dates, late_kpi, period_dates, plan_lines

    def mentee_lines(result: Any) -> list[str]:
        if not isinstance(result, dict):
            return ["The plan is not available."]
        return plan_lines(result.get("plan"), f"{result.get('mentee', 'Mentee')}'s plan")

    @server.tool(annotations=STEPS, structured_output=False)
    async def send_my_mbo_for_review(fiscal_year: str, quarter: int, ctx: Context) -> str:
        """Sends the person's saved MBOs and weekly plan together to their
        mentor, who is notified. Every MBO needs at least one week planned.

        Use it once both are saved: the first time, after corrections the mentor
        asked for, or after a change the mentor allowed. Sending twice does nothing.
        """
        plan = await _ask(hrms, ctx, "send_my_mbo_for_review", period(fiscal_year, quarter))
        return "\n".join(["Sent to your mentor."] + plan_lines(plan, "Plan"))

    @server.tool(annotations=STEPS, structured_output=False)
    async def confirm_my_mbo_plan(fiscal_year: str, quarter: int, ctx: Context) -> str:
        """Confirms the person's mentor-approved MBOs.

        Not needed for a quarter from Q4 2026-27: the mentor's approval is final and
        there is nothing to confirm. Only for an older plan that still waits for
        the person to confirm, and only when they ask. Show the approved goals first, with
        get_my_mbo_plan, since the mentor may have edited them.
        """
        plan = await _ask(hrms, ctx, "confirm_my_mbo_plan", period(fiscal_year, quarter))
        return "\n".join(["Confirmed."] + plan_lines(plan, "Plan"))

    @server.tool(annotations=STEPS, structured_output=False)
    async def request_my_mbo_change(
        fiscal_year: str, quarter: int, reason: str, ctx: Context
    ) -> str:
        """Asks the person's mentor to allow changes to their MBOs or weekly plan.

        For goals or weekly tasks that are locked because the last day for
        setting them has passed. reason is why they need the change, in their
        own words: ask them if they have not said. Nothing can be changed until
        the mentor allows it, and it locks again once the mentor approves the changes.
        """
        if not reason.strip():
            raise ToolError("Say why the change is needed.")
        plan = await _ask(hrms, ctx, "request_my_mbo_change", {
            **period(fiscal_year, quarter), "reason": reason.strip(),
        })
        return "\n".join(["Asked your mentor."] + plan_lines(plan, "Plan"))

    @server.tool(annotations=REPLACES, structured_output=False)
    async def submit_my_mbo_for_evaluation(fiscal_year: str, quarter: int, ctx: Context) -> str:
        """Submits the person's MBOs for evaluation, at the end of the quarter.

        It goes to their mentor first, who confirms it or suggests changes; the
        mentor's confirmation sends it to HR. The person cannot change it while
        the mentor has it, and after it reaches HR only HR can unlock it. From
        Q4 2026-27 the mentor must have approved the goals first (send them with
        send_my_mbo_for_review), and the last day to submit is the 17th of the
        quarter's last month: after it only HR can unlock the MBO. Only when the
        person has clearly asked to submit.
        """
        plan = await _ask(hrms, ctx, "submit_my_mbo_for_evaluation", period(fiscal_year, quarter))
        return "\n".join(["Sent to your mentor to confirm."] + plan_lines(plan, "Plan"))

    @server.tool(annotations=STEPS, structured_output=False)
    async def review_mentee_final_mbo(
        fiscal_year: str,
        quarter: int,
        mentee: str,
        decision: str,
        revision: int,
        ctx: Context,
        comment: str = "",
        ratings: str = "",
    ) -> str:
        """For a mentor: answers a mentee's Submit MBO.

        decision is "approve" (confirms it and submits it to HR; neither can
        change it afterwards) or "send_back" (suggests changes: needs a comment
        saying what to change, in the mentor's own words). revision is the final
        review revision get_mentee_mbo_plans showed. Show the goals and their
        progress first. Only on the mentor's clear decision.

        To approve, give the mentor's rating of each goal, a percentage from 0 to
        100 (0 is allowed). ratings is the mentor's own numbers, one per goal,
        numbered as the plan shows them, as JSON text:
        [{"mbo_number": 1, "rating": 80}, ...]. Ask for any that are missing,
        and if the mentor gives 0 for a goal, say it back before approving; never
        make one up.
        """
        if decision not in ("approve", "send_back"):
            raise ToolError('decision must be "approve" or "send_back"')
        if decision == "send_back" and not comment.strip():
            raise ToolError("Say what should change.")
        given = _ratings(ratings)
        arguments: dict[str, Any] = {
            **period(fiscal_year, quarter), "mentee": named(mentee),
            "decision": decision, "revision": revision, "comment": comment.strip(),
        }
        if given:
            arguments["ratings"] = json.dumps(given)
        result = await _ask(hrms, ctx, "review_mentee_final_mbo", arguments)
        done = "Confirmed. It is submitted to HR for evaluation." if decision == "approve" \
            else "Sent back with your suggestions."
        return "\n".join([done] + mentee_lines(result))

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
            asks = " (asks to change their goals)" if review.get("change_reason") else ""
            final = review.get("final_review", "")
            waits = " (waiting for your final review)" if final.startswith("Waiting") else ""
            lines.append(f"- {row.get('mentee', '')}: {status}{asks}{waits}")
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
        """For a mentor: approves a mentee's MBOs and weekly plan, sends them
        back, or answers the mentee's request to change them.

        decision is "approve", "request_changes" (needs a comment saying what
        to change, in the mentor's own words), "allow_change" or
        "decline_change" (for a waiting change request). revision is the one
        get_mentee_mbo_plans showed with the goals the mentor decided on. Only
        on the mentor's clear decision.
        """
        if decision not in DECISIONS:
            raise ToolError(
                'decision must be "approve", "request_changes", "allow_change" or "decline_change"'
            )
        if decision == "request_changes" and not comment.strip():
            raise ToolError("Say what should change.")
        result = await _ask(hrms, ctx, "review_mentee_mbo", {
            **period(fiscal_year, quarter), "mentee": named(mentee),
            "decision": decision, "revision": revision, "comment": comment.strip(),
        })
        return "\n".join([DECISIONS[decision]] + mentee_lines(result))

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
        if any(kpi_dates(row["kpi"]) for row in rows):
            # The mentee's plan's own dates in the HRMS decide, as for their own.
            found = await _ask(hrms, ctx, "get_mentee_mbo_plans", {
                **arguments, "mentee": named(mentee),
            })
            plan = found.get("plan") if isinstance(found, dict) else None
            window = period_dates({**arguments, **(plan or {})})
            if window and (why := late_kpi(rows, window[1])):
                raise ToolError(why)
        result = await _ask(hrms, ctx, "save_mentee_mbo_plan", {
            **arguments, "mentee": named(mentee), "revision": revision,
            "mbos": json.dumps(rows),
        })
        return "\n".join(["Saved the corrected goals. Not yet approved."] + mentee_lines(result))
