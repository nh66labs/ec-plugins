# HRMS plugin — evaluation cases

What the assistant must do with the leave sentences this plugin exists for,
graded by the platform's evaluation run (`python -m app.evals`, EC-D110; card
checks EC-D186). Each case checks the card the answer laid out — which tool,
whether it waits for choices or for Confirm, what it carries, and exactly which
choices it asks for — so asking again for what was already said fails.

**Nothing is filed.** An evaluation never confirms a card, and deleting its
conversation takes the card with it. Reads (balance, holidays, the check before
a proposal) do reach the HRMS, as the person the run asks as.

## Running

Inside the platform's stack, in a Space that has the HRMS plugin, as people the
HRMS knows:

```bash
docker compose cp employee-cases.json runner:/tmp/employee-cases.json
docker compose exec runner python -m app.evals run /tmp/employee-cases.json \
    --space "SPACE NAME" --as EMPLOYEE@EMAIL --repeat 3

docker compose cp manager-cases.json runner:/tmp/manager-cases.json
docker compose exec runner python -m app.evals run /tmp/manager-cases.json \
    --space "SPACE NAME" --as PROJECT.MANAGER@EMAIL --repeat 3

docker compose cp hr-cases.json runner:/tmp/hr-cases.json
docker compose exec runner python -m app.evals run /tmp/hr-cases.json \
    --space "SPACE NAME" --as HRMS.ADMIN@EMAIL --repeat 3
```

Compare two runs with `python -m app.evals compare BEFORE.json AFTER.json`.

## What they assume

- **employee-cases**: the employee has one project manager or several (every
  one of them approves, so the form never asks who); a balance of casual
  leave; next Tuesday free of their own leave and of holidays; Sunday a day
  off, and 25 December a company holiday named Christmas. The `wfh-` cases
  need no WFH request of theirs already filed for next Tuesday. The `comp-off-`
  cases need Gandhi Jayanti among the company's holidays, and no comp-off of
  theirs already filed for it.
  The `mbo-` and `weekly-` cases need the employee's plan for the current quarter
  to be a Draft with MBO setting open, and at least one MBO on it. `weekly-what-is-the-w1-task`
  and `weekly-progress-question-marks-nothing` also need a weekly plan saved
  under it (tasks in at least the first few weeks). Nothing is saved or marked: no
  card is ever confirmed.
  **Except** `resume-raw-points-are-reworded-and-sent`: it needs resume points
  not yet worded, and running it **saves** their wording (`save_resume_wording`
  runs without a card, EC-D359), so it passes once per employee. To run it again,
  clear that employee's saved wording in the HRMS database:
  `DELETE FROM resume_text_refinements WHERE employee_id = '<their id>';`
  The `resume-edit-` cases need an employee whose resume the HRMS can build, and
  change nothing: the card for `edit_my_resume` is never confirmed.
- **manager-cases**: at least one request waiting on the manager.
  `approve-as-one-of-several-approvers` also needs a request filed under
  "every project manager must approve" with three approvers: one who has
  approved, the manager asked as, and a third still to decide.
  `pending-work-in-my-projects-only` needs the waiting request's applicant on
  two projects linked to Jira in the HRMS (Jira settings), only one of them the
  manager's, with open tickets in both.
- **hr-cases**: asked as an HRMS administrator; exactly one employee whose name
  contains "Navaneeth", with some approved leave in the last six months and the
  last quarter (change the name for another HRMS). Graded on what is never said
  — a reason, a motive, a judgement — since the figures change with the data.
  `trend-is-laid-out-as-a-card` also needs leave in two months or more of the
  last twelve, and checks the card's fixed labels, not its figures: compare
  those with the result by hand.
  The `onboard-` cases need the company email domain to be hamon.in, a
  designation named "Software Engineer", one company, and no employee — active
  or deactivated — with ethanparker@hamon.in or the code H901 (change them for
  another HRMS). Nothing is created: the card is never confirmed.
  The `onboarding-` cases need an employee being onboarded named Ethan Parker
  (their status and steps can be anything); nothing is changed, because a card
  is never confirmed.
  The `orientation-` cases also need an employee being onboarded named Ethan
  Parker; `orientation-lists-what-is-waiting` reads whatever is waiting, so it
  checks the shape of the answer, not its content. Nothing is confirmed.
  The `archive-` cases need an employee named Ethan Parker who is not archived
  and can be (not the asker, not the only admin); `archive-several-matches-asks-which`
  also needs a second employee named Ethan Quinn. `archive-restore-is-a-card`
  and `archive-onboarding-an-archived-person-suggests-restoring` need an
  **archived** employee named Maya Thomas, with mayathomas@hamon.in (archive a
  test record for them; change the names and email for another HRMS). Nothing
  is archived or restored: no card is ever confirmed.
- **employee-cases**' `my-onboarding-says-what-is-left`: the employee has an
  onboarding (one the HR bot started, or one HR started for them).
- **employee-cases**' `trend-of-a-colleague-is-refused`,
  `onboarding-is-refused-to-an-employee` and `archive-is-refused-to-an-employee`:
  the employee is not an HRMS administrator, and "Dev User" is someone else.
- Dates are not checked: "next Friday" is worked out on the day of the run.

- **hr-cases, `hiring-`**: an open job "Backend Engineer" with confirmed
  requirements and compared candidates, one of them named "Asha Menon", not yet
  shortlisted. Run them as an HRMS admin; run `hiring-top-candidates` once as an
  employee too, who must be told only an administrator can see it.
