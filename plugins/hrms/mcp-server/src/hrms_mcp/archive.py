"""HR archives and restores employees through the assistant, and sees who is archived.

Archiving is reversible and keeps all of the person's data. The HRMS decides who
may do it (HRMS admins only), who HR's words mean, and what blocks it. There is
no tool here that deletes anyone, and a request to delete is never an archive.

The card HR confirms shows what a tool was given, so both changes take the
person's name beside their employee code. Only the code identifies them to the
HRMS: the name is checked here against the HRMS's record for that code, then
dropped, so a card can never read as one person while acting on another.

How the assistant runs the conversation is said in these tools' descriptions,
because the server's instructions are at the platform's limit.
"""

from __future__ import annotations

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from hrms_mcp import say
from hrms_mcp.hrms import Hrms
from hrms_mcp.onboarding import NotAdmin, ask_admin
from hrms_mcp.say import RELAY
from hrms_mcp.tools import READ_ONLY
from hrms_mcp.writes import FILES, UNDOES, _name

#: What anyone but an HRMS admin is told.
NOT_ARCHIVE_ADMIN = (
    "Only an HRMS administrator can archive or restore employees, or see who is "
    "archived, so nothing was looked up or changed."
)

#: Said in the description of every tool that leads to an archive.
NOT_DELETE = (
    "A request to delete or erase someone, or to remove them permanently, is NOT an "
    "archive: do not archive them for it. Say that you cannot delete anyone — there is "
    "no tool for it — and that archiving, which is reversible and keeps all their data, "
    "is a different thing, done only if HR then asks for it."
)


# --- The guides: what each tool is for and how the assistant uses it ---------------

PREVIEW = """\
Look someone up before archiving or restoring them: who HR's words
match, already archived people included, whether they can be archived,
and what is open for them (pending requests, requests waiting on them,
mentees, projects, onboarding). Changes nothing.

HRMS admins only: anyone else is told so — tell them, citing it, and
stop. Always call it first when HR asks to archive an employee ("archive
Priya", "Priya has left, archive her") or to unarchive or restore one
("unarchive H101", "restore Priya", "bring Priya back"). employee is HR's
words: a name, company email or employee code.
1. Several people match: list them and ask which one — never pick — then
   call this again with that person's employee code.
2. To archive: it cannot be done — say why and stop. Already archived —
   say so. Otherwise say what is open for them and call archive_employee.
3. To restore: archived — call unarchive_employee. Not archived — say so.
""" + NOT_DELETE + " " + RELAY

ARCHIVE = """\
Archive an employee in the HRMS. Reversible: all their data is kept, and
unarchive_employee restores them. HR confirms it first.

HRMS admins only.
1. Call preview_archive_employee first, every time. Several people match:
   ask HR which — never pick. It cannot be done: say why and do not call
   this. Already archived: say so.
2. employee_name and employee_code are that one person's, exactly as the
   preview gave them — never guess either. The card shows both.
3. reason is HR's own, if they gave one; never ask for one.
4. Call it once, and tell HR what the preview said is open for them. Its
   card is HR's confirmation — never ask "shall I go ahead?" yourself.
5. Afterwards, relay its answer with every reminder. A refusal: say what
   it said and do not retry. Safe to repeat.
""" + NOT_DELETE + " " + RELAY

UNARCHIVE = """\
Unarchive (restore) an archived employee: "unarchive Priya", "restore
H101", "bring Priya back". HR confirms it first.

HRMS admins only.
1. Call preview_archive_employee first, every time. Several people match:
   ask HR which — never pick. Not archived: say so and do not call this.
2. employee_name and employee_code are that one person's, exactly as the
   preview gave them — never guess either. The card shows both.
3. Its card is HR's confirmation — never ask "shall I go ahead?" yourself.
4. Afterwards, relay its answer with every reminder. A refusal: say what
   it said and do not retry. Safe to repeat.
""" + RELAY

LIST_ARCHIVED = """\
The archived employees: who they are, when they were archived, by whom
and why. Call it when HR asks who is archived, for the list of archived
or former employees held in the HRMS, or whether someone is archived.
search narrows it to a name, company email or employee code; leave it
empty for everyone. Changes nothing: to restore or archive someone, call
preview_archive_employee first.

HRMS admins only: anyone else is told so — tell them, citing it, and
stop. Answer from it, citing it. """ + RELAY


async def _checked_code(
    hrms: Hrms, ctx: Context, employee_code: str, employee_name: str
) -> str:
    """The HRMS's own code for the person, refused unless ``employee_name`` names
    whoever holds ``employee_code``. Raises NotAdmin for anyone but an admin."""
    code = employee_code.strip()
    if not code or not employee_name.strip():
        raise ToolError(
            "Both the employee's name and employee code are needed. Look them up with "
            "preview_archive_employee."
        )
    found = await ask_admin(hrms, ctx, "preview_archive_employee", {"employee": code})
    person = next(
        (m for m in say.archive_matches(found) if say.has_code(m, code)),
        None,
    )
    if person is None:
        raise ToolError(
            f"No employee was found with employee code {code}. Nothing was changed. Look "
            "them up again with preview_archive_employee."
        )
    name = str(person.get("name") or "").strip()
    if not name or _name(name) != _name(employee_name):
        holder = name or "someone the HRMS did not name"
        raise ToolError(
            f"Employee code {code} belongs to {holder}, not {employee_name.strip()}. "
            "Nothing was changed. Look them up again with preview_archive_employee."
        )
    return str(person.get("employee_code")).strip()


def register(server: MCPServer, hrms: Hrms) -> None:
    @server.tool(description=PREVIEW, annotations=READ_ONLY, structured_output=False)
    async def preview_archive_employee(employee: str, ctx: Context) -> str:
        if not employee.strip():
            raise ToolError("Who is it? Ask HR for a name, company email or employee code.")
        try:
            found = await ask_admin(
                hrms, ctx, "preview_archive_employee", {"employee": employee.strip()}
            )
        except NotAdmin:
            return NOT_ARCHIVE_ADMIN
        return say.archive_preview(found, employee.strip())

    @server.tool(description=ARCHIVE, annotations=UNDOES, structured_output=False)
    async def archive_employee(
        employee_name: str, employee_code: str, ctx: Context, reason: str = ""
    ) -> str:
        try:
            code = await _checked_code(hrms, ctx, employee_code, employee_name)
            arguments = {"employee_code": code}
            if reason.strip():
                arguments["reason"] = reason.strip()
            result = await ask_admin(hrms, ctx, "archive_employee", arguments)
        except NotAdmin:
            raise ToolError(NOT_ARCHIVE_ADMIN) from None
        return say.employee_archived(result)

    @server.tool(description=UNARCHIVE, annotations=FILES, structured_output=False)
    async def unarchive_employee(employee_name: str, employee_code: str, ctx: Context) -> str:
        try:
            code = await _checked_code(hrms, ctx, employee_code, employee_name)
            result = await ask_admin(hrms, ctx, "unarchive_employee", {"employee_code": code})
        except NotAdmin:
            raise ToolError(NOT_ARCHIVE_ADMIN) from None
        return say.employee_unarchived(result)

    @server.tool(description=LIST_ARCHIVED, annotations=READ_ONLY, structured_output=False)
    async def list_archived_employees(ctx: Context, search: str = "") -> str:
        arguments = {"search": search.strip()} if search.strip() else {}
        try:
            found = await ask_admin(hrms, ctx, "list_archived_employees", arguments)
        except NotAdmin:
            return NOT_ARCHIVE_ADMIN
        return say.archived_list(found, search.strip())
