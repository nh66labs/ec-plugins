"""What HR's onboarding, orientation and archive tools say, in plain sentences.

The HRMS answers these tools with data (names, steps, statuses). The assistant used
to be handed that data and asked to word it, and sometimes showed it as it was — field
names, quotes and braces. These functions do the wording instead, so HR always reads
a sentence, the same every time: names and dates as people write them, no field names,
no tool names, no ids. Nothing here is a person's pronoun: a person is "they"/"their".
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

from hrms_mcp.tools import day_of

#: Said at the end of every tool description that answers with these sentences.
RELAY = (
    "Its answer is already written in plain words: relay it as it is (you may shorten "
    "it, keeping every name, date and fact) — never show data, field names, tool names "
    "or JSON."
)


def _need(data: Any, what: str, where: str = "the Onboarding card") -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ToolError(f"The HRMS did not say {what}. Check {where}.")
    return data


def _s(value: Any) -> str:
    """A field as text, empty when the HRMS left it out — never the word "None"."""
    return "" if value is None else str(value).strip()


def _rows(value: Any) -> list[dict[str, Any]]:
    """The dict rows of a list the HRMS sent; anything else in it is left out."""
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _texts(value: Any) -> list[str]:
    """A list of texts; a lone text is one item, not a string to split into letters."""
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [text for item in items if (text := _s(item))]


def _told(state: str) -> str:
    return {
        "sent": "They have been told.",
        "failed": "I could not deliver it to them, so please let them know yourself.",
        "skipped": "Slack messages are switched off, so they were not told — please let "
        "them know yourself.",
        "not_sent": "They could not be reached by Slack or email, so please let them know "
        "yourself.",
    }.get(state, "I could not tell whether they were told, so please check with them.")


def _calendar(r: dict[str, Any]) -> str:
    """Whether the orientation reached Google Calendar, said only when it matters."""
    state = r.get("calendar")
    if state == "added":
        return " The calendar event has been created."
    if state == "updated":
        return " The calendar event was updated."
    if state == "failed":
        why = f" ({r['calendar_error']})" if r.get("calendar_error") else ""
        return f" I could not put it on the calendar{why}, so please add it yourself."
    return ""


def orientation_confirmed(data: Any) -> str:
    r = _need(data, "whether the orientation was confirmed")
    # The write is already done by now, so only what the sentence is about is required:
    # a missing name or place is left out, not turned into a failure.
    when = _s(r.get("when"))
    if not when:
        raise ToolError("The HRMS did not confirm the orientation. Check the Onboarding card.")
    who, place = _s(r.get("employee")), _s(r.get("place"))
    owner = f"{who}'s HR orientation" if who else "The HR orientation"
    at = f", at {place}" if place else ""
    was_when, was_place = _s(r.get("was_when")), _s(r.get("was_place"))
    time_moved = bool(was_when) and was_when != when
    place_moved = bool(was_place) and bool(place) and was_place != place
    if r.get("rescheduled") and time_moved:
        head = f"{owner} has been rescheduled from {was_when} to {when}{at}."
    elif r.get("rescheduled") and place_moved:
        head = f"{owner} stays on {when}, but the place has changed from {was_place} to {place}."
    elif r.get("rescheduled"):
        head = f"{owner} has been rescheduled; it is now on {when}{at}."
    else:
        head = (
            f"{owner} is confirmed for {when}{at}. The \"HR "
            "orientation scheduled\" step is done; the onboarding finishes only after "
            "the orientation has been held, when HR marks it completed."
        )
    return f"{head} {_told(_s(r.get('employee_told')))}{_calendar(r)}"


def orientation_completed(data: Any) -> str:
    r = _need(data, "whether the orientation was marked completed")
    if r.get("orientation") != "completed":
        raise ToolError(
            "The HRMS did not mark the orientation completed. Check the Onboarding card."
        )
    who = _s(r.get("employee"))
    head = f"{who}'s HR orientation is marked as completed." if who else (
        "The HR orientation is marked as completed."
    )
    if r.get("onboarding_complete"):
        return f"{head} Their onboarding is now complete — every step is done."
    progress = _s(r.get("progress"))
    return f"{head} Their onboarding is not complete yet" + (f": {progress}." if progress else ".")


def _who(r: dict[str, Any]) -> str:
    """"Priya (EC123)", the code only when the HRMS sent one."""
    name, code = _s(r.get("employee")), _s(r.get("employee_code"))
    return f"{name} ({code})" if name and code else name or code or "Someone"


def onboarding_list(data: Any) -> str:
    rows = _rows(_need(data, "who is being onboarded").get("in_progress"))
    if not rows:
        return "No one is being onboarded right now."
    lines = [
        f"{len(rows)} {'person is' if len(rows) == 1 else 'people are'} being onboarded:"
    ]
    for r in rows:
        line = f"• {_who(r)}"
        if progress := _s(r.get("progress")):
            line += f" — {progress}"
        if step := _s(r.get("current_step")):
            line += f"; now on: {step}"
        if needs := _texts(r.get("needs_hr")):
            line += "; waiting on HR: " + "; ".join(needs)
        lines.append(line + ".")
    return "\n".join(lines)


_STATUS_WORDS = {
    "completed": "done",
    "in_progress": "in progress",
    "pending": "not started",
    "failed": "failed",
    "not_required": "not required",
}


def _plain(status: Any) -> str:
    """A status in words people use; one we have no word for is shown as it is."""
    key = _s(status)
    return _STATUS_WORDS.get(key, key.replace("_", " ")) or "unknown"


def onboarding_status(data: Any) -> str:
    s = _need(data, "where the onboarding stands")
    status = _s(s.get("status"))
    state = "complete" if status == "completed" else _plain(status) if status else "in progress"
    head = f"{_who(s)} — onboarding {state}"
    if progress := _s(s.get("progress")):
        head += f": {progress}"
    if started := _s(s.get("started")):
        head += f". Started {started}"
    if completed := _s(s.get("completed")):
        head += f", completed {completed}"
    lines = [head + "."]
    for st in _rows(s.get("steps")):
        line = f"• {_s(st.get('step')) or 'A step'} — {_plain(st.get('status'))}"
        if detail := _s(st.get("error")) or _s(st.get("note")):
            line += f": {detail}"
        lines.append(line)
    o = s.get("orientation")
    if isinstance(o, dict):
        if o.get("status") == "confirmed":
            place = _s(o.get("place"))
            when = _s(o.get("confirmed_for"))
            lines.append(f"HR orientation: {when}" + (f", at {place}." if place else "."))
        elif times := _texts(o.get("proposed_times")):
            lines.append(
                "HR orientation: they proposed " + "; ".join(times)
                + " — waiting for HR to confirm one."
            )
    reminders = [
        f"{_s(r.get('when'))} by {_s(r.get('channel'))} ({_s(r.get('status'))})"
        for r in _rows(s.get("reminders_latest"))
    ]
    if reminders:
        lines.append("Latest reminders: " + "; ".join(reminders) + ".")
    return "\n".join(lines)


_CHANGE_WORDS = {
    "completed": "is done",
    "in_progress": "is being done now",
    "pending": "is back on the list to be done",
    "failed": "has failed",
    "not_required": "is marked not required",
}


def step_change(data: Any) -> str:
    r = _need(data, "what happened to the step")
    status = _s(r.get("status"))
    word = _CHANGE_WORDS.get(status, f"is now {_plain(status)}")
    line = f"{_s(r.get('step')) or 'The step'} for {_s(r.get('employee')) or 'them'} {word}."
    if progress := _s(r.get("progress")):
        line += f" Onboarding: {progress}."
    if note := _s(r.get("note")):
        line += f" Note: {note}"
    return line


def onboarding_started(data: Any) -> str:
    r = _need(data, "whether the onboarding started")
    who = _s(r.get("employee")) or "The"
    on = _s(r.get("started_on"))
    progress = f" {_s(r.get('progress'))}." if _s(r.get("progress")) else ""
    if r.get("started"):
        return (
            f"Started {who}'s onboarding" + (f" on {on}" if on else "")
            + f"; the setup email is on its way.{progress}"
        )
    return (
        f"{who}'s onboarding had already begun" + (f" on {on}" if on else "")
        + f" — nothing was changed.{progress}"
    )


# --- archiving and restoring employees ----------------------------------------------

_EMPLOYEES = "the Employees page"


def _listed(data: Any, key: str, what: str) -> list[dict[str, Any]]:
    """The rows under ``key`` — refused when the HRMS sent no list, so that a
    broken answer is never read as "no one"."""
    rows = _need(data, what, _EMPLOYEES).get(key)
    if not isinstance(rows, list):
        raise ToolError(f"The HRMS did not say {what}. Check {_EMPLOYEES}.")
    return _rows(rows)


def archive_matches(data: Any) -> list[dict[str, Any]]:
    """Who the HRMS matched, archived people included."""
    return _listed(data, "matches", "who matches")


def has_code(row: dict[str, Any], code: str) -> bool:
    return _s(row.get("employee_code")).casefold() == code.strip().casefold()


def _person(r: dict[str, Any]) -> str:
    """"Priya Nair (H101)", from a row naming the person ``name``."""
    name, code = _s(r.get("name")), _s(r.get("employee_code"))
    return f"{name} ({code})" if name and code else name or code or "Someone"


def _person_line(r: dict[str, Any]) -> str:
    about = ", ".join(t for t in (_s(r.get("designation")), _s(r.get("company_email"))) if t)
    return f"{_person(r)} — {about}" if about else _person(r)


def _since(r: dict[str, Any]) -> str:
    when = _s(r.get("archived_at"))
    return f" since {day_of(when)}" if when else ""


def _blocked(r: dict[str, Any]) -> str:
    return _s(r.get("blocked_reason")).removeprefix("cannot archive:").strip().rstrip(".")


def _count(value: Any, one: str, many: str) -> str:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        return ""
    return f"{value} {one if value == 1 else many}"


def _open_items(impact: dict[str, Any]) -> list[str]:
    """What is open for a person, one line each; nothing for what is empty."""
    items = [
        _count(impact.get("pending_leaves"), "pending leave request", "pending leave requests"),
        _count(
            impact.get("pending_wfh"),
            "pending work-from-home request",
            "pending work-from-home requests",
        ),
        _count(
            impact.get("pending_comp_off"),
            "pending comp-off request",
            "pending comp-off requests",
        ),
        *(
            _count(
                impact.get(key),
                f"{kind} request waiting for their decision",
                f"{kind} requests waiting for their decision",
            )
            for key, kind in (
                ("pending_leave_approvals", "leave"),
                ("pending_wfh_approvals", "work-from-home"),
                ("pending_comp_off_approvals", "comp-off"),
            )
        ),
    ]
    for key, label in (
        ("mentees", "Mentor of"),
        ("projects", "On projects"),
        ("managed_projects", "Project manager of"),
    ):
        if names := _texts(impact.get(key)):
            items.append(f"{label}: {', '.join(names)}")
    if impact.get("onboarding_in_progress") is True:
        items.append("Their onboarding is still in progress")
    return [item for item in items if item]


def archive_preview(data: Any, asked: str) -> str:
    matches = archive_matches(data)
    if not matches:
        return f"No employee, active or archived, matches “{asked}”. Nothing was changed."
    # A code names one person, even when it also turns up in someone else's details.
    exact = [m for m in matches if has_code(m, asked)]
    if len(exact) == 1:
        matches = exact
    if len(matches) > 1:
        lines = [
            f"{len(matches)} people match “{asked}”. Which one is meant? Give the "
            "employee code."
        ]
        for m in matches:
            line = f"• {_person_line(m)}"
            if m.get("archived") is True:
                line += f"; archived{_since(m)}"
            elif reason := _blocked(m):
                line += f"; cannot be archived: {reason}"
            lines.append(line + ".")
        return "\n".join(lines)
    (m,) = matches
    head = _person_line(m) + "."
    if m.get("archived") is True:
        return f"{head}\nAlready archived{_since(m)}. They can be restored (unarchived)."
    if reason := _blocked(m):
        return f"{head}\nNot archived. They cannot be archived: {reason}."
    head += "\nNot archived; they can be."
    impact = m.get("impact")
    if not isinstance(impact, dict) or not impact:
        return f"{head} The HRMS did not say what is open for them."
    items = _open_items(impact)
    if not items:
        return f"{head} The HRMS lists nothing open for them."
    return "\n".join([f"{head} Open for them now:", *(f"• {item}." for item in items)])


def _changed(data: Any, done: str, what: str) -> dict[str, Any]:
    """A change the HRMS confirmed (``done`` is true) and said whom it was about."""
    r = _need(data, what, _EMPLOYEES)
    if r.get(done) is not True or not (_s(r.get("name")) or _s(r.get("employee_code"))):
        raise ToolError(f"The HRMS did not say {what}. Check {_EMPLOYEES}.")
    return r


def _with_notes(head: str, r: dict[str, Any]) -> str:
    """The sentence, then the HRMS's own message and every reminder it sent."""
    if message := _s(r.get("message")):
        head += f" {message}"
    reminders = _texts(r.get("reminders"))
    if not reminders:
        return head
    return "\n".join([head, "Reminders:", *(f"• {line}" for line in reminders)])


def employee_archived(data: Any) -> str:
    r = _changed(data, "archived", "whether they were archived")
    if r.get("changed") is False:
        head = f"{_person(r)} is already archived{_since(r)} — nothing was changed."
    else:
        head = f"{_person(r)} is now archived. Their data is kept, and they can be restored."
    return _with_notes(head, r)


def employee_unarchived(data: Any) -> str:
    r = _changed(data, "unarchived", "whether they were restored")
    if r.get("changed") is False:
        head = f"{_person(r)} is not archived — nothing was changed."
    else:
        head = f"{_person(r)} is restored: no longer archived."
    return _with_notes(head, r)


def archived_list(data: Any, search: str = "") -> str:
    rows = _listed(data, "employees", "who is archived")
    if not rows:
        if search:
            return f"No archived employee matches “{search}”."
        return "No one is archived."
    count = data.get("count")
    total = count if isinstance(count, int) and count > len(rows) else len(rows)
    matching = f" matching “{search}”" if search else ""
    shown = f" (showing {len(rows)})" if total > len(rows) else ""
    lines = [f"{total} archived employee{'' if total == 1 else 's'}{matching}{shown}:"]
    for r in rows:
        line = f"• {_person_line(r)}"
        when, by = _s(r.get("archived_at")), _s(r.get("archived_by"))
        if when or by:
            line += "; archived"
            line += f" on {day_of(when)}" if when else ""
            line += f" by {by}" if by else ""
        if reason := _s(r.get("reason")).rstrip("."):
            line += f"; reason: {reason}"
        lines.append(line + ".")
    return "\n".join(lines)
