"""The MBO tools, against the same fake HRMS as the leave tools.

What matters most: the context is gathered from the HRMS as the person asking
and read as lines; a save reaches the HRMS only as a complete set whose
weightages total 100, in the one field the HRMS takes; and every schema is one
Enterprise Claw binds and shows as readable lines on a confirm card.
"""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from starlette.testclient import TestClient

from hrms_mcp import mbo
from hrms_mcp.app import create_app
from hrms_mcp.config import Settings
from tests.test_server import (  # noqa: F401, F811 - pytest fixtures
    EC_TOKEN,
    FakeHrms,
    call,
    client,
    hrms,
    rpc,
    text,
)

PLAN = {
    "fiscal_year": "2026-27", "quarter": 3, "status": "Draft", "mbo_access_enabled": True,
    "can_edit": True, "mentor": "Mira", "total_weightage": 100,
    "mbos": [
        {"title": "Ship v2", "kpi": "Released by 15 Nov", "weightage": 60,
         "completion_percent": 0, "manager_rating": 0},
        {"title": "Cut P1 bugs", "kpi": "Below 5 open", "weightage": 40,
         "completion_percent": 0, "manager_rating": 0},
    ],
}
PREVIOUS = {
    "fiscal_year": "2026-27", "quarter": 2, "status": "Evaluated", "can_edit": False,
    "why_not_editable": "the Q2 2026-27 plan is Evaluated; only a Draft plan can be changed",
    "mbos": [{"title": "Learn the billing module", "kpi": "Own 3 tickets", "weightage": 100,
              "completion_percent": 90, "manager_rating": 80}],
}


#: What Enterprise Claw keeps of a server's instructions (its
#: ``INSTRUCTIONS_LIMIT``, EC-D180); the rest is cut without a word.
PLATFORM_INSTRUCTIONS_LIMIT = 4_000


@pytest.fixture()
def mbo_hrms(hrms: FakeHrms) -> FakeHrms:  # noqa: F811
    hrms.results.update({
        "get_my_profile": {
            "name": "Ravi", "employee_code": "EMP-042", "designation": "Software Engineer",
            "date_of_joining": "2024-01-15", "mentor": "Mira", "skills": ["Go", "React"],
            "previous_experiences": [{"company": "Acme", "role": "Intern"}],
        },
        "get_my_projects": [
            {"id": "p-1", "name": "Phoenix", "description": "Billing platform rewrite",
             "project_managers": [{"id": "pm-1", "name": "Priya"}]},
        ],
        "get_timesheet": [
            {"date": "2026-09-20", "project_name": "Phoenix", "hours": 6, "note": "invoice API"},
            {"date": "2026-09-21", "project_name": "Phoenix", "hours": 7, "note": "invoice API"},
            {"date": "2026-09-22", "activity_type_name": "Training", "hours": 2, "note": ""},
        ],
        "save_my_mbo_plan": PLAN,
        "send_my_mbo_for_review": PLAN,
    })
    return hrms


NEXT = {
    "fiscal_year": "2026-27", "quarter": 4, "status": "Not started", "can_edit": False,
    "why_not_editable": "MBO setting for Q4 2026-27 has not been opened — HR enables it",
    "mbos": [],
}


def _plans(fake: FakeHrms, current: dict, previous: dict, upcoming: dict = NEXT) -> None:
    """get_my_mbo_plan answers the current plan with no period given, else the
    quarter before or after it."""
    def answer(arguments: dict) -> dict:
        if not arguments.get("quarter"):
            return current
        return previous if arguments["quarter"] < current["quarter"] else upcoming

    fake.results["get_my_mbo_plan"] = answer


# --- what Enterprise Claw sees -----------------------------------------------------


def test_the_mbo_tools_are_listed_with_their_kind(client) -> None:  # noqa: F811
    tools = {t["name"]: t for t in rpc(client, "tools/list").json()["result"]["tools"]}
    assert tools["get_my_mbo_context"]["annotations"]["readOnlyHint"] is True
    assert tools["get_my_mbo_plan"]["annotations"]["readOnlyHint"] is True
    save = tools["save_my_mbo_plan"]
    assert save["annotations"]["readOnlyHint"] is False
    assert save["annotations"]["idempotentHint"] is True
    # One field per value, so a confirm card reads "Objective 1: …", not a record.
    properties = save["inputSchema"]["properties"]
    wanted = {"objective_1", "kpi_1", "weight_1", "objective_5", "kpi_5", "weight_5"}
    assert wanted <= set(properties)
    assert all(node["type"] in {"string", "number", "integer"} for node in properties.values())
    assert set(save["inputSchema"]["required"]) == {
        "fiscal_year", "quarter", "objective_1", "kpi_1", "weight_1",
    }


def test_the_handshake_carries_the_mbo_coaching(client) -> None:  # noqa: F811
    result = rpc(
        client, "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {},
         "clientInfo": {"name": "enterprise-claw", "version": "2"}},
    ).json()["result"]
    # What the platform keeps of it, not what is sent: the rules past its limit
    # never reach the model, which is how "never save" was once lost unnoticed.
    said = result["instructions"][:PLATFORM_INSTRUCTIONS_LIMIT]
    assert "get_my_mbo_context and recall_about_me first" in said
    assert "exactly three MBOs" in said
    assert "genuinely different" in said
    assert "totalling exactly\n   100" in said
    assert "Never save before they agree a set the criteria guide allows" in said
    assert "Only ever discuss the person's own MBOs" in said
    assert "and for the guides its result names" in said
    # A goal the person proposes is judged by the guide, searched and cited: answered
    # from the conversation alone, it had no sources and was replaced by "nothing found".
    # So is a change they ask for — "make it only 2 MBOs". In the context read, as
    # 0.18.2 had it, the rule never reached that later turn: a tool's result is
    # not carried in the thread, the instructions are. Answered unsourced, the
    # reply was replaced by "I couldn't find anything".
    assert (
        "Judge any goal or change they propose by\n   the criteria guide: search it and cite it."
        in said
    )



def test_the_instructions_fit_what_the_platform_keeps(client) -> None:  # noqa: F811
    result = rpc(
        client, "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {},
         "clientInfo": {"name": "enterprise-claw", "version": "2"}},
    ).json()["result"]
    assert len(result["instructions"]) <= PLATFORM_INSTRUCTIONS_LIMIT


# --- the context ------------------------------------------------------------------


def test_the_context_gathers_what_the_hrms_knows_as_lines(client, mbo_hrms) -> None:  # noqa: F811
    _plans(mbo_hrms, PLAN, PREVIOUS)
    said = text(call(client, "get_my_mbo_context"))

    assert "Designation: Software Engineer" in said and "Mentor: Mira" in said
    assert "This quarter's plan (Q3 2026-27, 01 Oct 2026 to 31 Dec 2026): Draft." in said
    assert "It is open" in said
    assert "Last quarter's plan (Q2 2026-27, 01 Jul 2026 to 30 Sep 2026): Evaluated." in said
    assert "Learn the billing module" in said and "manager rating 80" in said
    assert "Phoenix: Billing platform rewrite (managed by Priya)" in said
    assert "Phoenix: 13 hours" in said and "Training: 2 hours" in said
    assert "invoice API" in said
    assert "Next quarter's plan (Q4 2026-27, 01 Jan 2027 to 31 Mar 2027): Not started." in said


def test_the_context_ends_with_how_to_present_suggestions(client, mbo_hrms) -> None:  # noqa: F811
    _plans(mbo_hrms, PLAN, PREVIOUS)
    said = text(call(client, "get_my_mbo_context"))
    guide = said[said.index("How to present suggestions"):]

    # KPI dates are this quarter's, the open one.
    assert "between 01 Oct 2026 and 31 Dec 2026" in guide
    assert "weightages total exactly 100" in guide
    assert "No tables" in guide and "no list of sources" in guide
    assert "Mention no other Slack activity" in guide
    # Laid out for Slack: a bold status line, then each MBO as a bold title with its
    # weightage and two bullets, a blank line between them.
    assert "about 120 words" in guide
    # Two natural sentences on why these three, before them, in place of a bare note.
    assert "<two short sentences, said naturally, as a mentor would: why these three" in guide
    # One status line, then the note as its own paragraph: the web app joins single
    # line breaks, so separate lines ran into one paragraph there.
    status = "  **<the quarter, like Q3 2026-27> plan · <its status>** · <their designation> ·"
    assert status in guide
    assert "  **1. <the objective: one actionable goal, at most 8 words>** — <weightage>%" in guide
    assert "  - Why: at most 8 words, tied to what their role expects" in guide
    assert "End with one short question" in guide and "save them as a Draft?" in guide
    # The Confirm card already shows the set; saying it again only made the answer long.
    assert guide.rstrip().endswith("say one line, not the set again.")


def test_the_context_names_the_guides_with_the_persons_designation(
    client, mbo_hrms  # noqa: F811
) -> None:
    _plans(mbo_hrms, PLAN, PREVIOUS)
    said = text(call(client, "get_my_mbo_context"))
    guides = said[said.index("Before suggesting"):said.index("How to present suggestions")]

    assert '"MBO acceptance criteria": every MBO must meet it' in guides
    assert '"Role expectations by designation", the part for Software Engineer' in guides
    # Without the company's criteria the coach still holds MBOs to SMART.
    assert "use SMART: Specific, Measurable, Achievable, Relevant" in guides
    assert "do not quote them or explain that the MBOs pass them" in guides
    assert "a guide or their designation's part of it), saying preliminary" in said


def test_the_guide_dates_kpis_in_next_quarter_when_only_it_is_open(
    client, mbo_hrms,  # noqa: F811
) -> None:
    closed = {**PLAN, "status": "Submitted", "can_edit": False}
    _plans(mbo_hrms, closed, PREVIOUS, {**NEXT, "can_edit": True})
    said = text(call(client, "get_my_mbo_context"))
    assert "between 01 Jan 2027 and 31 Mar 2027" in said


def test_the_guide_names_no_dates_when_no_plan_is_open(client, mbo_hrms) -> None:  # noqa: F811
    _plans(mbo_hrms, {**PLAN, "can_edit": False}, PREVIOUS)
    said = text(call(client, "get_my_mbo_context"))
    assert "  - KPI: a number or a date, at most 12 words\n" in said


def test_the_context_asks_for_the_quarter_before_and_the_last_three_months(
    client, mbo_hrms,  # noqa: F811
) -> None:
    _plans(mbo_hrms, PLAN, PREVIOUS)
    call(client, "get_my_mbo_context")
    plans = [c["arguments"] for c in mbo_hrms.calls() if c["name"] == "get_my_mbo_plan"]
    assert plans == [{}, {"fiscal_year": "2026-27", "quarter": 2},
                     {"fiscal_year": "2026-27", "quarter": 4}]
    calls = {c["name"]: c["arguments"] for c in mbo_hrms.calls()}
    # The session's date (29 Sep 2026) less 90 days.
    assert calls["get_timesheet"] == {"start_date": "2026-07-01", "end_date": "2026-09-29"}


def test_every_call_is_made_as_the_person_and_names_no_one(client, mbo_hrms) -> None:  # noqa: F811
    _plans(mbo_hrms, PLAN, PREVIOUS)
    call(client, "get_my_mbo_context")
    for sent in mbo_hrms.calls():
        assert sent["_identity"]["user_id"] == "emp-0042"
        assert not {"employee_id", "caller_id", "approver_id"} & set(sent["arguments"])


def test_a_quarter_not_yet_opened_says_why(client, mbo_hrms) -> None:  # noqa: F811
    closed = {"fiscal_year": "2026-27", "quarter": 3, "status": "Not started", "can_edit": False,
              "why_not_editable": "MBO setting for Q3 2026-27 has not been opened — HR enables it",
              "mbos": []}
    _plans(mbo_hrms, closed, PREVIOUS)
    said = text(call(client, "get_my_mbo_context"))
    assert "Not started" in said and "HR enables it" in said and "No MBOs on it yet" in said


def test_no_identity_asks_the_hrms_nothing(client, mbo_hrms) -> None:  # noqa: F811
    result = call(client, "get_my_mbo_context", identity=None)
    assert result["isError"]
    assert mbo_hrms.calls() == []


# --- one plan ---------------------------------------------------------------------


def test_a_past_quarter_is_read_by_its_period(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = PREVIOUS
    said = text(call(client, "get_my_mbo_plan", {"fiscal_year": "2026-27", "quarter": 2}))
    assert "Evaluated" in said and "self rating 90%" in said
    assert mbo_hrms.calls()[-1]["arguments"] == {"fiscal_year": "2026-27", "quarter": 2}


def test_the_current_quarter_sends_no_period(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = PLAN
    call(client, "get_my_mbo_plan")
    assert mbo_hrms.calls()[-1]["arguments"] == {}


# --- the save ---------------------------------------------------------------------

AGREED = {
    "fiscal_year": "2026-27", "quarter": 3,
    "objective_1": "Ship v2", "kpi_1": "Released by 15 Nov", "weight_1": 60,
    "objective_2": "Cut P1 bugs", "kpi_2": "Below 5 open", "weight_2": 40,
}


def test_a_save_sends_the_agreed_set_as_the_hrms_takes_it(client, mbo_hrms) -> None:  # noqa: F811
    said = text(call(client, "save_my_mbo_plan", AGREED))
    assert "Saved 2 MBOs as a Draft." in said and "Submit it in the HRMS" in said
    sent = mbo_hrms.calls()[-2]
    assert sent["name"] == "save_my_mbo_plan"
    assert sent["arguments"]["fiscal_year"] == "2026-27" and sent["arguments"]["quarter"] == 3
    assert json.loads(sent["arguments"]["mbos"]) == [
        {"title": "Ship v2", "kpi": "Released by 15 Nov", "weightage": 60},
        {"title": "Cut P1 bugs", "kpi": "Below 5 open", "weightage": 40},
    ]


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"weight_2": 30}, "total 90"),
        ({"kpi_2": ""}, "objective and a KPI"),
        ({"weight_1": 0, "weight_2": 100}, "above 0"),
        ({"objective_3": "Mentor a junior", "kpi_3": "Weekly pairing", "weight_3": 0}, "above 0"),
        ({"objective_2": "", "kpi_2": "", "weight_2": 0, "objective_3": "x", "kpi_3": "y",
          "weight_3": 40}, "without gaps"),
        ({"quarter": 5}, "quarter must be 1-4"),
        # Found live: a certification dated after a quarter ending 15 Dec.
        ({"kpi_2": "Certificate in hand by 15 Jan 2027"}, "after the quarter ends on 31 Dec 2026"),
        ({"kpi_2": "Done by 2027-01-01"}, "MBO 2's KPI is dated 01 Jan 2027"),
    ],
)
def test_an_incomplete_set_is_refused_before_the_hrms(
    client, mbo_hrms, change: dict, says: str,  # noqa: F811
) -> None:
    result = call(client, "save_my_mbo_plan", {**AGREED, **change})
    assert result["isError"]
    assert says in text(result)
    assert all(c["name"] != "save_my_mbo_plan" for c in mbo_hrms.calls())


def test_the_hrms_refusing_a_save_is_said_plainly(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.errors["save_my_mbo_plan"] = (
        "cannot save: the Q3 2026-27 plan is Submitted; only a Draft plan can be changed"
    )
    result = call(client, "save_my_mbo_plan", AGREED)
    assert result["isError"] and "only a Draft plan can be changed" in text(result)


# --- the delete -----------------------------------------------------------------------

AFTER_DELETE = {
    **PLAN,
    "total_weightage": 60,
    "mbos": [PLAN["mbos"][0]],
}
GONE = {"fiscal_year": "2026-27", "quarter": 3, "objective": "Cut P1 bugs"}


def test_the_delete_is_listed_as_a_write_that_names_the_goal(client) -> None:  # noqa: F811
    tools = {t["name"]: t for t in rpc(client, "tools/list").json()["result"]["tools"]}
    delete = tools["delete_my_mbo"]
    assert delete["annotations"]["readOnlyHint"] is False
    assert delete["annotations"]["destructiveHint"] is True
    # The card shows the objective, so what is confirmed reads as the goal deleted.
    assert set(delete["inputSchema"]["required"]) == {
        "fiscal_year", "quarter", "mbo_number", "objective",
    }


def test_a_delete_removes_the_named_goal_and_says_what_is_left(client, mbo_hrms) -> None:  # noqa: F811
    answers = iter([PLAN, AFTER_DELETE])
    mbo_hrms.results["get_my_mbo_plan"] = lambda _arguments: next(answers)
    mbo_hrms.results["delete_my_mbo"] = AFTER_DELETE
    said = text(call(client, "delete_my_mbo", {**GONE, "mbo_number": 2}))
    assert "Deleted MBO 2: Cut P1 bugs." in said
    assert "1. Ship v2" in said and "Cut P1 bugs —" not in said
    assert "now total 60, not 100" in said
    sent = mbo_hrms.calls()[-1]
    assert sent["name"] == "delete_my_mbo"
    assert sent["arguments"] == {
        "fiscal_year": "2026-27", "quarter": 3, "mbo_number": 2, "title": "Cut P1 bugs",
    }


def test_a_repeated_delete_changes_nothing(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = AFTER_DELETE
    said = text(call(client, "delete_my_mbo", {**GONE, "mbo_number": 2}))
    assert "Nothing changed" in said
    assert all(c["name"] != "delete_my_mbo" for c in mbo_hrms.calls())


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"mbo_number": 1}, "not MBO 1 on the plan now"),
        ({"mbo_number": 0}, "counts from 1"),
        ({"objective": "  "}, "its objective is needed"),
        ({"quarter": 5}, "quarter must be 1-4"),
    ],
)
def test_a_delete_that_does_not_name_one_goal_is_refused_before_the_hrms(
    client, mbo_hrms, change: dict, says: str,  # noqa: F811
) -> None:
    mbo_hrms.results["get_my_mbo_plan"] = PLAN
    result = call(client, "delete_my_mbo", {**GONE, "mbo_number": 2, **change})
    assert result["isError"] and says in text(result)
    assert all(c["name"] != "delete_my_mbo" for c in mbo_hrms.calls())


def test_the_hrms_refusing_a_delete_is_said_plainly(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = PLAN
    mbo_hrms.errors["delete_my_mbo"] = (
        "cannot delete: the Q3 2026-27 plan is Submitted; only a Draft plan can be changed"
    )
    result = call(client, "delete_my_mbo", {**GONE, "mbo_number": 2})
    assert result["isError"] and "only a Draft plan can be changed" in text(result)


# --- the clear ------------------------------------------------------------------------

EMPTY = {**PLAN, "total_weightage": 0, "mbos": []}
ALL_GONE = {"fiscal_year": "2026-27", "quarter": 3, "mbo_count": 2}


def test_the_clear_is_listed_as_a_write_that_says_how_many(client) -> None:  # noqa: F811
    tools = {t["name"]: t for t in rpc(client, "tools/list").json()["result"]["tools"]}
    clear = tools["clear_my_mbo_plan"]
    assert clear["annotations"]["readOnlyHint"] is False
    assert clear["annotations"]["destructiveHint"] is True
    # The card shows how many goals go, so one confirm reads as what it does.
    assert set(clear["inputSchema"]["required"]) == {"fiscal_year", "quarter", "mbo_count"}


def test_a_clear_deletes_every_goal_in_one_call(client, mbo_hrms) -> None:  # noqa: F811
    answers = iter([PLAN, EMPTY])
    mbo_hrms.results["get_my_mbo_plan"] = lambda _arguments: next(answers)
    mbo_hrms.results["clear_my_mbo_plan"] = EMPTY
    said = text(call(client, "clear_my_mbo_plan", ALL_GONE))
    assert "Deleted all 2 MBOs: Ship v2; Cut P1 bugs." in said
    assert "No MBOs on it yet." in said and "kept, empty" in said
    sent = mbo_hrms.calls()[-1]
    assert sent["name"] == "clear_my_mbo_plan"
    assert sent["arguments"] == {"fiscal_year": "2026-27", "quarter": 3, "mbo_count": 2}


def test_clearing_an_empty_plan_changes_nothing(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = EMPTY
    said = text(call(client, "clear_my_mbo_plan", ALL_GONE))
    assert "Nothing changed" in said
    assert all(c["name"] != "clear_my_mbo_plan" for c in mbo_hrms.calls())


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"mbo_count": 3}, "has 2 MBO(s) now, not 3"),
        ({"mbo_count": 0}, "at least 1"),
        ({"quarter": 5}, "quarter must be 1-4"),
    ],
)
def test_a_clear_that_does_not_match_the_plan_is_refused_before_the_hrms(
    client, mbo_hrms, change: dict, says: str,  # noqa: F811
) -> None:
    mbo_hrms.results["get_my_mbo_plan"] = PLAN
    result = call(client, "clear_my_mbo_plan", {**ALL_GONE, **change})
    assert result["isError"] and says in text(result)
    assert all(c["name"] != "clear_my_mbo_plan" for c in mbo_hrms.calls())


def test_the_hrms_refusing_a_clear_is_said_plainly(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = PLAN
    mbo_hrms.errors["clear_my_mbo_plan"] = (
        "cannot delete: the Q3 2026-27 plan is Submitted; only a Draft plan can be changed"
    )
    result = call(client, "clear_my_mbo_plan", ALL_GONE)
    assert result["isError"] and "only a Draft plan can be changed" in text(result)


def test_the_mbos_never_reach_the_log(client, mbo_hrms, caplog) -> None:  # noqa: F811
    caplog.set_level("DEBUG")
    call(client, "save_my_mbo_plan", AGREED)
    assert "Released by 15 Nov" not in caplog.text
    assert "emp-0042" not in caplog.text


# --- pure helpers -------------------------------------------------------------------


def test_the_quarter_before_crosses_the_fiscal_year() -> None:
    assert mbo.previous_quarter("2026-27", 3) == ("2026-27", 2)
    assert mbo.previous_quarter("2026-27", 1) == ("2025-26", 4)
    assert mbo.previous_quarter("2099-00", 1) == ("2098-99", 4)


def test_recent_work_keeps_distinct_notes_newest_first() -> None:
    entries = [
        {"date": f"2026-09-{d:02d}", "project_name": "Phoenix", "hours": 1, "note": f"note {d}"}
        for d in range(1, 13)
    ]
    lines = mbo.work_lines(entries, date(2026, 7, 1))
    assert lines[1] == "- Phoenix: 12 hours"
    notes = lines[-1]
    assert notes.startswith("Recent notes: note 12 | note 11")
    assert notes.count("|") == mbo.RECENT_NOTES - 1


def test_a_plan_period_is_its_own_dates_else_the_hrms_window() -> None:
    assert mbo.period_of({"period_start": "2026-07-01", "period_end": "2026-09-30",
                          "fiscal_year": "2026-27", "quarter": 2}) == "01 Jul 2026 to 30 Sep 2026"
    assert mbo.period_of({"fiscal_year": "2026-27", "quarter": 1}) == "01 Apr 2026 to 30 Jun 2026"
    assert mbo.period_of({"fiscal_year": "2026-27", "quarter": 4}) == "01 Jan 2027 to 31 Mar 2027"
    assert mbo.period_of({"fiscal_year": "?", "quarter": 9}) == ""


def test_the_quarter_after_crosses_the_fiscal_year() -> None:
    assert mbo.next_quarter("2026-27", 2) == ("2026-27", 3)
    assert mbo.next_quarter("2026-27", 4) == ("2027-28", 1)


def test_the_coaching_keeps_deadlines_inside_the_period() -> None:
    plan = {"fiscal_year": "2026-27", "quarter": 3, "can_edit": True}
    lines = mbo.presentation_lines(plan, date(2026, 9, 20))
    assert (
        "  - KPI: a number or a date between 01 Oct 2026 and 31 Dec 2026, at most 12 words"
        in lines
    )
    assert not any("period end" in line for line in lines)
    assert any(
        'call save_my_mbo_plan with the fiscal year and quarter of the plan worked on (the open'
        ' one: fiscal_year "2026-27", quarter 3)' in line and "card shows the set" in line
        for line in lines
    )
    assert "lay suggestions out as its result says" in mbo.INSTRUCTIONS


def test_the_coaching_warns_when_the_period_is_nearly_over_or_over() -> None:
    plan = {"fiscal_year": "2026-27", "quarter": 3, "can_edit": True}
    assert (
        "- Its period ends on 31 Dec 2026, 3 days from now: say so before suggesting, and keep"
        " targets to what fits." in mbo.presentation_lines(plan, date(2026, 12, 28))
    )
    assert "- Its period ended on 31 Dec 2026: say so before suggesting." in (
        mbo.presentation_lines(plan, date(2027, 1, 5))
    )
    assert (
        "- Its period ends today: say so before suggesting, and keep targets to what fits."
        in mbo.presentation_lines(plan, date(2026, 12, 31))
    )


def test_with_both_quarters_open_the_coaching_gives_each_ones_dates_and_save() -> None:
    this = {"fiscal_year": "2026-27", "quarter": 3, "can_edit": True}
    following = {"fiscal_year": "2026-27", "quarter": 4, "can_edit": True}
    said = "\n".join(mbo.presentation_lines(this, date(2026, 12, 28), other=following))
    assert "this quarter: 01 Oct 2026 to 31 Dec 2026; next: 01 Jan 2027 to 31 Mar 2027" in said
    assert 'next quarter\'s, if they named it: fiscal_year "2026-27", quarter 4' in said
    assert "- If working on this quarter: its period ends on 31 Dec 2026" in said


def test_a_plan_without_a_quarter_still_gives_the_coaching() -> None:
    plan = {"fiscal_year": "2026-27", "quarter": None, "can_edit": True}
    assert mbo.period_dates(plan) is None
    assert "  - KPI: a number or a date, at most 12 words" in mbo.presentation_lines(
        plan, date(2026, 9, 20)
    )


def test_the_guides_are_searched_by_the_titles_the_server_is_given() -> None:
    plan = {"fiscal_year": "2026-27", "quarter": 3, "can_edit": True}
    guides = mbo.Guides.named("Hamon MBO rules", "  Hamon   role levels ")
    said = "\n".join(mbo.presentation_lines(plan, date(2026, 9, 20), guides=guides))
    assert '- "Hamon MBO rules": every MBO must meet it' in said
    assert '- "Hamon role levels", the part for their level' in said
    assert "MBO acceptance criteria" not in said


def test_a_renamed_guide_set_on_the_server_reaches_the_context(mbo_hrms) -> None:
    _plans(mbo_hrms, PLAN, PREVIOUS)
    settings = Settings(
        hrms_mcp_url="http://hrms.test/api/v1/mcp", hrms_api_key="api-key",
        hrms_lookup_url="http://hrms.test/lookup", hrms_lookup_token="lookup-token",
        ec_token=EC_TOKEN, mbo_role_guide="Hamon role levels", _env_file=None,
    )
    app = create_app(settings, hrms_transport=httpx.MockTransport(mbo_hrms.handler))
    with TestClient(app, base_url="http://hrms-mcp:8000") as renamed:
        said = text(call(renamed, "get_my_mbo_context"))
    assert '"Hamon role levels", the part for Software Engineer' in said
    assert '"MBO acceptance criteria": every MBO must meet it' in said


def test_a_blank_title_means_the_default_one() -> None:
    assert mbo.Guides.named("", " ") == mbo.Guides(
        "MBO acceptance criteria", "Role expectations by designation"
    )


def test_without_a_designation_the_role_guide_is_searched_for_their_level() -> None:
    plan = {"fiscal_year": "2026-27", "quarter": 3, "can_edit": True}
    said = "\n".join(mbo.presentation_lines(plan, date(2026, 9, 20)))
    assert '"Role expectations by designation", the part for their level' in said
    assert "the part for \n" not in said


def test_with_no_plan_open_the_coaching_offers_no_save() -> None:
    said = "\n".join(mbo.presentation_lines(None, date(2026, 9, 20)))
    assert "nothing can be saved until HR opens one" in said
    assert "save them as a Draft" not in said and "save_my_mbo_plan" not in said


# --- what the person told the coach before (EC-D280 on the platform) ---------------


def test_the_coaching_reads_and_keeps_what_the_person_said_about_themselves(
    client, mbo_hrms  # noqa: F811
) -> None:
    """The platform's recall_about_me and remember_about_me: read with the
    context, the suggestions shaped by it, an achievement never suggested again,
    and what the person says they want to grow in kept."""
    _plans(mbo_hrms, PLAN, PREVIOUS)
    said = text(call(client, "get_my_mbo_context"))
    assert "Make the three stretch goals: a step beyond their current work" in said
    # Found live: a KPI dated 31 Dec in a quarter ending 15 Dec, and one that waited on
    # the client's use — both against the criteria guide, corrected only when asked.
    assert "Every KPI date falls inside the quarter worked on, never after" in said
    assert "never a client's or another team's decision" in said
    assert "from their project and from what they told you before (recall_about_me)" in said
    assert "at least one of the three grows it, still tied to their project or role" in said
    assert "Never suggest what they marked achieved" in said
    assert "build the next step on it" in said
    assert "keep it with remember_about_me" in said


# --- KPI dates (live: a certification dated after the quarter) ----------------------


@pytest.mark.parametrize(
    ("kpi", "dates"),
    [
        ("Certificate in hand by 31 Dec 2026", [date(2026, 12, 31)]),
        ("live by 15th December 2026", [date(2026, 12, 15)]),
        ("merged by Nov 30, 2026", [date(2026, 11, 30)]),
        ("by Sept 20 2026", [date(2026, 9, 20)]),
        ("signed off 2026-12-15", [date(2026, 12, 15)]),
        ("by 15/12/2026", [date(2026, 12, 15)]),
        ("Released by 15 Nov", []),
        ("20 test scenarios passing in CI", []),
        ("Below 5 open P1 bugs in 2026", []),
        ("by 31 Feb 2026", []),
    ],
)
def test_the_dates_a_kpi_names_are_read(kpi: str, dates: list[date]) -> None:
    assert mbo.kpi_dates(kpi) == dates


def test_a_set_inside_the_quarter_saves(client, mbo_hrms) -> None:  # noqa: F811
    result = call(client, "save_my_mbo_plan", {**AGREED, "kpi_1": "Released by 15 Dec 2026"})
    assert not result.get("isError")
    assert mbo_hrms.calls()[-2]["name"] == "save_my_mbo_plan"


def test_the_plans_own_dates_in_the_hrms_decide(client, mbo_hrms) -> None:  # noqa: F811
    mbo_hrms.results["get_my_mbo_plan"] = {
        **PLAN, "period_start": "2026-10-01", "period_end": "2026-12-20",
    }
    late = call(client, "save_my_mbo_plan", {**AGREED, "kpi_1": "Released by 28 Dec 2026"})
    assert late["isError"] and "ends on 20 Dec 2026" in text(late)
    assert all(c["name"] != "save_my_mbo_plan" for c in mbo_hrms.calls())


def test_the_coaching_names_the_quarters_last_day() -> None:
    lines = "\n".join(mbo.presentation_lines(PLAN, date(2026, 10, 1)))
    assert "never after 31 Dec 2026" in lines
