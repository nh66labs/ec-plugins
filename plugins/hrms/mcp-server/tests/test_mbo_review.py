"""The mentor review tools, against the same fake HRMS as the leave tools."""

from __future__ import annotations

from starlette.testclient import TestClient

from tests.test_mbo import PLAN, mbo_hrms  # noqa: F401, F811 - pytest fixtures
from tests.test_server import (  # noqa: F401, F811 - pytest fixtures
    FakeHrms,
    call,
    client,
    hrms,
    text,
)

REVIEWED = {
    **PLAN,
    "mentor_review": {
        "status": "Changes requested by the mentor", "revision": 3,
        "mentor_comment": "Add a date", "reviewed_by": "Mira",
        "last_day_to_set_goals_and_weekly_plan": "2027-01-08", "goals_locked": False,
    },
}
GOALS = {
    "fiscal_year": "2026-27", "quarter": 3,
    "objective_1": "Ship v2", "kpi_1": "Released by 15 Nov 2026", "weight_1": 100,
}


def asked(fake: FakeHrms) -> list[str]:
    return [c["name"] for c in fake.calls()]


def test_saving_sends_to_the_mentor_unless_a_draft_is_wanted(
    client: TestClient, mbo_hrms: FakeHrms,  # noqa: F811
):
    mbo_hrms.results["send_my_mbo_for_review"] = REVIEWED
    said = text(call(client, "save_my_mbo_plan", GOALS))
    assert "Sent to your mentor" in said
    # The KPI names a date, so the plan's own quarter dates are read first.
    assert asked(mbo_hrms) == ["get_my_mbo_plan", "save_my_mbo_plan", "send_my_mbo_for_review"]
    mbo_hrms.requests.clear()
    said = text(call(client, "save_my_mbo_plan", {**GOALS, "send_to_mentor": "no"}))
    assert "Not sent to your mentor" in said
    assert asked(mbo_hrms) == ["get_my_mbo_plan", "save_my_mbo_plan"]


def test_a_plan_says_where_the_review_stands(
    client: TestClient, mbo_hrms: FakeHrms,  # noqa: F811
):
    mbo_hrms.results["get_my_mbo_plan"] = REVIEWED
    said = text(call(client, "get_my_mbo_plan", {}))
    assert "Mentor review: Changes requested by the mentor (revision 3)." in said
    assert "Comment from Mira: Add a date" in said
    assert "Last day to set the goals and weekly plan: 2027-01-08." in said


def test_a_mentor_lists_reads_and_decides(
    client: TestClient, mbo_hrms: FakeHrms,  # noqa: F811
):
    mbo_hrms.results["get_mentee_mbo_plans"] = {
        "fiscal_year": "2026-27", "quarter": 3,
        "mentees": [{"mentee": "Ravi", "mentor_review": {"status": "Waiting for the mentor"}}],
    }
    assert "- Ravi: Waiting for the mentor" in text(call(client, "get_mentee_mbo_plans", {}))
    mbo_hrms.results["review_mentee_mbo"] = {"mentee": "Ravi", "plan": REVIEWED}
    decision = {"fiscal_year": "2026-27", "quarter": 3, "mentee": "Ravi", "revision": 3}
    said = text(call(client, "review_mentee_mbo", {**decision, "decision": "approve"}))
    assert said.startswith("Approved.") and "Ravi's plan" in said
    mbo_hrms.requests.clear()
    said = text(call(client, "review_mentee_mbo", {**decision, "decision": "request_changes"}))
    assert "Say what should change" in said
    assert asked(mbo_hrms) == []


def test_a_mentors_incomplete_set_never_reaches_the_hrms(
    client: TestClient, mbo_hrms: FakeHrms,  # noqa: F811
):
    short = {**GOALS, "weight_1": 60, "mentee": "Ravi", "revision": 3}
    said = text(call(client, "save_mentee_mbo_plan", short))
    assert "100" in said
    assert asked(mbo_hrms) == []


def test_the_last_day_to_submit_and_its_lock_are_said() -> None:
    from hrms_mcp.mbo_review import review_lines

    open_plan = {"mentor_review": {
        "status": "Approved by the mentor", "revision": 2,
        "last_day_to_submit_for_evaluation": "2027-03-17",
    }}
    said = "\n".join(review_lines(open_plan))
    assert "Last day to submit for evaluation: 2027-03-17." in said
    assert "locked" not in said
    shut = {"mentor_review": {
        **open_plan["mentor_review"], "locked_after_last_day_to_submit": True,
    }}
    said = "\n".join(review_lines(shut))
    assert "has passed, so this MBO is locked" in said and "Only HR can unlock it" in said


def test_a_mentor_confirms_with_a_rating_for_each_goal(
    client: TestClient, mbo_hrms: FakeHrms,  # noqa: F811
):
    mbo_hrms.results["review_mentee_final_mbo"] = {"mentee": "Asha", "plan": PLAN}
    ask = {"fiscal_year": "2026-27", "quarter": 3, "mentee": "Asha",
           "decision": "approve", "revision": 1}
    said = text(call(client, "review_mentee_final_mbo", {
        **ask, "ratings": '[{"mbo_number": 1, "rating": 80}, {"mbo_number": 2, "rating": 70}]',
    }))
    assert "Confirmed" in said
    sent = [c for c in mbo_hrms.calls() if c["name"] == "review_mentee_final_mbo"][-1]
    assert '"rating": 80.0' in sent["arguments"]["ratings"]
    refused = call(client, "review_mentee_final_mbo", {
        **ask, "ratings": '[{"mbo_number": 1, "rating": 120}]',
    })
    assert "percentage from 0 to 100" in text(refused)
    # A goal can truly be rated 0.
    zero = text(call(client, "review_mentee_final_mbo", {
        **ask, "ratings": '[{"mbo_number": 1, "rating": 0}]',
    }))
    assert "Confirmed" in zero
