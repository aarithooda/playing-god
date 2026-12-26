# Decisions (append-only)
Entry format: Date · Decision · Context/reason · Alternatives · Consequences · Status (proposed/accepted/rejected/superseded). Never record a tentative idea as accepted.

## D-001 — Backend owns authoritative simulation state
- Date: 2026-10-23
- Decision: The Python backend holds the only authoritative physics state; the frontend renders it and sends actions.
- Reason: Single source of truth; testable physics; no divergent simulations.
- Alternatives: Simulate in the browser (JS) — rejected for validation and engine reasons.
- Consequences: Needs an efficient state-sync API.
- Status: accepted

## D-002 — Stack: React + TS + Vite + Three.js frontend, FastAPI backend
- Date: 2026-10-23
- Reason: Team skills and hackathon speed.
- Alternatives: none evaluated.
- Consequences: Vite dev proxy `/api` -> backend :8000 (implemented). Three.js not yet installed.
- Status: accepted

## D-003 — Physics engine (REBOUND) selection
- Date: 2026-10-23
- Decision: Evaluate REBOUND in a feasibility spike before committing (integration, collisions, checkpoints, performance, licensing).
- Alternatives: custom integrator; other N-body libraries.
- Consequences: No engine dependency until the spike concludes.
- Status: accepted via D-008 (spike complete 2026-10-23)

## D-004 — Team workflow (branches, PRs, file ownership)
- Date: 2026-10-23
- Decision: Follow `TEAM_WORKFLOW.md`: topic branches, PRs with one cross-area reviewer, `main` always runnable, append-only shared logs, one editor per file.
- Reason: four people on different AI accounts must avoid conflicting edits.
- Alternatives: everyone commits directly to `main` — rejected as risky for a 36-hour build.
- Consequences: needs collaborator access (T-005).
- Status: proposed (accept once all four collaborators confirm)

## D-005 — Repository is public
- Date: 2026-10-23
- Decision: `aarithooda/playing-god` is public so teammates can clone it.
- Reason: simplest collaboration access. Note that push access still requires collaborator invites.
- Consequences: never commit secrets; M0 license review must consider publishing implications.
- Status: accepted

## D-006 — Provisional M0 recommendation: REBOUND with a custom collision layer
- Date: 2026-10-23
- Decision: Provisionally use REBOUND for gravity/integration/checkpoints, with our own merger logic, de-duplication of collision callbacks, id mapping, and resolver re-registration after restore; prefer `'line'` collision detection over `'direct'`.
- Reason: see Results in `PHYSICS_SPIKE.md` (E4 direct misses fast collisions; line caught all tested; E5 merger and E7 restore pass).
- Alternatives: in-house core (fallback); built-in `"merge"` only (conserves mass/momentum but gives no diagnostics and depends on 'direct' detection).
- Consequences: GPL-3.0-only license must be reviewed before release. Untested items are listed in `PHYSICS_SPIKE.md`.
- Status: superseded by D-008 (kept for history)

## D-007 — SI units project-wide
- Date: 2026-10-23
- Decision: Position m, velocity m/s, mass kg, time s, radius m, energy J, angular momentum kg·m²/s; G = 6.67430e-11 m³ kg⁻¹ s⁻². Code, tests, docs and API contracts use SI (API fields carry the unit, e.g. `massKg`, `radiusM`).
- Reason: team decision (project lead, 2026-10-23); unambiguous for physics review and for the API.
- Alternatives: dimensionless/code units (rejected: hides unit errors), AU–solar-mass–year (rejected: awkward for small bodies).
- Consequences (verified): REBOUND's `sim.units` sets G = 6.67408e-11 (3.3e-5 lower), so `sim.G` must be set explicitly; times and dt are seconds; WHFast dt in seconds; doubles resolve ~3e-5 m at 1 AU. Coordinate convention: D-010.
- Status: accepted

## D-008 — Physics engine: REBOUND with a custom collision/merger layer
- Date: 2026-10-23
- Decision (recommended GO WITH CUSTOM COLLISION LAYER): use REBOUND for gravity, integration and checkpoints with IAS15 (not WHFast), `collision = "line"`, a fixed `rand_seed`, our own resolver that merges (heavier body keeps its `name`, COM state, volume-conserving radius, heat and spin ledgers, contact-time estimate, exception capture) and re-selects IAS15 after each merge, body identity by `name` never by array index, resolver re-registration after every restore, a step cap so that a_rel·dt²/8 ≪ contact distance, and no state in which two centres coincide. Supersedes D-006.
- Reason: evidence in `PHYSICS_SPIKE.md` (88 tests passed on 2026-10-23): gravity and conservation excellent; `direct` detection misses fast collisions; `line` had 0 errors in 144 swept scenarios and every analytic and independent fixture; bitwise checkpoint reproducibility; all observed failure modes F1–F11 have a tested mitigation or an avoidable trigger.
- Alternatives: plain GO with built-in `merge`/`direct`/WHFast (rejected: tunnelling, momentum error, random order, no diagnostics or ids); NO-GO and an in-house engine (kept as fallback; the layer and tests carry over).
- Consequences: `line` reliability is evidence, not proof (one seed, limited curvature; see untested list); the IAS15 warning after a merge with capped chunks (F10) is unresolved; the energy loss and orbital angular momentum of mergers exist only as bookkeeping ledgers; GPL-3.0-only (D-009).
- Status: accepted (team decision 2026-10-23, recorded by the project lead after review of `PHYSICS_SPIKE.md`). Limitations stay documented there and are open work for later milestones: `line` reliability is evidence not proof, strongly curved paths, tree modes, many simultaneous collisions, IAS15 warning F10. REBOUND is added to the app's dependencies only by the next engine-integration milestone (P-001), not by M0.

## D-009 — License: GPL-3.0-only for PLAYING GOD
- Date: 2026-10-23
- Decision: PLAYING GOD is licensed under GPL-3.0-only (top-level `LICENSE`, GPL v3 text as shipped with REBOUND 5.2.2), consistent with the GPL-3.0-only REBOUND dependency. Third-party licenses and notices are kept in `THIRD_PARTY_NOTICES.md` and must be preserved when redistributing. This is the team's project decision, not legal advice.
- Reason: REBOUND declares GPL-3.0-only (installed package metadata); distributing a combined work carries GPL-3.0 obligations; releasing the whole project under the same license is the simplest compatible choice. Other dependencies checked on 2026-10-23 declare MIT, BSD, Apache-2.0, PSF-2.0 or MPL-2.0 (certifi, transitive), all generally GPL-3.0-compatible.
- Alternatives: hosted-only demo without releasing source (rejected as the default); replacing REBOUND (kept as fallback in `PHYSICS_SPIKE.md`).
- Consequences: contributors license their contributions under GPL-3.0-only; re-check dependency licenses when adding packages (Three.js is not installed yet); each new dependency is added to `THIRD_PARTY_NOTICES.md`.
- Status: accepted

## D-010 — Coordinate convention: right-handed Cartesian
- Date: 2026-10-23
- Decision: the agreed right-handed Cartesian system (x, y, z) in metres in one inertial frame; velocities in m/s in the same axes; angular-momentum vectors follow the right-hand rule (e.g. r x v). The API and the Three.js scene must map to it explicitly (Three.js is also right-handed; document any axis permutation used for display).
- Reason: team decision (project lead, 2026-10-23); consistent with the cross products used in the merger ledgers and the API contract fields `positionM` / `velocityMPerS`.
- Alternatives: none recorded. The choice of origin (e.g. barycentric) is left to the scenario definition; no origin is mandated.
- Status: accepted

## D-011 — IAS15 uses the GLOBAL step-size criterion
- Date: 2026-10-24
- Decision: every (re-)selection of IAS15 goes through `backend/collisions.py::select_ias15`, which sets `adaptive_mode = "global"` (REBOUND's default is PRS23).
- Reason: with PRS23, `integrate` never returns when a body's net force cancels by symmetry (3 or 5 equal masses at rest on a line, 3x3 grid): the middle body's acceleration is round-off noise (~1e-29) and dt collapses to ~1e-18 s. Observed in pure REBOUND 5.2.2 and in the live backend (it wedged the process and its lock). GLOBAL completed every symmetric layout tried in ~10 steps; `min_dt`, INDIVIDUAL and AARSETH85 did not fix it.
- Consequences: numerics differ slightly from the M0/validation runs (orbit closure error ~3.6e-14 of a instead of ~1e-15; detection timestamps move by one internal step). All 204 tests pass; two fixture tolerances in `tests/validation/` were restated from first principles. Confirmed by Vaibhav (see Status).
- Status: accepted 2026-10-24 (Vaibhav, physics reviewer, as relayed by the project lead in the session request; the implementation, tests and evidence are unchanged). Implementation: `backend/collisions.py::select_ias15`, `backend/simulation.py` (heartbeat is part of D-012); tests: `tests/test_step_guard.py`, `tests/test_stress_p003.py`.

## D-012 — Wall-clock budget per step, HTTP 503
- Date: 2026-10-24
- Decision: a step exceeding `PG_STEP_TIME_LIMIT_S` (default 10 s) is stopped (between chunks and via REBOUND's heartbeat), rolled back through the existing transactional path and answered 503. Event ids of the rolled-back step are restored.
- Reason: a hung engine holds the service lock forever; N=200 with dtS=1e7 takes >10 s. A failed step must never leave state partly advanced.
- Consequences: a new error status for the frontend (already handled as a generic non-OK response); rollback rebuilds the engine, so replays use a different internal step grid. 10 s is a judgement call and configurable.
- Status: accepted 2026-10-24 (Vaibhav, as relayed by the project lead). Implementation: `SimulationService.step/_advance/_heartbeat/_restore` and the 503 handler in `backend/main.py`; tests: `tests/test_step_guard.py` (state, time, events, event ids and ledgers restored; service continues; real stall stopped; HTTP 503), `tests/test_events_endpoint.py`.

## D-013 — System diagnostics embedded in the state response
- Date: 2026-10-24
- Decision: `SimulationState.diagnostics` carries total mass, total momentum, kinetic energy, potential energy (point-mass, zero at infinity), angular momentum about the fixed origin, and the total booked merger spin, in SI, version 1. Undefined values are JSON `null`, never NaN/Infinity. Pure function `backend/diagnostics.py::compute_diagnostics`, called from `SimulationService._snapshot`; no caching.
- Reason: embedding makes diagnostics atomic with `bodies` (one lock hold, one particle read) without a revision counter; the frontend parser ignores unknown keys. A separate endpoint was rejected because two requests cannot be made consistent. Measured 3.7 ms at N=200.
- Consequences: six exact-shape test assertions changed. K+U is not conserved across mergers and orbital L is only conserved together with booked spin; clients re-baseline on events, edits and reset. Deferred: centre of mass, per-body fields, energy-loss ledger, orbital elements, conservation epoch.
- Status: **accepted 2026-10-24.** Reviews (per `TEAM_WORKFLOW.md`): independent physics review by Vaibhav approved (one P3, `potentialEnergyJ` for an unusable `g`, fixed in `8405ac2`); the frontend owner, Nikhil, approved consuming `diagnostics` and suggested `Literal[1]` for `version` (adopted). Merged via PR #1 (`d2352b0`, backend) and PR #2 (`3ca349e`, frontend data path: types, strict parser, view model; no UI). Implementation: `backend/diagnostics.py`, `SimulationService._snapshot`, `backend/models.py::Diagnostics`; tests: `tests/test_diagnostics_physics.py`, `tests/test_diagnostics_service.py`, `tests/test_api_diagnostics.py`, `frontend/src/api/parse.test.ts`.

## D-014 — One-time owner exception: PR #3 merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). PR #3 (T-012 system diagnostics panel, branch `frontend/t012-diagnostics-panel`) is merged by project-owner decision **without** a recorded independent review. This is not a claim that an outside review occurred: GitHub shows no review on the PR. The only outside feedback is Nikhil's PR comment (2026-10-23), which reports a layout problem (below) and says the diagnostics component and data work "looks separate from that layout concern"; it is not an approval.
- Reason: unblock the planned integration of the team's independently developed UI work (Nikhil's sidebar layout, then the other UI branches) before Experiment 01.
- Conditions: CI must pass on the exact PR head being merged (checked immediately before merging; the head is `c736da3` plus the docs-only commit that records this decision, no code differs); normal GitHub merge commit; no direct push to `main`, no force-push. Local results at `c736da3`: pytest 259, tsc clean, vitest 96, build OK.
- Known issue deferred: the panel is mounted bottom-left (`absolute`, `bottom: 20px; left: 20px`) against the older layout and overlaps the full-height Event History sidebar in Nikhil's `panel` layout (`origin/panel`, not merged). **It must be resolved when that layout is integrated:** move `DiagnosticsPanel` into the left sidebar's scrollable content below Event History (an `inSidebar` prop like `EventTimeline`'s), remove the obsolete bottom-left mount, and add a test for the new placement.
- Scope: this decision applies to PR #3 only. It does not change, waive or weaken the review requirement for any other or future PR; `TEAM_WORKFLOW.md` is unchanged and contains no waiver.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-015 — One-time owner exception: PR #5 merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). PR #5 (starfield zoom stability and minimum on-screen body size, branch `frontend/starfield-zoom-stability`) is merged by project-owner decision **without** a recorded independent review. **No independent review was recorded**: GitHub shows no review or approval on the PR, and none occurred. The only checks are the author's own (an AI session working for the owner), the owner's manual visual verification in the browser, and CI.
- Scope of the change (frontend only): a `StarfieldShell` that scales drei's `<Stars>` shell uniformly with camera distance beyond 700 scene units (with star point-size compensation and a larger `camera.far`), and a display-only minimum 3 px on-screen radius for celestial bodies. Physics, backend, API, camera controls and body positions are untouched.
- Reason: the owner wants the zoom fix on `main` before the remaining UI branches are integrated one at a time.
- Conditions: CI (backend pytest and frontend tsc/vitest/build) must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push. The code is commit `7445312`; the PR head is that commit plus the docs-only commit that records this decision (no code differs). Local results at `7445312`: pytest 259 passed (isolated venv), tsc clean, vitest 117, build OK.
- Scope of the exception: **PR #5 only.** It does not change, waive or weaken the review requirement for any other or future PR (including the remaining UI branches); `TEAM_WORKFLOW.md` is unchanged and contains no waiver. It does not extend or renew D-014, which covered PR #3 only.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.


## D-016 — One-time owner exception: docs PR #6 merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). PR #6 (docs only: the `context/STATUS.md` and `context/WORKLOG.md` entries recording the merge of PR #5, branch `docs/starfield-zoom-merged`) is merged by project-owner decision **without** a recorded independent review. **No independent review was recorded**: GitHub shows no review or approval on the PR, and none occurred.
- Reason: record the confirmed PR #5 merge on `main` so project status is accurate before the remaining UI branches are integrated.
- Conditions: documentation only, no code; CI must pass on the exact PR head being merged, checked immediately before merging (head `0347d0a` plus the docs-only commit that records this decision); normal GitHub merge commit; no direct push to `main`, no force-push.
- Scope of the exception: **PR #6 only.** It does not extend D-014 (PR #3) or D-015 (PR #5), and it does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-017 — One-time owner exception: docs PR #4 merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). PR #4 (docs only: `context/STATUS.md`, `TASKS.md` and `WORKLOG.md` entries recording the T-012 merge, branch `docs/t012-merged`) is merged by project-owner decision **without** a recorded independent review. **No independent review was recorded**: GitHub shows no review or approval on the PR, and none occurred.
- Authorization: the project owner (Aarit) stated in chat that, as the only person currently implementing and integrating, they authorize proceeding with the UI integration series without waiting for teammate reviews, with each exception recorded here one PR at a time. This entry covers PR #4 only.
- Reason: PR #4 conflicted with `main` in `STATUS.md` and `WORKLOG.md`; reconciling it first (milestone M0) keeps later integration PRs from re-resolving the same documentation conflicts.
- What was done: `origin/main` (`7f9aea0`) was merged into `docs/t012-merged` with a normal merge commit (no force-push, no rewrite); in the two conflicts every entry from both sides was kept (the starfield zoom-stability entries stay on top, the T-012 "MERGED" rewrite replaces the stale "PR open" heading, and the D-014 worklog entry precedes the starfield worklog entry). The PR's own diff against `main` stays documentation only.
- Conditions: CI must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push.
- Scope of the exception: **PR #4 only.** It does not extend D-014, D-015 or D-016, and it does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged. Later integration PRs get their own entries.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-018 — One-time owner exception: M1 integration PR merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). The M1 integration PR (branch `integration/m1-inspector-placement`: `origin/bugfix/body-inspector-close` merged onto `main`, plus the dismissal rework, coordinate readout and undo) is merged by project-owner decision **without** a recorded independent review. **No independent review was recorded or occurred.**
- Authorization: the project owner (Aarit) stated in chat that they are currently the only person implementing and integrating, and authorized proceeding without waiting for teammate reviews, recording each exception here one PR at a time. This entry covers the M1 PR only.
- Evidence instead of review (author's own checks, not independent): `tsc` clean, `vitest` 138 passed, `npm run build` OK, backend `pytest` 259 passed, a manual real-browser pass (details in `STATUS.md`), and GitHub CI on the exact head.
- Conditions: CI must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push; teammate commits preserved (merge, not rewrite).
- Scope of the exception: **the M1 PR only.** It does not extend D-014 to D-017 and does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-019 — One-time owner exception: M2 integration PR merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). The M2 integration PR (branch `integration/m2-panels`: `origin/panel` merged onto `main`, plus the sidebar/layout rebuild, the view-offset centring, the diagnostics relocation and the first-use state) is merged by project-owner decision **without** a recorded independent review. **No independent review was recorded or occurred.** (Nikhil authored the `panel` commits; this is not a review by him.)
- Authorization: the project owner (Aarit), as the only person currently implementing and integrating, authorized proceeding without waiting for teammate reviews, recording each exception one PR at a time. This entry covers the M2 PR only.
- Evidence instead of review (author's own checks, not independent): `tsc` clean, `vitest` 156 passed, `npm run build` OK, backend `pytest` 259 passed, a manual real-browser pass (details in `STATUS.md`), and GitHub CI on the exact head.
- Closes the follow-up deferred in D-014: `DiagnosticsPanel` now lives in the left sidebar below Event History and the bottom-left mount is gone.
- Conditions: CI must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push; teammate commits preserved (merge, not rewrite).
- Scope of the exception: **the M2 PR only.** It does not extend D-014 to D-018 and does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-020 — One-time owner exception: M3 selection/focus PR merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). The M3 PR (branch `integration/m3-selection-focus`: thin selection outline, camera follow of the focused body, Focused badge) may be merged by project-owner decision **without** a recorded independent review. **No independent review was recorded or occurred**, and the implementing AI session did not review its own PR.
- Authorization: the project owner (Aarit), as the only person currently implementing and integrating, authorized proceeding without waiting for teammate reviews, with each exception recorded one PR at a time. This entry covers the M3 PR only and takes effect only if the owner merges it.
- Evidence instead of review (author's own checks, not independent): `tsc` clean, `vitest` 165 passed, `npm run build` OK, backend `pytest` 259 passed, a manual real-browser pass (details and gaps in `STATUS.md`), and GitHub CI on the exact head.
- Conditions: CI must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push.
- Scope of the exception: **the M3 PR only.** It does not extend D-014 to D-019 and does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-021 — Reads never wait for a running step; mutations wait a bounded time (HTTP 503 "busy")
- Date: 2026-10-24
- Status: **accepted 2026-10-24 by the project owner (Aarit)**, who verified the change and directed the merge of PR #10. **No independent review occurred**: this is a one-PR-only owner exception for PR #10, it does not extend any earlier exception and does not weaken the review requirement for any other PR. (D-020 is reserved by the open M3 PR #9; this entry deliberately took the next number.)
- Decision: `SimulationService.snapshot()` and `events()` no longer take the simulation lock; `snapshot()` returns a copy of the last committed state, published at the end of every successful mutation or step. Every mutation and step takes the lock through `_guard()`, waiting at most `lock_wait_s` (default: step budget + 5 s) and then raising `SimulationBusyError`, answered as HTTP 503 with `Retry-After`. Frontend side: every API request has a timeout (reads 8 s, writes and steps 35 s) and ends in `ApiError("timeout")` instead of never settling; a step whose outcome is unknown (timeout, network error) is followed by a re-read of the committed state, never a guess.
- Reason: on 2026-10-24 a stuck `integrate` held the lock, every `GET /state` queued behind it forever while `/healthz` (lock-free) kept saying "connected", and the UI sat on "Connecting to the simulation backend…" with no way out (no request timeouts, one FIFO request queue). Evidence: `context/WORKLOG.md`. The numerical cause itself (D-011, D-012) was already fixed on `main`; this removes the amplification that turned one stuck step into an unusable application.
- Consequences: a read during a step shows the pre-step state (equivalent to "the read happened before the step"); no API shape change. Mutations during a long step fail visibly with 503 instead of hanging. Not solved: a native call that never reaches the heartbeat still cannot be stopped in-process (would need a worker process); recorded as a limitation.

## D-022 — One-time owner exception: M4 axes/grid PR merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). The M4 PR (branch `integration/m4-axes-grid`: independent Axes and Grid view toggles, the temporary placement grid, the units legend) may be merged by project-owner decision **without** a recorded independent review. **No independent review was recorded or occurred**, and the implementing AI session did not review its own PR.
- Authorization: the project owner (Aarit), as the only person currently implementing and integrating, authorized proceeding without waiting for teammate reviews, with each exception recorded one PR at a time. This entry covers the M4 PR only and takes effect only if the owner merges it.
- Evidence instead of review (author's own checks, not independent): `tsc` clean, `vitest` 198 passed, `npm run build` OK, backend `pytest` 265 passed, a manual real-browser pass (details and gaps in `STATUS.md`), and GitHub CI on the exact head.
- Conditions: CI must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push.
- Scope of the exception: **the M4 PR only.** It does not extend D-014 to D-021 and does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-023 — One-time owner exception: M5 final-integration PR merged without the normal independent review
- Date: 2026-10-24
- Decision: **a documented, one-PR-only exception to `TEAM_WORKFLOW.md`** ("Pull requests need one reviewer from another area and passing tests"). The M5 PR (branch `integration/m5-final-docs`: the narrow-window framing fix in `sim/framing.ts`, the rewritten `ARCHITECTURE.md`, README and status documents) may be merged by project-owner decision **without** a recorded independent review. **No independent review was recorded or occurred**, and the implementing AI session did not review its own PR.
- Authorization: the project owner (Aarit), as the only person currently implementing and integrating, authorized proceeding without waiting for teammate reviews, with each exception recorded one PR at a time. This entry covers the M5 PR only and takes effect only if the owner merges it.
- Evidence instead of review (author's own checks, not independent): `tsc` clean, `vitest` 203 passed, `npm run build` OK, backend `pytest` 265 passed, a manual real-browser journey (details and gaps in `STATUS.md`), and GitHub CI on the exact head.
- Conditions: CI must pass on the exact PR head being merged, checked immediately before merging; normal GitHub merge commit; no direct push to `main`, no force-push.
- Scope of the exception: **the M5 PR only.** It does not extend D-014 to D-022 and does not change, waive or weaken the review requirement for any other or future PR. `TEAM_WORKFLOW.md` is unchanged.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-024 — Owner authorization for the closing integration, and a one-time exception for its docs PR
- Date: 2026-10-24
- Decision: (a) On 2026-10-24 the project owner (Aarit) explicitly authorized, in chat ("Autonomous Final Integration, M5 Completion, and Repository Handover"), the AI session to create and merge PRs, resolve ordinary conflicts and delete verified merged branches **without asking again**, while forbidding force-pushes, history rewrites, bypassing CI or branch protection, falsifying reviews, discarding unmerged work and losing user data. Under that authorization the session merged PR #12 (the M5 PR, which D-023 already covers as an owner exception) with a pinned-head normal merge commit after CI passed, and performed the branch cleanup recorded in `STATUS.md`. (b) The handover docs PR (#13, docs only, branch `docs/final-handover`) is merged under a **one-PR-only owner exception** to `TEAM_WORKFLOW.md`'s independent-review rule. **No independent review was recorded or occurred for either PR**, and the implementing AI session did not review its own PR.
- Scope: this exception covers PR #13 only. It does not extend D-014 to D-023, does not change or weaken the review requirement for any other or future PR, and does not authorize anything beyond the closing integration described above. The authorization in (a) is not a standing one: later work needs the owner's instructions again. `TEAM_WORKFLOW.md` is unchanged.
- Evidence instead of review (author's own checks): fresh `pytest` 265 passed, `tsc` clean, `vitest` 203 passed, build OK and GitHub CI success on the merged `main`; the PR changes documentation only.
- Status: accepted 2026-10-24 by the project owner (Aarit), as a one-time exception.

## D-025 — Simulation Lab architecture (independent universes, epoch guards, recorded history, renderer boundary)
- Date: 2026-10-24
- Status: **owner-approved scope** (specs `context/specs/SIMULATION_LAB_SPEC.md` Draft 0.2 + amendment 1 and `EXPERIMENT_01_SPEC.md` Draft 0.3 + amendment 1; design in `context/EXPERIMENT_01_IMPLEMENTATION_PLAN.md`); implemented on `feature/simulation-lab-experiment-01`. The technical choices below are the plan's A1-A16, **engineering defaults** adopted by the implementer under OD-4, not owner decisions of their own. The physics configuration decisions D-007, D-008, D-010, D-011, D-012 and D-021 are unchanged.
- Decision: (A1) one `SimulationService` engine per universe, owned by a `UniverseRegistry`; a universe id alone is never independence. (A2) every mutation echoes the **activation epoch** it was issued under; the engine re-checks it under its lock on entry and again immediately before commit, so a stale or late request (including A to B to A) is refused or rolled back. (A3) activation cancels the outgoing universe's running step and never integrates. (A4) only the active universe can be mutated; reads work on any universe. (A5) snapshots are `rebound.Simulation.copy()` plus the service state, in memory only. (A6) reset restores a per-universe immutable initial snapshot. (A7) loading a preset always creates a new universe. (A8) the Orbit Lab modified run is derived from the baseline's *initial* snapshot. (A9) the backend records and serves history and computes comparisons. (A10) the legacy routes act on `uni-default` and answer 409 `universe_not_active` while another universe is active. (A11) the frontend mounts one `UniverseWorkspace` keyed `universeId:activationEpoch`. (A12) no persistence (OD-5). (A13) preset data are archived and checked in; the runtime never uses the network. (A14) Experiment 01 uses Sun + Earth-Moon barycentre, not Earth's centre. (A15) history has two modes, `grid` (exact k x interval samples) and `step` (one per committed change, a ring). (A16) the renderer gains exactly one input, `trajectories` (UI-0).
- Semantic changes recorded here and in `API_CONTRACT.md`: **reset means "the initial state"** of that universe (empty for a sandbox, so the default universe behaves as before); body ids are unique per universe (preset bodies have stable ids such as `body-earth`); `Body` gained `kind` and `catalogueEntryId`; every universe response carries a `revision`.
- Guarantee of a restore (measured, `tests/test_snapshots.py::test_snapshot_restore_bitwise_continuation`): within one backend process, the same sequence of steps after a restore gives a **bit-identical** state and history. Not claimed across restarts, machines, OS or REBOUND versions.
- Evidence: `context/STATUS.md` (Simulation Lab section), `context/EXPERIMENT_01_PROTOCOL.md`, `context/PRESETS.md`.

## D-026 — Owner decisions OD-1 to OD-6, UI-2 and UI-0 (recorded as accepted by the owner, 2026-10-24)
- Date: 2026-10-24
- Status: **accepted by the project owner** as recorded in the two specs; this entry only restates them so the code, the specs and the decision log agree. They are not the implementer's decisions.
- OD-1: the Solar System preset is required and sufficient; any further preset only if sourced and validated to the same standard; Kepler-90 removed; TRAPPIST-1 gated (see D-027). OD-2: a catalogue of 5 stars and 4 planets with value, source, uncertainty and basis; estimated values disclosed. OD-3: the scientific question is confirmed; Sun + Earth-Moon barycentre, J2000.0, speed factors 0.90/0.95/1.05/1.10, a 730-day window with daily samples, Moon consequences documented. OD-4: the implementer works autonomously within scope; the baseline is an immutable reference; uncontrolled changes to the modified run are identifiable. OD-5: no persistence across restarts; in-process semantics are tested. OD-6: the owner reviews product behaviour; an independent technical review follows the PR; the implementer never merges. UI-2: Nikhil's history proposal accepted with the constraints of spec section 8.1 (backend-recorded, bounded, partitioned, missing data shown as missing). UI-0: the renderer integration boundary of spec section 8.2. "UI-1" is named by the owner but specified nowhere; nothing implements it.
- Branching: one feature branch and one PR (no separate docs PR).

## D-027 — TRAPPIST-1 preset excluded: the plan's validation gate is not met (decision for the owner pending)
- Date: 2026-10-24
- Status: **applied under the owner's rule** (OD-1: included only if it passes its gate; otherwise excluded and documented). Whether to approve a different gate is **open for the owner**.
- Finding: the conversion of the Agol et al. 2021 elements was built and verified; it reproduces the authors' published best-fit transit times within 0.0009 d for all 21 first-three transits per planet. The gate as written (first 3 transits of each planet within 0.0035 d of the *observed* times) fails at 0.0134 d, and the authors' own model fails the same transits by the same amounts (observational scatter, a 3.5-sigma outlier for planet g). No tolerance was loosened and no other gate was substituted. Details: `context/PRESETS.md`.
- Option for the owner: a gate against the published model times (for example 0.002 d) with observed residuals shown as information; that needs an owner decision and about one session of work (the verified scripts are in the implementation session's notes folder).

## D-028 — Implementation deviations from the plan (recorded, none changes a requirement)
- Date: 2026-10-24
- Status: engineering deviations recorded by the implementer under OD-4 / plan section 19.5; the full list with reasons is in `WORKLOG.md` per milestone.
- Deviations: activating the already-active universe is a no-op (no epoch change); CRUD, reset and restore roll back from a private `sim.copy()` checkpoint (bitwise) rather than the records rebuild, which still serves failed steps; step-mode history also records a sample for each committed edit; the history hook takes its scope from the scoped client; `App.tsx` gained the Orbit Lab hook and a few props in M9 because experiments span two universes and refresh the universe list that App owns, and it owns the simulation speed so it survives a switch; the Orbit Lab panel also lists existing experiments (open and delete) when the active universe is not part of one; the comparison returns at most the 731-sample window.
- **Specification discrepancy, corrected in the finalisation sprint (arithmetic and test bounds verified in the final fix pass; owner to confirm the wording):** `EXPERIMENT_01_SPEC.md` section 4.2 had said the modified run's barycentre drift is "about 0.6 km" over the window and "about 10^-7" of the position differences; 9.2 mm/s over 730 d is about 580 km (about 6e-6 to 6e-5 of the separations). The mechanism and the 9 mm/s figure are right; the sentence has a 1000x unit slip. The test asserts the measured value (`EXPERIMENT_01_PROTOCOL.md`).

## D-029 — UI foundation + Simulation Lab integration: body contract and rendering (branch `integration/ui-simulation-lab`)
- Date: 2026-10-24
- Status: applied on the integration branch; `feature/body-render-metadata` is **not** merged by this change.
- Body contract, both kept: `kind` (star | planet, physics role) and `catalogueEntryId` stay required (Simulation Lab); `bodyType` and `assetKey` stay optional (UI renderer metadata). When `bodyType` is absent the frontend derives it from `kind` only (star -> "star", else "default"), the same rule as `BODY_RENDER_METADATA.md`; never from name, id or catalogue entry. Until the backend sends `assetKey`, bodies use the type fallback visuals (the Sun gets the generic star map, planets their colour).
- Rendering: the verified overlap fix (uniform display-only radius shrink, star-lit scene, near plane follows the smallest drawn body) is kept; the inspector reports the radius actually drawn. Physical radii, positions, velocities and all backend code are unchanged.
- UI: axes/grid/play/fit live in the UI view toolbar; the View panel keeps only "Show paths". The UI's CRUD feedback and delete confirmation are kept with the lab's edit blocking and confirm-reset.
- Tests: the UI Playwright specs run against the universe layer through `frontend/e2e/universeLayer.ts` stubs (no assertion weakened). `rendering-profile.spec.ts` (64-body frame pacing) fails the same way on the unmodified UI foundation in a software-rendered headless browser (8 vs the required >10 frames per 1.5 s); it needs a GPU-backed browser.

## D-030 — Moons as real bodies: new preset, `moon`/`primaryId` metadata, step-size criterion, chunk limit (branch `feature/moons-system`)
- Date: 2026-10-24
- Status: applied on the feature branch; not merged.
- Preset: `solar-system-moons-j2000` (19 bodies) is added next to, not instead of, `solar-system-j2000` (9 bodies, Earth = Earth-Moon barycentre). The 9-body preset, its independent validation and Experiment 01 are untouched. The moons preset is listed first so the UI offers it by default. Earth, Jupiter and Saturn become planet-centre bodies (Horizons 399, 599, 699) with the Moon, Io, Europa, Ganymede, Callisto, Titan, Rhea, Iapetus, Dione and Tethys; Mars, Uranus and Neptune stay system barycentres. Details and sources: `PRESETS.md`.
- Frame: moon and planet states come from the same Horizons call (`CENTER=500@0`, ecliptic J2000, TDB, geometric), so no planet-relative transformation exists to get wrong; the existing translation to the barycentre of the included bodies is the only shift. Masses: moon GM from the Horizons object-data pages, planet GM = DE440 planet-system GM minus the listed moons, so each planet system keeps exactly the DE440 system GM the barycentre preset uses (unlisted small moons are carried by the planet).
- Metadata: `bodyType` gains `"moon"` (display class, textured with the Moon map tinted by the body colour; `assetKey` `moon` is the Moon itself) and every body carries `primaryId` (nullable id of the body it orbits; set only by presets; not patchable). It is relationship metadata for labels, grouping and framing: the frontend never derives a position from it. A merger result gets `primaryId: null`. History body metadata now includes `bodyType`, `assetKey` and `primaryId` (the HTTP response model had been dropping the first two).
- Numerical policy change 1 (evidence): `select_ias15` keeps the GLOBAL step-size criterion except for systems with satellites (a body whose strongest attractor is lighter than 0.1 x the heaviest body), which use PRS23. With GLOBAL the moons preset's IAS15 step collapsed erratically (day ~220: ~1 s steps, no progress; removing Tethys or Io changed where it failed), while PRS23 covers 300 days in 0.6 s with a minimum step of ~4,000 s. PRS23's known stall needs a body whose net force cancels exactly; every body of a satellite system has a well-defined acceleration. All existing presets and the equal-mass stall tests keep GLOBAL (tested).
- Numerical policy change 2 (evidence): the per-pair curvature limit on the chunk length (a_rel dt^2/8 <= 1 % of the contact distance) forced ~480 s chunks because moon pairs have tiny contact distances although they never approach (4.3 s per 5-day step, 140x slower than before). A pair that provably cannot reach contact within a longer chunk (gap, closing speed and relative acceleration, factor-2 margin) now takes that longer chunk instead; a pair near contact is limited exactly as before. One chunk-limit test was adjusted and one added.
- Display: moons are excluded from the planetary radius-separation factor; each planet + moons get their own smaller factor (relative sizes kept) and the planet keeps an `apparentRadius`, so far away it is still drawn at its planetary size, capped at half the moon distance on screen. The near plane follows the distance to the nearest body instead of the smallest drawn radius. Name tags and a nested body list make moons discoverable.

## D-031 — Body sizes: physical mode by default; planet paths stay visible with moons (branch `feature/moons-system`)
- Date: 2026-10-24
- Findings (reproduced with the real preset bodies): (1) Earth looked as large as the Sun because the renderer drew every body at a logarithmic display radius (`displayRadiusUnits`: Sun 2.93, Earth 2.01 scene units, ratio 1.5 instead of 109); the radii themselves were correct end to end (backend `radiusM` -> API -> `toSceneBody`). (2) Earth shrank (2.01 -> 0.0017 units) once its Moon was present because `separateDisplayRadii` shrinks radii by a factor derived from the closest pair of bodies, and my first moons change added a per-system factor of the same kind: a body's size depended on its neighbours. (3) With the moons preset, "Show paths" with a body selected drew only that body's path (the existing selection rule), and with 20+ bodies none at all, so selecting a moon or adding a few bodies removed every planetary orbit.
- Fix: `SizeMode` `"physical"` (default) | `"exaggerated"` (the old logarithmic mode, kept and selectable). Physical: the scene radius is `radiusM / metersPerUnit` and nothing else; on screen a body is enlarged only up to `visibleRadiusPx(radiusM)` (8 px x (r / R_sun)^0.35, 1..24 px, a function of the body's own radius only), boosted mildly when the camera closes in (`zoomBoost`), and never beyond half the distance to its moon/primary. `sceneBodies.ts` builds the scene bodies; the crowding shrink and the per-system factor are used only in exaggerated mode. Paths: with moons present every non-moon body keeps its path (selected or not) and a selected moon adds its own; the moons never count towards the 20-body limit.
- Tests: `frontend/src/sim/sizeMode.test.ts`, `e2e/moons-sizes.spec.ts`, backend `tests/validation/test_preset_moons.py` (radii/identity across presets, history API, fixture currency).

## D-032 — Universe View and Exploration View replace the physical/exaggerated toggle (supersedes the size rules of D-031)
- Date: 2026-10-24
- Root cause of "Earth nearly disappears with the Moon": the visibility floor added in D-031 was capped by half the planet-moon distance on screen (`clearance`). At the overview that distance is ~0.015 px, so the cap fell to its 1 px minimum and Earth dropped from 1.55 px (without the Moon) to 1 px, equal to the smallest bodies. A size therefore depended on a satellite's separation, which is neighbour dependence again. Camera, scene bounds, primary ids and the radius data path were not involved (verified: radiusM is exact end to end).
- Design: both views draw the TRUE radius (`radiusM / metersPerUnit`) and differ only in the minimum on-screen size (`SIZE_LAWS`, `minimumRadiusPx`, a function of the body's own radius) and zoom-in growth. Universe View (default): minimum 8 px for the Sun, ~1.6 px Earth, 1 px smallest, no growth. Exploration View: 12 px Sun, ~3.7 px Earth, ~2.7 px Moon, minimum 2.5 px, growth up to 8x as the camera closes in. In a moon system the growth (never the base size) is limited so the largest member stays within 35 % of the planet-moon distance on screen, with one shared factor for planet and moons so their ratio is kept. The limit cannot reduce any body below its overview size. The logarithmic display radius and the crowding shrink (`radiusSeparation.ts`) are removed from rendering (`displayRadiusUnits` remains only for the create-form placement clearance).
- Limitation: below the minimum a body is drawn larger than its true size, so Universe View is to scale in geometry and in orbital distances but not in pixel sizes of small bodies; the Moon and Earth overlap at the overview in both views (sub-pixel separation) and are told apart by labels, the Bodies list and zooming.

## D-033 — Collision & particle engine: owner decisions DQ-1, DQ-2, DQ-12, DQ-14 and the LS12 scientific gate (branch `planning/collision-particle-engine`)
- Date: 2026-10-24
- Status: **accepted by the project owner (Aarit), 2026-10-24**, in the planning session; recorded on the planning branch only (no implementation authorised by this entry). Numbering continues from D-032 on `feature/moons-system`; renumber at merge if `main` has taken D-033 meanwhile. Options and trade-offs: `context/COLLISION_RISK_REGISTER.md` §3; plan: `context/COLLISION_ENGINE_PLAN.md`.
- DQ-1 (a): `PROJECT_BRIEF.md` is to reference the collision and particle engine specification (`context/specs/COLLISION_PARTICLE_ENGINE_SPEC.md`); hydrodynamics/SPH stays explicitly out of scope. The brief edit is made in Stage 0, not before.
- DQ-2 (a): a body without a material profile resolves with exactly the legacy perfect merge (same `merger` event, same fields, same body state; no spin state is created for it) and the outcome is labelled `material_unspecified` in the collision record. A rocky (or any) material is never assigned silently, and a collision is never refused only because a material is missing. Default mode: `outcome-v1` becomes the default for **new sandbox universes only after Stage 4's acceptance criteria, tests and compatibility checks pass** (a separate final Stage 4 step); until then every universe uses `legacy-merge`. Preset universes and Orbit Lab runs stay on `legacy-merge` until Stage 11. The new mode must not be activated earlier. Interpretation recorded by the planner (owner may overturn): the startup sandbox `uni-default` is a new sandbox universe (it is created fresh in every process); its bodies have no material, so its behaviour is unchanged.
- DQ-12 (a): everything that represents material follows simulation state and displayed simulation time. Purely visual effects (flash, glow) may use short wall-clock durations, freeze while paused, replay when the view seeks back across the event, and never represent or alter physical mass.
- DQ-14 (d): an independent AI session performs routine physics checks; a **named human reviewer** is required for CP-SCI-1 and for the final Definition of Done review (CP-5). Vaibhav if available, otherwise another qualified human identified before the checkpoint is reached. Independent calculations, sources, discrepancies and resolutions are recorded in `WORKLOG.md`.
- Mandatory scientific gate (part of CP-SCI-1): before any disputed Leinhardt–Stewart 2012 constant is implemented, the paper's reported worked values must be reproduced independently from the original paper: Q*_RD,γ=1 = 5.3 J/kg (planning calculation ≈ 3.35 J/kg; UD-1) and b_crit = 0.66 for γ = 0.1 (planning calculation 0.683; UD-2). Both are unresolved discrepancies; equations, definitions, assumptions and units are traced; a human signs off before the affected constants are used. No bypass, no guessed substitute values.
- Consequences: no new dependency; Stage 4 gains a final mode-default step and tests; Stage 3 may build structure and the non-LS12 models before the gate, but no code path that uses the disputed LS12 constants; Stage 9 gains visual-only timing tests; Stage 11 owns switching presets and Orbit Lab.
- Addendum (owner, 2026-10-24): **confirmed** — the startup sandbox `uni-default` counts as a new sandbox universe and gets the `outcome-v1` default after Stage 4 step 4b, like any other new sandbox. The interpretation above is no longer open.

## D-034 — Collision & particle engine: architecture E-1..E-12 and Stage 0 implementation choices (branch `collision/stage-0-contracts`)
- Date: 2026-10-24
- Status: **proposed** (plan engineering decisions E-1..E-12 move to `accepted` only after review per `TEAM_WORKFLOW.md` "Interface changes"; the Stage 0 implementation choices below are routine and follow the plan). Numbering continues from D-033; renumber at merge if `main` has taken D-034.
- Context: the approved plan (`context/COLLISION_ENGINE_PLAN.md` section 12.1) and D-033 authorise a staged implementation. This entry records the architecture decisions the later stages build on.
- E-1: collisions are **resolved outside the REBOUND callback**. The callback only records the contact and stops integration; bodies are added/removed between `integrate` calls (probes P1-P4: adding particles inside the callback hangs; an unresolved overlap re-triggers ~15,000 callbacks per 0.5 s).
- E-2: keep `collision="line"` detection plus the existing curvature-bounded chunking (D-008 evidence: 0 misses in 144 swept scenarios); only resolution changes.
- E-3: new package `backend/impact/` with pure outcome models; only the applier mutates state, inside the existing step transaction.
- E-4: random sampling is content-addressed: seed = SHA-256(universe seed, canonical impact state, model id and version), so replay after rollback, restore or derive is identical.
- E-5: localized damage is stored as body-local impact sites, not meshes.
- E-6: today's perfect merge is preserved bit-for-bit as the `legacy-merge` mode and as the documented fallback; bodies without a material resolve exactly as legacy (D-033 DQ-2).
- E-7: small debris is represented by massive, gravitating, collision-eligible REBOUND "parcels" (pending DQ-4); visual particles carry no mass.
- E-8: identity table of plan section 3.7 (who keeps an id, who is retired, new id prefixes `rem-`, `frag-`, `debris-`; ids are never reused).
- E-9: collision records are bounded at 1,000 per universe (summaries kept, detail dropped with a flag).
- E-10: diagnostics v2 is additive; v1 fields stay byte-identical when no new state exists.
- E-11: conservation tolerances of plan section 9.2 (mass 1e-14, momentum 1e-12, angular momentum 1e-10 relative; dissipated energy >= -1e-9 KE_com).
- E-12: hit-and-run remnants are separated along their post-impact relative velocity to a gap of 1e-3 (R1+R2) with the COM fixed; time is not advanced.
- Stage 0 implementation choices (no behaviour change; nothing existing imports `backend.impact`):
  - Layout: `serialization.py` (strict typed frozen dataclasses, canonical JSON, SHA-256 digest), `config.py` (`CollisionConfig`, `CollisionTolerances`, `DEFAULT_SANDBOX_MODE`), `contracts.py` (all schemas of plan section 4). The split avoids an import cycle (`CollisionInput` embeds `CollisionConfig`).
  - Readers are strict: unknown keys, wrong types, non-finite numbers and unknown `schemaVersion` raise `ContractError`; integers are canonicalised to floats; writer and reader are one codebase, so an additive field ships with its reader. `Vec3` is serialised as `{x, y, z}` like the existing API; quaternions as `[w, x, y, z]`.
  - `DEFAULT_SANDBOX_MODE = "legacy-merge"` (flipped only in Stage 4 step 4b, D-033). `CollisionConfig.tracked_fragment_min_mass_fraction` is `None` because DQ-6 is unanswered: no engineering default is invented. `DEFAULT_SEED = 12345` mirrors `backend.simulation.RAND_SEED` (a test asserts equality) so the package does not import the service.
  - `VisualOnlyEffect` has no mass field (DQ-12 a); a test asserts it and that an extra `massKg` key is rejected.
- Sequencing note: `COLLISION_SONNET_EXECUTION_GUIDE.md` §1 says one stage per session. The owner's implementation instruction of 2026-10-24 asks for autonomous continuation through every unblocked stage; that instruction governs session scope, while every stage prerequisite, stop condition and checkpoint of the guide still applies. Because nothing may be merged, each stage branch (`collision/stage-<n>-<topic>`) is created from the previous stage's branch tip.
- Consequences: none for runtime behaviour. Open items stay in `COLLISION_RISK_REGISTER.md` section 3 (DQ-3..DQ-11, DQ-13).

## D-035 — Stage 1: deferred collision resolution, mode mapping and a legacy defect found (branch `collision/stage-1-deferred-resolution`)
- Date: 2026-10-24
- Status: **proposed**; the equivalence evidence is the CP-1 review package (`WORKLOG.md`, Stage 1 entry). Nothing is switched on by this entry: every universe still uses `legacy-merge`.
- Mode mapping (implements E-1, E-6, D-033): `SimulationService(collision_config)`. `legacy-merge` (default) is the unchanged in-callback `MergeResolver`; `outcome-v1` records contacts in the callback (`ContactRecorder`: record, `stop()`, keep both bodies) and resolves them between `integrate` calls (`CollisionEngine`). The merge arithmetic exists once (`backend/impact/models/perfect_merge.py::merge_pair`) and both paths call it; the golden values of the unchanged f2c2da3 code are reproduced byte for byte in `legacy-merge` after that refactor.
- Finding 1 (measured, REBOUND 5.2.2): after `stop()` in a callback REBOUND still reports every pair of the pass, in arbitrary order, and resets `sim.dt` (IAS15's suggested next step) to 0.001 s when `integrate` returns, whereas the legacy resolver continues with the suggestion. Without a correction the deferred path restarted IAS15's step ramp and detected the second merge of a chain 0.1 s late. The recorder therefore stores `sim.dt` and the engine restores it before resuming. With it, the chain and the independent pairs match the legacy values.
- Finding 2 (legacy defect, evidence in `tests/impact/test_deferred_equivalence.py::test_legacy_resolver_merges_bodies_that_do_not_touch_in_a_ring_of_six`): when a detection pass contains three or more contacts, the legacy resolver receives callbacks whose indices refer to particles shifted by the first removal and merges bodies that do not touch (ring of 6: two bodies 12.94 m apart, contact distance 11.30 m, merged at t = 9.0217 s; ring of 12: 14.09 m vs 11.30 m). The deferred engine re-checks the live overlap of a pair that involves a body changed earlier in the pass and merges it later when it really touches. Decision requested at CP-1: keep `legacy-merge` exact (including this defect) as D-033 requires (recommended), or fix it in the legacy path as a documented improvement.
- Resolution order (plan 3.4): (estimated contact time, sorted ids). It differs from REBOUND's index order for exactly simultaneous contacts; consequences measured: a different, mirror-image pair merges first in a symmetric ring (the booked spin of such a symmetric contact is round-off noise), a different intermediate remnant inside a three-body cluster; times, speeds and final states are unchanged.
- Records: `col-<n>` shares the event counter with `evt-<n>` (`CollisionRecord.legacy_event_id` links them; field added, additive). Records are part of rollback, checkpoint, snapshot, restore and derive; at most 1,000 are kept.
- Detection envelope: `SimulationService.last_detection` and `ImpactState.chunkCriterionSatisfied` report chunks whose curvature criterion was overridden by `MAX_CHUNKS_PER_STEP`. Not an API field yet.
- Consequences: the Stage 0 import-boundary test is an allow-list (`collisions.py`, `simulation.py`). Open: the CP-1 decision above; Stage 2 may not start until CP-1 is accepted (guide).

## D-036 — CP-1 accepted by the owner; Stage 2 authorised (branch `collision/stage-2-materials-spin`)
- Date: 2026-10-24
- Status: **accepted by the project owner (Aarit)** in the implementation session, in chat, after the Stage 1 report.
- Decision: the CP-1 evidence of Stage 1 (golden comparisons, legacy regression, collision-free latency, the identified differences and limitations; D-035) is accepted. Stage 2 is authorised. `legacy-merge` stays byte for byte as it is: the legacy defect documented as D-035 is **not** to be fixed or altered under this authorisation (D-035 option a). `outcome-v1` stays isolated from default universe behaviour until the approved rollout steps (Stage 4 step 4b, Stage 11).
- Boundaries unchanged: this does not approve CP-SCI-1, does not answer DQ-7/8/9, authorises no disputed scientific constant and no stage whose prerequisites remain unmet.

## D-037 — Stage 2: materials, spin and orientation (branch `collision/stage-2-materials-spin`)
- Date: 2026-10-24
- Status: **proposed** (implementation choices inside the approved plan; the deviations below are called out for review).
- Registry content (risk R-05): only numbers with a citation ship. Rock: LS12 c* = 5 +/- 2, mu_bar = 0.37 (verbatim, planning read); rubble: c* = 5.5, mu_bar = 0.365 (verbatim PKDGRAV fit); the homogeneous moment-of-inertia factor k = 0.4 is the analytic uniform-sphere identity, labelled an approximation. Iron, ice and a gas envelope carry no LS12/cratering numbers (declared `incomplete`). Differentiated profiles (earth-like, icy-rock, gas-giant core) are NOT shipped: their core fractions and moments of inertia are [VERIFY] in the planning documents. No LS12 value is used by any model; CP-SCI-1 is unaffected.
- Contract changes (additive/relaxing): `MaterialProfile.momentOfInertiaFactor` is nullable (null = unsourced, no spin state) and `incomplete` was added.
- Deviation from the plan wording "diagnostics v2": the diagnostics `version` stays 1 and the new spin term is an optional key present only when a rotation state exists. Reason: the frontend parser rejects any other version, which would hide diagnostics for every universe with a spinning body; v1 fields stay byte-identical.
- Body fields are omitted from responses when null (the plan lists `representation`, `originEventId`, `fragmentClass`, `debris` as response-only; they belong to fragments/parcels and are added by Stage 5, so material-less bodies keep exactly the old JSON, DQ-2).
- Spin policy: a spin or orientation requires a material whose profile has a moment of inertia (422 `rotation_requires_material`); a material change that would leave a rotating body without one is refused. Editing mass or radius keeps omega and rescales I (angular momentum is not conserved by a user edit).
- Legacy merge of bodies that have the new state (both modes, only for such bodies): the spin angular momentum I*omega of both bodies is added to the existing booked-spin ledger so nothing vanishes, their rotation states end (the remnant has no rotation model until Stage 4), and the remnant keeps a material only if both bodies had the same one. Bodies without such state merge exactly as before.
- Material and spin edits are audited but not "physical": they do not flag an Orbit Lab run uncontrolled (gravity ignores them).
- Latitude/longitude convention: the pole is the spin axis (fixed in the body), the prime meridian the body-local x axis projected perpendicular to it. The plan's text ("+z along the spin axis for bodies created with spin") is satisfied up to this fixed rotation; the published orientation at creation is the identity unless one is given.
- Consequences: `outcome-v1` records now contain rotation and materials; all universes remain `legacy-merge`.

## D-038 — Provisional use of the planning calculations for UD-1 and UD-2 (branch `collision/stage-3-models`)
- Date: 2026-10-24
- Status: **provisional engineering decision, instructed by the project owner (Aarit) in chat on 2026-10-24**. It is NOT a scientific sign-off: **CP-SCI-1 is not signed off**, no human reviewer has confirmed or agreed to review (Vaibhav was approached; no agreement exists), and nothing here is independently validated.
- Context: D-033 required UD-1 (LS12 Q*_RD,gamma=1 = 5.3 J/kg vs planning ~3.35) and UD-2 (b_crit = 0.66 for gamma = 0.1 vs planning 0.683) to be reproduced from the original paper and signed off by a named human before any disputed LS12 constant is used.
- Decision: to avoid blocking all later work, development continues with the planning notes' relations as WORKING ASSUMPTIONS: Q*_RD,gamma=1 = c* (4/5) pi rho_1 G R_C1^2 with R_C1 the radius of a sphere of the combined mass at rho_1 = 1000 kg/m^3 (eq. 28), and b_crit = R_t/(R_t + R_p) with the radius ratio from equal densities (eq. 6). The equations are not modified to match the reference values.
- What the implementer could check (a fetch sub-agent read the first ~37 % of the arXiv text; model-assisted, to be checked against the printed paper): eq. 28 and eq. 6 appear in that portion with exactly these forms; eq. 15 prints the exponent `2 - 3 mubar/2`; eq. 23 prints `(1/4 (gamma+1)^2/gamma)^(2/(3 mubar) - 1)`; hydrodynamic planets c* = 1.9 +/- 0.3, mubar = 0.36 +/- 0.01; small bodies c* = 5 +/- 2, mubar = 0.37 +/- 0.01. The worked examples (5.3 J/kg; 0.66) were NOT in the portion read, so the discrepancy remains OPEN: the paper's stated inputs (radii vs diameters, densities, R_C1) are unknown to us. Observations for the reviewer (arithmetic, not claims): the printed V* = 6.5 m/s is consistent with 5.3 J/kg (V* = sqrt(8 Q*) for gamma = 1); with the same formula 5.3 J/kg needs R_C1 = 2.51 km (we get 3.355 J/kg at 2 km), i.e. a combined-mass density ratio rho/rho_1 = 7.9 for two 1 km-radius bodies; 0.66 corresponds to R_p/R_t = 0.515, i.e. rho_t/rho_p = 1.37 for gamma = 0.1 (equal densities give 0.464 and 0.683).
- Isolation: every function that uses an LS12 relation or constant is registered in `backend/impact/models/provisional.py` with its id, status `provisional` and the open item; model outputs and collision records carry the label `provisional:CP-SCI-1`. The assumptions live in one module, so they can be revised in one place. Regression tests pin the selected equations and their outputs.
- Gate handling (not removed): the production default is not changed by this decision. `outcome-v1` stays opt-in; Stage 4 step 4b (default for new sandboxes) additionally needs its own review (CP-4b) and, as long as CP-SCI-1 is unsigned, the owner is asked to confirm it knowing the models are provisional. Presets and Orbit Lab stay legacy until Stage 11.
- Alternatives considered: stop all development until a human reviews (rejected by the owner); implement with `NotImplementedError("CP-SCI-1")` (the guide's default; superseded by this instruction); adjust the formulas to hit 5.3 / 0.66 (rejected: no justification, would hide the cause).
- Consequences: all LS12-based outcomes are labelled provisional; if a simulation behaves unexpectedly the full chain (equations, units, geometry, classification, integration, conservation) must be investigated, not these values alone.

## D-039 — DQ-7: structural classification comes from the material profile's `structureClass` (provisional, owner-instructed)
- Date: 2026-10-24. Status: accepted as a product decision by the owner's instruction; implementation details provisional.
- Decision: the LS12 constants (c*, mu_bar) of a body come from its material profile (`ls12` block), and which profile/structure applies is the profile's explicit `structureClass` (rubble | strong | strengthless-planet | envelope-dominated). There is no radius threshold and no inference from size or from `bodyType`. A missing material, missing `ls12` block or an unsupported class is reported as `Unsupported` (explicit reasons), never defaulted. The pair's constants are taken from the target's profile (the more massive body); a pair whose two profiles disagree on `structureClass` is flagged in the record (`structure_class_mixed`) and uses the target's.
- Alternatives: radius rule, interpolation between c* classes (rejected: hidden physics). Consequence: today only silicate-rock and rubble-silicate carry an `ls12` block; strengthless-planet constants (c* = 1.9, mu_bar = 0.36) are verbatim in the paper but no profile ships them yet, so such pairs are `Unsupported` until a sourced profile is added.

## D-040 — DQ-8: `envelope_merge_approximation` for gas-envelope-dominated collisions (provisional threshold)
- Date: 2026-10-24. Status: accepted by the owner's instruction; the 0.5 threshold is a **provisional engineering threshold, not a physical law**.
- Decision: a body is envelope-dominated when the mass fraction of its gas-phase layers is >= 0.5 (exactly 0.5 counts as envelope-dominated). Routing: target envelope-dominated and projectile not -> `envelope_deposition` (Scenario B: projectile deposited, no resolved gas dynamics); both envelope-dominated -> `envelope_merge_approximation` (perfect merge, fidelity `unsupported`, warning `envelope_dynamics_not_resolved`); a rocky target hit by an envelope-dominated projectile -> `Unsupported` (no model; never sent through a rigid-body model). A mixed body below the threshold is treated by its structure class, with the gas fraction recorded. Mass and linear momentum are conserved exactly; angular momentum is booked as remnant spin where the model represents it, otherwise reported as unmodelled.
- Alternatives: reject gas+gas (kept as the `Unsupported` path for the unsupported rocky-target case); no new physical model beyond the notes. Consequence: identifiable via `outcome`, `modelId` and warnings in records.

## D-041 — DQ-9: strength-regime disruption is outside the v1 supported envelope
- Date: 2026-10-24. Status: accepted by the owner's instruction.
- Decision: no Benz & Asphaug / Stewart & Leinhardt strength-regime model is implemented (its constants are unverified). The LS12 gravity-regime model is applied only inside an explicit validity envelope kept as data (`backend/impact/models/validity.py`): (1) target radius >= 1.0e4 m, the smallest target of the LS12 simulation set (Sec. II/Table 1, R_targ = 10^4 m, as read by the sub-agent; PROVISIONAL, to be checked); below it the strength regime may matter and a disruptive outcome (partial erosion, catastrophic, super-catastrophic) is `Unsupported`; (2) mass ratio gamma >= 1/45000 (LS12 abstract range), below it the cratering model is the supported route; (3) impact speed within 1 m/s .. 5 km/s (LS12 calibration band as recorded in the notes): outside it LS12 is still evaluated but labelled `approximation` with warning `outside_calibration_velocity` (documented extrapolation). Mergers at v_i <= v_esc need no strength model and stay supported at any size. No size threshold is inferred from the material class.
- Consequence: small bodies (target radius < 1e4 m) hitting each other above the escape speed produce `Unsupported` -> documented fallback (perfect merge labelled `unsupported_regime`, as in plan 3.6), never an LS12 disruption outcome.

## D-042 — Diagnostics compatibility deviation reaffirmed (version 1 + optional spin term)
- Date: 2026-10-24. Status: confirmed by the owner's instruction; supersedes nothing (D-037 introduced it).
- The plan's "diagnostics v2" is deliberately NOT adopted: `version` stays 1 and `spinAngularMomentumKgM2PerS` is an optional additive key, because the frontend parser rejects other versions. Plan, traceability and API contract were updated to say so; frontend tests cover payloads with and without the key.

## D-043 — Stage 4a: application of outcomes, DQ-13 and the placeholders (branch `collision/stage-4a-application`; provisional)
- Date: 2026-10-24. Status: **provisional engineering decisions inside the approved plan** (the owner told the implementer to choose the safest documented option for routine choices); none is human-approved; revisit at CP-4b.
- Routing: a pair in which a body has no material resolves with the EXACT legacy merge (DQ-2); every other pair goes selector -> pure realiser -> whole-result validation -> atomic application; the legacy `merger` event is unchanged and the new `collision` event shares the event counter (`col-<n>` / `evt-<n>`).
- Three resolution tiers, never an unrecoverable error: (1) the model's outcome; (2) the labelled perfect-merge fallback (`model_failed_fallback`, fidelity `unsupported`); (3) a merge without rotation states (`spin_not_represented_fallback`): the angular momentum is booked in the existing ledger and reported unmodelled. Found by the grid: a slow, very grazing equal-mass impact would need a remnant spin above break-up, so tiers 1 and 2 are rejected by the energy check. Only if all three fail (non-finite input) the step is rolled back with `collision_unresolvable`.
- DQ-13 (super-critical remnant spin), provisional: with a single remnant and no debris the spin is kept and reported (`remnant_spin_supercritical`, option (a)); when a debris parcel exists the remnant spin is capped at the break-up spin sqrt(G M / R^3) and the excess angular momentum is attributed to the untracked debris population: booked in the ledger and reported `unmodelled` (warning `remnant_spin_capped_at_breakup`; a minimal form of option (b), because a tiny remnant forced to carry the whole budget has an absurd rotational energy S^2/2I).
- Debris placeholder until Stage 5 (DQ-6 choice (a) in spirit): ONE parcel per event, launched with relative speed 1.1 x the mutual escape speed (the practice of Chambers 2013 / Childs & Steffen 2022, called "somewhat arbitrary" there) along the downrange direction; remnant and parcel lie on a line through the COM so they carry no orbital angular momentum. Labelled `debris_launch_speed_placeholder`. The parcel's collision radius is that of a sphere of the bulk density; its energy accounting carries NO self-gravity (a dispersed population has none; crediting the compact-sphere binding energy invented energy).
- Hit-and-run (E-12, made concrete): the normal component of the relative velocity is removed (inelastic contact, tangential motion kept), the pair is separated along the normal by a factor kappa >= 1 + eps chosen so the projectile clears the target group, and the tangential speed is divided by kappa: momentum and angular momentum are exact, the removed kinetic energy is dissipated. The projectile is unchanged (its erosion, LS12 eqs. 46-54, is not modelled; warning `projectile_erosion_not_modelled`).
- Energy acceptance: `dissipated + placement artefact >= -1e-9 KE_com`, where the placement artefact is the potential-energy cost of keeping products apart (reported in the result as `placementShiftJ`).
- Budgets: a parcel is only created if the global parcel budget (32) and the body cap with the reserve of 8 allow it; otherwise the debris is returned to the largest remnant (`debris_returned_to_remnant`), mass conserved.
- New side table `_products` (representation, origin event, parcel descriptor) with the same persistence as materials; body JSON gains optional `representation`, `originEventId`, `debris` (omitted for ordinary bodies); `DebrisDescriptor.sizeDistribution` is null until Stage 5.
- Consequences: `outcome-v1` stays opt-in; all universes are `legacy-merge`; Stage 4b (default for new sandboxes) is NOT started and needs the CP-4b review of this evidence.

## D-044 — REBOUND 5.2.2 name-corruption defect found and worked around (branch `collision/stage-4a-application`)
- Date: 2026-10-24. Status: engineering fix, evidence-based; touches legacy code paths WITHOUT changing any physics or event.
- Finding: `Simulation.add(..., name=...)` leaves a dangling name string; after interleaved `remove()` / `add()` calls, particle names read as `None` or garbage bytes. Reproduced on plain REBOUND with no project code (first corruption after 203-754 operations in 5 of 5 seeds); no corruption in 20,000 randomised operations when the name is set through the particle's name setter. Identity in this codebase is the particle name, so the defect could silently break the existing add-body-after-merge workflow too.
- Fix: `backend.collisions.add_named_particle(sim, name, **fields)` (add, then set the name via the setter) is used by `add_body`, `load_bodies`, the step-restore path and the applier. The legacy-merge golden values are unchanged (tests/impact/test_deferred_equivalence.py passes unmodified).
- Alternatives: avoid remove+add (not possible for merges); reuse particle slots (does not cover add_body after a merge). Consequence: regression fuzz tests in `tests/impact/test_rebound_names.py`.

## D-045 — CP-4b: the owner accepts the Stage 4a implementation evidence; default mode switched for new sandboxes (branch `collision/stage-4b-default-mode`)
- Date: 2026-10-24. Status: **owner decision** (instruction in chat) on the Stage 4a *implementation evidence* only.
- What is accepted: the Stage 4a evidence for proceeding to Stage 4b, subject to the existing acceptance criteria and regression checks (conservation, legacy exactness, atomic application, tests as reported in D-043).
- What is NOT decided: this is **not a scientific sign-off**. CP-SCI-1 stays **provisional and unsigned**; UD-1/UD-2, the LS12 equation set, eq. 44/beta, the envelope threshold 0.5 and the validity envelope remain PROVISIONAL (D-038) and every outcome still carries the `provisional:CP-SCI-1` label. No reviewer has agreed to review; nothing is signed on anyone's behalf.
- Decision (implemented): `DEFAULT_SANDBOX_MODE = "outcome-v1"`. Every newly created **sandbox** universe, **including the startup `uni-default`**, gets `outcome-v1`. **Presets** (`create_preset_universe`) and **Orbit Lab** (baseline and modified runs) construct their engines with the explicit `LEGACY_MERGE_CONFIG` and stay `legacy-merge` until Stage 11, whatever the default is. The mode is fixed at creation; step, reset, snapshot restore and rollback never change it.
- Behaviour consequence: in a sandbox a pair in which a body has no material profile still resolves with the EXACT legacy merge and `merger` event (DQ-2), so plain sandbox bodies behave as before; pairs of bodies with materials produce `collision` events and records.
- Contract tests updated (not weakened): the two tests that pinned the legacy default now pin the new default and are accompanied by `tests/impact/test_mode_defaults.py`; the tests that exercise the legacy resolver itself (`_resolver`, the in-callback `MergeResolver`, golden values) construct their service with `LEGACY_MERGE_CONFIG`.
- Rollback: set `DEFAULT_SANDBOX_MODE` back to `"legacy-merge"` (one constant); no stored state depends on it.
- Still open for Stage 5 (CP-2): DQ-4, DQ-5, DQ-6 (see HANDOFF.md).

## D-046 — DQ-4: debris representation — massive gravitating parcels plus massless statistical visual samples (CP-2)
- Date: 2026-10-24. Status: **owner decision** (instruction in chat), with safeguards.
- Decision: small debris is represented by debris parcels = massive, gravitating, collision-eligible REBOUND bodies, plus frontend-only massless statistical visual samples (plan 3.9 B and C).
- Safeguards (binding): a parcel represents an AGGREGATE debris population, never a literal individual fragment, and is labelled `statistical` / `approximation`; mass and momentum accounting is exact (parcels are inside the conservation report); the approximation is documented in COLLISION_SCIENTIFIC_MODELS.md and the API contract; visual samples never contribute physical mass (they are not bodies, are not sent through the engine, and a boundary test asserts the backend never counts them).
- Not chosen: massless tracer particles (needs a vectorised chunk limit) and an analytic cloud without gravity.

## D-047 — DQ-5: body budget — `MAX_BODIES = 200` stays, shared by bodies, tracked fragments and parcels (CP-2)
- Date: 2026-10-24. Status: **owner decision** (instruction in chat), with safeguards.
- Decision: keep `MAX_BODIES = 200`, shared by physical bodies, tracked fragments and parcels, with the existing reserve (`reserveForUser = 8`) and per-event / total budgets of CollisionConfig.
- Safeguard (binding): the cap NEVER justifies silently dropping represented mass or momentum. When the budget is exceeded the debris is aggregated in a defined, conservation-aware order: (1) fewer or heavier tracked fragments (the untracked tail mass moves to the parcels); (2) fewer parcels (the remainder is merged into the parcels of the same event, mass-weighted, momentum-conserving); (3) if no body can be created at all, the debris is accreted onto the largest remnant (`debris_returned_to_remnant`), momentum conserved. Every step is reported in the mass ledger and warnings, and is tested at and beyond the cap.

## D-048 — DQ-6 (refined): ejection speed, cratering and the tracked-fragment threshold (CP-2)
- Date: 2026-10-24. Status: **owner decision**: modelling direction approved, acceptance criteria refined as below. The numerical values stay PROVISIONAL.
- (1) Disruption ejecta use an escape-speed-scaled ejection. The multiplier range 1.05-1.1 (Chambers 2013 and Childs & Steffen 2022 practice, which they themselves call "somewhat arbitrary" and "likely an underestimate") is a **provisional engineering parameter, not a universal constant**: it is registered in the provisional registry (`DQ6-ejection-factor`), carried in every result's warnings (`provisional:CP-SCI-1`, `ejection_speed_provisional`) and must be re-derived or replaced before it is presented as anything but a placeholder. Its source and applicability (planetary-scale protoplanet collisions; applied here to every disruption outcome as an approximation) are documented in COLLISION_SCIENTIFIC_MODELS.md; no source for other regimes exists in the repository. The primary papers have not been read verbatim by the implementer (only secondary text), which is recorded.
- (2) **Cratering stays `Unsupported` for every profile** unless the exact Housen & Holsapple 2011 reference, equations, parameters and regime are documented and satisfy the scientific specification. The repository has no verified HH11 constants (`HH11-cratering-form` is `unverified`), so no distribution is implemented and none is invented to complete Stage 5. Consequence: cratering-class impacts keep their documented fallback; Stage 5 delivers disruption/erosion/accretion fragmentation only.
- (3) Tracked fragments use a **body-budget-aware threshold**: a fragment is tracked when its mass is at least `m_track = max(trackedFragmentMinMassFraction x M_tot, mass implied by the free budget)`; the default config fraction stays unset (no invented number): the threshold is derived from the per-event and global budgets and the reserve. **Untracked debris policy:** the untracked mass is realised in parcels with the same power law (`statistical`); if parcels cannot be created it goes to the largest remnant (D-047). Full accounting: the mass ledger (`remnants`, `fragments`, `parcels`, `returnedToRemnant`), the momentum closure and the conservation report always close; nothing is silently discarded.
- The fragment mass distribution is the LS12 power law with beta = 2.85, still `unverified` in the registry (D-038); fragments are never equal-mass with identical motion.

## D-049 — Stage 5 implementation choices inside D-046..D-048 (branch `collision/stage-5-fragments`; provisional)
- Date: 2026-10-24. Status: **provisional engineering decisions** inside the owner's approved direction; none is a scientific sign-off (CP-SCI-1 unsigned).
- Fragments are bodies with `representation: "fragment"`, ids `frag-<seq>-<k>`; parcels keep `debris-<seq>-<k>` and now carry a power-law `sizeDistribution`. Budgets: parcels first (they hold the mass nothing else can), then tracked fragments, within per-event, global and `MAX_BODIES - reserveForUser` limits (D-047).
- Momentum closure by one uniform shift of all bodies (not on the largest remnant alone): a deliberate deviation from plan 3.9, because a very light remnant would otherwise receive an unbounded velocity (found by the engine grid: super-catastrophic disruption). Reported as `momentumClosureRecoilMPerS`; documented in COLLISION_SCIENTIFIC_MODELS.md 4.7a.
- Placement must leave every pair unbound at its start (found by the engine grid: neighbouring massive parcels re-collided within the step).
- Hit-and-run debris stays on the Stage 4a single-parcel path (limitation, documented). Cratering stays Unsupported (D-048 (2)).
- Test change: `run_and_check_conservation` used `max(|L|, 1)` as the angular-momentum reference, which is meaningless for a head-on pair (L = 0, ring rounding of a few 1e14 kg m^2/s against 1e34 scale); the reference is now max(|L|, p x pair size), the same quantity the engine's report uses. Tolerance (1e-8) unchanged.
- The replay test now replays from a snapshot (ids are never reused, so names differ) and a separate test states what a fresh universe guarantees.

## D-050 — Stage 6: impact sites and the surface disturbance front; wave speeds are static unless sourced (branch `collision/stage-6-damage`; provisional)
- Date: 2026-10-24. Status: **owner instruction** (use the static-site fallback wherever a profile lacks a verified, applicable wave speed; do not block the stage; do not invent or silently substitute a speed) plus **provisional engineering choices** inside it. Not a scientific sign-off.
- Per-profile status (all five shipped profiles): **static fallback**. No profile carries `waveSpeedMPerS`: the repository has no source for it, the primary geophysics references were not read, and a body-wide effective speed for a layered planet is itself an approximation that needs a documented reference per profile. Nothing was borrowed from another profile or from memory. A profile becomes **propagation supported** only when it carries a finite positive wave speed AND a provenance entry for it with basis `measured` or `literature` whose value equals the number; `damage.propagation_support` decides and states the reason; the registry already refuses numbers without provenance. Invalid, missing or engineering-only data are static, never repaired.
- Sites: body-local unit direction (stable under rotation), contact time, energy = pair kinetic energy in the COM frame, damage footprint = the other body's radius (geometric scale), power-law falloff with exponent 1 (`DMG-falloff-exponent`, placeholder), ejecta cone = the hemisphere (half angle 90 deg: no directional claim). **Crater radius and depth are 0 and labelled unmodelled** (`site_crater_size_unmodelled`): cratering is Unsupported (D-048 (2)). Every site carries `propagation_disabled_no_wave_speed` unless supported.
- Where sites exist: bodies whose identity survives the event and whose profile is not gas (target for merge/accretion/erosion, both bodies for hit-and-run); disruption supersedes sites (L-SP-GLOBAL); material-less pairs never get one (DQ-2). At most 64 per body; beyond that the two lowest-energy sites merge into a labelled aggregate (`agg-*`, static).
- Propagation (supported profiles only): front angle c (t - t_site) / R, arrival at the antipode pi R / c, a dimensionless relative geometric spreading factor sqrt(sin_reg(D_ref)/sin_reg(D)) with focusing near pi, regularised with a provisional 0.05 rad width (`PROP-regularisation`). Attenuation is not modelled (no attenuation length in the profiles). It is labelled an approximation, never a shock, and states nothing about absolute damage, mass loss or forces.
- State: sites are a side table `_sites` (body id -> tuple of ImpactSite) with the same persistence as materials and products (capture, rollback, snapshot, restore, reset, derive, deletion; digest only when non-empty, so existing digests are unchanged).
- API: `GET /api/v1/universes/{uid}/bodies/{id}/surface[?atTimeS=]` and a top-level `propagation` map in `GET /api/v1/materials` (additive). Frontend is unchanged (Stage 9).
- The 90 deg cone, exponent 1, footprint rule and 0.05 rad width are placeholders without sources and are registered as provisional.

## D-051 — DQ-10 (a) accepted; Stage 7 debris lifecycle (branch `collision/stage-7-lifecycle`)
- Date: 2026-10-25. Status: **owner decision** for DQ-10 (instruction in chat); the rest are **provisional engineering decisions** inside the plan. Not a scientific sign-off; CP-SCI-1 stays unsigned.
- **DQ-10 (a):** when `maxResolutionsPerStep` (default 64) is reached, the step is SHORTENED: it ends at the current simulation time, is committed, `advancedS < dtS`, and the response carries `warnings: ["collision_budget_reached"]` (key present only when non-empty). The count is per step. The check runs after a detection pass, so contacts REBOUND has already reported are always resolved (never left overlapping): a pass may take the count past the budget. `advancedS` is therefore no longer "== dtS up to rounding" (API_CONTRACT.md updated). Anything still touching is detected at the start of the next step.
- **Lineage (SEC-ID):** a contact in which a body was created by an earlier event (fragment, parcel, remnant) is a child event: `parentEventId` = the creating event (if both were created by events, the higher generation, then the later one), `generation` = parent + 1, `rootEventId` = the parent's root. Ordinary pairs are generation 0 roots. Records and the legacy `merger` path carry the same lineage in the record. A trimmed parent record counts as generation 0 of its own root.
- **Cascade limit (RA-3):** an event whose parent has generation >= `maxFragmentingGeneration` (default 2) resolves with non-fragmenting outcomes only: no tracked fragments (parcels only); outcomes that would fragment (disruption, erosion, hit-and-run) are replaced by the labelled perfect merge; warning `cascade_limit_reached`. `m_fragmenting_min` of the plan is not configured (the validity envelope already routes small bodies to the labelled fallback).
- **Classification (BE-1..4, BE-DYN):** computed from the present state with two-body Kepler energies, never by visual distance. `escaping`: positive specific energy relative to the barycentre of all other bodies; `bound_to_remnant`: negative energy relative to the largest remnant of the product's own event AND apocentre not beyond the remnant's Hill radius about the heavier dominant attractor (if none, the remnant dominates); else `orbiting_system`. Body JSON gains the optional `fragmentClass` (fragments and parcels only). The Hill-radius boundary is an engineering criterion (provisional).
- **Escape removal (LC):** the only way a product leaves the simulation besides a collision: `escaping` AND farther from the barycentre of all other bodies than `escapeRemovalRadiusFactor` (default 1000) x the system extent (largest distance of a non-product body from the non-product barycentre, at least the largest such radius). Its mass, momentum and angular momentum (orbital about the origin plus spin and booked spin) move to the escaped-material ledger, reported in diagnostics as the additive optional key `escaped` (`massKg`, `momentumKgMPerS`, `angularMomentumAboutOriginKgM2PerS`, `bodyCount`); totals including the ledger are conserved (mass 1e-15). No event is emitted for a removal (a UI event is left to Stages 8/9); energy carried away is not tracked. Only fragments and parcels can be removed, never user bodies or remnants. Diagnostics stay `version: 1`.
- **Reaccretion / aggregation:** a returning fragment or parcel is an ordinary contact (secondary impact). Parcels carry no material, so parcel contacts resolve with the exact legacy merge (momentum-conserving aggregation, `merger` event, DQ-2); fragments have the target's material and go through the full pipeline.
- **Integrator finding:** with the GLOBAL step criterion a remnant + debris system took 1.5 s or 10-44 s per run depending on the seed (IAS15 steps collapsing to ~0.05 s with all physical timescales >= 2000 s; 3 of 10 and 8 of 12 runs). Debris is a two-timescale system like a moon, so `has_satellites` is true whenever a `frag-*` or `debris-*` body exists and PRS23 is used (12/12 runs 1.1-1.7 s). This extends D-030's rule and changes no legacy path (legacy universes never contain such bodies).
- **Scenario E:** run with Sun, Earth and Moon taken from the moons preset data in outcome-v1 (the preset itself stays legacy until Stage 11); structural and conservation assertions only; the Moon is not claimed to be hit.

## D-052 — Stage 8: collision records API, inspector and deterministic dry-run replay (branch `collision/stage-8-records`)
- Date: 2026-10-25. Status: **owner instruction** to proceed (CP-SCI-1 stays unsigned) plus **provisional engineering decisions**. No scientific sign-off.
- **Routes (read-only, additive):** `GET /api/v1/universes/{uid}/collisions` (summaries, oldest first, `limit` 1-200, `offset`, filters `rootEventId`, `parentEventId`), `GET .../collisions/{eventId}` (the full record = every item of spec 10.2, lineage `childEventIds`, the present state of the products incl. `fragmentClass`, the escaped ledger, a note that the science is provisional), `POST .../collisions/{eventId}/replay` (dry run). A legacy `merger` event id (`evt-<n>`) finds the record of the same physical event. Unknown or dropped records: 404 `collision_record_not_found` naming the retention bound (1000). Deviation from plan 3.11: records past the bound are dropped whole, not kept as summaries with `detailDropped` (the flag exists and is always false; the events list keeps the summary).
- **Replay = recompute and compare digests, never mutate.** It checks the input digest, the content-addressed seed, the selection (skipped, with the reason, when an engine fallback or cascade limit replaced the model's choice), and re-runs `realise` on the recorded spec with the recorded live-state parameters, comparing the result digest and the conservation report. A mismatch lists the differing top-level result fields. Same-platform replay is expected to be bitwise identical; cross-platform tolerances (plan 9.5) are NOT applied here (they are Stage 10).
- **Recorded replay parameters:** the body budget, the parcel permission and the spin tier are live-state inputs of `realise` that are not in the frozen impact, so they are stored in the result's `fieldsExtra` (`replayParcelAllowed`, `replayRepresentSpin`, `replayBudgetFragments`, `replayBudgetParcels`, `replayMinMassFraction`). This changes every result digest relative to Stage 7 (the digest covers `fieldsExtra`); no stored data depends on the old digests.
- **Inspector (frontend):** read-only panel opened from a collision event ("Inspect record"). Every text is built from API fields (`sim/collision/describe.ts`): the reasons are the backend's `regimeReasons`; a notice is shown whenever any quantity is not `computed`/`model`; fidelity labels carry their meaning; the provisional note is shown. Replay results state "Nothing was changed". It never derives an outcome.
- **Not done (Stage 9 / 10):** the visual event description (`VisualEventDescription`), effects, timeline rendering; persistence of records beyond the in-process snapshots; cross-platform tolerance helper.

## D-053 — CP-3 APPROVED: the Stage 9 UI-0 canvas boundary extension
- Date: 2026-10-25. Status: **owner decision** (instruction in chat). This approves the specified boundary change; it is NOT a claim of browser-level visual validation (no Playwright, no WebGL inspection has been done), and it is not a scientific sign-off (CP-SCI-1 and CP-5 stay pending).
- Approved, and only this: (1) `UniverseCanvas` gains exactly two OPTIONAL inputs, `collisionEffects` and `surfaceMarks`, with conditional layers (absent or empty = the canvas renders exactly as before); (2) `canvasBoundary.test.ts` pins the new prop list: the execution guide's "ONLY approved existing-test change"; (3) `CelestialBody.tsx` applies an orientation only when the body has one. `frontend/src/render/contract.ts` gains the types `CollisionEffectInput` and `SurfaceMarkInput` and still imports nothing.
- Preserved unrelated UI-0 constraints: the contract imports nothing from the canvas or the app; history modules do not import canvas components; body materials stay renderer-owned; pure logic lives in `sim/*` (jsdom has no WebGL, so the 3D components are untested by design); the renderer reads only the `VisualEventDescription` and body states and derives no outcome.

## D-054 — DQ-11: remain in memory (OD-5 confirmed); versioned `CollisionState` serialisation only
- Date: 2026-10-25. Status: **owner decision** (instruction in chat): option (a).
- Confirms OD-5 / D-026: no persistence across restarts. Stage 10 implements a canonical, versioned (`schemaVersion: 1`) JSON serialisation of the `CollisionState` with round-trip tests, as the migration anchor for a possible future format, and adds NO disk save/load, storage path, dependency or persistence behaviour. A restart still clears every universe, records and replay included.

## D-055 — The Stage 8 `visual.py` gap: a guide/plan discrepancy that Stage 9 makes binding; resolved with the smallest backend generator
- Date: 2026-10-25. Status: resolution of a documentation discrepancy by the implementer, within the owner's instruction (investigate; implement only if needed to freeze the Stage 8 contract for Stage 9).
- Evidence compared: the execution guide's Stage 8 scope lists `visual.py` and "§4.9-4.10"; the plan's Stage 8 file list omits it. But plan 3.12 says "Backend publishes `VisualEventDescription` (section 4.10) built only from the validated, committed result"; 3.11 defines visual replay as "history seek + `VisualEventDescription` evaluated at the viewed time"; Stage 9's prerequisite is "stage 8 contract frozen (fixtures)" and the renderer "reads only VisualEventDescription + body states". The contract type has existed since Stage 0 and events carry `hasVisual`, which was always false. Nothing publishes a description, so Stage 9 would have no input.
- Verdict: **genuine required deliverable** (the plan's Stage 8 file list is incomplete; 3.12 and the Stage 9 prerequisite require it). The specification is not changed.
- Resolution: `backend/impact/visual.py` (pure) derives the description from a recorded, validated result only (never from the model's spec alone, never from a legacy merge, which has no result), plus `GET /api/v1/universes/{uid}/collisions/{eventId}/visual`, and `hasVisual` is true exactly for events whose record has a result. Phase durations of material-representing phases are NOT modelled (they start at the contact time and end at null, following body states); the wall-clock flash duration, the flash intensity and the cloud numbers are labelled visual/approximation constants without physical meaning. Documented in API_CONTRACT.md and the scientific notes.

## D-056 — Stage 9 implementation choices inside CP-3 (D-053) and DQ-12 (a); Stage 10 inside DQ-11 (a) (D-054)
- Date: 2026-10-25. Status: **provisional engineering decisions**; no scientific sign-off; no browser-level validation.
- **Flash clock (DQ-12 a):** per event, `ageWallS` of `lifetimeWallS`. It grows by the wall-clock delta ONLY while the display is advancing (simulation running, or a history replay); a pause of any length changes nothing; a seek to a time before the event resets it (the event then plays again as the view crosses it); a seek to a time after the event ends it (no flash); the material effects are unaffected. The renderer and the hook never send anything to the simulation.
- **Material effects** (cloud radius `r0 + v t` and a thinning opacity from the description; debris samples inside each parcel's sphere at its displayed position) are pure functions of the displayed simulation time and the body states. No duration of any material phase is invented (the description has none). Samples are deterministic per parcel id (FNV-1a + mulberry32) and carry no mass.
- **Budget (V-PERF):** at most 8 events drawn (newest first) and 20,000 samples, with 4 level-of-detail tiers by event count (4000 / 1500 / 400 / 0 samples per event); LOD changes only the sample count. These are display constants, not physical.
- **Orientation:** the backend quaternion (w, x, y, z) is converted to the scene frame (x, y, z) -> (x, z, -y) by conjugation with the -90 degree rotation about x, applied to the sphere and its marks only (atmosphere and rings are untouched), only when the body supplies a unit quaternion. History frames carry no orientation, so a body viewed in history is drawn unrotated. Surface marks are drawn as children of the oriented group at the body-local direction of the visual description's impact site (display size fixed at 0.05 rad; the crater size is not modelled).
- **Not done in Stage 9:** the e2e spec `e2e/collision-effects.spec.ts` and the manual WebGL alignment check with screenshots (no Playwright browsers and no WebGL inspection were available); the renderer components (`CollisionEffectsLayer`, `DebrisParticles`, `SurfaceMarks`, the orientation in `CelestialBody`) are untested by design (jsdom has no WebGL) and have never been run in a browser; effects exist for the live and history views but reaccretion / escape sequences (V-EVT-SEQ-7/8) are not drawn.
- **Stage 10:** `backend/impact/collision_state.py` defines `CollisionState` (schemaVersion 1) with a canonical JSON form; `SimulationService.collision_state()` builds it read-only. There is no loader, no disk behaviour, no endpoint (D-054). Cross-platform replay tolerance (1e-12 relative, plan 9.5) is documented but NOT implemented: replay equality stays same-platform bitwise (R-36).

## D-057 — Browser verification of Stage 9: what was run, what it shows, two defects found and fixed
- Date: 2026-10-25. Status: engineering record. It is NOT a scientific validation, NOT a GPU or cross-browser validation, and CP-SCI-1 / CP-5 stay pending.
- **Environment:** headless Chromium 153 (chrome-headless-shell, revision 1243) with --disable-gpu, i.e. software WebGL, driven by Playwright 1.64.1 against a STUBBED API; not a GPU run, not a headed browser, not Firefox/Safari, not the real backend. The installed Playwright (1.64.1) expects Chromium revision 1248; only revision 1243 is installed and nothing was downloaded. `playwright.config.ts` now accepts `PW_CHROMIUM_PATH` to use an already installed Chromium (otherwise unchanged); without it every browser spec fails with "Executable doesn't exist" (the earlier report "browsers missing" was this version mismatch).
- **Spec:** `frontend/e2e/collision-effects.spec.ts` (it did not exist before; it was a documented Stage 9 deliverable I had not written). 7 tests: WebGL context available and the scene mounts without page or console errors; the effect is drawn, labelled as visual, with the same sample count after a reload; a paused display keeps the flash's remaining life for longer than its whole life, playing runs it out, pausing freezes it; a history seek (before the event: nothing; at the event: a fresh flash; past it: no flash, material samples stay); empty and error states (no events; a missing description = a 404 draws nothing and breaks nothing); the inspector opens, shows the provisional caveat and replays; a pixel-centroid alignment check (orange mark on a blue body, identity orientation vs +45 degrees about the simulation z axis: the mark moved right by 0.55-0.85 of the disc radius, as the frame mapping predicts). Screenshots: `context/evidence/stage9-webgl/mark-identity.png`, `context/evidence/stage9-webgl/mark-eighth-turn.png`. The 3 existing specs (events-and-recovery, moons-sizes, rendering-profile) also pass with the changed canvas.
- **Defects the browser found (not visible to any unit test), fixed:** (1) surface marks were never visible: `lookAt` takes WORLD coordinates but the mark sits in a scaled body group, so the disc faced inward and was culled; it now uses a body-local quaternion; the mark is also lifted 1.2 % of the radius with a polygon offset against z-fighting. (2) the effect label (an HTML overlay at the impact point) intercepted clicks on the body; it now has `pointerEvents="none"`. Also: the e2e stub needed a `revision` in the state before the app fetches history (a test-fixture matter).
- **Test hooks added:** the effect label carries `data-event-id`, `data-flash-remaining`, `data-particles` and `data-cloud-radius-m`, mirroring the effect input, so a browser test can read what was drawn. They change nothing.
- **Not verified:** time scale / overlapping events / the 8-event and 20,000-sample caps in a browser; frame pacing with effects (only the existing 64-body profile ran); GPU rendering; the real backend end to end (the API was stubbed); the debris sample positions on screen (only their count is read; their determinism is unit-tested); the cloud and flash meshes' appearance beyond "no runtime error".

## D-058 — DQ-3 (a): annotate the Solar System and moons presets with sourced material profiles (Stage 11), with safeguards; reviewer prerequisite NOT satisfied
- Date: 2026-10-25. Status: **owner decision** (instruction in chat). Option (a). Stage 11's implementation gate is **closed**: DQ-3 (a) requires a named reviewer; Vaibhav has not confirmed and no alternative is confirmed. No reviewer is named or invented here, and the prerequisite is NOT marked satisfied.
- Safeguards (binding): (1) every material property has a traceable source, units, assumptions and applicability to the body; no density, composition, structure class or moment of inertia is invented to complete a profile; (2) where a required property cannot be sourced reliably the profile stays INCOMPLETE and explicitly UNSUPPORTED for the models that need it, with no guessed substitute; (3) Experiment 01 and the trajectory validation stay bit-identical, verified with the specified regression tests (materials do not affect gravity); (4) CP-SCI-1 stays unsigned and all provisional labels stay: sourced material inputs do not validate the collision-outcome models; (5) this record, the traceability matrix, the risk register, the task board and HANDOFF.md are kept accurate.
- Allowed now: safe, non-destructive source inventory and preparation: `context/STAGE11_SOURCE_INVENTORY.md` (what the repository holds per body, what is missing, what the reviewer/owner must supply, the acceptance tests to write when the gate opens). Not allowed until a qualified reviewer is actually named: any change to `backend/presets/*`, the preset loader, preset/Orbit Lab modes, or the validation baselines.
- Consequence if no reviewer is named: Stage 11 stays blocked; Stage 12 follows Stage 11 or a recorded skip (owner decision) and cannot be marked complete before its acceptance criteria and the CP-5 human sign-off.

## D-059 — GOVERNANCE CHANGE: proceed on provisional science; CP-SCI-1 and CP-5 waived for continued development only
- Date: 2026-10-25. Status: **owner decision** (instruction in chat). Supersedes the gating parts of D-033, D-038 and D-058 that made Stage 11 and Stage 12 wait for a named human reviewer.
- Decision: the owner authorises completing the remaining stages (11 and 12) **without waiting for external scientific review**, on the provisional assumption that the current scientific calculations and models are acceptable for continued development, based on the evidence and tests already available.
- **Two statuses that must never be conflated.** (1) *Owner-accepted for continued development* = the owner permits work to proceed on the provisional models; this is a project-governance act. (2) *Independently scientifically validated* = a qualified human reviewed the equations, constants and claims; this has **NOT** happened. CP-SCI-1 and CP-5 are **waived only to the extent of this record** (stages may proceed and be committed locally). They are **not signed**: there is no reviewer, no signature, no scientific approval. Documents must say "owner-accepted, not independently validated".
- What stays unchanged and visible: every `provisional:CP-SCI-1` label and the registry `backend/impact/models/provisional.py`; UD-1 and UD-2; the unsourced engineering parameters; unsupported models (cratering size, wave speeds, LS12 for planets); the review package for Vaibhav remains available for a later real review. All software safety, conservation, compatibility and test requirements stay. "Tests pass" is still software correctness, not scientific validation.
- Stage 11 under this decision: only material properties that a **fetched, citable source** supports are recorded (D-058 safeguards 1-2, 3, 5 remain binding). A body lacking required evidence keeps an incomplete profile marked unsupported for the models that need the missing value. No reviewer is named or invented. Trajectory baselines are captured first and must remain bit-identical.
- Stage 12 under this decision: scenarios, performance checks, regression tests and the Definition-of-Done audit are executed; each unmet criterion is reported as unmet. The CP-5 row reads "WAIVED by owner governance change D-059 (no human sign-off)", never "signed".
- Not authorised by this record: pushing, merging, deploying, destructive git, new dependencies, hydrodynamics, claims of scientific validation, invented citations or measurements.

## D-060 — Stage 11: sourced material annotations of the presets (branch `collision/stage-11-12`)
- Date: 2026-10-25. Inside D-058 (safeguards) and D-059 (governance). **Owner-accepted for development, not independently validated.**
- Built: `backend/presets/data/body-materials.json` (cited values only), `_annotations()` in `backend/presets/loader.py` (rejects an annotation lacking value, units, basis, http(s) source, source label, retrieval date or applicability; rejects unknown quantities; moment of inertia must be in (0, 0.4]); `LoadedPreset.material_annotations` (body id -> properties + computed `unsupported` list). Tests: `tests/validation/test_stage11_trajectory_baseline.py` (digests captured BEFORE the change, still identical after), `tests/validation/test_preset_material_annotations.py`.
- Sourced values (NASA NSSDCA fact-sheet pages, row 'Moment of inertia (I/MR2)', retrieved 2026-10-25 through a web-fetch sub-agent, not re-read by a human): Mercury 0.35, Venus 0.337, Earth 0.3308, Moon 0.394, Mars 0.366, Jupiter 0.254, Saturn 0.210, Uranus 0.225. Neptune's page has no such row. Sun and Io, Europa, Ganymede, Callisto, Titan, Rhea, Iapetus, Dione, Tethys: no moment-of-inertia source was fetched (the JPL SSD satellite page lists GM, radius and density only), so they stay unsupported. The pages state no uncertainty; none is recorded. Mean density is computed from the preset's own GM and radius (basis derived).
- NOT sourced for any body, so UNSUPPORTED for the models that need them: composition/layers, structure class (DQ-7 (a)), LS12 c* and mu_bar, wave speed, cratering constants. No generic registry profile was assigned to any named body (R-41).
- Design choice: annotations are descriptive and are NOT attached to the engine side tables, so presets and Orbit Lab stay `legacy-merge` and spin states are not created (D-033, D-045). Wiring them into collisions would need a structure class and LS12 applicability that no source supplies.
- Evidence: trajectory digests of both presets (20 steps of 5 d, exact float bytes) identical before and after; backend 1388 passed (1373 + 15 new); tests/validation 100 passed.

## D-061 — Stage 12: scenarios A-H, performance checks, Definition-of-Done audit (branch `collision/stage-11-12`)
- Date: 2026-10-25. Under D-059: CP-5 is WAIVED by the owner, not signed; no outcome is independently validated.
- Added `tests/impact/test_scenarios_e2e.py` (9 tests), `tests/impact/test_performance.py` (2), `context/STAGE12_DOD_AUDIT.md`. Results: backend 1399 passed; vitest 502; tsc clean; build OK; Playwright 14 passed (software WebGL, stubbed API).
- **Unmet criteria, reported honestly:** DOD-2 (matrix rows not all VERIFIED: 44 MISS, 14 open, 94 PART, many stale but not individually re-audited); frame pacing with 8 effects and 20,000 particles unmeasured; browser scenario G, GPU/other browsers/real backend not run; cross-platform replay tolerance not implemented. Stage 12 is therefore NOT marked done; it is `[-]` with these items open.

## D-062 — Traceability re-audit (Stage 12 follow-up)
- Date: 2026-10-25. Under D-059. All 135 MISS/open/PART rows were re-checked against existing tests and documents. 59 became VERIFIED (software, provisional science), 75 stay PART with their gaps stated, 1 is WAIVED (OD33-REVIEW), none stays MISS. DOD-2 stays UNMET (75 PART rows in the matrix). Details: `context/STAGE12_DOD_AUDIT.md`, `COLLISION_REQUIREMENT_TRACEABILITY.md`.

## D-063 — Integration on current `main`; contact state at the contact time; detection criterion on internal steps
- Date: 2026-10-25. Branch `integration/main-plus-collision-engine` (base `origin/main` 4ae90a2). Author: Claude Opus 5.5. Not reviewed; under D-059 (owner-accepted, not independently validated).
- **Integration:** `integration/collision-engine` merged into `origin/main` 4ae90a2 (merge `6902d35`). Three textual conflicts (canvas files) resolved by keeping both sides. The Stage 2/11 moons-preset bit-identity baselines were re-captured because `main` changed that preset's DATA; pure `origin/main` code (via `git archive`) and the merged code give identical digests for both presets, so the collision engine still changes no preset dynamics.
- **Defect confirmed (reported event "Earth merged into Earth, 1.14e4 m/s"):** REBOUND `line` detection reports a pair at the END of the internal IAS15 step, after the overlap began. The impact state rewound positions linearly but kept detection-time velocities, so speed, Q_R and KE referred to a later time than the positions. Reproduced with two Earths from rest: +0.09 % to +1.3 % in speed (+0.2 % to +2.7 % KE) depending on the step grid, and not convergent in dt.
- **Fix:** `backend/impact/contact.py` integrates a copy of the whole system (collisions off) back from detection and root-finds the first time the integrated path reaches R_t + R_p (bracket over the last internal step, then safeguarded Newton). `capture_impact` takes the relative state from it and the pair's centre of mass from the live detection state, which keeps momentum continuous. Two-Earth check: contact speed matches the analytic value to 1e-12 relative (vs 1.8e-3 before). New optional fields: `contactStateMethod` ("integrated"/"linear_rewind"), `detectionRelativeSpeedMPerS`, `contactSeparationResidualRel`. If refinement is unavailable, the old linear rewind is used and the record carries the warning `contact_state_linear_rewind`. The live simulation is never rewound.
- **Legacy unchanged:** the `merger` event and body state of material-unspecified pairs (and of mode legacy-merge) are bit-identical; only the outcome-v1 RECORD of such a pair now reports the integrated contact state next to the detection speed.
- **Chunk criterion:** `chunkCriterionSatisfied: false` came from the MAX_CHUNKS_PER_STEP floor making the CHUNK longer than the curvature limit at large Sim Speed. `line` detection sweeps each INTERNAL step, and those were far below the limit (37.7 s vs ~455 s). The criterion is now judged on the longest internal step (heartbeat). `last_detection` gains `chunksAboveLimit` (the old measure); `degradedChunks` counts only chunks whose internal steps exceeded the limit. Missed grazing contacts within a genuinely degraded chunk remain possible and are still flagged.
- Not done: convergence studies for grazing, near-miss, high-speed and multi-body cases; material picker in the UI; collision-mode display.

## D-064 — Solar System reference orbits, outer-body web and main-belt sample: display only, sourced from JPL
- Date: 2026-10-25. Branch `feature/solar-system-viz` (base `main` 72b1525). Author: Claude Opus 5.5. Not reviewed. Frontend display only: no backend code, preset data or simulated body changes.
- **What is drawn (Solar System presets only, while the Sun exists):** (1) each planet's J2000.0 heliocentric osculating Kepler ellipse, drawn only while that planet's body exists; (2) the J2000.0 ellipses of Pluto (system barycentre, Horizons 9), Haumea, Makemake, Quaoar, Orcus, Chiron, 523727 (2014 NW65) and 532037 Chiminigagua (2013 FY27), each with a labelled marker; (3) 10,000 numbered main-belt asteroids as one GPU point cloud. Orbit colours: Neptune blue, Uranus teal, Saturn muted brown, Pluto orange, a grey web for the other outer bodies; a planet's recorded path takes its guide colour.
- **Data (all committed, the app never uses the network):** Horizons GEOMETRIC osculating elements at JD 2451545.0 TDB, centre 500@10 (Sun), REF_PLANE=ECLIPTIC, REF_SYSTEM=ICRF, AU-D; SBDB Query API (`sb-class=MBA`, numbered, number order, limit 10000), elements at the database epoch (JD 2461200.5), 4 significant digits as served. Raw responses and SHA-256: `backend/presets/sources/reference-orbits/`; script `scripts/presets/fetch_reference_orbits.py`; derived data `frontend/src/data/referenceOrbits.json`, `mainBelt.json`.
- **Validation:** `tests/validation/test_reference_orbits.py` re-parses the archives to the committed values, checks the hashes, and checks that each planet's Horizons elements reproduce the preset's own J2000 heliocentric position and velocity to < 1e-9 relative (pins frame, epoch and orientation). `keplerOrbit.test.ts` repeats the position check in the frontend code path.
- **Not physics, and labelled so in the UI:** none of these objects is simulated or affects the simulation. Guides are J2000 osculating ellipses, not ephemerides; the simulated planets drift from them as the integration runs (that drift is real). Outer-body markers and belt asteroids move by two-body propagation from their element epoch with the displayed simulation time (t = 0 s is J2000.0); perturbations are ignored, so their positions are illustrative (the belt is propagated ~26 years back from its 2026 elements to J2000). The belt sample is the first 10,000 numbered MBAs, biased towards large, early-discovered asteroids; it is not a complete or density-calibrated population.
- **Camera:** these presets open on a tilted overview (52 degrees above the ecliptic, 105 au away) instead of the generic default; narrow windows pull back at most 2.5x. Pan, rotate, zoom, focus, selection and reset are unchanged; guides, labels and points have no pointer handlers, so they are never ray-cast.
- Not done: guides for other presets or user-created universes; Jupiter trojans, Hildas, Kuiper-belt population; selectable outer bodies (they are not bodies).

## D-065 — Finding (not a decision): presets were moved to `outcome-v1` with default materials without a record; CI red since PR #23
- Date: 2026-10-26 (consolidation). Author: Claude Sonnet 5.5. **Recorded as found; the owner has not decided.**
- `8396fbd` (an auto-snapshot "WIP" commit folded into the UI redesign, PR #23, `4f862a1`) changed `create_preset_universe` to build a sandbox-mode engine and to attach `default_material(bodyType)` to every preset body. This contradicts D-045 and D-060 (presets stay `legacy-merge`; annotations do not touch engine bodies) and five tests; `main`'s Backend CI job has failed since. Trajectory baselines still pass.
- Options and acceptance: `docs/ROADMAP.md` task 1. Until decided, treat preset collision behaviour as `outcome-v1`-with-default-materials in code and `legacy-merge` in documents/tests.
- Related undocumented changes on `main` since D-064, now acknowledged: play-loop lookahead of 3 steps (`9e5f5e3`), Ring World intruder reactions (`6ab28ab`, visual only), create-body material selector (`717dc6b`), engine errors fall back to merging with a warning (`c779415`), "orbit the star" velocity helper (`8f2dcd6`).

## D-066 — Repository consolidation, 2026-10-26
- `main` is the single canonical branch. Unique unmerged work was never deleted: archived by tag (`archive/*`) or kept as a branch (`wip/frontend-motion-uncommitted`, `animations`). Fully merged feature branches and superseded branches (content on `main` by another path) were removed after tagging.
- Docs: `docs/ENGINEERING_STATUS.md` is the authoritative status; `docs/ARCHITECTURE.md` the current overview; `docs/ROADMAP.md` the plan. `context/DECISIONS.md` stays the only decision log (no `docs/DECISIONS.md`, to avoid two logs). `context/STATUS.md`, `HANDOFF.md` and `ARCHITECTURE.md` remain as historical detail with banners.
- No test, tolerance or scientific model was changed. Two tests unique to superseded `8cf6ad6` were recovered.

## D-067 — Presets restored to `legacy-merge`; Python dependencies pinned (2026-10-26)
- Resolves D-065. D-045 ("Presets and Orbit Lab construct their engines with the explicit `LEGACY_MERGE_CONFIG` and stay `legacy-merge` until Stage 11") and D-060 ("annotations are NOT attached to the engine side tables, so presets and Orbit Lab stay `legacy-merge`") are the standing owner decisions; no later decision changes them. The backend hunks of `8396fbd` were reversed (`b052592`): five tests pass unedited; trajectory digests unchanged. Wiring materials into presets remains a future, explicitly decided step (needs a structure class and LS12 applicability per D-060). The frontend material selector for user-created sandbox bodies is unaffected.
- Dependencies: `backend/requirements.txt` uses bounded ranges; `backend/constraints.txt` records the exact CI-resolved versions; CI installs with `-c`. Supported interpreter: Python 3.11. Verified in a fresh virtualenv: 1422 backend tests passed.

## D-068 — Smooth motion: backend look-ahead produces, a motion buffer draws (2026-10-26, branch `motion/integration`)
- **Found:** three overlapping efforts. (1) `main` had the Play-loop look-ahead (`9e5f5e3`): up to 3 steps computed ahead, released at a steady tick; the screen still jumped at each release. (2) `wip/frontend-motion-uncommitted`: a `MotionBuffer` that interpolates between authoritative states per animation frame (Hermite / Kepler, hierarchical hosts, collision cuts), with 38 tests, but written against the pre-look-ahead hook and bundling an unrelated step-budget limiter. (3) `animations`: orbit-trail smoothing, galaxy backdrop and labels - graphics of the recorded trail, not playback motion.
- **Decision:** keep (1) as the only producer and add (2)'s interpolation as the only drawing path; they do not overlap (one decides when states arrive, the other what the eye sees between arrivals). Not taken: the step-budget limiter (separate concern, would change request sizes) and the `animations` work (kept on its branch). The buffer is told the release cadence (`intervalS`) instead of using its padded estimate, which exists for backend-paced arrivals and would let the display trail further behind with a steady release.
- **Invalidation rules:** see `docs/ARCHITECTURE.md`. New relative to both sources: a generation counter discards look-ahead steps fetched before a mutation (on `main` a body deleted during Play could reappear from a buffered step; fixed and covered by a test that fails without the counter), and the buffer bounds itself (`MAX_BUFFERED_STATES`) when nothing samples it.
- **Unchanged:** API contracts, backend, physics, collision semantics, the history view, step sizes.
- **Not verified:** how it looks (no human or GPU check; Chromium here uses software WebGL). Behaviour is covered by unit/hook tests and a Playwright pacing spec.
- **Amendments after owner testing (2026-10-27), each found by measurement in real Chrome (instrumentation injected by request interception, no source edits):**
  1. *Trail endpoint sync.* The live orbit trail has a trail recorder (dense points along the displayed interpolation; the recorded history alone is a star polygon when a step is a large part of an orbit), drawn as a React-built recorded line plus a per-frame head. The recorded line is cut at the displayed segment's start and held in React state, so it was stale for 1+ frames after every segment change; the head started at the segment start, so in 28-30% of frames (22/67, 18/63, 19/73 at three speeds) a whole step of path between the drawn line and the head was not drawn (the orbit looked late and detached), and the head was sampled at a different `performance.now()` than the planet (head end vs planet up to 941 s / 2.8e7 m apart). Now the head starts at the drawn line's last point and carries the recorder points up to the segment start (`trailHead.ts`), and is built at the planet's frame time (`drawWallMs`): 0 s and 0 m endpoint error and 0 frames with a gap in the same measurement at four speed/throttle settings.
  2. *Pause.* The freeze is done by the click (`hold`, synchronously) at the last DRAWN frame's time, not by React's later effect cleanup; held (look-ahead, in-flight) steps are buffered with `hold: true` and never touch the displayed time, the clock readout or the pace; the buffer cap drops only segments behind the displayed time (dropping the displayed one made the planet jump forward after Pause in about 1 click in 10: 5/40, 4/40 and 1/40 failing clicks in the stress harness before, 0/160 after); the pause duration is not measured as an arrival gap (Resume crawled otherwise); `MAX_BACKLOG_STEPS` is 7 so Resume never cuts into the held backlog.
  3. *Maximum speed.* Trails are recorded and heads evaluated only for bodies whose trail is drawn, and only those bodies set the piece count: at the maximum step the cost per released state fell from 11 ms to 0.15 ms and per frame from 3.8-5.7 ms to 0.06 ms (12 bodies, one trail); the release pace is a minimum, so the buffer plans over the measured gap when states arrive slower.
  4. *First Play after creating a body.* A body created in the UI was not yet among the drawn trails when the create refresh restarted the trail recorder (its trajectory needs its history, which arrives later), so it had no trail; when it became wanted, the first released step started its trail at the step's END and the drawn line jumped from the history sample at t = 0 to that point (a 54 degree chord, 0.936 rad between consecutive drawn points, in 3 of 3 browser runs). The recorder now starts such a body at the segment's START (`trail.ts`): recorder start 0 and no chord in 3 of 3 runs at three speeds. A test that had pinned "a newly wanted body starts at the next state" encoded the defect and was corrected.
  5. *Pause on press.* After item 2 the picture froze exactly when the Pause handler ran, but the handler ran on `click`, i.e. on the RELEASE of the mouse button: with human-length presses (50-170 ms) the rendered planet kept moving after the press in 20 of 20 presses (measured on the rendered three.js objects after each render). Pause now acts on `pointerdown`; the click ending the press (which lands on the Play control that replaces Pause) is swallowed; keyboard activation still pauses on click: 0 of 90 presses moved afterwards.
  6. *Pause at the physical press (2026-10-28).* Item 5 was still measured from when the handler ran. Measured in headed Chrome with the GPU against the press's hardware timestamp (`event.timeStamp`) at the maximum speed: the browser dispatched the press 1-45 ms after it, behind the frame it was computing, and that frame (not on screen at the press) was the one frozen: the planet ended one frame further on than the user saw (7 of 12 presses, 1-6 orbits); a step released by the play-loop timer in that window moved the clock after the handler; the held look-ahead steps made the trail recorder drop the oldest points (the drawn ones), and the trail was redrawn 25-180 ms after the handler; a display stalled at the newest state moved its trail cut when a held state arrived; a recorded-line rebuild computed just before the press reached the screen after it. Fixed at the source of each: `SimulationBar` passes the event's timestamp; `MotionBuffer.hold(now, pressedAtMs)` freezes the last frame whose drawing FINISHED before the press (`frameDrawn`, called after each render; the last `FRAME_MEMORY` frames and their segments are kept), exposes `heldFrameWallMs`, and a hold while already held changes nothing; `pause()` takes back a release committed after the press (only Play-loop releases); a held push records trail points without trimming, and trimming never drops points the display may still draw; at a state's exact time the buffer stays in the segment ending there; `TrajectoryLayer` keeps the last few builds of the recorded line mounted and picks, per frame, the newest one (playing) or exactly the build the frozen frame showed, chosen once per pause (paused). Verified by pixel comparison of every frame drawn in the 2.5 s after the handler with the frame on screen at the press (starfield twinkle, a display-only clock effect, stopped for the measurement): 0 differing frames in 216 presses (normal speed 20, maximum 40, maximum at 4x CPU throttle 16, rapid Pause/Resume with 0-600 ms late step responses 140). Unavoidable: a frame the browser finished drawing after the press but before the handler can run is shown for one frame (up to ~100 ms on a loaded page) before the frozen frame replaces it.
  Source of truth for display time: `MotionBuffer` (see `docs/ARCHITECTURE.md`). Remaining: not seen on a GPU or by eye; a newly selected body's trail is dense only from the next release on (the older part is the recorded history).

## D-069 — Collision-engine repair phase after the 2026-10-28 audit (preserved on a checkpoint branch, not merged)
- Date: 2026-10-28. Author: Claude Opus 5.5, owner-requested repair session working from the audit in the same session. Not
  independently reviewed. Preserved on branch `checkpoint/collision-engine-repair-2026-10-28` (from `main` `df7c435`), NOT merged into
  `main`. Collision-engine development is PAUSED here by the owner: the items below are a documented milestone, not a completed or
  scientifically validated engine (see `docs/ENGINEERING_STATUS.md` §14).
- **H1 repaired.** The merge-only retry of D-065 / `c779415` left `_deferred = False` after a successful retry, so one failure turned a
  universe into a plain merger for good (also after reset) while `collision_config.mode` still said `outcome-v1`; and ANY step exception
  was retried as a collision failure. Now only an exception raised by contact detection/resolution (`_resolve_contacts`) is retried,
  the retry lasts one step, and the configured mode is restored afterwards. `tests/test_stall_resilience.py::
  test_a_valid_step_succeeds_after_a_transient_failure` had encoded the misclassification (a non-collision `_advance` failure expected to
  produce `collisions_merged_fallback`); it now expects the rollback in both modes. Tests: `tests/impact/test_engine_failure_policy.py`.
- **H2 — OWNER DECISION (2026-10-28): keep D-035, no mixing model.** A product keeps a material only when both colliding bodies have
  the same material reference; otherwise it has none (and therefore no rotation state: its angular momentum is booked and reported
  unmodelled). This is INTENTIONAL POLICY, not a pending repair; a mixing/composition model (plan 3.9 "layered stripping") remains
  unimplemented SCIENTIFIC functionality. The loss is never silent: `product_material_unspecified` is on the `collision` event and its
  record for every outcome-v1 path that loses it (remnant, fragments, parcels; the parcel descriptor's `materialProfileId` is null too),
  and on the STEP response when a legacy `merger` of two different materials loses it (mode `legacy-merge`, e.g. a user adds bodies
  with materials to a preset, and the H1 merge-only retry), because the `merger` event itself stays byte-exact (D-033). Hit-and-run
  loses nothing (each remnant keeps its own material; the debris is the target's). A later contact of a material-less product is the
  `material_unspecified` legacy merge, as D-033 DQ-2 requires. Consequence, stated: a system of mixed materials drops out of the outcome
  models after its first mixed impact. Tests: `tests/impact/test_product_materials.py`.
- **H3 repaired.** Parcels now carry a material under the same rule (their descriptor's `materialProfileId` follows it too: before it
  named the target's profile even for mixed events); the impact state records each body's representation; two parcels aggregate into
  one parcel (plan 3.9 explicit rule; descriptor mass follows the parcel, no rotation state, no impact site); a parcel-body contact goes
  through the ordinary pipeline (plan 3.10) with `debris_parcel_contact`; a parcel taking part in a contact is accounted for like a
  body in the energy partition (uniform sphere of its collision radius, before and after: approximation; excluding it made merges into a
  parcel appear to create energy and fail validation), and it never gets a rotation state. Effect: debris falling back on its same-material parent no longer strips the
  parent's material and spin. **Open:** whether rigid-body models (LS12, cratering) should apply to a statistical parcel at all; the
  plan routes it through the ordinary pipeline, and the warning says so. Tests: `tests/impact/test_product_materials.py`.
- **H4 — OWNER DECISION (2026-10-28): D-036 stands; NOT repaired, outstanding defect.** The legacy resolver still merges
  non-touching bodies when one detection pass reports three or more contacts (pinned by
  `test_legacy_resolver_merges_bodies_that_do_not_touch_in_a_ring_of_six`, golden values unchanged). It affects presets, Orbit Lab, any
  `legacy-merge` universe and the one-step merge-only retry of H1. `backend/collisions.py` is unchanged by D-069; the retry is pinned to
  give exactly the legacy-mode result and to restore the configured mode (`tests/impact/test_engine_failure_policy.py`).
- **M1 repaired.** The create-body form inferred a material from the display `bodyType` (stars as `gas-envelope-hhe`, ice giants as solid
  `water-ice`), against D-033 DQ-2 (a) and D-029. The default is now "Not specified" and sends no material; an explicit choice is sent as
  chosen. Test: `frontend/src/components/ui/createBodyMaterial.test.tsx`.
- **M3 repaired.** Degraded detection is in the step response (warning `collision_detection_degraded`, `detection` summary; absent
  otherwise), in both modes; the rest of a chunk after a resolution is judged (diagnostic only, integration unchanged). Frontend parses
  it; no UI notice is shown yet. Tests: `tests/impact/test_detection_visibility.py`, `frontend/src/api/parse.test.ts`.
- **M2 — OWNER DECISION (2026-10-28): deferred; renderer and motion buffer unchanged (CP-3 / D-053).** Confirmed discrepancy:
  `MotionBuffer` (D-068) draws bodies at a displayed time about one step interval BEHIND the newest state by design, while
  `useCollisionEffects` (`UniverseWorkspace.tsx`) is fed the newest state's time (`sim.simulationTimeS`) and positions. User-visible while
  playing: the flash and cloud start about one step before the drawn bodies touch; debris samples are drawn around each parcel's
  newest position, ahead of the parcel's own sphere; the cloud is centred on the fixed contact point and grows with that time without
  an end; on pause the bodies freeze at the last drawn frame and the effects at the newest state, so they stay apart. History view
  (no buffer) is consistent. Not fixable without the decision: `CollisionEffectInput` carries points and a cloud/flash state already
  evaluated at one time, so the layer cannot re-evaluate them per frame. Smallest future change (needs a CP-3 boundary amendment):
  give `CollisionEffectInput` the event time, the cloud's initial radius and speed, the flash lifetime and per-parcel sample offsets
  with parcel ids (all already in the `VisualEventDescription`), and let `CollisionEffectsLayer` evaluate them in `useFrame` at the
  buffer's displayed time with the canvas's `DisplayPositions` (no new time source, no new canvas prop; `canvasBoundary.test.ts`
  pins the contract type, so the amendment is visible). Decision needed: approve that input-shape change (or another) under CP-3.
- Scientific gaps unchanged and NOT addressed (no sourced model or constants): cratering/ejecta, propagation, iron/ice LS12 targets,
  projectile erosion, fragment rotation/composition, cross-platform replay tolerance, CP-SCI-1/CP-5. Science remains PROVISIONAL (D-059).

## D-070 — Space Mission Design: spacecraft are particles of the universe's own simulation; stop-on-contact (2026-11-15)

Context: second product pillar (Space Mission Design), built on `checkpoint/collision-engine-repair-2026-10-28` (`75abe67`). Reference:
`docs/SPACE_MISSION_DESIGN.md`.

- **One simulation.** A spacecraft is a REBOUND particle (`craft-<12 hex>`, `kind`/`bodyType` `spacecraft`) of the universe's
  `SimulationService`, integrated by IAS15 with everything else. Rejected: a separate propagator for spacecraft (two sources of truth,
  no interaction with step/reset/snapshot/history, and "planned" and "actual" could never be honestly compared).
- **Side table, not particle fields.** Propellant, engine, manoeuvre nodes, missions and the halt live in one `SpaceflightBook` of
  immutable records per universe, copied wherever the engine copies its other side tables (step capture, mutation checkpoint,
  snapshot, reset, digest). `SimulationService` gains them through `SpaceflightMixin` (`backend/spaceflight/engine.py`) so
  `simulation.py` grows by hooks only. `backend/spaceflight/` does not import `backend/impact/`.
- **Burns.** Impulsive: velocity jump + rocket-equation mass at an exact integration target. Finite: REBOUND `additional_forces` with
  the analytic mass `m0 − ṁ(t − t0)` at IAS15 sub-step times; ignition and cut-off are integration targets. Rejected: fixed
  sub-stepping of a burn (step-size dependent) and integrating mass as an extra variable (not needed for constant thrust).
- **IAS15 step criterion.** A universe holding a spacecraft uses PRS23 (as universes with moons already do, D-030): the default global
  criterion needs ~1e6 steps per simulated day with a low-orbit craft next to slow bodies (measured).
- **Planner.** Patched conics give only the first guess (and are labelled an estimate); the plan is found by shooting on a private copy
  of the universe's REBOUND simulation (1-D root find on the signed periapsis radius against departure time). Supported geometry is
  deliberately narrow (planet parking orbit → that planet's moon); everything else returns `unsupported` with the reason. Rejected:
  presenting a patched-conic or Lambert solution as the trajectory (it misses the Moon by thousands of km in the N-body simulation).
- **Missions are judged on the actual state** after every committed step (bound orbit, clear of the surface, apsides within tolerance,
  inside the SOI, sustained for one revolution). Plan-versus-simulation agreement is measured at each node against explicit tolerances
  (1 km, 1 m/s) and reported.
- **Collision policy of this phase: stop, report, keep a consistent state.** New collision mode `stop-on-contact` (third value of
  `CollisionMode`); any contact that involves a spacecraft stops the simulation **in every mode**. The system is put back to first
  contact with the existing `refine_contact`; a `contact` event and `halt` are published; steps are refused (409 `simulation_halted`)
  until reset, snapshot restore, or removal/edit of one of the pair. No collision physics was added or repaired; the outcome engine is
  untouched apart from the mode name.
- **RESOLVED by D-071 (owner decision, 2026-11-16): every universe stops on contact.** As first delivered it read: OWNER DECISION
  NEEDED, default collision mode of existing universes. Left unchanged on purpose: sandbox `outcome-v1`, existing
  presets and Orbit Lab `legacy-merge` (D-045, D-060, D-067 and their tests pin this, and the task forbids weakening existing tests).
  `stop-on-contact` is used by the new `earth-moon-j2000` preset and by universes created with `collisionMode: "stop-on-contact"`.
  Making it the default everywhere is a change of `SANDBOX_CONFIG`/the preset default plus deliberate updates of the tests that pin
  merges and outcomes.
- **Orbit reference plane** is the simulation's x-y plane (ecliptic in the presets); bodies have no spin axis, so planet-equatorial
  inclinations are not available. Stated in the UI and the docs.
- **Frontend.** No integrator in the browser (unchanged rule): conics are drawn from backend elements, flown paths from recorded
  positions, the planned path from the planner's samples; all body-relative. One new canvas prop (`spaceflight`), visible in
  `canvasBoundary.test.ts` (CP-3 amendment, additive).
- **Independent review before the PR.** A separate review pass over the backend diff reported 15 findings (9 reproduced): 13 fixed and 1 reduced,
  with regression tests (`tests/spaceflight/test_review_fixes.py`), 1 documented (PRS23 step collapse on exactly collinear head-on
  configurations, the price of the step criterion a low orbit needs). Summary in `docs/SPACE_MISSION_DESIGN.md` §8a.
- Verification and measured tolerances: `docs/SPACE_MISSION_DESIGN.md` §7; `tests/spaceflight/`,
  `tests/validation/test_spaceflight_validation.py`, `frontend/e2e/mission.real-backend.e2e.mjs`.

## D-071 — Owner decision: every collision stops the simulation; the PRS23 step collapse is fixed (2026-11-16)

Owner instruction after reviewing the D-070 handoff. Supersedes D-045 (sandbox `outcome-v1`), D-060 and D-067 (presets and Orbit
Lab `legacy-merge`) as far as the collision mode of a universe is concerned.

- **Policy.** Stop-on-contact is the collision behaviour of every universe the application creates: the startup sandbox, new
  sandboxes, all presets, Orbit Lab baseline and modified runs, derived engines. `CollisionConfig()` and `SimulationService()`
  default to it (`DEFAULT_MODE`, `SimulationService.DEFAULT_CONFIG`); `create_preset_universe`, `create_universe` and `orbit_lab`
  construct it; `collisionMode` in a request accepts only `"stop-on-contact"`. No particle fragmentation, debris, ejecta or
  collision aftermath exists on the active path.
- **The merge resolver and the collision-outcome engine are dormant, not deleted.** `backend/impact/`, `MergeResolver`, the
  collision-record routes, the collision inspector and effects in the frontend remain in the tree and unreachable: nothing the
  application does can select `legacy-merge` or `outcome-v1`. Reason for keeping them: the instruction was to remove them from the
  active collision path, deleting about 4,300 lines of engine and its 858 tests is a step
  the owner did not ask for, and a later collision phase can start from tested code. **Open for the owner:** delete them, or keep
  them.
- **Tests.** (a) 55 existing test functions (67 cases) that pin merging or collision outcomes through an engine created without a configuration carry
  the marker `dormant_collisions`: for them only, the engine default is `outcome-v1`, as when they were written
  (`tests/conftest.py`). Their assertions are unchanged. (b) The tests that pinned the old defaults are rewritten to pin the policy
  (`tests/impact/test_mode_defaults.py`, two tests of `test_contracts.py`, `test_snapshots.py`, `test_api_simulation.py`, the
  live-server journey, two spaceflight tests). (c) New `tests/test_collision_policy.py`: the active path against closed forms
  (Kepler and free-fall contact times to 1e-8 / 1e-9, fast and near-relativistic passes, grazing geometry, several pairs, a
  converging ring, no aftermath with materials and spin, presets, resolve and continue, the API). (d) The real-backend collision
  journey (`npm run e2e:collision`) now drives a contact stop through the UI.
- **H4 of D-069** (the legacy resolver could merge bodies that do not touch when three or more contacts were reported in one pass)
  can no longer occur in the application; it remains a defect of the dormant resolver.
- **PRS23 step collapse (the limitation recorded under D-070).** Root cause, from REBOUND `src/integrator_ias15.c`: the PRS23
  timescale of a particle, `tau^2 = 2|a|^2 / (|j|^2 + |a||s|)`, is the time left until a zero of that particle's acceleration, so the
  step shrinks geometrically towards the zero and never passes it. Reached on exactly collinear configurations (two bodies closing
  head-on along the line through a third; three masses on a line). Fix: `StepCollapseGuard` (`backend/collisions.py`) lets the
  GLOBAL criterion choose 32 steps once PRS23 has driven the step below 1e-3 of the fastest conceivable contact-crossing time (or
  64 ulp of the time variable), then PRS23 resumes. Every step is still chosen by a valid IAS15 error criterion; above the
  threshold nothing changes (existing golden-value tests pass unchanged; zero hand-overs on the reference lunar mission). Rejected:
  REBOUND's `min_dt` floor (it also gets the reproduction through, in 70 to 21,000 steps depending on the floor, but a floor is a
  step no error criterion asked for: one high enough to be efficient can bind in a legitimate fast close approach, one low enough
  to be safe crawls through the region where the acceleration is round-off noise); selecting GLOBAL for universes with a spacecraft (a million steps per simulated
  day); AARSETH85 as the standing criterion (it changes every existing trajectory at round-off level). The same guard also cures
  the stall of three masses at rest on a line that D-030 / `select_ias15` avoid by choosing GLOBAL. The planner's copies carry the
  guard and a budget stop. Tests: `tests/spaceflight/test_step_collapse.py`.
- **PR structure.** PR #27 is retargeted from `main` to `checkpoint/collision-engine-repair-2026-10-28`, so it contains the
  mission-design work only; the checkpoint's own content reaches `main` separately, when the owner decides.

## D-072 — Owner decision: real collision outcomes everywhere, assumed materials, universes saved to disk (2026-12-23)

Supersedes D-071 (stop on contact in every universe) and the material part (M1) of D-069. The step-collapse guard of D-071 stays.

- **Policy.** Every universe the application creates (sandbox, presets, Orbit Lab runs) resolves contacts with the outcome models
  (`outcome-v1`). A contact that involves a spacecraft still stops the simulation and fails its mission. A sandbox may ask for
  `stop-on-contact`; `legacy-merge` is reachable from code only.
- **Materials.** A body without a chosen material gets one assumed from its type (`assumed_material`); the create form names it.
- **Energy check.** The self-gravity of a merged remnant is computed as layers (denser body as core). With a uniform remnant, 17 of
  48 natural rock impacts on an Earth failed the energy check and were silently replaced by a plain merge; now none.
- **Budgets.** At most 8 fragments and 2 debris parcels per event, to keep a universe light after an impact.
- **Display.** A step reports the positions at each contact (`contactFrames`), so approach, touch and debris are shown in order.
  The burst is started by the displayed time, anchored to the struck body and labelled as a visual effect; it has no influence on the
  physics. The earlier, heavier effect layers were removed.
- **Persistence.** `backend/storage.py` saves universes, snapshots, missions and Orbit Lab runs every 3 s and at shutdown, by
  atomic rename, one file per universe. An unreadable file is set aside, never deleted. Files are read by a restricted unpickler.
- **numpy.** REBOUND tries `import numpy` at every particle access; where numpy is missing that cost 3.3 ms each time on Windows
  and mission design ran out of time. `backend/__init__.py` records the absence once.
- **Tests.** The marker `dormant_collisions` is now `plain_merges`: those tests pin the engine without assumed materials.
- **Orbit Lab view.** A run no longer shows the outer Solar System guides of D-064: they framed the scene so wide that the two compared
  orbits were a few pixels. This was the cause of the failing Experiment 01 journey (`npm run e2e`), which passes now.
- **Reconnect.** When the backend answers again, the page re-reads the universes, so the first Play after a restart works.
- **Not done.** Tidal deformation and craters (offered, not chosen). The outcome models remain provisional and unreviewed.

## D-073 — Missions between planets: surveyed as two-body arcs, designed and flown as N-body (2026-12-25)

Extends D-070, whose planner knew one geometry (a planet to its own moon).

- **Two models, each for what it is good at.** A launch-window survey is 3,456 Lambert arcs between N-body positions of the bodies (0.7 s with
  the integration). The chosen window is then designed by shooting with every body's gravity on a private copy. The survey is labelled a
  survey; a mission is judged on the simulated state only, as before.
- **Checked against a publication.** The survey reproduces five minimum launch energies of JPL Publication 82-43 to 0.074 %. Nothing was
  tuned to them.
- **Windows a flight can hold.** Near half a revolution the two-body cost is low but depends violently on the date. Such points are left out of
  the recommended windows by their sensitivity, and can still be asked for: the plan then says what they really cost.
- **Targets.** Three burn components against the two B-plane coordinates and the arrival time. A periapsis radius alone, the target of the
  lunar planner, leaves the approach plane and the date open.
- **Corrections are asked for, never automatic.** The user sees the miss first. A correction becomes part of the plan, so the flight is compared
  with what was last intended.
- **Planning budget** raised from 25 s to 60 s; typical Mars designs take 2 to 5 s.
- **Not done:** gravity assists, deep-space manoeuvres, more than one revolution, low thrust.

## D-074 — Spacecraft and manoeuvres by intent; vehicles with sources; what the picture may do (2026-12-25)

- **Orbit changes by goal.** Theory chooses the burns; flying them on a copy sets the numbers. The assistant uses the engine's own burn code,
  so the orbit it promises is the one the simulation gives. A proposal is drawn dashed, like a mission's.
- **Vehicles.** A figure enters the list only with its source, printed number and unit. A vehicle whose specific impulse is not stated is left
  out rather than guessed.
- **Performance comes from the backend** (`orbit-preview`), so that the interface holds no rocket equation.
- **Advancing to a time** runs the ordinary step queue in bounded steps: burns, collisions and missions on the way happen as in Play.
- **A pause freezes the picture; an arrival does not.** The display runs a step behind the committed state. Pause must stop what the eye sees.
  When an advance arrives or a contact stops the run, the picture runs on to that state, or it would show another moment than the clock.
- **The camera's near plane follows the displayed positions**, not the committed ones: they can differ by millions of kilometres.
- **Trails keep the points their shape needs** (a turn of 0.05 rad), not every sample: 200,000 line segments per frame held the scene at 4.5
  frames per second on an integrated GPU.

## D-075 — Rendezvous: a place on the target's own path, and a verdict measured a revolution later (2026-12-26)

- **A mission objective, not a new kind of tool.** The destination may be a spacecraft. The proposal, its dashed path, the timeline, corrections and
  the comparison of plan and simulation are those of every mission.
- **The arrival point lies on the target's path**, on the side the spacecraft comes from. There it stays without burns, and never flies past
  the target. Matching the target's position itself would end in a collision, which stops the simulation.
- **"Stays there" is measured.** Speed relative to the target says little: two spacecraft 1 km apart on one circular orbit have 1.1 m/s between them in
  inertial axes and keep their distance for ever. So the engine observes the distance twice, one revolution apart.
- **Convergence to a centimetre**, because a radial offset drifts by 19 times its size every revolution.
- **No arc below a third of the lower orbit's altitude.** The simulation has no air. The cheapest phasing orbits skimmed Earth at 5 to 70 km, which would
  teach something false. The fraction is a convention, not physics.
- **A target must coast.** Where it will be after burns of its own is not known to the planner; that is said, not guessed.

## D-076 — The way home; finite burns that end in the orbit asked for (2026-12-26)

- **A return is planned as its own kind.** The arrival is a fall on an ellipse, which has no B-plane. The angular momentum about the planet takes its place as the
  target of the shooting: it answers almost linearly to the burn, and stays defined when the first guess would hit the ground.
- **Waiting instead of a plane change.** Out of a polar lunar orbit the way home lies in the orbit's plane twice a month. The planner takes the earliest departure
  that is nearly the cheapest (5 m/s and 0.5 %), so an orbit that can leave now leaves now.
- **A finite insertion is solved for the whole orbit**, not for its size alone. The old plans predicted the wrong orbit correctly and did not say that it was
  not the one asked for. Radial thrust and timing are the missing unknowns; the engine already flew both.
- **A plan says when it does not deliver** the orbit, or when a long burn costs over 5 % more than an instant one.
- **Corrections on the way to a moon** were possible all along and only hidden. They are offered now.

## D-077 — Vehicles in stages: one number says which stage burns (2026-12-26)

- **The propellant left in the whole vehicle is the state.** A stage is dropped the moment it is empty, and the next goes on without a gap. So the total
  propellant alone gives the active stage, the mass and the remaining delta-v. The planners, which carry one number for the propellant through
  hundreds of trial flights, needed no second one, and use the engine's own arithmetic (`drive.py`).
- **A burn may run through several stages.** It is flown in legs, one per stage, and each boundary is an integration target: the result does not depend on the
  step size. The rocket equation is exact in every leg.
- **Dropping a stage that is not empty is asked for**, by hand, after a burn, or after the departure of a mission. It is never decided for the user, and
  the plan says what is thrown away. A spacecraft that keeps its stage brakes with it first.
- **A dropped stage leaves the simulation.** Following it as a body would put a second object at the same place, which the collision rule would
  report at once, and it matters to nobody's orbit. An event records its mass and what was left in it.
- **Spacecraft without stages go through the old formulas**, and their flights are identical bit for bit.
- **At most four stages**, in series. Engines that burn side by side (boosters) are not modelled.
- **Planned paths are sampled where they bend**, and drawn round between the samples like the trails. The samples themselves are untouched.

## D-078 — Long coasts: what cannot meet is not watched (2026-12-26)

- **The integrator was not the problem.** Of 46 s for a simulated year with 21 bodies and a spacecraft, REBOUND needed 8. The rest went into stopping every 19 minutes to look for
  contacts, because Phobos circles 6,000 km above Mars. A symplectic integrator, the plan until now, would have bought little and needed its own validation.
- **Closed orbits whose shells do not touch cannot meet**, for as long as the bound on every disturbance says. Until now the argument was used for spacecraft
  only. It covers all satellites now, neighbours in the same family included. The year takes 13 s, and the spacecraft ends 0.6 m
  from where it ended before.
- **The bound is proved piece by piece**, not by the absence of collisions: real disturbances cancel, and an integration does not notice a bound a hundred times too
  generous. Each piece has a test that fails when that piece is weakened.
- **Only in universes with a spacecraft.** Without one the chunks, and with them the trajectories, stay as validated to the last bit. Such a year still takes 40 s.
- **Price:** where the argument buys nothing, looking for it still costs: a low orbit about Europa takes 20 % longer than before, a crowd of 40 crossing rocks with a
  spacecraft 40 to 80 % longer.

## D-079 — Flights past a third body (2026-12-26)

- **The flyby makes no burn.** Real missions seldom burn there, and without one the arrival date follows from the other two: a search over two dates, not three.
- **Every survey shows the direct way too.** For Mars, Venus and Jupiter nothing beats it, and the answer says so. Past Venus, Mercury costs 1.8 km/s less.
- **The plan contains a trim it does not size.** A flyby turns the last digit of a position into a hundred kilometres. The alternatives were a mission that fails
  now and then for no reason the user could see, or looser tolerances for all. The engine works the trim out from the actual state, at most 5 m/s; beyond that it leaves
  the course alone and says so. It is the only burn in the application whose size is not known beforehand.
- **The plan corrects itself at the same place.** The flight that becomes the plan stops at other times than the ones that aimed, and missed the altitude by up to 10 km for it.
- **Moons are followed where they matter**: those of the body left from the start, all of them near the flyby, the destination's after it. Merging the Moon into Earth for the whole flight,
  tried first, put the spacecraft 414 km off at the departure and a billion kilometres off at Saturn.

## D-080 — A lopsided ring of fragments is drawn again (2026-12-26)

- One disruption in a few hundred ended as a perfect merge. The fragments start in random directions; when they came out so lopsided that closing the momentum would
  have thrown the remnant out faster than its escape speed, the result was rejected and the documented fallback for failures, a merge, took its place.
- Now the ring is drawn again from the same generator, up to 50 times. A replay draws the same rings. A collision whose first ring was accepted, which is nearly all of them, is unchanged.
- The rejection stays for what no draw can balance: one product heavier than all the rest.

## D-081 — Flattened planets and air, for spacecraft only, off by default (2026-12-26)

- **Off by default**, because every plan, test and picture so far was made with the gravity of points, and because a universe should change only when somebody asks.
  The choice is part of the universe's state: a reset or a snapshot brings the old one back, and existing plans become stale.
- **On spacecraft only.** The inner moons feel their planets' bulges in reality, and would follow their ephemerides better with them. But the presets are validated as
  points, bit for bit; the force would need its reaction on the planet, and the comparison with the ephemerides would have to be made again. That is work of its own.
- **The force itself, not averaged rates.** The averages are shown to the user, computed from first-order theory; the flight does not use them. That makes them a check on each other.
- **Only for bodies that are what the table describes**: a planet of the presets within 2 % of its mass and radius. "Earth with twice the mass" has no known J2, and
  guessing one would be a figure without a source.
- **Nothing falls slower than 98 m/s.** The braking is limited to a tenth of the speed per second. The alternative was a simulation that stands still over a sail near the ground.
- **No drag at Mars and Venus**: no density table with the standing of the US Standard Atmosphere was found. The interface says that the air is known for Earth only.
- **The planners needed no new method.** They fly copies of the universe; the copies feel the same forces. The price is time: the flight to the Moon among 21 bodies
  is designed in 5.7 s instead of 1.1.
- **The contact search had to learn both** (D-078): an orbit that sinks leaves its shell. Drag is a disturbance that grows on the way down; flattening widens the shell by a
  measured amount with a margin of two. Without the forces its answers are the same to the last bit.

## D-082 — Node 26, and no other (2026-12-26)

- **Owner's decision.** Node 20 has had no support since 2026-04-30. Node 26 is the long-term release since 2026-10-28 and is supported until 2029-04-30. `.nvmrc`, `engines`,
  CI and `scripts/run_tests.py` say 26; it replaces the pin to 20 (D-068). npm only warns on another version, `run_tests.py` refuses it.
- **One thing broke:** ten unit tests about the stored theme and the entry sequence. Node now has a `localStorage` of its own, undefined unless it is given a file, and Vitest does
  not put the one of jsdom over it. The test processes run with `--no-experimental-webstorage`. The application was never affected: a browser has its own.
- **GitHub's actions** (`checkout`, `setup-node`, `setup-python`, `upload-artifact`) went to v7, which runs on Node 24. The versions before were built for Node 20, and GitHub warned of it.
