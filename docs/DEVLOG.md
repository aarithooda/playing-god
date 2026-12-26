# Development log

Newest first. What was built, what went wrong and what was learnt. Decisions are in [`context/DECISIONS.md`](../context/DECISIONS.md), results of
the test runs in [`ENGINEERING_STATUS.md`](ENGINEERING_STATUS.md). Earlier work: `context/WORKLOG.md` (up to 2026-10-25).

## 2026-12-25: missions between planets (`feature/space-mission-design`)

Started from `6d060b1`. The application could create a spacecraft, burn, and fly to the moon of a planet. It could not fly between planets, say
when to leave, correct a course, or change an orbit without the user working out the burns.

### 1. Transfers between planets, launch windows, corrections (`b835e4d`)
- Lambert solver, survey of departure dates and flight times, design by N-body shooting, mid-course correction.
- Checked against JPL Publication 82-43: five launch energies within 0.074 %, three arrival speeds within 0.005 %.
- *Learnt:* the cheapest cell of the grid is often one no flight can hold (near half a revolution). Windows are now recommended by cost **and** by how
  little they change with the date.

### 2. Speed (`f045c45`, `794a07d`)
- A spacecraft in a parking orbit held the whole universe to 240 s pieces. The limit now follows the spacecraft's own orbit.
- The scan for contacts and the step guard cost 2.4 times less. Trajectories stay identical bit for bit
  (`tests/validation/test_stage11_trajectory_baseline.py`).

### 3. Orbit changes by goal (`6414192`)
- Circularise, move an apsis, reach an orbit, change the inclination, match a plane, escape. Each burn is designed by flying it.

### 4. Launch windows in the interface, advancing to a time (`55a92ce`, `0c4df0c`, `23b378a`, `b51045e`)
- The chart, the best windows, and three steps from a chosen window to a mission. The simulation can be run to a date or to the next burn.
- *Went wrong:* the first version of the pacing measured the fixed cost of a request as if it were work, and crawled. It now separates the two.
- *Went wrong:* the planned path drew the whole wait in the parking orbit with 60 points, which looked like a comb. It now starts at the last revolution.

### 5. The scene was slow (`1112823`)
- 4.5 frames per second with the moons on an integrated GPU: trails drew about 200,000 line segments per frame. They now keep the points their shape
  needs. 27 to 39 frames per second while playing, 60 paused.

### 6. Vehicles and creation (`e2fb753`)
- Five real vehicles; each figure keeps its source, number and unit. Mars Reconnaissance Orbiter was left out because no source states its specific
  impulse, Dawn because this model has no low thrust.
- The form tells what the spacecraft can do before it exists, and fills the tanks for a chosen transfer.

### 7. The course of a mission (`a0082d1`, `878443e`)
- The mission card shows its stops in dates and what is next, checks the course on the way and corrects it.
- *Found while flying it:* after an advance the spacecraft was invisible. The camera's near plane was computed from the committed positions, 2.5 million km
  from the displayed one. The same look showed that the picture stopped up to a step short of the moment it had been asked for.
- *Found by a test written for that:* after a single step, the time until Play was counted as computing time, and the first state crawled. This was
  older than this branch.

### 8. Narrow windows, tests, documentation (`e732b87`, `205f4df` and later)
- The bottom bar overlapped itself between 760 and 1,020 px.
- `npm run e2e:interplanetary` flies Earth to Mars through the interface, pushes the spacecraft off course, corrects it, and recomputes the orbit from
  raw state vectors.
- *Went wrong:* the Moon journey failed. It counted violet pixels in a picture that included the panels, and a new form added pale text. It now counts
  only the free part of the scene. The first explanation (a slow machine) was wrong; measuring the count before the design showed it.
- *Went wrong:* a reason code added to the step-timeout answer also reached the legacy routes, whose shape is pinned. The full suite caught it.

- *Found by sending edge cases to the new routes:* launch windows to Neptune were refused by default (61 years of flight need too many samples), and the
  advice in the refusal could not help. The default range now ends where the samples end, still beyond the Hohmann time.
- *Went wrong:* three browser specs at a time on software rendering starve each other: four failed. With one worker, as the project
  configures it, they pass.

- *Found by a test that failed 1 run in 50* (also before this branch): the projectile aimed at a random fragment is sometimes caught by the main remnant.
  The scenario now checks its premise on a copy. Stepping that copy showed a second, latent defect: a universe copied from a snapshot reused event ids,
  and the step could fail on a division by zero. No route reaches it today; fixed.

### Corrected expectations
Two tests expected a flight time of "3 d 24 h", because the formatter rounded the hours after splitting off the days. The formatter was corrected, and
with it the expected text ("4 d 0 h").

## 2026-12-26 — Meeting another spacecraft (D-075)

The branch is pull request #29, stacked on #28. Its checks passed on GitHub (backend, frontend, stubbed browser tests, the Moon journey).

- `rendezvous.py`: survey with Lambert arcs of many revolutions, shooting on the N-body copy, finite burns, corrections, a check of the approach.
- The mission panel asks for the target and the distance to keep. On the way the mission says how far away the target is.
- `npm run e2e:rendezvous` flies it through the interface, with a push off course.

*What the closed forms and the pictures showed:*
- The first version arrived behind the target every time. When catching up it flew past the target at 59 to 285 m to get there. It now stops on the side it comes from.
- The first tolerance of the shooting (0.5 m) let the pair drift by 7 m per revolution. It is now a centimetre.
- My first test asked for a relative speed below 0.1 m/s. Two spacecraft at rest on one path do not have that. The verdict now measures the distance twice.
- A cost of 372 m/s looked like a defect: 69 was expected. The target was no longer where I thought, because the page had run on. A sweep over the phase
  gave the curve theory asks for, and showed something else: phasing orbits 5 km above the ground. There is a floor now.
- "Advance to the burn (Closest approach…)": an observation was offered as a burn, for flybys too. Fixed.
- Side by side, the two name tags were printed over each other, and the target had two. Fixed.
