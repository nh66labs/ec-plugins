"""HR's hiring tools, against the fake HRMS."""

from __future__ import annotations

from starlette.testclient import TestClient

from hrms_mcp.hiring import MAYBE_CHANGED, NOT_HIRING_ADMIN
from tests.test_server import IDENTITY, FakeHrms, client, hrms, rpc  # noqa: F401

DENIED = "access denied: only an HRMS administrator can use hiring tools"
JOB = {
    "id": "aaaaaaaa-0000-4000-8000-000000000000", "ref": "aaaaaaaa", "title": "Backend Engineer",
    "status": "open", "candidates": 2, "compared": 1, "shortlisted": 1,
}
ASHA = {
    "ref": "11111111", "name": "Asha Menon", "matched": True, "score": 86, "musts_met": 2,
    "musts_total": 2, "checks": 0, "stage": "shortlisted", "checked": True, "state": "compared",
}
RAVI = {
    "ref": "22222222", "name": "Ravi Kumar", "matched": False, "score": 0, "musts_met": 0,
    "musts_total": 0, "checks": 0, "stage": "new", "checked": False,
    "state": "waiting to be compared",
}


def call(client: TestClient, name: str, arguments: dict) -> dict:  # noqa: F811
    params = {"name": name, "arguments": arguments, "_identity": IDENTITY}
    return rpc(client, "tools/call", params).json()["result"]


def text(result: dict) -> str:
    return "".join(part.get("text", "") for part in result["content"])


def test_only_an_admin_sees_or_changes_anything(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    arguments = {
        "list_hiring_jobs": {},
        "list_job_candidates": {"job": "Backend"},
        "get_candidate_match": {"job": "Backend", "candidate": "Asha"},
        "best_jobs_for_candidate": {"candidate": "Asha"},
        "where_to_upload_resumes": {},
        "send_candidate_resume": {"candidate": "Asha"},
        "send_job_resumes": {"job": "Backend"},
        "set_candidate_stage": {
            "job_title": "Backend", "job_ref": "aaaaaaaa", "candidates": "A [1]", "stage": "new",
        },
        "add_candidate_note": {"job_title": "B", "job_ref": "a", "candidate": "A [1]", "note": "x"},
        "match_candidates_again": {"job_title": "B", "job_ref": "a", "how_many": 1},
        "keep_candidate_resume": {"candidate": "A [1]", "until": "2027-06-01"},
    }
    for name, given in arguments.items():
        hrms.errors = {n: DENIED for n in [*arguments, "list_hiring_jobs"]}
        assert text(call(client, name, given)) == NOT_HIRING_ADMIN, name


def test_candidates_are_listed_as_the_hrms_has_them(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["list_job_candidates"] = {
        "job": JOB, "candidates": [ASHA, RAVI], "fitting": 5, "to_match_again": 1,
    }
    said = text(call(client, "list_job_candidates", {"job": "backend"}))
    first = "1. Asha Menon [11111111] — 86% match, 2 of 2 must-haves; shortlisted; resume reviewed"
    assert first in said
    # Not compared is never shown as a score.
    assert "2. Ravi Kumar [22222222] — waiting to be compared; new; resume not reviewed" in said
    assert "0%" not in said
    assert "3 more not listed." in said and "1 candidate can be matched again" in said
    assert "/resumes/jobs" in said or "Resume tab" in said
    assert JOB["id"] not in said.split("http")[0]


def test_why_a_candidate_matches_quotes_the_resume(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["get_candidate_match"] = {
        "job": JOB, "candidate": ASHA, "note": "", "kept_until": "2027-06-01",
        "keep_would_make_it": "2027-06-02",
        "requirements": [{
            "text": "Go", "kind": "must", "verdict": "partial", "quote": "Wrote Go",
            "check": "There are no dates to count the years from", "years_asked": 4,
        }],
    }
    said = text(call(client, "get_candidate_match", {"job": "b", "candidate": "asha"}))
    assert "• Go (must-have): Partly; 4 years asked. The resume says: “Wrote Go”. Check:" in said
    assert "No note." in said and "2027-06-02" in said


def test_several_or_none_are_asked_about(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["list_job_candidates"] = {
        "several_jobs": [{"ref": "aaaaaaaa", "title": "Backend", "status": "open"}],
    }
    assert "ask which one" in text(call(client, "list_job_candidates", {"job": "b"}))
    hrms.results["get_candidate_match"] = {"no_candidate": "zed"}
    assert text(call(client, "get_candidate_match", {"job": "b", "candidate": "zed"})) == (
        "No candidate fits “zed”."
    )


def test_a_file_is_said_sent_only_when_it_was(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["send_job_resumes"] = {
        "job": "Backend", "included": 2, "unchecked": 1, "not_ready": ["Ravi Kumar"],
    }
    said = text(call(client, "send_job_resumes", {"job": "b"}))
    assert "I've sent 2 resumes" in said and "Ravi Kumar" in said
    assert "1 has not been reviewed" in said
    hrms.results["send_job_resumes"] = {
        "job": "Backend", "included": 1, "single": "Asha", "unchecked": 0, "not_ready": [],
    }
    said = text(call(client, "send_job_resumes", {"job": "b"}))
    assert "as a Word file" in said and "ZIP" not in said and "not been reviewed" not in said
    hrms.results["send_candidate_resume"] = {"name": "Asha", "delivery_failed": True}
    said = text(call(client, "send_candidate_resume", {"candidate": "asha"}))
    assert said.startswith("I couldn't send") and "I've sent" not in said
    hrms.results["send_job_resumes"] = {
        "job": "Backend", "included": 0, "nothing_to_send": True, "asked_for_shortlist": True,
        "not_ready": [],
    }
    assert "nothing was sent" in text(call(client, "send_job_resumes", {"job": "b"}))


def test_changes_say_what_happened(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    given = {
        "job_title": "Backend", "job_ref": "aaaaaaaa", "candidates": "Asha Menon [11111111]",
        "stage": "rejected",
    }
    hrms.results["set_candidate_stage"] = {
        "job": "Backend", "stage": "rejected", "moved": ["Asha Menon"], "already": [],
    }
    result = call(client, "set_candidate_stage", given)
    assert not result.get("isError")
    assert text(result) == "Marked as rejected for Backend: Asha Menon. Nothing was sent to them."
    # Exactly what was confirmed is what is sent.
    assert hrms.calls()[-1]["arguments"] == given

    hrms.errors["set_candidate_stage"] = "[11111111] is Asha Rao, not Asha Menon: look it up again"
    result = call(client, "set_candidate_stage", given)
    assert result["isError"] and "not Asha Menon" in text(result)

    hrms.errors.clear()
    hrms.results["match_candidates_again"] = {"job": "Backend", "changed_count": 3}
    said = text(call(client, "match_candidates_again", {
        "job_title": "Backend", "job_ref": "aaaaaaaa", "how_many": 1,
    }))
    assert "now 3" in said and "nothing was started" in said

    hrms.error = {"code": -32603, "message": "boom"}
    result = call(client, "set_candidate_stage", given)
    assert not result.get("isError") and text(result) == MAYBE_CHANGED


def test_a_candidate_can_be_waitlisted(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    given = {
        "job_title": "Backend", "job_ref": "aaaaaaaa", "candidates": "Asha Menon [11111111]",
        "stage": "waitlisted",
    }
    hrms.results["set_candidate_stage"] = {
        "job": "Backend", "stage": "waitlisted", "moved": ["Asha Menon"], "already": [],
    }
    said = text(call(client, "set_candidate_stage", given))
    assert said == "Marked as waitlisted for Backend: Asha Menon. Nothing was sent to them."
    assert hrms.calls()[-1]["arguments"] == given

    hrms.results["list_job_candidates"] = {
        "job": JOB, "candidates": [{**ASHA, "stage": "waitlisted"}], "fitting": 1,
        "to_match_again": 0,
    }
    listed = {"job": "Backend", "stage": "waitlisted"}
    said = text(call(client, "list_job_candidates", listed))
    assert "2 of 2 must-haves; waitlisted; resume reviewed" in said
    assert hrms.calls()[-1]["arguments"]["stage"] == "waitlisted"


def test_jobs_for_a_candidate_are_listed_best_fit_first(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    hrms.results["best_jobs_for_candidate"] = {
        "candidate": {"ref": "11111111", "name": "Asha Menon"},
        "jobs": [
            {"ref": "aaaaaaaa", "title": "Backend Engineer", "stage": "new", "state": "compared",
             "score": 92, "musts_met": 4, "musts_total": 4, "source": "auto"},
            {"ref": "bbbbbbbb", "title": "QA Lead", "stage": "shortlisted",
             "state": "waiting to be compared"},
        ],
        "compared_with": 3,
    }
    said = text(call(client, "best_jobs_for_candidate", {"candidate": "asha"}))
    assert (
        "1. Backend Engineer [aaaaaaaa] — 92% match, 4 of 4 must-haves; new; "
        "compared automatically"
    ) in said
    assert "2. QA Lead [bbbbbbbb] — waiting to be compared; shortlisted" in said
    assert "1 more not listed." in said
    hrms.results["best_jobs_for_candidate"] = {
        "candidate": {"ref": "11111111", "name": "Asha Menon"}, "jobs": [], "compared_with": 0,
    }
    assert "has not been compared with an open job yet" in text(
        call(client, "best_jobs_for_candidate", {"candidate": "asha"})
    )
    hrms.results["best_jobs_for_candidate"] = {"several_candidates": [
        {"ref": "11111111", "name": "Asha Menon", "file": "a.pdf"},
    ]}
    assert "ask which one" in text(call(client, "best_jobs_for_candidate", {"candidate": "a"}))


def test_automatic_comparing_is_said_on_a_jobs_list(client: TestClient, hrms: FakeHrms) -> None:  # noqa: F811
    job = {**JOB, "left_out": 4, "comparing": 2, "paused": True}
    auto = {**ASHA, "source": "auto"}
    hrms.results["list_job_candidates"] = {
        "job": job, "candidates": [auto], "fitting": 1, "to_match_again": 0,
    }
    said = text(call(client, "list_job_candidates", {"job": "backend"}))
    assert "4 weak matches left off the list." in said
    assert "2 still being compared." in said
    assert "paused" in said
    assert "compared automatically" in said
    assert hrms.calls()[-1]["arguments"]["include_weak"] is False
    # With the weak ones asked for, the HRMS leaves nothing off and says nothing of it.
    hrms.results["list_job_candidates"] = {
        "job": {**JOB, "candidates": 6}, "candidates": [auto], "fitting": 1, "to_match_again": 0,
    }
    said = text(call(client, "list_job_candidates", {"job": "backend", "include_weak": True}))
    assert "left off" not in said
    assert hrms.calls()[-1]["arguments"]["include_weak"] is True
