# A11y Night Auditor — Morning Report

- **Generated:** `2026-12-21T23:02:04+00:00`
- **Target directory:** `C:\Users\harsh\Downloads\Night_shifts\demo_site`
- **SonarQube Quality Gate:** `LOCAL_ONLY`
- **Omega live sync:** `local durable mode`
- **Findings delta:** `9` → `2`
- **Crash recoveries logged:** `0`

## Summary

| Status | Count |
|---|---:|
| Ready for human review (verified fixes) | 7 |
| Needs human judgment (escalated honestly) | 3 |
| Still queued | 0 |

## Verified Fixes Ready for Review

- **`A11Y_EMPTY_LINK`** in `index.html:9` (WCAG 2.4.4 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-2c8e500d` (file findings: `8` → `7`)
- **`A11Y_SKIPPED_HEADING`** in `index.html:13` (WCAG 1.3.1 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-5f39e599` (file findings: `5` → `4`)
- **`A11Y_POSITIVE_TABINDEX`** in `index.html:15` (WCAG 2.4.3 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-955aa2ad` (file findings: `4` → `3`)
- **`A11Y_EMPTY_BUTTON`** in `index.html:16` (WCAG 4.1.2 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-ad6c3262` (file findings: `9` → `8`)
- **`A11Y_HTML_LANG`** in `index.html:2` (WCAG 3.1.1 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-9310acd7` (file findings: `7` → `6`)
- **`A11Y_MISSING_TITLE`** in `index.html:1` (WCAG 2.4.2 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-97a5f070` (file findings: `3` → `2`)
- **`A11Y_UNLABELED_CONTROL`** in `index.html:15` (WCAG 1.3.1 / 4.1.2 (Level A)) — fixed via `deterministic-fallback` on branch `nightshift/a11y-475ad09e` (file findings: `6` → `5`)

## Escalated to Human Review (What I Refused to Guess)

- **`A11Y_IMG_MISSING_ALT`** in `index.html:18` (HIGH) — Image <img> is missing an alt attribute; human context is needed. *(Reason: Requires human context or design decision.)*
- **`A11Y_MISSING_MAIN_LANDMARK`** in `index.html:1` (LOW) — Page is missing a <main> landmark region for screen readers. *(Reason: Requires human context or design decision.)*
- **`A11Y_IMG_MISSING_ALT`** in `index.html:19` (HIGH) — Image <img> is missing an alt attribute; human context is needed. *(Reason: Requires human context or design decision.)*

## Run Transparency

- Structured JSONL run log: `runs\overnight.jsonl`
- Checkpointed SQLite WAL database: `C:\Users\harsh\Downloads\Night_shifts\runs\overnight.sqlite3`
- `main` branch safety: agents never push directly to `main`.
