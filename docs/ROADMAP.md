# Roadmap (evidence-based, 2026-10-26)

Ordered by the priority scheme: integrity/reproducibility, core correctness, collisions and state consistency, frontend/backend
synchronisation, regression and scientific validation, performance, preset fidelity, then new features. Evidence for each item is in
[ENGINEERING_STATUS.md](ENGINEERING_STATUS.md).

## The five next tasks

### 1. ~~Make `main` green again (resolve KD-1)~~ DONE 2026-10-26 (option (a), D-067)
- **Why:** CI has been red since PR #23; with it red, no regression signal is trustworthy. Cause: presets silently moved to
  `outcome-v1` with default materials (`api_universes.py`, `impact/materials.py`), contradicting D-045/D-060 and five tests.
- **Decide first (owner):** (a) revert the preset branch of `create_preset_universe` to `LEGACY_MERGE_CONFIG` and drop
  `InitialBody.material` for presets, restoring the documented behaviour and the five tests unchanged; or (b) keep the new behaviour,
  record a decision superseding D-045/D-060, update the five tests, regenerate preset digests deliberately, and correct the stale comments
  (`impact/config.py`, `simulation.py` docstring). (a) is the smaller change; (b) is only appropriate if outcome models for presets are intended.
- **Depends on:** nothing. **Acceptance:** `python -m pytest` and CI Backend job pass with no test weakened; a decision record exists.

### 2. Reproducible environments (Python part DONE 2026-10-26, D-067; remaining: Python version pin, one-command test script, e2e writing into tracked files, Windows/Linux fresh-clone check)
- **Why:** local pydantic 2.7 vs CI-latest changes which tests pass (KD-3); Playwright's Chromium pin is a recurring snag.
- **Do:** split runtime/dev requirements, add upper bounds or a lock file (`pip-compile`/`uv`), pin the Python version, make CI use it, add a one-command
  "run everything" script, make e2e tests not write into tracked files (KD-4).
- **Depends on:** #1 (a green baseline to lock). **Acceptance:** a fresh clone on Windows and Linux runs the documented commands with identical results.

### 3. ~~Decide the motion model~~ DONE on branch `motion/integration` (D-068; PR open). Remaining: eyes/GPU check, then merge. `origin/animations` stays separate.
- **Why:** `wip/frontend-motion-uncommitted` (interpolation) and `origin/animations` (graphics) hold unreviewed work that conflicts with the lookahead buffer; leaving
  them rots them.
- **Acceptance:** a decision record; either a rebased branch with tests passing and a browser check, or the branches archived with a reason.
- **Depends on:** #1.

### 4. Collision-engine validation plan
- **Why:** the engine is the project's largest and least validated component. Provisional science (D-059), cratering unsupported, no convergence
  studies for grazing/high-speed/multi-body cases (D-063), same-platform replay only.
- **Do:** obtain the independent review the repo prepared (`context/COLLISION_REVIEW_PACKAGE_FOR_VAIBHAV.md`), run the missing convergence studies, close the
  `PART` rows of `context/COLLISION_REQUIREMENT_TRACEABILITY.md`, add cross-platform replay in CI.
- **Acceptance:** each model carries a documented validity envelope tested at its edges; the traceability matrix has no unexplained `PART`/`MISS`.

### 5. Persistence and state-consistency hardening — delivered 2026-12-23 (D-072, `backend/storage.py`)
- **Why:** all universes, snapshots and history die with the process; the frontend/back-end contract relies on in-memory epochs.
- **Do:** versioned on-disk save/load using the existing `CollisionState` serialisation; a backend-restart test through the real UI path.
- **Depends on:** #1, #2. **Acceptance:** restart keeps a saved universe bit-identically (same platform) and the UI reconnects without stale lookahead.

## Space Mission Design (pillar 2) — delivered 2026-11-15 on `claude/clever-curie-d7sf4k` (D-070; PR open, not merged)
Spacecraft as simulation entities, orbits from elements, impulsive and finite burns, planet → moon transfer design, missions judged on
the simulated state, stop-on-contact. Reference and limits: [SPACE_MISSION_DESIGN.md](SPACE_MISSION_DESIGN.md). Open items, in order:
1. ~~Owner decision on the default collision mode~~ DONE 2026-12-23 (D-072): real outcomes in every universe; a spacecraft
   collision stops the simulation.
2. ~~Mission design inside the full Solar System presets through the UI~~ DONE 2026-12-25 for the 9-body preset
   (`npm run e2e:interplanetary`); the 21-body preset works but is slow over a year of flight.
3. ~~Transfers between planets, plane changes, corrections~~ DONE 2026-12-25 (D-073, D-074). Next, in order of value:
   a. ~~**Rendezvous** with another spacecraft~~ DONE 2026-12-26 (D-075). Docking is not modelled.
   b. ~~**Return leg**: from a moon to its planet, then home from another planet~~ DONE 2026-12-26 (D-076).
   c. ~~**Stages**: separate propulsion per stage~~ DONE 2026-12-26 (D-077). Boosters that burn side by side are not modelled.
   d. ~~**Speed over long coasts** with moons~~ DONE 2026-12-26 (D-078): 13 s per simulated year of flight between planets, 46 s before. A universe without a spacecraft
      keeps its validated chunks and takes 40 s.
   e. ~~**Gravity assists**~~ DONE 2026-12-26 (D-079): one flyby per flight. Tours of several bodies are not modelled.
   f. ~~J2 and drag as optional models~~ DONE 2026-12-26 (D-081), for spacecraft. Next would be the air of Mars and Venus (a sourced table is needed) and aerobraking on it.

## Then (in order)
Performance (bundle splitting, >64-body frame pacing, 200+-body step latency under load); long-horizon integrator accuracy and energy-drift study;
visual regression for the WebGL scene; preset fidelity (more moons, sourced materials); only then new features (tidal deformation, new presets).

## Explicitly not yet
Tidal deformation; new presets or bodies; simulating ring grains in REBOUND; multi-user/auth; GPU-heavy visual effects; rewriting
`simulation.py`; any claim that the collision models are physically validated.
