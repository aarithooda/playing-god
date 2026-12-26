# Space Mission Design

The second pillar of Playing God: spacecraft that fly inside the same N-body simulation as the planets and moons, with orbits set
from classical elements, manoeuvres that change the simulated state, and missions that are designed, shown as a proposal, flown, and
judged on what the simulation actually did.

This document is the reference for the feature: how to use it, how it is built, the physics and its assumptions, what was verified
and to what tolerance, and what is not implemented. Decision records: D-070 and D-073 to D-081 in [`context/DECISIONS.md`](../context/DECISIONS.md).
Endpoint contract: the "Space Mission Design" section of [`context/API_CONTRACT.md`](../context/API_CONTRACT.md).

**Maturity.** Implemented and verified for the cases listed in section 7. Supported are flights from a planet to its own
moon (section 5.6) and back (5.14), and between two bodies that circle the same primary, directly (5.9) or past a third one (5.17);
everything else is refused with a reason rather than approximated. The simulation is point-mass
Newtonian gravity. Flattened planets (J2) and the air of the Earth can be switched on for spacecraft (5.18). No solar radiation pressure, no attitude
dynamics.

## 1. Using it

Open the **Missions** tool in the left rail. It has three sections: Spacecraft, Manoeuvres and Missions.

1. **Create a spacecraft.** "New spacecraft…" starts from a real vehicle (Apollo CSM, Orion, Cassini, Centaur III, S-IVB; every figure
   with its source) or from your own dry mass, propellant, thrust and specific impulse, and says at once what they can do: delta-v,
   burn time, thrust to weight, and the propellant a chosen transfer needs. It is placed by position and velocity, or by an orbit about a
   body of the universe: periapsis altitude (or semi-major axis), eccentricity, inclination, longitude of the ascending node,
   argument of periapsis and true anomaly, with the angles measured from the ecliptic or from the planet's equator, or "match the plane of" another body (useful for a lunar transfer: the parking orbit is
   placed in the Moon's orbit plane). **Stages** can be added below it, from a real upper stage or your own figures; the form says what each
   adds (section 5.16). The form shows a **preview computed by the backend** (speed, period, periapsis and apoapsis
   altitudes, warnings such as "periapsis is below the surface") before anything is created.
2. **Inspect it.** Selecting a spacecraft opens the Spacecraft Inspector: the body it is orbiting now, altitude, speed, the osculating
   elements about that body, masses, propellant gauge, remaining delta-v, and its manoeuvre nodes. A vehicle in stages is shown as it
   stands, the stage that burns next at the bottom, with a button to separate it. In the scene a spacecraft is a
   diamond marker with a label (never a sphere), with its present orbit drawn about the body it is orbiting.
3. **Change the orbit.** Say what it should become (circular, another apsis, another orbit, another inclination, the plane of a body, or
   escape). "Work out the burns" shows the burns, their cost and the orbit they lead to, dashed in the scene; nothing is scheduled
   until you ask for it (section 5.11). Or burn by hand: choose when (now, after a delay, at the next periapsis or apoapsis, or at a time), the components
   (prograde / normal / radial-out, in m/s; negative values are retrograde / anti-normal / radial-in), and the mode: **impulsive** or
   **finite** (constant thrust for the duration the rocket equation gives). The panel previews the orbit after the burn, the
   propellant it needs and whether the craft has it. "Burn now" / "Add node" schedules it; the simulation executes it when its time
   comes, and the node then shows what was delivered.
4. **Design a mission.** "New mission…" picks the spacecraft, the destination and the objective (an orbit of given periapsis and
   apoapsis altitude, prograde or retrograde, or a flyby at a given altitude). "Design transfer" asks the backend for a plan. The
   result is a **proposal**: delta-v per burn, propellant, flight time, the predicted orbit, and a dashed violet path in the scene.
   Nothing is scheduled and the simulation is untouched. With a stage below the spacecraft, "Drop … after the departure burn" leaves it behind.
   **Between planets** the time of departure decides the cost. "Find launch windows…" surveys it: departure date across, flight time up,
   colour for the cost, the best opportunities numbered. Choose one, "Advance to the window", create a spacecraft in the plane the
   departure needs, and design the transfer (sections 5.9 and 5.10).
   **Past a third body:** set "Route" to "With a flyby", or press "Look for a flyby on the way". The routes are listed with the direct way beside them and drawn
   from above. The three steps after that are the same (section 5.17).
   **Home again:** from an orbit about the Moon, Earth is offered as the destination. The plan may wait some days for the right moment and says why
   (section 5.14).
   **To another spacecraft** the objective is "Meet a spacecraft": say how far from it to stay, and by when to arrive. More time costs less
   (section 5.13).
5. **Fly it.** "Commit plan" schedules the plan's burns as ordinary manoeuvre nodes. Press Play (or "Run the simulation"). The
   mission status moves through *Planned · scheduled*, *In progress* (departure burn, coasting, insertion burn, in the destination's
   orbit), and ends *Completed* or *Failed*, with the list of conditions that were checked on the actual state and the measured
   difference between the plan and the simulation at each burn. The card shows the course in dates and what comes next; "Advance to the
   insertion burn" runs the simulation there. Between planets, "Check the course" says how far the flight will pass from its aim
   point, and schedules a correction if one is needed.

**Finer forces**, below the list of spacecraft, switches on flattened planets and air resistance (section 5.18). Both are off at first. With them a
low orbit turns and sinks as it does in reality, the inspector says how fast, and flights are designed with them.

The preset **Earth and Moon: mission design** (Universes drawer) is the reference scenario: Earth and the Moon at J2000.0 from
archived JPL Horizons data. As in every universe, a collision of a spacecraft stops it (section 6).

Screenshots of this journey, taken by the automated browser test against the real backend, are in
[`docs/evidence/space-mission-design/`](evidence/space-mission-design/).

## 2. Architecture

```
backend/spaceflight/
  orbits.py       two-body mathematics (pure functions, no REBOUND): elements <-> state, Kepler's equation, vis-viva, Hohmann, SOI, VNB
  propulsion.py   rocket equation, exhaust velocity, mass flow, burn duration
  drive.py        the propulsion of a whole vehicle: which stage burns, the mass, the remaining delta-v, a burn in legs
  craft.py        the records: Spacecraft, Maneuver, Mission, Halt, and SpaceflightBook (one per universe)
  dynamics.py     burns on a REBOUND simulation (impulse arithmetic, the finite-thrust force), body hierarchy and spheres of influence
  planner.py      transfer design: patched-conic first guess, then N-body shooting on a private copy of the universe
  lambert.py      Lambert's problem: the orbit between two positions in a given time
  windows.py      launch-window survey: a grid of Lambert arcs between N-body positions, and its best opportunities
  interplanetary.py  transfer between two bodies of one primary (N-body shooting on the B-plane) and mid-course corrections
  homeward.py     the way back from a satellite to the body it orbits
  rendezvous.py   meeting another spacecraft: phasing survey, shooting, corrections
  assist.py       orbit changes by goal: the burns that lead to a requested orbit
  vehicles.py     real vehicles with sourced figures (vehicles_data.json)
  missions.py     mission state machine: judges a mission on the actual simulated state
  engine.py       SpaceflightMixin: the part of SimulationService that owns spacecraft, nodes, missions and the collision halt
  schemas.py requests.py   response and request models
backend/api_spaceflight.py  routes under /api/v1/universes/{id}
frontend/src/sim/spaceflight/        formatting, conic geometry, the scene description, the useSpaceflight hook
frontend/src/components/canvas/      SpacecraftMarker, SpaceflightLayer (orbits, flown path, planned path)
frontend/src/components/ui/          SpacecraftPanel, ManeuverPanel, MissionPanel, SpacecraftInspector
```

**One simulation.** A spacecraft is a particle of the universe's own REBOUND simulation, named `craft-<12 hex>`, integrated by the
same IAS15 integrator in the same `integrate` call as every other body. There is no second propagator for the "real" trajectory: what
the user watches, what the mission is judged on, and what the planner predicted all come from N-body integration of the same
system. Its gravitational mass is dry mass + propellant (it pulls on the planets as any particle does; the effect is negligible but
not removed).

**A spacecraft is not a planet.** In the data model a body with `kind: "spacecraft"` / `bodyType: "spacecraft"` always carries a
`spacecraft` object (dry mass, propellant, thrust, specific impulse, remaining delta-v, the body it is orbiting, osculating
elements), and the two are validated together (a planet cannot carry it; a spacecraft cannot lack it). Its mass can only be changed
through its dry mass and propellant. In the UI it has its own marker, inspector, list and tool.

**The spaceflight book.** Everything the simulation does not hold as a particle (propellant split, engine, manoeuvre nodes,
missions, the halt) lives in one `SpaceflightBook` per universe, made of immutable records. The engine copies it wherever it copies
its other side tables: the transactional capture of every step (so a failed or timed-out step restores it), every mutation
checkpoint, snapshots, reset, and the replay digest. Pause, resume, step size, reset, snapshots and universe switching therefore
need no special handling.

**Burn scheduling.** A step is split at every pending node time: the engine integrates exactly to the node, executes it, and
continues. An impulsive node changes the particle's velocity and mass at that instant. A finite burn installs a thrust force from
ignition to cut-off (section 5.4); both ends are integration targets, so a burn does not depend on the step size the user chose, and
it continues across steps. A zero delta-v node is an observation: the engine lands on it and records the state.

**Planning does not block the simulation.** `plan_mission` copies the REBOUND simulation under the engine lock, releases the lock,
designs the transfer on the copy (bounded by `PG_PLAN_TIME_LIMIT_S`, default 60 s), then stores the plan only if the universe has not
changed in the meantime (otherwise 409 `plan_outdated`). One design runs at a time per universe (409 `plan_in_progress`), and a
departure to a moon may be asked for at most two revolutions of the destination ahead, so no request can occupy a worker for long.

**Frontend.** The frontend still has no integrator. Orbits are drawn as conics from the elements the backend reports; the flown path
is the recorded positions; the planned path is the planner's samples (`GET .../missions/{id}/trajectory`). All three are drawn
**relative to a body** (the present position of the body plus the recorded offset), so a lunar orbit stays a closed curve around the
moving Moon instead of a spiral, and a low orbit is not lost in single-precision scene coordinates. The canvas receives one new
prop, `spaceflight` (types in `frontend/src/render/contract.ts`).

## 3. Conventions

- **Units:** SI in every field and every function (m, m/s, kg, s, N); angles are radians inside the backend and degrees in the API
  (`...Deg`). `g0 = 9.80665 m/s²` (exact, by definition). `G = 6.67430e-11` (the simulation's value).
- **Frame:** the simulation's one inertial, right-handed Cartesian frame. Orbital elements are measured from its **x-y plane and x
  axis**. In the J2000 presets that plane is the **ecliptic**, not a planet's equator: an "inclination 51.6°" orbit about Earth is
  inclined to the ecliptic. The UI says so next to the field. For the eight planets inclination and node can be given from the **equator** instead
  (`anglesFrom: "equator"`); the node is then counted eastward from where the equator goes down through the x-y plane, for Earth the vernal equinox.
- **Elements:** semi-major axis `a` (negative for a hyperbola), eccentricity `e`, inclination `i` ∈ [0, π], longitude of the
  ascending node `Ω`, argument of periapsis `ω`, true anomaly `ν`. Singular cases follow Vallado's conventions: equatorial orbit
  `Ω = 0` and `ω` measured from x; circular orbit `ω = 0` and `ν` measured from the node (or from x if also equatorial). Exactly
  parabolic orbits (`e = 1`) are refused.
- **Manoeuvre frame (VNB) about a reference body:** `V = v̂` (prograde), `N = ĥ = (r × v)/|r × v|` (orbit normal), `B = V × N`
  (radial-out for a circular orbit; in general perpendicular to the velocity in the orbit plane, pointing away from the body).
- **Reference body of a craft:** the innermost body whose sphere of influence contains it (section 5.5), computed from the present
  state at every read. It is a description, not a dynamical switch: gravity from every body always acts.

## 4. API and state

Routes (all under `/api/v1/universes/{id}`; mutations take the usual `?activationEpoch=` guard):

| Route | Purpose |
|---|---|
| `POST /spacecraft` | create (orbit from elements, or a state vector) → 201 `{body, warnings}` |
| `POST /spacecraft/orbit-preview` | what an orbit or a state vector would give, and what the propulsion can do; creates nothing |
| `GET /api/v1/catalogue/vehicles` (not under a universe) | real vehicles with sources |
| `PATCH /spacecraft/{craftId}` | dry mass, propellant, thrust, specific impulse (of the spacecraft itself, not of its stages), drag area and coefficient |
| `GET` · `PATCH /spacecraft-forces` | whether flattening and drag act on spacecraft, and on which bodies they are known |
| `POST /spacecraft/{craftId}/separate` | drop the stage that burns next, with what is in it |
| `POST /spacecraft/{craftId}/maneuvers` | schedule a manoeuvre node → 201 |
| `POST /spacecraft/{craftId}/maneuvers/preview` | the orbit after a manoeuvre (two-body about the reference body); changes nothing |
| `POST /spacecraft/{craftId}/orbit-change` | the burns for a goal; schedules them only with `execute` |
| `DELETE /maneuvers/{id}` | remove a pending node |
| `POST /transfer-windows` | launch-window survey; changes nothing |
| `POST /flyby-routes` | ways past a third body, compared with the best direct one; changes nothing |
| `POST /missions` · `POST /missions/{id}/plan` · `/commit` · `/abort` · `DELETE /missions/{id}` | mission workflow |
| `POST /missions/{id}/correction` | how far the flight passes from its aim point, and the burn that corrects it; schedules it only with `execute` |
| `GET /missions/{id}/trajectory` | the planned path (samples relative to origin and destination) |

`SimulationState` gains two optional keys, absent when there is nothing to say: `spaceflight` (`maneuvers`, `missions`, `forces`) and `halt`.
Events gain `maneuver` (a node executed or failed), `separation` (a stage left) and `contact` (the simulation stopped at a collision). A step that stops at a
contact carries the warning `collision_stopped`. Error codes are listed in `context/API_CONTRACT.md`.

## 5. Physics

### 5.1 Two-body relations (`orbits.py`)
With `μ = G(M + m)`:
- circular speed `v = √(μ/r)`; escape speed `√(2μ/r)`; vis-viva `v² = μ(2/r − 1/a)`; period `T = 2π√(a³/μ)`;
- elements → state through the perifocal frame: `r = p/(1 + e cos ν)`, `p = a(1 − e²)`,
  `r_pf = r(cos ν, sin ν, 0)`, `v_pf = √(μ/p)(−sin ν, e + cos ν, 0)`, rotated by `R3(−Ω) R1(−i) R3(−ω)`;
- state → elements from `h = r × v`, the node vector `n = ẑ × h` and the eccentricity vector `e = (v × h)/μ − r̂`;
- Kepler's equation `M = E − e sin E` (Newton iteration with a bisection safeguard) and its hyperbolic form `M = e sinh H − H`;
- Hohmann transfer between circular radii `r1`, `r2`: `a_t = (r1 + r2)/2`, `Δv1 = √(μ/r1)(√(2r2/(r1 + r2)) − 1)`,
  `Δv2 = √(μ/r2)(1 − √(2r1/(r1 + r2)))`, time `π√(a_t³/μ)`.

### 5.2 Propulsion (`propulsion.py`)
Exhaust velocity `v_e = Isp · g0`; mass flow `ṁ = F/v_e`; Tsiolkovsky `Δv = v_e ln(m0/m1)`, so a burn of `Δv` from mass `m0` uses
`m0(1 − e^(−Δv/v_e))` of propellant. A craft with `Isp = 0` has no engine and cannot manoeuvre; a finite burn also needs `F > 0`.

### 5.3 Impulsive burn
At the node time the craft's velocity changes by the commanded vector and its mass drops by the rocket-equation propellant. If the
propellant on board gives less than the commanded delta-v, the burn delivers what it can, in the commanded direction, and the node is
marked failed with the shortfall. An impulsive burn is the standard idealisation of a burn much shorter than the orbital period; it
is not a claim that the engine has infinite thrust, and the craft's `thrustN` is not used by it.

### 5.4 Finite burn
From ignition `t0` to cut-off, the force `F` along the burn direction is added to the craft in REBOUND's force evaluation
(`additional_forces`). The mass is the analytic `m(t) = m0 − ṁ(t − t0)`, evaluated at the integrator's own sub-step times, so the
acceleration `F/m(t)` is integrated to IAS15's precision with no fixed sub-stepping and no separate mass integration. The direction
is either fixed in inertial space or follows the craft's VNB frame about its reference body (recomputed at every force evaluation;
the integrator is told the force is velocity dependent). The duration is the one that delivers the commanded delta-v:
`Δt = m0(1 − e^(−Δv/v_e))/ṁ`, shortened if the propellant runs out. A centred burn starts `Δt/2` before the node. Thrust, mass flow,
specific impulse and mass are therefore consistent by construction: the propellant used is exactly `ṁ Δt` and the delivered delta-v
is exactly `v_e ln(m0/m1)`. The exhaust is not simulated: thrust is an external force, and the system's total momentum changes by the
impulse delivered. One burn per craft at a time: overlapping nodes are refused when scheduled, and a node that comes due while the
engine is still burning for another fails. If the reference body of a VNB burn stops existing during the burn (it merged into
another body), the engine is shut down at that moment and the node fails with the propellant and delta-v it actually delivered.

### 5.5 Hierarchy and spheres of influence (`dynamics.py`)
A body's parent is the nearest heavier body whose Hill sphere `r_H = d (m/3M)^(1/3)` contains it (so the Moon belongs to the Earth
although the Sun pulls harder on it); failing that, the heavier body that attracts it most. Its sphere of influence is Laplace's
`r_SOI = d (m/M)^(2/5)`, with `d` the present distance to the parent. These are used for **description and decision only**: which
body an orbit is reported about, when a mission is "in the destination's sphere of influence", and the first guess of the planner.
They never switch gravity on or off.

### 5.6 Transfer to a moon (`planner.py`)
Supported geometry, checked before any computation: the craft is in a near-circular (`e < 0.02`), prograde parking orbit about a
body P, well inside (`r < 0.5 d`) the orbit of the destination D, and D's parent is P. In short: **planet → its moon** (Earth →
Moon; Jupiter → Ganymede; ...). Two bodies that circle the same primary go to section 5.9, the way back from a moon to
section 5.14. Anything else (from one planet to a moon of another, to the body already being orbited, ...) returns `unsupported` with the reason.

1. **Patched-conic estimate** (labelled as an estimate in the plan). A transfer ellipse from the parking radius whose apoapsis lies
   beyond the destination's distance by twice the wanted hyperbolic impact parameter (so the craft passes on the side that gives the
   requested prograde or retrograde orbit), or, if a flight time is requested, the ellipse that reaches the destination's distance in
   that time. This gives the departure delta-v and an estimate of where on the parking orbit to burn.
2. **N-body targeting.** On a private copy of the universe's REBOUND simulation (collisions off, same burn code as the live
   engine), the departure time is varied until the **signed periapsis radius** at the destination equals the target (positive for a
   prograde pass, negative for retrograde). The planner scans outward from the estimate (±40° of parking-orbit phase in 2° steps) for
   a sign change, then closes with regula falsi (Illinois) to 1 m. Each trial is a full N-body flight. In universes of more than six
   bodies the bracketing uses a reduced model (craft, origin, destination and the origin's ancestors) and the refinement uses the full
   system.
3. **Finite burns.** If the craft's engine makes the departure burn long, the delta-v and the apse line are corrected for gravity
   loss by re-flying with the finite burn until the same periapsis is reached.
4. **Insertion.** At the predicted periapsis the retrograde delta-v is the difference between the arrival speed and the speed of the
   target orbit at its periapsis (vis-viva about the destination). A finite burn is tuned further (section 5.15). A flyby has no insertion; it has an observation node at periapsis.
5. **Prediction.** The whole plan is flown once more on the copy, for two revolutions of the target orbit, to record the predicted
   path and the predicted state before each burn. Those predicted states are what the simulation is later compared against.

The plan states its model (`n-body-shooting`), the patched-conic and Hohmann reference figures beside the N-body ones, the number of
trial flights, and any warnings (for example: propellant does not cover the plan).

### 5.7 Mission status (`missions.py`)
Evaluated after every committed step, on the craft's actual state:
- **Completed (orbit):** the orbit about the destination is bound, clear of the surface, its periapsis and apoapsis are within the
  objective's tolerance (default 50 km) of the target, its apoapsis is inside the destination's sphere of influence, and all of
  this has held for one full revolution since the insertion burn. Reaching the Moon is not success; neither is a burn that was
  merely executed.
- **Completed (rendezvous):** the spacecraft is at the requested distance from its target at the arrival and again one revolution later
  (section 5.13).
- **Completed (flyby):** at the observation node (the planned time of closest approach) the osculating periapsis about the
  destination is within tolerance of the target altitude **and** the craft is at that altitude. Being aimed correctly but early or
  late is a failure.
- **Failed:** a burn of the mission failed (out of propellant, craft removed), the craft collided, the craft left the destination's
  sphere of influence unbound after the insertion, the orbit that resulted does not meet the conditions, or the user aborted.
- **Plan-versus-simulation agreement:** at each node, the distance between the planned and the actual pre-burn state, against
  explicit tolerances of **1 km** and **1 m/s**. Exceeding them is reported on the mission; it does not by itself fail it (the
  outcome is always judged on the actual orbit).
- A committed plan whose universe is edited before departure (a body added, removed or changed) is flagged as outdated.

### 5.8 Numerical method
IAS15 (Rein & Spiegel 2015): 15th-order Gauss-Radau with adaptive steps. With a spacecraft in low orbit next to slow planets,
REBOUND's global step criterion collapses the step (measured: about a million steps for one simulated day); the engine therefore
selects the PRS23 criterion (Pham, Rein & Spiegel 2023) for any universe that holds a spacecraft, as it already did for universes
with moons. Burn boundaries restart the integrator's predictor.

**The PRS23 step collapse, and its guard.** PRS23 takes for every particle the timescale `τ² = 2|a|² / (|j|² + |a||s|)`
(acceleration, jerk, snap at the end of the step; REBOUND `src/integrator_ias15.c`) and steps with the smallest. `τ` is the time in
which the acceleration changes by its own size, a sound measure of orbital curvature, except where a particle's acceleration passes
through **zero** while its jerk does not: there `τ = √2 |a|/|j|` is simply the time left until the zero. Every step then covers a
fixed fraction (about a quarter) of the remaining time, the zero is never reached, and the step shrinks geometrically without bound
(measured: to 1e-25 s, far below the resolution of the time variable); `integrate` never returns. A body's acceleration is exactly
zero only where the pulls on it cancel as vectors, that is on exactly collinear configurations: two bodies closing head-on along
the line through a third, or three masses on a line. The GLOBAL criterion has no such singularity and walks through these points in
a handful of steps.

The fix (`StepCollapseGuard`, `backend/collisions.py`): when PRS23 has driven the step below any physically meaningful time, the
next 32 steps are chosen by GLOBAL, then PRS23 resumes. The threshold is 1e-3 of the fastest conceivable crossing of the smallest
contact distance in the system (sum of the two smallest radii, over twice the largest present speed plus the speed of a fall to
the deepest reachable point of the potential), and never less than 64 units of resolution of the time variable; a healthy PRS23
step is at least 250 times larger. What this does and does not change:
- Every step taken is one a valid IAS15 error criterion asked for; no minimum step is imposed and no step is skipped. Accuracy is
  not traded. Measured on the reproduction: the guarded PRS23 run agrees with a pure GLOBAL run to 3e-11 m and 1e-12 m/s.
- Above the threshold nothing changes: the guard is inert, and existing trajectories are bit-identical (every golden-value and
  digest test of the suite passes unchanged; the reference lunar mission runs with zero hand-overs and a smallest step more than a
  thousand times above the threshold).
- The planner's copies carry the same guard, plus a stop at the planning budget, so a copy that stops making progress cannot hold a
  worker thread.
- The step time limit and its rollback are unchanged and remain the last line of defence for a stall nothing cures.

**How long the simulation may run without looking for contacts** (`backend/chunking.py`). REBOUND finds contacts along straight pieces of path, so a
long step is cut into pieces short enough for that, unless it is certain that no two bodies can meet. In a universe with a spacecraft three reasons
count: the path is nearly straight; the two are out of each other's reach; or both are on closed orbits whose shells do not touch, and a bound on
all disturbances says for how long that stays so. With the third, the moons of the Solar System no longer hold it to 19 minutes at a time. After a
year of flight between planets the position of a spacecraft differs by 0.6 m from the one computed with the short pieces.

### 5.9 Transfer between two bodies of one primary (`interplanetary.py`)
Earth to Mars, or Io to Europa. The craft circles the origin on any bound orbit with `e < 0.9`.

1. **Window.** Departure and arrival times come from the request (a chosen window) or from the cheapest opportunity of section 5.10.
2. **Departure.** The copy is flown to the last parking revolution. For each of 240 points on it, the velocity on the hyperbola whose
   outgoing excess velocity is the wanted *vector* has a closed form (Battin), so the cheapest burn is a one-dimensional search. If the
   parking plane does not contain the departure direction, the burn contains the plane change and the plan says what it costs.
3. **N-body shooting.** Newton iterations correct the three components of the burn until the flight, integrated with every body's
   gravity, meets three targets: the two coordinates of the aim point in the destination's B-plane, and the arrival time.
   The Jacobian comes from flights without other planets' moons; the last iterations use the whole universe. Converged means 5 m.
4. **Arrival.** A retrograde burn at the predicted periapsis (circular or elliptical orbit), or none for a flyby. The plan is flown once
   more to predict the orbit and to sample the path, from the last parking revolution on.

**Mid-course correction.** On the way to a planet, to a moon and home from one. The same shooting starts from wherever the craft is. `POST .../correction` reports the miss without a burn and
the burn that removes it; below 1 mm/s it says that none is needed.

### 5.10 Launch windows (`windows.py`, `lambert.py`)
A survey, not a plan. The universe is copied, satellites are merged into their planets, and the copy is integrated over the period; the
positions are interpolated. Each point of the grid (72 departures by 48 flight times by default) is one Lambert arc about the primary, less
than one revolution, in the sense of the origin's motion. The excess speeds at both ends become burns at the parking and capture
periapsides (patched conics), and `parkingPlane` names the plane that contains the departure direction.

Opportunities are local minima that a real flight can hold. Near half a revolution the plane of the arc is fixed by the small tilt between
the orbits: the two-body cost is low on paper but changes violently with the date. Such points are excluded by their sensitivity
(`MAX_FRAGILITY`), not by hand.

### 5.11 Orbit changes by goal (`assist.py`)
Two-body theory says which burn is needed (at an apsis, or at the node where the craft is slower for a plane change; of the four orders for
two apsides the cheapest). The numbers come from flying: each burn is designed on a copy at the place the perturbed craft really reaches,
and the next one starts from the result. A finite burn is retuned until the flown orbit is the requested one, so its gravity loss is
included. A change that the propellant does not cover is shown but not scheduled.

### 5.12 Vehicles (`vehicles_data.json`)
Each figure stores the number and unit printed in its source, the conversion, the citation and the date it was read. A vehicle without a
stated specific impulse is left out (Mars Reconnaissance Orbiter), as is a low-thrust one (Dawn): this model would misrepresent it.

### 5.13 Rendezvous with another spacecraft (`rendezvous.py`)
Two burns bring a spacecraft to another one that orbits the same body, and leave it there.

1. **Where it arrives.** On the target's own path, `distanceM` away (1 km by default): the state the target had, or will have, `distance / speed`
   seconds from the arrival. Two spacecraft on one path keep their order, so this is a formation that holds without further burns, not a pass.
   The side is the one the spacecraft comes from. Out of a lower orbit it is slower than the target when they meet, and drifts back
   towards it from **ahead**; out of a higher one it catches up from **behind**. On the other side it would first fly past the target
   (measured before this rule: at 59 to 285 m, for a distance of 1 km).
2. **Survey.** Both paths are integrated with every body's gravity and interpolated. Departure and arrival are searched in steps of a twentieth of
   a revolution with Lambert arcs of any number of revolutions: leave at any time and fly up to 1.15 revolutions (wait for the phase), or
   leave during the first revolution and fly for as long as there is time (a phasing orbit). The best six optima are refined.
   Arcs do not go below a third of the lower orbit's altitude: nothing would stop them here, but a real flight would meet the air.
3. **Shooting.** Newton iterations on the first burn until the flight on a copy of the universe is at the arrival point, to a centimetre. That is
   not vanity: an offset `x` along the radius grows into a drift of `6 pi x` every revolution. The second burn matches the
   velocity. Finite burns are flown as finite burns inside the iteration.
4. **Check.** The approach may not come closer than half the distance (nor than five times the two collision radii), and the copy is flown on for
   a revolution to say how the distance will vary. The next best optimum is taken if this fails.

**Verdict.** Two observation nodes relative to the target: at the arrival and one revolution later. Both distances must be within the
tolerance (a fifth of the distance by default). The second one is measured, not derived from the orbit. Correction on the way as in section 5.9.

**Refused, with the reason:** a target about another body, or one with burns ahead of it; an open orbit; no propulsion; more than 40
revolutions; a distance too small for the size of the two. When the target schedules burns after the plan was made, a proposal goes out of
date and a flight under way says so.

### 5.14 The way back from a satellite (`homeward.py`)
From an orbit about the Moon to Earth, from Io to Jupiter; and by the same rule from an orbit about Earth down towards the Sun.

1. **When to leave.** The spacecraft must leave the satellite with an excess velocity that cancels most of the satellite's own, so that it falls on
   an ellipse with the periapsis asked for. That velocity has a closed form for each departure and flight time, and so has the burn out of the
   parking orbit (as in section 5.9). The survey covers one revolution of the satellite in 96 steps. The satellite goes round while the plane of
   the parking orbit keeps its direction, so the way home lies in that plane twice per revolution, whatever its inclination. The earliest
   departure within 5 m/s and 0.5 % of the cheapest is taken.
2. **Shooting.** As between planets, but the arrival is an ellipse, not a hyperbola, so there is no B-plane. The three targets are two components of
   the angular momentum about the planet (periapsis distance and plane) and the time of the periapsis. The first stage measures half-way, the last
   at the planned periapsis.
3. **Arrival.** A burn into the orbit asked for, in the plane of the satellite's orbit (prograde or retrograde), or a pass without a burn.

A flight time may be given (up to 1.15 times the fall from rest at the satellite's distance). The periapsis must lie inside half the satellite's distance.
Air is not modelled: a pass at 120 km is a pass at 120 km.

### 5.15 Finite burns into orbit (`planner.capture_burn`)
An instant burn at the periapsis needs only a size. A real one takes part of a revolution: it also turns the orbit and leaves it eccentric. Tuned for the
semi-major axis alone, a 214 s burn at Mars ended in 348 × 452 km instead of 400 × 400, and one of 22 minutes at Earth 310 km below the
ground. So three unknowns (delta-v along the track, delta-v along the radius, time) are solved for three conditions (size of the orbit, both components
of its eccentricity) by Newton iterations on the N-body copy. A long burn is approached through a series of stronger engines. A solution that would dip
below half the periapsis altitude on the way is rejected. The plan says so when the burn costs over 5 % more than an instant one, or cannot reach
the orbit.

### 5.16 Vehicles in stages (`drive.py`)
Up to four stages can stand below a spacecraft, each with its own dry mass, propellant, thrust and specific impulse. The lowest burns first. When it is empty
it is dropped, in the middle of a burn if need be, and the next goes on at once. The last to burn is the spacecraft itself.

One number therefore describes the vehicle: the total propellant left, `P`. The stage that burns is the first one whose propellant is not yet covered by what
stands above it; the mass is `P` plus the dry masses of everything still attached; the remaining delta-v is the sum of the rocket equations
of the parts, each pushing all that is above it. The planners and the engine use the same functions.

A burn that runs through several stages is flown in **legs**. Within a leg thrust and mass flow are constant and the rocket equation is exact; each change of
stage is an integration target, so the result does not depend on the step size. A finite burn is centred on its node over all its legs.

A stage with propellant left can be separated by hand, after a burn (`separateAfter`) or after the departure of a mission (`separateAfterDeparture`). Only the
stage that began the burn is dropped: if the burn has emptied it, the next one stays. Its velocity is the spacecraft's, so the flight goes on unchanged. The
stage itself is not followed any further. The plan lists what is dropped, where, and with how much propellant.

### 5.17 Past a third body (`gravity_assist.py`)
**Survey.** Two Lambert arcs meet at the body flown past. Without a burn there the spacecraft must leave as fast as it came, seen from that body; this fixes the
arrival once departure and flyby are chosen. The angle between the two excess velocities gives the closest approach,
`sin(turn/2) = 1 / (1 + r_p v² / mu)`; a route is kept only if that stays above the surface (and the air, where the body has some). The two free dates are then
refined to the least delta-v. The direct way of the same period is always worked out with it, so the saving is a comparison and not a claim.
Bodies past which the flight would take many times as long as the direct one are left out, and named.

**Design.** The two-body route is flown with the gravity of every body, on two levels. The first aims at a point beside the flyby body, like any transfer. The
second moves that point until the destination is met. The arrival time follows from the flight.

**The trim.** A flyby magnifies whatever is wrong before it, a thousand times and more. Positions at 1 AU from the origin end at 30 µm. A day in a
low orbit makes a few millimetres of that, and one of them became 112 km at Mercury. So every such plan has a node some way behind the flyby without a burn of its own.
When it is due, the engine compares the actual state with the planned one and makes the small burn that leads back (`lambert.steer`). On the way to Mercury that takes
12.6 m/s per metre of error at the departure. Over 160 flights, placed a day before they leave and stepped differently, half stayed below 0.026 m/s; the largest took
0.147 m/s. Above 5 m/s it does nothing and says that the course has to be checked: then something else is wrong, and it is for the user to decide.

**Moons on long flights.** Following Io for fourteen years is what takes long. The flight begins with the moons elsewhere merged into their planets, but keeps
those of the body it leaves: without the Moon, Earth is 4,700 km away from where it is. Near the flyby it goes on among all moons, whose motion was computed once.
Behind it, only the destination's are followed. A moon that circles too often even for that is merged, and the plan names it.

### 5.18 Flattened planets and air (`environment.py`)
Two forces beyond the gravity of points, each off until it is switched on. They act on **spacecraft only**; planets and moons move as before, and so does every
universe without a spacecraft, to the last bit.

**Flattening.** The first term of the planet's bulge, `J2`, exact at every step and not averaged:
`a = 1.5 J2 mu R² / r⁴ · ((5 s² − 1) r̂ − 2 s p̂)`, with the pole `p̂` and `s = r̂ · p̂`. It turns the plane of an orbit and its long axis:
`dΩ/dt = −1.5 n J2 (R/p)² cos i`, `dω/dt = 0.75 n J2 (R/p)² (5 cos² i − 1)`. The inspector and the preview of a new orbit show these two rates. J2, equatorial
radius, pole and rotation of the eight planets are those of the NASA planetary fact sheets. The Moon has none: its sheet lists no pole, and its other terms are as
large as J2.

**Air.** `a = −½ ρ (C_d A / m) |u| u`, with `u` relative to air that turns with the planet, and the density of the US Standard Atmosphere 1976 up to 1,000 km,
interpolated in its logarithm. Only the Earth has one here; no table of the same standing was found for Venus and Mars, and the interface says that none is known.
Area and coefficient belong to the spacecraft (10 m² and 2.2 unless given). The real density above 200 km changes several times over with the activity of the Sun.

Drag takes away at most a tenth of the speed through the air per second. Only a body that has already lost its orbital speed meets this limit; without it a light one
would float down in millions of tiny steps. So nothing falls slower than 98 m/s: what a parachute or a large sail does near the ground is not modelled. The moment of touch-down is
found by going back along the way it came, with the same forces.

**Only real planets.** A body has these properties if it is one of the eight planets with the mass and radius of the real one, within 2 %. Edited or merged it is a
point again.

**Missions** are designed with the forces the flight will feel: transfers, orbit changes, rendezvous, corrections. Switching a force makes existing plans stale. With
flattening the apsides swing by some kilometres within each revolution, so an orbit reached as planned can read 387 × 413 km a little later.

**The search for contacts** (5.8) stops the integrator as rarely as before. Flattening moves an orbit outside the shell between its apsides by at most 3.0 (below) and
4.3 ((1+e)/(1−e))² (above) units of `J2 R² / r_p`, measured on 1,900 orbits up to e = 0.8; the shells are widened by 6 and 9. Drag counts as a disturbance that
grows as the orbit sinks.

## 6. Collision policy

A contact that involves a **spacecraft** stops the simulation, in every universe: **stop, report, keep a consistent state.** All other
contacts are resolved by the collision-outcome engine and the run goes on (owner decision D-072, which supersedes D-071). A sandbox
can be created with `stop-on-contact`; then the rules below hold for every pair of bodies.

- The whole system is put back to the instant of first contact (the existing contact refinement), so the stored state is one
  consistent instant of the simulation: the two bodies touch (to 1e-9 of the contact distance) and do not overlap.
- A `contact` event is recorded (who, when, relative speed) and the state carries `halt`. The UI shows a banner naming the bodies
  and blocks Play and Step Forward, saying why. A mission of that spacecraft fails.
- Further steps are refused (409 `simulation_halted`) until the user resets, restores a snapshot, or removes or edits one of the two
  bodies. A halt cannot be left by stepping while the bodies are still closing.
- No body is merged, removed or created by a halt, and mass, momentum, angular momentum and energy are those of the motion up to it.

**Verified** (`tests/test_collision_policy.py`, in `stop-on-contact` mode, against closed forms): the contact time of a bound orbit
with periapsis inside the contact distance equals Kepler's equation to 1e-8; of a radial free fall, the closed form to 1e-9; a
head-on pass at 2 km/s is caught whatever the step length; a pass at 0.98 c is caught; a grazing pass 0.1 % inside the contact
distance stops and one 0.1 % outside does not; of several pairs the first to touch stops everything and the others are found after
it is resolved; a 30 km/s impact of two rocky planets with materials and spin leaves two untouched bodies; a rock sent into the
Earth of the Solar System preset stops that preset.

## 7. Verification

All figures below are measured by the test suite on this branch (`tests/validation/test_spaceflight_validation.py`, run with the
application's own engine unless stated). The independent references are written in the tests themselves: closed-form two-body
results, a separate Kepler propagator, and a fixed-step RK4 integrator that shares no code with REBOUND.

| # | Check | Reference | Result | Tolerance asserted |
|---|---|---|---|---|
| V1 | 400 km circular Earth orbit: speed, period, closure | `√(μ/r)`, `2π√(a³/μ)` | 7672.594 m/s, 5544.865 s; returns to start within 1e-3 m after one period | 1e-12 relative; 1e-3 m |
| V2 | Unforced eccentric orbit (e = 0.74), 100 revolutions | independent Kepler propagation | worst position error 8.1e-5 m; energy drift 1e-15 | 1 m; 1e-12 |
| V3 | Hohmann transfer 400 km → 35,786 km, impulsive | closed form | Δv 2427.652 and 1467.572 m/s; final `a − r` = 0.000 m, e = 0 | 50 m on `a`; e < 1e-5; masses 1e-12 relative |
| V4 | Finite burn, 139.2 s, tangential | independent RK4 with variable mass | 6.8e-8 m, 5.5e-11 m/s | 1e-2 m; 1e-5 m/s |
| V5 | Earth → Moon plan (preset, 300 km parking → 100 km lunar orbit) | patched-conic ranges | departure 3115.02 m/s, insertion 815.66 m/s, flight 3.984 d | departure within 1e-4 of the Hohmann figure to the aimed apoapsis; 3.05–3.2 km/s; 0.75–0.9 km/s; 3.5–5.5 d; predicted periapsis altitude within 1 m |
| V6 | Translunar coast, 2.96 d, 353,574 km | independent RK4 three-body | 0.08 m (the RK4's own step-halving error: 1.19 m) | 100 m (reference self-convergence < 20 m) |
| V7 | Plan vs simulation, and the outcome | the plan's predicted states; orbit recomputed from state vectors | departure 3.4e-9 m / 3.7e-12 m/s; insertion 3.0e-5 m / 1.8e-8 m/s; actual lunar orbit 99.992 × 100.087 km, e = 2.6e-5, period 7067.7 s; five more revolutions stay within 99.996–100.081 km | test: 1e-2 m and 1e-5 m/s at each node, altitudes ±500 m, later revolutions 99–101 km; product tolerance: 1 km, 1 m/s, ±50 km |
| V8 | The same departure flown with the Sun present | – | closest approach 2155 km from the Moon's centre instead of 1837 km | reported, not a pass/fail on accuracy |

| V9 | Launch energy C3 of five Earth–Mars opportunities, 2001–2005 | JPL Publication 82-43, energy-minima tables | within 0.074 % (worst: 7.8596 against 7.8538 km²/s², 2001 type II) | 0.2 % |
| V10 | Arrival speed at Mars, three opportunities | JPL Publication 82-43 | within 0.005 % | 0.5 % |
| V11 | The search finds the 2003 window by itself | JPL: 7 June 2003, C3 8.8102 km²/s² | same date and energy | 2 days; 0.2 % |
| V12 | Lambert solver | textbook case (Vallado); propagation by an independent method; parabola and Hohmann limits | agree | 1e-4 km/s; 1e-10 for the parabola |
| V13 | Earth → Mars plan flown by the simulation, 199 days | the plan; orbit recomputed from state vectors | 23 m and 0.015 m/s from the plan at the insertion; orbit 400.0 × 400.0 km | ±2 km |
| V14 | The same flight pushed off course by 3.6 m/s, 20 days after departure | state vectors | would pass 70,477 km from its aim point; corrected with 3.589 m/s; orbit 400.0 × 400.0 km. Uncorrected, the mission fails | ±2 km (backend test), ±50 km (browser journey) |
| V15 | Orbit changes: Hohmann, bi-apsis, plane, escape | closed forms | cost within 1e-6; altitudes within 10 m | as stated |
| V16 | Published delta-v of the Apollo CSM and Cassini | 9,200 ft/s; 2,352 m/s | the listed figures give it within 6 % (2,879 against 2,804 m/s for the CSM) | 6 % |
| V17 | Rendezvous 300 → 420 km, 40° behind, time to wait | Hohmann, closed form | 68.62 against 68.60 m/s; leaves after 6.0 h | 0.5 % |
| V18 | Catching up on one 400 km orbit in 5 and 12 revolutions, from 40° behind, 40° ahead and 120° behind | Kepler's third law and vis-viva | cost of the phasing orbit | 3 % |
| V19 | Rendezvous flown by the simulation, impulsive and finite, circular, inclined and elliptical targets | state vectors | at the requested distance within 5 m, a revolution after the arrival | 5 m |
| V20 | The same about Europa at 100 km among 21 bodies, finite burns | the plan | 1000.0 m at the arrival, 1045 m a revolution later (planned: up to 1047 m); 0.01 m from the plan | reported (script check, not in the suite) |
| V21 | Moon → Earth, 100 km lunar orbit → 400 km | two-body theory | departure 815.6 against 822.9 m/s, arrival 3083.3 against 3083.8 m/s, 5.10 against 4.98 days | 3 %; 1 %; 15 % |
| V22 | The same out of a polar lunar orbit | the cost without a plane change | waits 6.3 days, then 821.9 m/s | 10 % |
| V23 | Flown by the simulation: impulsive, finite, prograde, retrograde, pass at 120 km; Moon and back with one spacecraft | orbit recomputed from state vectors | within 5 km of the orbit asked for | 5 km |
| V24 | Among 21 bodies: Moon → Earth, Io → Jupiter, Titan → Saturn | closest approach observed | as asked for | 2 km |
| V25 | Finite insertion at Mars, 214 s | orbit elements after the burn | 400.0 × 400.0 km for 8 m/s more (before: 348 × 452) | 100 m |
| V26 | A push of 2 to 5 m/s on the way to the Moon, corrected | orbit after the insertion | 100.0 × 100.0 km | 100 m |
| V27 | A burn through two stages in free space, in 1, 4 and 137 steps | closed forms for mass, speed and distance, leg by leg | agree | 1e-9 or better |
| V28 | A stage without dry mass and with the same engine | a spacecraft with the propellant of both | the same flight | 1e-9 |
| V29 | Apollo spacecraft on an S-IVB from 185 km to lunar orbit at 110 km, finite burns, stage dropped after the departure; and home, past Earth at 120 km | rocket equation from the published figures; positions from state vectors | 3,154 m/s in 327 s and 819 m/s in 239 s, propellant and duration as the equation says; 110.0 km above the Moon; home with 799 of the 2,060 m/s left, 120.0 km above Earth at 10.99 km/s | 1e-6; 20 km; 5 km |
| V30 | A departure that empties the first stage and ends on the second; a stage that is kept and brakes first; a correction, a rendezvous and an orbit change on stages | the plan; orbit from state vectors | as planned | 2 km for the orbits; 1 m impulsive and 50 m finite against the plan |
| V31 | Three flybys that took place, found from their dates alone | distance from the centre at the closest approach: Mariner 10 at Venus 11,820 km (5,768 km above the surface); Voyager 1 and 2 at Jupiter 348,890 and about 722,000 km | 11,791 km; 338,756 and 694,801 km | 1 %; 5 % |
| V32 | Earth → Venus → Mercury, flown by the simulation | state vectors at Venus and in the final orbit | Venus at 1,718.7 km, as planned; perihelion 0.629 AU before it and 0.408 AU behind it; trim 0.026 m/s in that run (up to 0.147 in 160 others, section 5.17); orbit 399.7 × 400.4 km. The survey has it 1.811 km/s cheaper than the direct way | 2 km at Venus; 50 km in orbit |
| V33 | Among 21 bodies: Earth → Jupiter → Saturn (14 years) and → Uranus (20 years) | the plan | both arrive; 6.6 and 4.7 km from the plan at the closest approach; trims below 0.001 m/s | reported (script); the suite flies the first until behind Jupiter |
| V34 | Orbits about a flattened Earth for three days: 51.64° at 420 km; 98.2° at 712 km; 90° | `dΩ/dt` above; the station's known −5° a day; the Sun's 0.9856° a day | −4.978 (theory −4.965), +0.988 (+0.985) and 0.000° a day | 1 %; 2 % against the known figures |
| V35 | The long axis of an orbit with e = 0.5 over 40 revolutions, at 28.5°, 63.435° and 80° | `dω/dt` above | 12.56 (12.45), −0.02 (0) and −3.64° (−3.69°) | 2 % or 0.05° |
| V36 | Energy with the bulge's potential, 23 hours about Saturn | conserved | conserved | 1e-10; that of a point alone varies by more than 1e-3 |
| V37 | A polar circle at 300 km with drag, ten revolutions | `Δa = −2π (C_d A/m) ρ a²` per revolution, with the growing density | 1,196 m (theory 1,194) | 1 % |
| V38 | 420 t with 1,600 m² at 415 km, like the space station | it is known to sink by about 2 km a month | 2.3 km a month | 0.7 to 6 km |
| V39 | Poles of the planets against the planes of their orbits in the preset, two independent sources | published obliquities | agree | 0.12° |
| V40 | Missions with both forces on: to the Moon with impulsive and finite burns, orbit change | the plan | 0.25 and 3.1 m from it; orbits 100.0 × 100.0 and 100.0 × 100.1 km. Planned without them, the same flight misses its points by more than 10 km | 50 m; 300 m for the apsides |
| V41 | Entry from 130 km until the ground, two light craft (0.59 and 220 m²/kg), against an integration of our own in steps of 0.2 s | Runge-Kutta 4, written separately | within 35 m on the way, touch-down within 0.2 s; the same to 1e-4 s for steps of 10, 50 and 200 s | reported (script); the suite checks the touch-down for four step sizes |

Reading these honestly:
- V1–V4 and V6 show the propagation and the burn arithmetic agree with independent calculations to far better than any user-visible
  quantity. They validate **this code**, not the fidelity of the model to the real Solar System.
- V7's plan/simulation agreement is tiny because the planner and the simulation integrate the same system with the same integrator.
  It demonstrates that the plan shown is the trajectory flown, not that either matches reality.
- V8 is the model limitation in numbers: the mission preset has no Sun, and the Sun moves a lunar arrival by about 300 km. A plan
  designed in the Earth-Moon preset is not a plan for the full Solar System. Planned **in** the 21-body
  `solar-system-moons-j2000` preset, the same mission also completes (script check, not in the test suite and not through the UI:
  plan 1.2 s, departure 3115.40 m/s, insertion 817.40 m/s, orbit 99.98 × 100.09 km).
- V9–V11 compare with an independent publication: the positions of the planets, the Lambert solver and the search together reproduce
  JPL's tables. They say nothing about low thrust, which is not modelled.
- V31 compares two-body arcs between dates with what was flown. It shows that the geometry is right, not that a mission could be flown from it: the real
  flights were steered, and Voyager's dates were chosen for the moons.
- V16 is loose because the published figures do not state the same residuals and payload.
- The published figures for real lunar missions (translunar injection about 3.1 km/s, lunar orbit insertion about 0.8–0.9 km/s,
  three to four days) are consistent with V5; that is a plausibility check, not a validation against flight data.

Other automated tests: `tests/spaceflight/` (orbits, propulsion, engine integration, collision stop, missions, API) and the frontend
suites (`frontend/src/sim/spaceflight/*.test.ts`, `src/api/parse.spaceflight.test.ts`, `src/components/ui/missionDesign.test.tsx`,
`src/sim/useSimulation.halt.test.tsx`, `e2e/mission-design.spec.ts`). The end-to-end journey
`frontend/e2e/mission.real-backend.e2e.mjs` (`npm run e2e:mission`) starts the real backend and the real UI in a browser and performs
the whole workflow of section 1, recomputing the final lunar orbit from the state vectors the API returns; it then sends a spacecraft
into the Earth and checks the halt. `frontend/e2e/interplanetary.real-backend.e2e.mjs` (`npm run e2e:interplanetary`) flies V13 and V14
through the interface, from the launch-window chart to an orbit change about Mars, and `frontend/e2e/rendezvous.real-backend.e2e.mjs`
(`npm run e2e:rendezvous`) flies V17 with a push off course and its correction; `frontend/e2e/homeward.real-backend.e2e.mjs` (`npm run e2e:homeward`)
flies home from a polar lunar orbit; `frontend/e2e/apollo.real-backend.e2e.mjs` (`npm run e2e:apollo`) flies V29; `frontend/e2e/gravity-assist.real-backend.e2e.mjs`
(`npm run e2e:gravity-assist`) flies V32; `frontend/e2e/satellites.real-backend.e2e.mjs` (`npm run e2e:satellites`) switches the finer forces on and follows a
sun-synchronous satellite, one that sinks and one that comes down. Counts and results of the last full run are in `docs/ENGINEERING_STATUS.md` §23.

## 8. Assumptions and limitations

- **Gravity of points**, unless flattening and drag are switched on (5.18). Then still: no higher harmonics (no J3, no J22, so no geostationary drift and no frozen
  orbits), no bulge of the Moon, no air of Venus, Mars or Titan, no effect of the Sun on the air, no lift, no heating and no break-up: what comes down reaches the
  ground whole, at its falling speed. Never: solar radiation pressure, relativity, tides.
- **The reference plane is the simulation's x-y plane** (the ecliptic in the presets) unless the equator is chosen, which is known for the eight planets only. The poles
  are fixed in the directions of J2000.0.
- **Surfaces are spheres** of the body's radius; "impact" means the centre-to-centre distance reached the sum of the radii. A
  spacecraft has a nominal radius of 5 m.
- **Engine model:** constant thrust and specific impulse, instant start and stop, perfect pointing, no throttling, no
  ullage or boil-off, one engine per stage. Impulsive burns ignore thrust.
- **Stages** (section 5.16) burn one after another without a pause. A dropped stage is not a body of the universe: it can neither be tracked nor hit
  anything, and it takes no push from the separation. No boosters that burn side by side, no propellant moved between stages.
- **Transfer planner:** only the geometries of sections 5.6, 5.9, 5.14 and 5.17; one departure burn and one insertion burn. To a moon there is no plane
  change (the parking orbit should be in or near the destination's orbit plane: "match the plane of" does this; an inclined one is
  handled only as far as a solution exists within the scan). Between planets there are
  no deep-space manoeuvres and no transfers of more than one revolution. No free-return or low-energy transfers; no launch from the surface; no landing.
- **Flybys** (section 5.17): one per flight, without a burn at the closest approach. No tours, and no second pass by the same body. The search takes from some seconds to half a minute. Designing the way to
  Saturn or Uranus among 21 bodies takes 14 and 25 s on an idle machine and up to 60 s on a busy one, which is the time limit; flying it takes more than a minute.
- **Rendezvous** (section 5.13): two burns and corrections, no attitude, no relative navigation, no docking. The target must coast.
- **A long wait in the parking orbit** is flown, not skipped: the other bodies turn its plane, and it takes time to compute. Design a transfer
  between planets close to its window. In the 21-body preset a year of
  flight between planets takes about 13 s, a year in low Earth orbit about 46 s, and a year without a spacecraft about 40 s.
- **Planning time** is bounded (60 s by default); a plan that cannot be found in time returns `no_solution` with the reason. Transfers
  faster than the fastest ellipse from the parking orbit (about two days to the Moon from low Earth orbit) would need a hyperbolic
  departure and are refused. A requested flight time is the two-body time to the destination's distance; the planned flight is a few
  per cent shorter because the destination's gravity speeds up the last leg.
- **Integrator step criterion.** Universes with a spacecraft (or moons) use IAS15's PRS23 criterion, whose step collapses where a
  body's acceleration passes through zero. That stall is fixed by the guard of section 5.8. What remains: the planner flies copies
  with collisions switched off, so two bodies that would touch in the live universe can pass through each other's centre there, a
  true singularity; such a design ends at its time budget with that reason instead of hanging. And a stall of a kind not seen so
  far would still end at the step time limit (HTTP 503, state rolled back).
- **Manoeuvre preview** in the Manoeuvre panel is two-body about the reference body (labelled so); the mission plan is N-body.
- **Spheres of influence** use the present distance instead of the semi-major axis, and are descriptive only.
- **Limits:** 32 spacecraft, 64 pending nodes and 16 missions per universe.
- **Persistence:** spacecraft, nodes and missions are saved with their universe every 3 s (D-072).
- **Collision policy:** a collision of a spacecraft stops the simulation (section 6); what it does to the spacecraft is not modelled.

## 8a. Independent review

After implementation the backend diff was reviewed by a second, independent pass that had not written the code, with instructions
to look for real defects and to reproduce them. It reported fifteen findings; nine were reproduced with scripts. Thirteen are fixed and
one is reduced (previews still wait for a running step, but being refused is no longer recorded as a failure of the universe),
each with a regression test that reproduces the original failure (`tests/spaceflight/test_review_fixes.py`); the remaining one, the
PRS23 step collapse, was first documented as a limitation and then root-caused and fixed (section 5.8,
`tests/spaceflight/test_step_collapse.py`). The most serious were: a finite burn with almost no propellant left kept thrusting
for the rest of the step; a merger of two unrelated bodies during a burn (legacy-merge universes) redirected the thrust to a
bystander body; the planner's time budget did not cover a far-future departure; and a state could be committed and then fail to
publish for an almost-radial hyperbolic orbit. None affected the validated Earth → Moon scenario (its numbers are unchanged), but
all were reachable through the API.

## 9. Not implemented

More than one flyby, burns at a flyby, and other transfer geometries; lift, aerobraking as a planned manoeuvre and heating at re-entry; gravity harmonics beyond J2;
low-thrust (spiral) trajectory design; attitude dynamics; boosters and other engines that burn side by side; launch; constellation tools; landing and surface
operations; docking; corrections made without being asked for (but for the trim behind a flyby, section 5.17). Asking for any transfer outside the
supported geometry returns `unsupported`; none of these is approximated silently.
