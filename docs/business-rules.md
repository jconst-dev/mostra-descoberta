# Business rules

These rules are enforced by the API. Where v1 differs from the original system, the difference is
stated; everything else is preserved and pinned by tests (see [legacy.md](legacy.md)).

## Events

- **Several events can coexist.** Each has its own courses, schools, projects, passports, criteria,
  settings and results.
- **Lifecycle:** `draft → open → closed → archived` (a draft can also be archived directly).
  - Visitors evaluate only while the event is `open`.
  - After `closed`, the challenge goal, completion target and ranking thresholds are frozen.
  - Closing waits for evaluations in flight, so none is accepted after the close.
- **Duplicating** an event copies its configuration: courses, schools and classes, projects with their
  current criteria, and settings. It never copies passports, evaluations, raffles, notices or audit entries.
- **Per-event settings:**

| Setting | Default |
|---|---|
| Challenge goal (distinct projects) | 3 |
| Completion target (%) | 60 |
| Ranking minimum evaluations (N) | 10 |
| Ranking minimum mean (X) | 4.50 |
| Evaluations required for the mean rule | 4 |
| Time zone | America/Sao_Paulo |

## Passports

- **Issuing.** Only organizers issue passports, in batches of up to 500. Codes are `MD-` plus 8 random
  characters (no ambiguous symbols). Codes imported from the old system (5 characters) remain valid.
- **States:** `issued → delivered → activated`, or `revoked` from any of them.
  - **Delivery.** At the desk, "Next passport" reserves an issued card for the attendant for 3 minutes.
    Two attendants never receive the same card, and reservations survive restarts. Delivery records the
    profile: a free visitor, or a school with a class when the school has classes.
  - **Activation.** The visitor scans the card's QR or types the code. Activation requires prior
    delivery (the old system did not).
  - **Revocation.** For lost or stolen cards: it ends the passport's sessions and blocks further use.
    Existing evaluations remain.
- **No personal data** is collected about visitors.

## Evaluations

- **Requirements.** An activated passport, an open event, a stand token of the same event, and no active
  bus call for the visitor's school or class. During a bus call, evaluation answers *paused* (423).
- **Scores.** One integer from 1 to 5 for every criterion of the project's current criteria version.
  Booleans, decimals, missing or extra values are rejected.
- **One per project.** At most one evaluation per passport and project. Re-sending identical scores (a
  retry after a lost response) answers success without creating anything. Different scores answer 409,
  and the first evaluation stands.
- **Criteria versioning.** Changing a project's criteria after it has evaluations creates a new version.
  Older evaluations keep their version; results show each version separately.
- **Weights.** Criteria may carry weights (default 1). The weighted mean is shown in results. The ranking
  keeps the original unweighted mean.
- **Jury.** Users with the judge role evaluate separately. Jury evaluations never enter the visitor
  ranking, progress or badges.
- **Archiving.** A project with evaluations cannot be deleted, only archived. The old system deleted the
  evaluations.

## Signatures, challenge and badges

Each evaluation of a new project is one signature. Badges depend only on *which* projects were
evaluated, never on the scores given.

| Badge | Rule |
|---|---|
| Primeira descoberta | 1 project |
| Conheça três (main challenge) | `challenge goal` distinct projects (default 3) |
| Explorador | 5 projects |
| Maratonista da ciência | 10 projects |
| Ponte entre cursos | projects of 2 different courses |
| Multidisciplinar | projects of 3 different courses |
| Curso completo | every project of one course that has at least 2 |
| Pioneiro | among the first 10 passports to complete the challenge |
| Mostra completa | every active project of the event |

- Projects without a course count for no course.
- **Permanence.** Badges are permanent once awarded: archiving a project or changing settings later does
  not take them back.
- **Pioneer order.** It follows the moment each passport completed the challenge, serialized per event,
  so exactly 10 pioneers exist even under concurrency.

## Ranking

- **Score.** For each project, `mean = sum of all scores / (evaluations × criteria)`. This is the old
  unweighted mean.
- **Eligibility.** A project is eligible when `evaluations ≥ N`, **or** when
  `evaluations ≥ evaluations-required-for-mean` **and** `mean ≥ X`. The comparison uses the exact mean,
  never a rounded one.
- **Ordering.** By the mean rounded to 2 decimals (descending), then by number of evaluations
  (descending). Equal rounded means share a position (1, 2, 2, 2, 5).
- **Filters.** By course, or "no course".
- **Publication.** Organizers always see the ranking. Teams, visitors and other staff see it only after
  the organization publishes the results.
- **Jury ranking.** A separate ranking computed with the same rules over jury evaluations
  (`kind=judge`).

## Bus calls (alerts)

- **Scope.** An organizer calls a whole school or one class.
  - A school-wide call pauses every class of that school; a class call pauses only that class.
  - Free visitors are never paused.
- **Notification.** The visitors concerned, the attendants and the teams are notified in real time.
- **Ending.** Ending the call resumes evaluations.

## Raffles

- **Eligibility.** Passports that completed the challenge and have not won before: one prize per
  visitor.
- **Draw.** Each draw records the prize, the pickup place (default "Balcão da organização") and the size
  of the eligible population. Concurrent draws always pick distinct winners.
- **Claim.** Marking a prize as claimed, or undoing it, is recorded in the audit trail.

## Notices

- **Audience.** Organizers send notices to everyone, visitors, staff, teams, or one school/class.
- **Read state.** Visitors mark notices as read.
- **Credentials.** Notices are rejected if they contain something that looks like a passport or team
  code.

## Indicators

- **Completion %.** Passports that completed the challenge divided by passports issued, excluding
  revoked ones. This is the old indicator, compared with the event's completion target. The same ratio
  over activated passports is also shown.
- **Other indicators:**
  - evaluations per hour, in the event's time zone, with the peak hour;
  - score distribution;
  - evaluations per course;
  - passports by state;
  - projects visited.
- **Exports.** CSV (UTF-8 with BOM, for spreadsheet programs) and XLSX for ranking, evaluations,
  projects and passports; PDF for the ranking. They contain no personal data.

## Teams

A project's team signs in with a team code (`/equipe#t=EQ-…`).
- **Shown once.** The code is shown once when generated; a new one invalidates the previous.
- **Scope.** The team sees only its own project: evaluations count, total points, overall and
  per-criterion means, and the score distribution.
- **No ranking.** It never sees the ranking or other projects.
