# A11y Night Auditor

An autonomous 4-agent team built for **WeMakeDevs Night Shift** (Sonar + Future AGI) that audits web applications overnight for **WCAG accessibility bugs** and **SonarQube Cloud issues**, dispatches **Tirion** to apply safe fixes on isolated branches, re-verifies every change, and delivers an honest **Morning Report**.

## What Chore Do the Agents Take Care Of?

Overnight, while you sleep, the crew continuously:
1. Scans HTML/web files and **SonarQube Cloud** open issues/hotspots.
2. Auto-fixes **low-risk, deterministic** accessibility issues (`<html lang>`, missing `<title>`, skipped headings, positive `tabindex`, empty buttons/links, unlabeled inputs) on isolated `nightshift/<task-id>` branches.
3. **Refuses to guess** on high-risk or subjective changes (e.g., missing `<img>` `alt` text requiring human context, missing `<main>` landmark architecture, security/auth/crypto rules) — escalating them honestly to human review.
4. Re-audits every patched file before marking it `ready_for_review` (rolls back cleanly if verification fails twice).
5. Writes timestamped JSONL logs to `runs/` and generates `reports/morning-report.md`.

## Agent Team & Handoffs

| Agent | Role | Output |
|---|---|---|
| **Scout** | Scans HTML/WCAG rules + SonarQube Cloud API (`SONAR_TOKEN`, `SONAR_PROJECT_KEY`) | Deduplicated tasks persisted in SQLite WAL |
| **Mechanic** | Isolates a `nightshift/<task-id>` branch and dispatches **Tirion** (with safe deterministic fallback if CLI absent) | Minimal patch + `PATCHED` checkpoint |
| **Inspector** | Re-runs verification; commits verified fix or rolls back & increments retry budget (max 2) | `ready_for_review` or `needs_human` |
| **Chronicler** | Appends ISO-timestamped JSONL events to `runs/` and compiles before/after deltas | `reports/morning-report.md` |

## How Pull-the-Plug Crash Recovery Works

Every task phase transition (`queued → branched → patched → verifying → ready_for_review | needs_human`) is written atomically to **SQLite in WAL mode (`synchronous=FULL`)**.

If you kill the process mid-task (`Ctrl+C` or `kill -9`) and restart it:
- On startup, `recover_interrupted_tasks()` detects any task stuck in `branched`, `patched`, or `verifying`.
- Tasks with remaining retry budget are safely requeued without losing state or duplicating work.
- Tasks that exhausted their retry budget are escalated honestly to `needs_human`.
- Every recovery is logged in both `runs/*.jsonl` and the Morning Report.

## Quick Start

```bash
# Run unit tests
python -m unittest discover -s tests -v

# Run a single local audit cycle against the seeded target site
python -m a11y_night_auditor --target demo_site

# Run an unattended 6+ hour overnight shift with isolated git branches
python -m a11y_night_auditor --target <your-web-app-dir> --hours 6.5 --poll-seconds 300 --git-branches
```

## Environment Configuration

Copy `.env.example` to `.env` (or export variables in your shell):

- `SONAR_TOKEN`, `SONAR_PROJECT_KEY`, `SONAR_ORGANIZATION`, `SONAR_HOST_URL` — connects **Scout** to SonarQube Cloud open issues and Quality Gate status.
- `TIRION_CMD` — path/name of Sonar's **Tirion** CLI (used first by **Mechanic** when available on `PATH`).
- `OMEGA_API_URL`, `OMEGA_API_KEY` — optional live sync with Future AGI **Omega** (`pip install ".[omega]"`).

## SonarQube Cloud

Update `sonar.projectKey` and `sonar.organization` in `sonar-project.properties` to match your SonarQube Cloud project. The default Quality Gate runs unmodified against `a11y_night_auditor` and `demo_site`.
