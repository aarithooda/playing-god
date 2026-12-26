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

## 2026-12-26 — Home again (D-076)

- `homeward.py`: from a satellite back to the body it orbits. Earth is the natural destination of a spacecraft at the Moon. The scene marks where the Moon will be at the
  departure, and the plan says why it waits.
- The common parts of the planner for planets were taken out of it first (parking orbit, waiting, description of a plan), with its tests unchanged.
- `npm run e2e:homeward` flies from a polar lunar orbit to 400 × 35,786 km about Earth through the interface. The start-up of the journeys is shared now.

*What the closed forms and the flights showed:*
- The first survey put the arrival 19 m/s too high: it used the mass of Earth and Moon together for the fall, where only Earth's counts.
- The first flight with a finite burn ended 310 km below the ground. The plan had predicted exactly that, without a word. The same method had left every finite insertion at
  Mars and at the Moon 5 to 50 km off its circle since it was written; the test only looked at the semi-major axis. All now end within 100 m.
- From a cold start the solver failed for burns of over 20 minutes. Going there through stronger engines works down to 20 kN for 36 tonnes.
- Mars to Earth after 385 days in a low parking orbit missed by 196 km: 4,700 revolutions amplify round-off. Designed near its window it arrives. That limit was known; the
  test does it the intended way.
- A launch window given for a flight to the Moon was ignored without a word. It is refused with a reason now.

## 2026-12-26 — Vehicles in stages (D-077)

- Up to four stages below a spacecraft, from published figures or typed in. The lowest burns first, is dropped when empty, and the next goes on without a gap. `drive.py` holds the
  arithmetic for the engine and all planners.
- The inspector shows the vehicle as it stands and separates a stage; a burn or the departure of a mission can end with the separation.
- `npm run e2e:apollo`: the Apollo spacecraft on an S-IVB, 3,154 m/s to the Moon on one engine, 819 m/s into lunar orbit on the other, home past Earth at 120 km and 11 km/s.

*What the closed forms and the pictures showed:*
- One number, the propellant left in the whole vehicle, is enough to say which stage burns. Every planner already carried that number, so none of them had to be rebuilt.
- The event list said that the stage had left before it said that the burn had ended. The order was wrong in the engine, not in the list.
- Near a planet the planned path had corners: a coast was sampled evenly in time, and a spacecraft turns by half a revolution in minutes there. It is now sampled where it bends.
- The journey pressed "Advance to the outcome" after a pass by Earth, and nothing came. A flyby is judged at its closest approach; the timeline had promised a stop that does not exist.
- A universe saved in the middle of a burn by the version before could not go on: the burn had no legs. Found by writing one with the old code and reading it with the new;
  the files of both earlier versions now continue to the last digit.
- A test started the whole application and with it opened the universes saved on this machine. Only a start counter had changed. No test can reach them now.
- Three tests of the whole app failed whenever something else used the machine: they had five seconds. The limit only ends a test that hangs, so it is thirty now.

## 2026-12-26 — Long coasts (D-078)

- A simulated year with a spacecraft among 21 bodies takes 13 s instead of 46 s. In orbit about Earth, the Moon or Mars, ten days take between a half and a fifth of the time.
  Where nothing can be gained it is slower: 20 % in a low orbit about Europa, 40 to 80 % in a crowd of 40 crossing rocks.
- `chunking.py`: the closed-orbit argument for every satellite. Moons count as each other's disturbances; a satellite's satellite moves with it.

*Learnt:*
- The plan was a symplectic integrator. Measuring first showed that more than 80 % of the time was spent around the integrator, not in it.
- My first tests of the new bound integrated random systems and watched for contacts. They passed. They also passed with the bound made a hundred times too generous.
  The tests that count check the shells, the disturbance, the sensitivity and the time separately; breaking any of them on purpose now fails one test.
- In a crowd of rocks the new search first cost seven times as much, because it worked out a safe time for pairs that a crossing pair had already overruled. It asks for the hard
  limits first now.

## 2026-12-26 — Past a third body (D-079), and disruptions that merged (D-080)

- Routes past another planet or moon: a survey that compares them with the direct way, the design with every body's gravity, the flight with a trim behind the flyby. In the interface:
  a choice of route in the launch-window explorer, a picture of the way seen from above, the flyby in the mission card and among the nodes.
- Planned paths between planets are drawn about the Sun now. Before, only the ends near the planets were visible.
- `npm run e2e:gravity-assist`: Earth, Venus, Mercury through the interface.

*Went wrong:*
- With 21 bodies the first flight to Mercury failed although plan and flight agreed to a millimetre at the departure: 112 km apart at the arrival. No tolerance would have been
  honest; the plan has a trim now.
- Saturn and Uranus failed by billions of kilometres. To save time every moon was merged into its planet, ours too. Then Uranus failed again, because the response to a shift of
  one metre was measured where the round-off is a kilometre.
- A picture of the finished journey showed 389 km where 400 were asked for: inside the tolerance, so every check was green. The first explanation, a search that stops too early, was
  wrong; undoing it changed nothing. The flight that becomes the plan stops for its samples, and the flyby made ten kilometres of that.
- Two collision tests failed in one full run and passed alone. One had only run out of time on a busy machine. The other had found a fault as old as the fragments: one head-on
  hit in a few hundred ended as a merge. Its ids are random, so it had never failed twice.

*Learnt:*
- A test that fails once and passes twice is a measurement of how rare something is, not of whether it is there.

## 2026-12-26 — Flattened planets and air (D-081)

- Two switches in the Missions panel, off at first: the planets' bulge and the air of the Earth. They act on spacecraft, in the flight and in every design. The
  inspector says how fast an orbit turns and how much height it loses; a new orbit can be given from the planet's equator, so a sun-synchronous one can be asked for.
- `environment.py` with the figures of the eight planets and the density table, each with its source. The contact search learnt what both forces can do to an orbit.
- The typefaces come with the application. The page asked Google's server for them before, and waited for it.
- `npm run e2e:satellites`: Landsat's plane keeps pace with the Sun, a low satellite sinks, a large sail brings it down.

*Went wrong:*
- The first version of the force cost 90 millionths of a second a call, eleven seconds for ten days in a low orbit. Reading every number through REBOUND's Python objects was
  the slow part. One view of the memory of all particles, and leaving out planets whose bulge is not felt, brought it to between one and two seconds.
- The browser journey first said that Landsat had sunk by ten kilometres in five days. It had not: with a bulge the long axis swings by that much within each revolution. The journey
  now takes the size from the energy with the bulge's share: one metre. Its first attempt at that had the axis of the Earth tilted the wrong way.
- The browser journey passed, but the server had answered one step with "took too long". A large sail near the ground needs steps of a tenth of a second; with 100 kg behind 100 m² a step
  of a thousand seconds was not done after a minute. Drag has an upper limit now. While checking that against an integration of my own, a second fault turned up: a falling spacecraft could stop
  half a kilometre below the ground. The engine went back to the touch as if there were no air, and took every other satellite along on the wrong way.
- The journey to Mercury failed once: its trim was 0.119 m/s, and the journey allowed 0.1. Old and new code give the same trims to the last bit, so the new forces were not it. The
  limit was a guess from a few flights; over 160 flights 4 exceed it, and all of the eight largest still arrive. My reason for the trim was wrong as well: not the clock but the last
  digit of the positions, 30 µm at 1 AU. With the origin moved to Earth the scatter after a day falls from 2 mm to 0.0004 mm. The journey now compares the trim with its cause.
- The inspector gave a height lost per revolution for a spacecraft that was already falling. There is no next revolution; it says nothing now.
- The first text for the decision record said that moons would follow their ephemerides less well with the force. The opposite is true. The reason to leave them alone is that it
  would have to be validated again.

*Learnt:*
- A limit in a test needs a reason, not a margin over the first value seen. And an explanation is a hypothesis until something has been measured that could have refuted it.
- "Passed, but one request failed" is a failure. Everything the second fault needed to be found followed from not waving the first one through.
- Two numbers everybody can look up were worth more than ten of my own: the plane of the space station's orbit turns five degrees a day, and it sinks two kilometres a month.

## 2026-12-26 — Node 26 (D-082)
- The owner's new machine has Node 26, and Node 20 is out of support. Everything that names a version says 26 now, GitHub's checks included.
- Ten unit tests failed on it, about the stored theme and the entry sequence: Node's own `localStorage` hid the one of the simulated page. One switch for the test processes.
- *Learnt:* the unchanged code went through the new version first. Type check and build were clean; only the tests showed that something was different.
