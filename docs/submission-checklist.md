# COM7033 Submission Checklist

This checklist records what is present in the repository and what still needs
manual confirmation before Moodle submission. It reflects the repository and
verification evidence inspected on 7 December 2026. The official COM7033
assessment brief and marking rubric were not found in the workspace, so the
student must compare the final work against the supplied module documents.

## Deliverables and evidence

| Deliverable | Repository evidence | Status / remaining action |
|---|---|---|
| Working application source | `app/`, `run.py`, `wsgi.py`, `scripts/` | Included in the final archive; no application code changed during this verification pass. |
| Installation and configuration | [README](../README.md), [deployment guide](deployment.md), pinned requirements files | Present; confirm the assessor's required Python version and startup command. |
| Student, Staff and Admin workflows | README, application templates/routes, screenshots and Playwright journeys | Present; capture any additional final-state screenshots requested by the brief. |
| Requirements and traceability | [requirements.md](requirements.md) | Present; compare IDs and wording against the supplied brief. |
| Architecture, data design and trust boundaries | [design.md](design.md) | Present; verify diagrams render correctly in the submission format. |
| STRIDE threat model | [threat-model.md](threat-model.md), [testing.md](testing.md) | Present; retain the stated residual risks. |
| Testing methodology and results | [testing.md](testing.md) | Final full suite on 7 December 2026: 178 passed, 0 failed, 0 skipped in 1,042.28 seconds across Chromium, Firefox and WebKit. Latest prior coverage result: 87% (2,186 statements, 281 missed); the final full run was not coverage-instrumented. The recorded pip-audit run reported “No known vulnerabilities found” for `requirements.txt` with TLS verification enabled. |
| Evaluation and reflection | [evaluation.md](evaluation.md) | Present; review that the personal reflection and trade-offs are genuinely the student's own. |
| Deployment and residual risks | [deployment.md](deployment.md), [evaluation.md](evaluation.md) | Present; no real hosting deployment has been performed. |
| AI-use declaration | [ai-use.md](ai-use.md) | Updated with the student's confirmed ChatGPT/OpenAI Codex declaration and stated purposes. No dates or external references were supplied; add them only if required by the brief and based on actual use/sources. |
| Visual evidence | [evidence index](evidence/README.md), current capture index at `submission/report/screenshots/figures.md` | 39 current-brand synthetic captures are selected (19 Playwright figures plus 20 supplemental workflow images). Two retired Admin escalation screenshots and the earlier-brand screenshots remain untouched in the workspace and are excluded. |

## Screenshot and manual-evidence gaps

The current capture set shows role selection, Student sign-in, request and case
views, Staff queue and case management, student privacy, pending/approved/rejected
applications, department overview and assignment, reports, audit verification,
system status, profiles, account security, ratings, workload, archived cases,
and current Admin case management. Two escalation images show a retired Admin
review UI and are excluded; the current outcomes workflow is documented in
the full browser tests. The images are
illustrative UI evidence, not proof of authorization or encryption. The older
01-15 and two portfolio screenshots are retained locally but excluded from the
submission archive because they show earlier branding; names in 09-15 have not
been independently confirmed as synthetic.

The following remain incomplete as visual evidence and should be captured only
if required by the official brief:

- current Admin overview at mobile width (the desktop view is captured);
- paginated report rows and the downloaded CSV contents (the current image shows filters, aggregates and the export control);
- password-reset request outcome;
- completed MFA enrollment and recovery-code flow, without exposing secrets or codes;
- a current Student registration form and separate current Staff/Admin sign-in captures, if those specific screens are required.

Use synthetic accounts and cases only. Do not capture passwords, reset tokens,
MFA seeds, recovery codes, environment variables, databases or real personal
data.

## ZIP preparation

The previously verified archive is `UniCare-COM7033-submission-2026-12-07-final.zip`
in the project root. It had 109 readable entries and 39 selected current-brand
screenshots, but predates the latest confirmed AI-use declaration, evaluation,
checklist and `.gitignore` edits; do not submit it. The refreshed archive target
is `UniCare-COM7033-submission-2026-12-07-final-v2.zip`. Keep the previous
archives unchanged. The refreshed archive should exclude other ZIPs, the
outdated 6 December `evidence_for_review.md` snapshot, earlier-brand and retired
Admin escalation screenshots, `.git`, virtual environments, caches, `.env`
files, local databases, backups, logs and account exports. The dated T01-T11
records remain historical focused-check evidence; `docs/testing.md` is the
latest full-suite baseline. No archive has been uploaded.

Before Moodle submission, perform a final inspection on the submission
computer. The 7 December full test baseline is 178 passed, 0 failed and 0
skipped across Chromium, Firefox and WebKit. The 87% coverage result is from
the latest prior coverage-instrumented run, not the final full run. No tests
were rerun during this packaging pass because the final full suite already
passed and no application code changed.

## Git history and branching

Do not create artificial commits. The existing history contains meaningful
implementation, testing, evidence and documentation commits; preserve it and
describe the real development sequence in the report. For any approved future
work, use a short-lived `feature/<topic>` branch and merge reviewed changes to
the release branch. Confirm the remote repository and publication permission
before pushing anything.

## Final limitations to disclose

- No supplied COM7033 brief or marking rubric is stored in this repository.
- The student should verify the confirmed AI-use declaration remains accurate,
  add dates or references only if required and supported by actual records, and
  complete any personal evaluation reflection in their own words.
- Current tests use isolated local SQLite databases; this is not evidence of
  production capacity or multi-worker hosting.
- The dependency-audit result is limited to the scanned `requirements.txt` dependency set and does not establish that every dependency group is vulnerability-free.
- SMTP delivery, real HTTPS termination, Redis-backed multi-worker throttling,
  backup restoration and production monitoring require environment-specific
  verification.
- Screenshot gaps listed above remain; screenshots do not replace functional or
  security test evidence.
