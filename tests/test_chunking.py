"""The chunk limit (backend/chunking.py): it must never let two bodies meet unseen, and it must not hold a parked spacecraft to seconds."""
import math
import random

import pytest
import rebound

from backend import chunking
from backend.collisions import add_named_particle
from backend.presets.loader import load_preset
from backend.simulation import CURVATURE_FRACTION, SimulationService
from backend.spaceflight import orbits
from tests.spaceflight.helpers import G, M_EARTH, R_EARTH, add_craft, earth_moon_service, earth_service, node

MU = G * M_EARTH


def about_earth(altitude, e=0.0, nu=0.0, i=0.0, m=1.0e4, r=5.0):
    a = (R_EARTH + altitude) / (1.0 - e)
    pos, vel = orbits.elements_to_state(orbits.Elements(a, e, i, 0.3, 0.2, nu), MU)
    return (m, r, pos, vel)


EARTH = (M_EARTH, R_EARTH, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
MOON = (7.346e22, 1.7374e6, (3.844e8, 0.0, 0.0), (0.0, 1022.0, 0.0))


def limit(*bodies, coasting=None):
    """Everything but the first body (the Earth) may be recognised as confined, unless told otherwise."""
    return chunking.chunk_limit(list(bodies), G, CURVATURE_FRACTION, set(range(1, len(bodies))) if coasting is None else coasting)


def test_a_lone_parked_craft_is_not_limited_and_the_moon_limits_it_to_hours():
    assert limit(EARTH, about_earth(300e3)) > 1e9  # nothing perturbs it
    with_moon = limit(EARTH, about_earth(300e3), MOON)
    assert 3600.0 < with_moon < 1.0e7
    curvature = math.sqrt(8 * CURVATURE_FRACTION * R_EARTH / (MU / (R_EARTH + 300e3) ** 2))
    assert with_moon > 50 * curvature


@pytest.mark.parametrize("craft", [
    about_earth(-200e3, e=0.02, nu=math.pi),  # the periapsis is below the surface
    about_earth(300e3, e=1.5, nu=-1.0),  # an unbound approach
    (1.0e4, 5.0, (R_EARTH + 300e3, 0.0, 0.0), (0.0, 0.0, 0.0)),  # falling
])
def test_an_orbit_that_can_reach_the_surface_keeps_the_strict_limit(craft):
    a_rel = MU / orbits.norm(craft[2]) ** 2
    gap, v = orbits.norm(craft[2]) - R_EARTH - 5.0, orbits.norm(craft[3])
    strict = max(math.sqrt(8 * CURVATURE_FRACTION * (R_EARTH + 5.0) / a_rel), 0.5 * (-v + math.sqrt(v * v + 2 * a_rel * gap)) / a_rel)
    assert limit(EARTH, craft) == pytest.approx(strict, rel=2e-3)


def test_thrust_ends_the_confinement():
    craft = about_earth(300e3)
    assert limit(EARTH, craft, coasting=()) < 300.0
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400e3, thrust=2000.0)
    assert svc._chunk_limit() > 1e6
    svc.add_maneuver(c.id, node(at="now", mode="finite", progradeMPerS=-300.0))
    svc.step(5.0)
    assert svc._flight.executing() and svc._chunk_limit() < 300.0


def test_two_craft_on_crossing_orbits_are_not_relaxed_and_on_separate_shells_they_are():
    low, crossing, high = about_earth(300e3), about_earth(300e3, i=1.0, nu=3.0), about_earth(900e3, i=1.0)
    assert limit(EARTH, low, high) > 1.0e4
    assert limit(EARTH, low, crossing) < 5.0e3


def test_the_limit_never_hides_a_contact():
    """Random systems (a planet, moons, craft on random orbits, many of them doomed): integrate freely for the allowed time and watch the
    distance of every pair densely. Whenever two bodies meet, the limit must have been the strict one (short enough for the swept test)."""
    rng = random.Random(63)
    relaxed = met = 0
    for _ in range(70):
        bodies = [EARTH]
        for _k in range(rng.randint(0, 2)):
            d, phase = 10.0 ** rng.uniform(7.6, 8.8), rng.uniform(0, 6.28)
            v = math.sqrt(MU / d) * rng.uniform(0.5, 1.3)
            bodies.append((10.0 ** rng.uniform(19, 23), 1.0e6, (d * math.cos(phase), d * math.sin(phase), 0.0), (-v * math.sin(phase), v * math.cos(phase), 0.0)))
        for _k in range(rng.randint(1, 3)):
            bodies.append(about_earth(10.0 ** rng.uniform(4.5, 7.5), e=rng.uniform(0, 0.8), nu=rng.uniform(0, 6.28), i=rng.uniform(0, 3.0)))
        allowed = min(limit(*bodies), 2.0e5)
        n = len(bodies)
        strict = math.inf
        acc = chunking.Accelerations(bodies, G)
        for i in range(n):
            for j in range(i + 1, n):
                a_rel = math.dist(acc[i], acc[j])
                strict = min(strict, math.sqrt(8 * CURVATURE_FRACTION * (bodies[i][1] + bodies[j][1]) / a_rel))
        if allowed <= strict * (1 + 1e-9):
            continue
        relaxed += 1
        sim = rebound.Simulation()
        sim.G = G
        for k, (m, r, x, v) in enumerate(bodies):
            add_named_particle(sim, f"b{k}", m=m, r=r, x=x[0], y=x[1], z=x[2], vx=v[0], vy=v[1], vz=v[2])
        closest = {}
        for s in range(1, 251):
            sim.integrate(allowed * s / 250)
            for i in range(n):
                for j in range(i + 1, n):
                    p, q = sim.particles[i], sim.particles[j]
                    gap = math.dist((p.x, p.y, p.z), (q.x, q.y, q.z)) - p.r - q.r
                    closest[i, j] = min(gap, closest.get((i, j), math.inf))
        if min(closest.values()) <= 0.0:
            met += 1
    assert relaxed > 20  # the property was really exercised
    assert met == 0


def simulated(bodies):
    sim = rebound.Simulation()
    sim.G = G
    for k, (m, r, x, v) in enumerate(bodies):
        add_named_particle(sim, f"b{k}", m=m, r=r, x=x[0], y=x[1], z=x[2], vx=v[0], vy=v[1], vz=v[2])
    return sim


def closed_orbits(bodies, eligible=None):
    pulls = [sum(G * m / math.dist(x, y) ** 2 for k, (m, _, x, _) in enumerate(bodies) if k != i) for i, (_, _, y, _) in enumerate(bodies)]
    return chunking.ClosedOrbits(bodies, chunking.Accelerations(bodies, G), pulls, G, set(range(len(bodies))) if eligible is None else eligible)


def apsides(sim, i, p):
    c, e = sim.particles[i], sim.particles[p]
    el = orbits.state_to_elements((c.x - e.x, c.y - e.y, c.z - e.z), (c.vx - e.vx, c.vy - e.vy, c.vz - e.vz), G * (c.m + e.m))
    return el.periapsis, el.apoapsis


def test_the_confined_orbit_stays_between_its_apsides_for_the_allowed_time():
    """The bound itself: the drift of both apsides stays below a tenth of the margin under the Moon's tide."""
    bodies = [EARTH, about_earth(800e3, e=0.1, nu=1.0, i=0.5), MOON]
    closed = closed_orbits(bodies)
    home = closed.orbit(1)
    room = home.periapsis - R_EARTH - 5.0
    held = closed.holds((1,), room)
    assert home.primary == 0 and held > 3600.0
    sim = simulated(bodies)
    for s in range(1, 200):
        sim.integrate(held * s / 200)
        periapsis, apoapsis = apsides(sim, 1, 0)
        assert abs(periapsis - home.periapsis) < 0.1 * room and abs(apoapsis - home.apoapsis) < 0.1 * room


# ---------- moons and planets of a universe with a spacecraft ----------
def preset(name="solar-system-moons-j2000"):
    """(names, bodies) of a preset, heaviest first as it comes."""
    rows = load_preset(name).bodies
    return [b.id for b in rows], [(b.massKg, b.radiusM, tuple(b.positionM), tuple(b.velocityMPerS)) for b in rows]


def about(bodies, primary, altitude, m=1.0e4, e=0.0, i=0.0, nu=0.0):
    mp, rp, xp, vp = bodies[primary]
    a = (rp + altitude) / (1.0 - e)
    x, v = orbits.elements_to_state(orbits.Elements(a, e, i, 0.4, 0.1, nu), G * mp)
    return (m, 5.0, tuple(p + q for p, q in zip(xp, x)), tuple(p + q for p, q in zip(vp, v)))


def test_every_moon_of_the_solar_system_is_on_a_closed_orbit_about_its_planet():
    names, bodies = preset()
    closed = closed_orbits(bodies)
    parent = {b.id: b.primaryId for b in load_preset("solar-system-moons-j2000").bodies}
    for i, name in enumerate(names):
        if parent[name] is not None:
            assert names[closed.orbit(i).primary] == parent[name]
    assert closed.orbit(names.index("body-sun")) is None


@pytest.mark.parametrize("where", [None, ("body-earth", 300e3), ("body-moon", 100e3), ("body-europa", 200e3), ("body-jupiter", 5.0e7), ("body-titan", 1.5e6)])
def test_the_moons_do_not_hold_the_solar_system_to_minutes(where):
    """Phobos alone held it to 1,153 s. None of the moons can reach anything within ten hours. A craft in a low orbit about a moon has less time, because
    the planet's tide can move its small margin; then its own orbit sets the limit, and nothing else."""
    names, bodies = preset()
    if where is not None:
        bodies = [*bodies, about(bodies, names.index(where[0]), where[1])]
    assert limit(*bodies, coasting=()) < 1.2e3
    everything = limit(*bodies, coasting=set(range(len(bodies))))
    if where is None or where[0] in ("body-earth", "body-jupiter"):
        assert everything > 3.6e4
    else:
        craft, moon = len(bodies) - 1, names.index(where[0])
        assert everything == max(closed_orbits(bodies).clear(craft, moon, bodies[moon][1] + 5.0), limit(bodies[moon], bodies[craft], coasting=()))


def test_the_moons_stay_in_their_shells_for_the_allowed_time():
    """What the limit of the Solar System rests on, watched in a free integration of that length: no apsis moves by more than its share."""
    names, bodies = preset()
    closed = closed_orbits(bodies)
    allowed = limit(*bodies, coasting=set(range(len(bodies))))
    moons = [i for i in range(len(bodies)) if closed.orbit(i) is not None and closed.orbit(i).primary != names.index("body-sun")]
    assert len(moons) == 12
    rooms = {}
    for i in moons:
        o = closed.orbit(i)
        rooms[i] = min([o.periapsis - bodies[o.primary][1] - bodies[i][1],
                        *(closed.apart(i, j)[0] for j in moons if j != i and closed.orbit(j).primary == o.primary)])
        assert rooms[i] > 0.0 and closed.holds((i,), rooms[i]) >= allowed * 0.999
    sim = simulated(bodies)
    for s in range(1, 60):
        sim.integrate(allowed * s / 60)
        for i in moons:
            o = closed.orbit(i)
            periapsis, apoapsis = apsides(sim, i, o.primary)
            assert abs(periapsis - o.periapsis) < 0.1 * rooms[i] and abs(apoapsis - o.apoapsis) < 0.1 * rooms[i], names[i]


# The pieces of the argument one by one: real disturbances mostly cancel, so an integration does not notice a bound that is far too generous.
def family(rng):
    """A planet with moons, some of them with moons of their own: (bodies, parents, place), `place()` puts every body at a random point of its orbit."""
    bodies, parents, ellipses = [(M_EARTH, R_EARTH, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))], [None], [None]

    def add(parent, a, m):
        el = (a, rng.uniform(0.0, 0.2), rng.uniform(0.0, 0.4), rng.uniform(0, 6.28), rng.uniform(0, 6.28))
        x, v = orbits.elements_to_state(orbits.Elements(*el, rng.uniform(0, 6.28)), G * (bodies[parent][0] + m))
        _, _, xp, vp = bodies[parent]
        bodies.append((m, 1.0e5, tuple(p + q for p, q in zip(xp, x)), tuple(p + q for p, q in zip(vp, v))))
        parents.append(parent)
        ellipses.append(el)

    a = rng.uniform(5.0e7, 1.0e8)
    for _ in range(rng.randint(2, 4)):
        m = 10.0 ** rng.uniform(19.5, 21.5)
        add(0, a, m)
        hill, moon = a * (m / (3.0 * M_EARTH)) ** (1.0 / 3.0), len(bodies) - 1
        if rng.random() < 0.6:
            add(moon, hill * rng.uniform(0.1, 0.35), 10.0 ** rng.uniform(4, 16))
        a *= rng.uniform(1.15, 2.0)

    def place():
        at = [(0.0, 0.0, 0.0)]
        for i in range(1, len(bodies)):
            x, _ = orbits.elements_to_state(orbits.Elements(*ellipses[i], rng.uniform(0, 6.28)), G * (bodies[parents[i]][0] + bodies[i][0]))
            at.append(tuple(p + q for p, q in zip(at[parents[i]], x)))
        return at
    return bodies, parents, place


def test_no_two_bodies_come_closer_than_their_shells_say():
    rng, tightest, pairs = random.Random(5), math.inf, 0
    for _ in range(60):
        bodies, parents, place = family(rng)
        closed = closed_orbits(bodies)
        if [None if (o := closed.orbit(i)) is None else o.primary for i in range(len(bodies))] != parents:
            continue
        spots = [place() for _ in range(400)]
        for i in range(len(bodies)):
            for j in range(i + 1, len(bodies)):
                least, closest = closed.apart(i, j)[0], min(math.dist(at[i], at[j]) for at in spots)
                assert closest >= least * (1 - 1e-9) if least > 0 else True
                pairs += 1
                if least > 0:
                    tightest = min(tightest, closest / least)
    assert pairs > 300 and tightest < 1.02  # it is a bound, and not an idle one


def test_no_disturbance_is_stronger_than_its_bound():
    rng, ratios = random.Random(6), []
    for _ in range(60):
        bodies, parents, place = family(rng)
        closed = closed_orbits(bodies)
        for b in range(1, len(bodies)):
            o = closed.orbit(b)
            if o is None or o.primary != parents[b]:
                continue
            drift, lasts, _ = closed._disturbance(b)
            bound = drift / (chunking.SPARE * o.sensitivity)
            for at in [[x[2] for x in bodies]] + ([place() for _ in range(60)] if lasts == math.inf else []):
                pull = [0.0, 0.0, 0.0]
                for k, (m, *_rest) in enumerate(bodies):
                    if k not in (b, o.primary):
                        db, dp = math.dist(at[k], at[b]), math.dist(at[k], at[o.primary])
                        for c in range(3):
                            pull[c] += G * m * ((at[k][c] - at[b][c]) / db ** 3 - (at[k][c] - at[o.primary][c]) / dp ** 3)
                assert orbits.norm(pull) <= bound * (1 + 1e-9)
                ratios.append(orbits.norm(pull) / bound)
    assert len(ratios) > 1000 and max(ratios) > 0.2


def test_no_push_moves_an_apsis_further_than_the_sensitivity_says():
    rng, largest = random.Random(8), 0.0
    for _ in range(4000):
        el = orbits.Elements(10.0 ** rng.uniform(6.9, 9), rng.uniform(0.0, 0.9), 0.3, 0.1, 0.2, rng.uniform(0, 6.28))
        x, v = orbits.elements_to_state(el, G * (M_EARTH + 1.0e4))
        o = closed_orbits([EARTH, (1.0e4, 5.0, x, v)]).orbit(1)
        size = 1.0e-7 * orbits.norm(v)
        push = orbits.unit(tuple(rng.gauss(0, 1) for _ in range(3))) if rng.random() < 0.7 else orbits.unit(v)
        after = closed_orbits([EARTH, (1.0e4, 5.0, x, tuple(p + size * q for p, q in zip(v, push)))]).orbit(1)
        moved = max(abs(after.periapsis - o.periapsis), abs(after.apoapsis - o.apoapsis)) / (o.sensitivity * size)
        largest = max(largest, moved)
    assert 0.7 < largest < 1.001


def test_an_orbit_that_has_drifted_is_not_more_sensitive_than_allowed_for():
    rng = random.Random(10)
    for _ in range(3000):
        periapsis, e = 10.0 ** rng.uniform(6.9, 9), rng.uniform(0.0, 0.7)
        apoapsis = periapsis * (1.0 + e) / (1.0 - e)
        room = periapsis - R_EARTH  # an apsis may move by a tenth of the room above the ground, at most
        moved = [periapsis + 0.1 * room * rng.uniform(-1, 1), apoapsis + 0.1 * room * rng.uniform(-1, 1)]
        low, high = min(moved), max(moved)

        def sensitivity(q, big):
            x, v = orbits.elements_to_state(orbits.Elements(0.5 * (q + big), (big - q) / (big + q), 0.1, 0.0, 0.0, 1.0), G * (M_EARTH + 1.0e4))
            return closed_orbits([EARTH, (1.0e4, 5.0, x, v)]).orbit(1).sensitivity
        assert sensitivity(low, high) <= chunking.SPARE * sensitivity(periapsis, apoapsis)


def test_a_time_leaves_four_fifths_of_the_room_and_rests_on_nothing_that_fails_sooner():
    rng, checked = random.Random(9), 0
    for _ in range(40):
        bodies, _, _ = family(rng)
        closed = closed_orbits(bodies)
        for i in range(len(bodies)):
            for j in range(i + 1, len(bodies)):
                least, on = closed.apart(i, j)
                room = least * rng.choice((1.0, 1.0e-2, 1.0e-4))
                time = closed.holds(on, room)
                if not time > 0.0:
                    continue
                checked += 1
                assert sum(closed._disturbance(k)[0] for k in on) * time <= 0.2 * room * (1 + 1e-9)
                seen, todo = set(on), list(on)
                while todo:  # everything it rests on, however indirectly, is still in place at that time
                    _, lasts, rests = closed._disturbance(todo.pop())
                    assert time <= lasts
                    for bodies_used, room in rests:
                        assert sum(closed._disturbance(k)[0] for k in bodies_used) * time <= 0.1 * room * (1 + 1e-9)
                        todo += [k for k in bodies_used if k not in seen]
                        seen.update(bodies_used)
    assert checked > 200


def test_the_distances_assumed_are_those_that_are_left():
    c = chunking
    assert 2.0 * c.DRIFT_KEPT <= 1.0 - c.KEPT + 1e-12  # two orbits drifting towards each other
    assert c.GEOMETRY_SPEED + 0.5 * c.GEOMETRY_FALL ** 2 <= 1.0 - c.KEPT  # a body that comes nearer at its present speed and acceleration
    assert 2.0 * c.DRIFT_ROOM < 1.0  # room is left between two bodies that must not touch


def test_moons_whose_orbits_cross_are_watched_closely():
    names, bodies = preset()
    europa, jupiter = names.index("body-europa"), names.index("body-jupiter")
    crossing = list(bodies)
    mj, _, xj, vj = bodies[jupiter]
    x, v = orbits.elements_to_state(orbits.Elements(6.0e8, 0.4, 0.0, 0.0, 0.0, 2.0), G * mj)
    crossing[europa] = (bodies[europa][0], bodies[europa][1], tuple(a + b for a, b in zip(xj, x)), tuple(a + b for a, b in zip(vj, v)))
    assert limit(*crossing, coasting=set(range(len(bodies)))) < 2.0e4  # as without the closed orbits
    assert closed_orbits(crossing).apart(europa, names.index("body-io"))[0] < 0.0


def test_families_of_moons_never_meet_unseen():
    """Like the random systems above, with heavy moons on neighbouring, touching and crossing orbits, and craft among them and about them."""
    rng = random.Random(11)
    relaxed = 0
    for _ in range(120):
        bodies, a = [EARTH], rng.uniform(1.0e7, 5.0e7)
        for _k in range(rng.randint(2, 4)):
            m, e = 10.0 ** rng.uniform(16, 21.5), rng.uniform(0.0, 0.15)
            x, v = orbits.elements_to_state(orbits.Elements(a, e, rng.uniform(0, 0.2), rng.uniform(0, 6), rng.uniform(0, 6), rng.uniform(0, 6)), G * (M_EARTH + m))
            bodies.append((m, 1.0e6 * (m / 1e22) ** (1 / 3), x, v))
            a *= rng.uniform(1.05, 2.2)
        bodies.append(about(bodies, rng.randrange(len(bodies)), 10.0 ** rng.uniform(5, 6.5), e=rng.uniform(0, 0.3), nu=rng.uniform(0, 6)))
        n = len(bodies)
        free, plain = limit(*bodies, coasting=set(range(n))), limit(*bodies, coasting=())
        assert free >= plain
        if free < 1.5 * plain:
            continue
        relaxed += 1
        sim = simulated(bodies)
        for s in range(1, 301):
            sim.integrate(min(free, 1.0e6) * s / 300)
            ps = [(p.x, p.y, p.z, p.r) for p in sim.particles]
            assert all(math.dist(ps[i][:3], ps[j][:3]) > ps[i][3] + ps[j][3] for i in range(n) for j in range(i + 1, n))
    assert relaxed > 20


def test_a_month_among_the_moons_is_a_handful_of_chunks_with_a_craft_and_unchanged_without(monkeypatch):
    calls = []
    original = SimulationService._chunk_limit
    monkeypatch.setattr(SimulationService, "_chunk_limit", lambda self: calls.append(1) or original(self))
    counts = {}
    for craft in (False, True):
        svc = SimulationService()
        svc.step_time_limit_s = 600.0
        p = load_preset("solar-system-moons-j2000")
        svc.load_bodies(p.bodies, history_mode=p.history_mode, sample_interval_s=1.0e9)
        if craft:
            add_craft(svc, "body-sun", 1.0e11)
        calls.clear()
        svc.step(5 * 86400.0)
        counts[craft] = len(calls)
        assert svc.last_detection["degradedChunks"] == 0
    assert counts[False] > 350 and counts[True] < 20


def test_a_parked_craft_costs_few_chunks(monkeypatch):
    """The reason for all this: a month in a low orbit is a handful of chunks, not eleven thousand."""
    svc = earth_moon_service(interval=1.0e7)
    add_craft(svc, "body-earth", 300e3)
    calls = []
    original = SimulationService._chunk_limit
    monkeypatch.setattr(SimulationService, "_chunk_limit", lambda self: calls.append(1) or original(self))
    svc.step(2.0e6)
    assert len(calls) < 400
    assert svc.last_detection["degradedChunks"] == 0


def test_the_pair_scan_skips_nothing_that_matters():
    """The scan leaves out pairs that cannot set the limit: the result must equal, to the last bit, the plain minimum over all pairs."""
    rng = random.Random(7)
    for _ in range(400):
        scale = 10.0 ** rng.uniform(6, 12)
        bodies = [(10.0 ** rng.uniform(3, 30), 10.0 ** rng.uniform(0, 7), tuple(rng.gauss(0, scale) for _ in range(3)),
                   tuple(rng.gauss(0, 10.0 ** rng.uniform(1, 5)) for _ in range(3))) for _ in range(rng.randint(2, 12))]
        acc = chunking.Accelerations(bodies, G)
        plain = math.inf
        for i, (_, ri, xi, vi) in enumerate(bodies):
            for j in range(i + 1, len(bodies)):
                _, rj, xj, vj = bodies[j]
                a, gap = math.dist(acc[i], acc[j]), math.dist(xi, xj) - (ri + rj)
                pair = math.sqrt(8.0 * CURVATURE_FRACTION * (ri + rj) / a)
                if gap > 0.0:
                    v = math.dist(vi, vj)
                    pair = max(pair, 0.5 * (-v + math.sqrt(v * v + 2.0 * a * gap)) / a)
                plain = min(plain, pair)
        assert limit(*bodies, coasting=()) == plain


def test_the_guard_reads_the_step_criterion_rebound_uses():
    """`uses_prs23` reads the field directly: it must agree with REBOUND's own attribute, whichever way the mode was set."""
    from backend.collisions import uses_prs23

    sim = rebound.Simulation()
    sim.integrator = "ias15"
    for mode in ("global", "prs23", "individual", "aarseth85", "prs23"):
        sim.integrator.adaptive_mode = mode
        assert uses_prs23(sim) == (mode == "prs23") == (str(sim.integrator.adaptive_mode).upper() == "PRS23")
