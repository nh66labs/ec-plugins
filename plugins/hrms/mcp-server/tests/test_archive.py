"""Archiving and restoring employees, against a fake HRMS: a preview before a change,
a card that cannot name one person and act on another, only the code sent to the
HRMS, refusals in its words, and nothing that deletes anyone."""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from hrms_mcp.archive import NOT_ARCHIVE_ADMIN
from tests.test_server import (  # noqa: F401, F811 - pytest fixtures
    FakeHrms,
    call,
    client,
    hrms,
    rpc,
    text,
)

IMPACT = {
    "pending_leaves": 2, "pending_wfh": 1, "pending_comp_off": 0,
    "pending_approvals_to_decide": 3, "pending_leave_approvals": 2, "pending_wfh_approvals": 1,
    "pending_comp_off_approvals": 0, "mentees": ["Asha Rao", "Dev Nair"],
    "projects": ["Atlas"], "managed_projects": ["Beacon"], "onboarding_in_progress": True,
}
ETHAN = {
    "employee_code": "H101", "name": "Ethan Parker", "company_email": "ethan@hamon.in",
    "designation": "Software Engineer", "archived": False, "archived_at": None,
    "blocked_reason": "", "impact": IMPACT,
}
QUINN = {
    **ETHAN, "employee_code": "H102", "name": "Ethan Quinn", "company_email": "quinn@hamon.in",
    "archived": True, "archived_at": "2026-11-02T10:00:00+05:30",
}
ARCHIVED = {
    "archived": True, "changed": True, "employee_code": "H101", "name": "Ethan Parker",
    "company_email": "ethan@hamon.in", "archived_at": "2026-11-29T10:00:00+05:30",
    "message": "They can no longer sign in.", "reminders": ["Reassign Beacon."],
}
RESTORED = {
    "unarchived": True, "changed": True, "employee_code": "H102", "name": "Ethan Quinn",
    "company_email": "quinn@hamon.in", "message": "", "reminders": ["Add them to projects."],
}

READ_TOOLS = ("preview_archive_employee", "list_archived_employees")
WRITE_TOOLS = ("archive_employee", "unarchive_employee")
ARCHIVE_ETHAN = {"employee_name": "Ethan Parker", "employee_code": "H101"}
RESTORE_QUINN = {"employee_name": "Ethan Quinn", "employee_code": "H102"}


def _matches(*people: dict) -> dict:
    return {"query": "x", "matches": list(people)}


def _sent(fake: FakeHrms, tool: str) -> list[dict]:
    return [c["arguments"] for c in fake.calls() if c["name"] == tool]


# --- the preview ------------------------------------------------------------------


def test_the_preview_says_who_and_what_is_open(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["preview_archive_employee"] = _matches(ETHAN)
    said = text(call(client, "preview_archive_employee", {"employee": "  Ethan Parker "}))
    assert _sent(hrms, "preview_archive_employee") == [{"employee": "Ethan Parker"}]
    assert said == (
        "Ethan Parker (H101) — Software Engineer, ethan@hamon.in.\n"
        "Not archived; they can be. Open for them now:\n"
        "• 2 pending leave requests.\n"
        "• 1 pending work-from-home request.\n"
        "• 2 leave requests waiting for their decision.\n"
        "• 1 work-from-home request waiting for their decision.\n"
        "• Mentor of: Asha Rao, Dev Nair.\n"
        "• On projects: Atlas.\n"
        "• Project manager of: Beacon.\n"
        "• Their onboarding is still in progress."
    )


def test_nothing_open_is_said_only_when_the_hrms_said_so(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    nothing = {k: [] if isinstance(v, list) else 0 for k, v in IMPACT.items()}
    hrms.results["preview_archive_employee"] = _matches({**ETHAN, "impact": nothing})
    said = text(call(client, "preview_archive_employee", {"employee": "Ethan"}))
    assert "The HRMS lists nothing open for them." in said
    hrms.results["preview_archive_employee"] = _matches({**ETHAN, "impact": None})
    said = text(call(client, "preview_archive_employee", {"employee": "Ethan"}))
    assert "did not say what is open" in said and "nothing open" not in said


def test_several_matches_are_listed_for_hr_to_choose(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    blocked = {**ETHAN, "employee_code": "H103", "name": "Ethan Rao",
               "blocked_reason": "cannot archive: you can't archive your own account"}
    hrms.results["preview_archive_employee"] = _matches(ETHAN, QUINN, blocked)
    said = text(call(client, "preview_archive_employee", {"employee": "Ethan"}))
    assert said.startswith("3 people match “Ethan”. Which one is meant?")
    assert "Ethan Parker (H101)" in said
    assert (
        "Ethan Quinn (H102) — Software Engineer, quinn@hamon.in; archived since Mon 2 Nov 2026."
    ) in said
    assert "cannot be archived: you can't archive your own account." in said
    assert "pending" not in said


def test_a_code_picks_its_own_person_from_several(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(ETHAN, QUINN)
    said = text(call(client, "preview_archive_employee", {"employee": "h101"}))
    assert said.startswith("Ethan Parker (H101)") and "Quinn" not in said


def test_an_archived_or_blocked_person_is_said_to_be(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(QUINN)
    said = text(call(client, "preview_archive_employee", {"employee": "Quinn"}))
    assert "Already archived since Mon 2 Nov 2026. They can be restored (unarchived)." in said
    hrms.results["preview_archive_employee"] = _matches(
        {**ETHAN, "blocked_reason": "Ethan Parker is the only active admin"}
    )
    said = text(call(client, "preview_archive_employee", {"employee": "Ethan"}))
    assert "They cannot be archived: Ethan Parker is the only active admin." in said


def test_no_match_is_said_and_a_broken_answer_is_not_no_match(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches()
    said = text(call(client, "preview_archive_employee", {"employee": "Zed"}))
    assert said == "No employee, active or archived, matches “Zed”. Nothing was changed."
    hrms.results["preview_archive_employee"] = {}
    result = call(client, "preview_archive_employee", {"employee": "Zed"})
    assert result["isError"] and "did not say who matches" in text(result)


# --- the changes ------------------------------------------------------------------


def test_only_the_code_and_hrs_reason_reach_the_hrms(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(ETHAN)
    hrms.results["archive_employee"] = ARCHIVED
    result = call(client, "archive_employee", {
        "employee_name": " ethan  parker ", "employee_code": " h101 ", "reason": " resigned ",
    })
    call(client, "archive_employee", ARCHIVE_ETHAN)
    assert _sent(hrms, "preview_archive_employee")[0] == {"employee": "h101"}
    assert _sent(hrms, "archive_employee") == [
        {"employee_code": "H101", "reason": "resigned"},
        {"employee_code": "H101"},
    ]
    assert text(result) == (
        "Ethan Parker (H101) is now archived. Their data is kept, and they can be restored. "
        "They can no longer sign in.\nReminders:\n• Reassign Beacon."
    )


def test_a_restore_sends_only_the_code(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["preview_archive_employee"] = _matches(QUINN)
    hrms.results["unarchive_employee"] = RESTORED
    said = text(call(client, "unarchive_employee", RESTORE_QUINN))
    assert _sent(hrms, "unarchive_employee") == [{"employee_code": "H102"}]
    assert said == (
        "Ethan Quinn (H102) is restored: no longer archived.\n"
        "Reminders:\n• Add them to projects."
    )


def test_repeating_a_change_says_nothing_changed(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(QUINN)
    hrms.results["archive_employee"] = {
        **ARCHIVED, "changed": False, "employee_code": "H102", "name": "Ethan Quinn",
        "archived_at": "2026-11-02T10:00:00+05:30", "message": "", "reminders": [],
    }
    assert text(call(client, "archive_employee", RESTORE_QUINN)) == (
        "Ethan Quinn (H102) is already archived since Mon 2 Nov 2026 — nothing was changed."
    )
    hrms.results["unarchive_employee"] = {**RESTORED, "changed": False, "reminders": []}
    assert text(call(client, "unarchive_employee", RESTORE_QUINN)) == (
        "Ethan Quinn (H102) is not archived — nothing was changed."
    )


@pytest.mark.parametrize("tool", WRITE_TOOLS)
def test_a_card_naming_someone_else_changes_nothing(
    client: TestClient, hrms: FakeHrms, tool: str  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(ETHAN)
    result = call(client, tool, {"employee_name": "Ethan Quinn", "employee_code": "H101"})
    assert result["isError"]
    assert "H101 belongs to Ethan Parker, not Ethan Quinn. Nothing was changed." in text(result)
    assert _sent(hrms, tool) == []


@pytest.mark.parametrize("tool", WRITE_TOOLS)
def test_a_code_nobody_holds_changes_nothing(
    client: TestClient, hrms: FakeHrms, tool: str  # noqa: F811
) -> None:
    # Matched on something else, but nobody holds the code itself.
    hrms.results["preview_archive_employee"] = _matches(ETHAN)
    result = call(client, tool, {"employee_name": "Ethan Parker", "employee_code": "H10"})
    assert result["isError"]
    assert "No employee was found with employee code H10." in text(result)
    result = call(client, tool, {"employee_name": " ", "employee_code": "H101"})
    assert result["isError"]
    assert _sent(hrms, tool) == []


def test_a_change_the_hrms_does_not_confirm_is_not_claimed(
    client: TestClient, hrms: FakeHrms  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(ETHAN)
    for tool in WRITE_TOOLS:
        hrms.results[tool] = {}
        result = call(client, tool, ARCHIVE_ETHAN)
        assert result["isError"], tool
        assert "Check the Employees page" in text(result), tool


# --- who is archived ------------------------------------------------------------


def test_the_archived_are_listed_in_sentences(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["list_archived_employees"] = {"count": 1, "employees": [{
        "employee_code": "H102", "name": "Ethan Quinn", "company_email": "quinn@hamon.in",
        "designation": "Software Engineer", "archived_at": "2026-11-02T10:00:00+05:30",
        "archived_by": "Priya", "reason": "resigned.",
    }]}
    said = text(call(client, "list_archived_employees"))
    assert said == (
        "1 archived employee:\n• Ethan Quinn (H102) — Software Engineer, quinn@hamon.in; "
        "archived on Mon 2 Nov 2026 by Priya; reason: resigned."
    )
    call(client, "list_archived_employees", {"search": " Quinn "})
    assert _sent(hrms, "list_archived_employees") == [{}, {"search": "Quinn"}]


def test_nobody_archived_is_said_in_words(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["list_archived_employees"] = {"count": 0, "employees": []}
    assert text(call(client, "list_archived_employees")) == "No one is archived."
    assert text(call(client, "list_archived_employees", {"search": "Zed"})) == (
        "No archived employee matches “Zed”."
    )
    hrms.results["list_archived_employees"] = {}
    assert call(client, "list_archived_employees")["isError"]


# --- who may, and what the HRMS refuses ------------------------------------------


def test_an_employee_is_told_only_hr_can(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    for tool in (*READ_TOOLS, *WRITE_TOOLS):
        hrms.errors[tool] = "access denied: admin only"
    for tool, args in (
        ("preview_archive_employee", {"employee": "Ethan"}),
        ("list_archived_employees", {}),
    ):
        result = call(client, tool, args)
        assert not result.get("isError"), tool  # an answer, which the reply can cite
        assert text(result) == NOT_ARCHIVE_ADMIN, tool
    for tool in WRITE_TOOLS:
        result = call(client, tool, ARCHIVE_ETHAN)
        assert result["isError"], tool
        assert NOT_ARCHIVE_ADMIN in text(result), tool
        assert _sent(hrms, tool) == [], tool


@pytest.mark.parametrize("refusal", [
    "cannot archive: you can't archive your own account",
    "cannot archive: Ethan Parker is the only active admin",
    "no employee found with employee code H101",
])
def test_the_hrms_refusals_reach_hr_in_its_words(
    client: TestClient, hrms: FakeHrms, refusal: str  # noqa: F811
) -> None:
    hrms.results["preview_archive_employee"] = _matches(ETHAN)
    hrms.errors["archive_employee"] = refusal
    result = call(client, "archive_employee", ARCHIVE_ETHAN)
    assert result["isError"]
    assert refusal in text(result)
    assert NOT_ARCHIVE_ADMIN not in text(result)


# --- what Enterprise Claw sees ----------------------------------------------------


def _tools(client: TestClient) -> dict[str, dict]:  # noqa: F811
    return {t["name"]: t for t in rpc(client, "tools/list").json()["result"]["tools"]}


def test_reads_and_writes_and_what_a_card_shows(client: TestClient) -> None:  # noqa: F811
    tools = _tools(client)
    for name in READ_TOOLS:
        assert tools[name]["annotations"]["readOnlyHint"] is True, name
    for name in WRITE_TOOLS:
        assert tools[name]["annotations"]["readOnlyHint"] is False, name
        schema = tools[name]["inputSchema"]
        assert set(schema["required"]) == {"employee_name", "employee_code"}, name
    assert tools["archive_employee"]["annotations"]["destructiveHint"] is True
    # The card lists arguments in this order: who, then their code, then why.
    assert list(tools["archive_employee"]["inputSchema"]["properties"]) == [
        "employee_name", "employee_code", "reason",
    ]
    assert not [name for name in tools if "delete" in name and "employee" in name]


def test_the_guide_for_each_tool_reaches_the_model(client: TestClient) -> None:  # noqa: F811
    said = {name: " ".join(t["description"].split()) for name, t in _tools(client).items()}
    for name in (*READ_TOOLS, *WRITE_TOOLS):
        assert "HRMS admins only" in said[name], name
        assert "relay it as it is" in said[name], name
    preview = said["preview_archive_employee"]
    for phrase in ('"archive Priya"', '"restore Priya"', '"unarchive H101"', "never pick"):
        assert phrase in preview, phrase
    for name in ("preview_archive_employee", "archive_employee"):
        assert "remove them permanently, is NOT an archive" in said[name], name
        assert "you cannot delete anyone" in said[name], name
    for name in WRITE_TOOLS:
        assert "Call preview_archive_employee first" in said[name], name
        assert "ask HR which" in said[name], name
        assert 'never ask "shall I go ahead?"' in said[name], name
    assert "who is archived" in said["list_archived_employees"]


def test_the_manifest_offers_them_and_changes_need_a_card() -> None:
    manifest = (Path(__file__).parents[2] / "manifest.yaml").read_text(encoding="utf-8")
    free = manifest.split("    confirm_free:\n")[1].split("    tools:\n")[0]
    reads, writes = manifest.split("      # Writes:")
    for name in READ_TOOLS:
        assert f"      - {name}\n" in reads, name
    for name in WRITE_TOOLS:
        assert f"      - {name}\n" in writes, name
        assert name not in free, name


# --- onboarding someone who is archived --------------------------------------------

CLASH = {
    "matched_on": "company_email", "name": "Ethan Quinn", "employee_code": "H102",
    "company_email": "quinn@hamon.in", "archived": True,
}
NEW = {
    "name": "Ethan Quinn", "company_email": "quinn@hamon.in", "employee_code": "H102",
    "designation": "Software Engineer", "company": "Hamon",
    "date_of_joining": "2026-12-01", "phone_number": "9876543210",
}


@pytest.mark.parametrize("deactivated", [False, True])
def test_an_archived_holder_is_said_to_be_and_restoring_is_suggested(
    client: TestClient, hrms: FakeHrms, deactivated: bool  # noqa: F811
) -> None:
    clash = {**CLASH, "deactivated": deactivated}
    hrms.results["find_existing_employee"] = {
        "matches": [clash, {**clash, "matched_on": "employee_code"}]
    }
    said = text(call(client, "check_new_employee", {"company_email": "quinn@hamon.in"}))
    assert "The company email is already used by Ethan Quinn (H102), who is archived." in said
    assert said.count("suggest restoring (unarchiving) Ethan Quinn (H102)") == 1
    assert "deactivated" not in said
    # The very same details are a clash, never "already created".
    result = call(client, "create_employee", NEW)
    assert result["isError"]
    assert "instead of creating a new record. Nothing was created." in text(result)
    assert "Already created" not in text(result)
    assert _sent(hrms, "create_employee") == []


def test_the_onboarding_guides_say_what_to_do_about_the_archived(
    client: TestClient,  # noqa: F811
) -> None:
    said = {name: " ".join(t["description"].split()) for name, t in _tools(client).items()}
    assert "suggest unarchiving them instead of creating" in said["check_new_employee"]
    assert "suggest unarchiving them instead of creating" in said["get_new_employee_options"]
