"""The chunk limit (backend/chunking.py): it must never let two bodies meet unseen, and it must not hold a parked spacecraft to seconds."""
import math
import random

import pytest
import rebound

from backend import chunking
from backend.collisions import add_named_particle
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
    assert 3600.0 < with_moon < 1.0e6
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


def test_the_confined_orbit_stays_between_its_apsides_for_the_allowed_time():
    """The bound itself: the drift of both apsides stays below a tenth of the margin under the Moon's tide."""
    bodies = [EARTH, about_earth(800e3, e=0.1, nu=1.0, i=0.5), MOON]
    home = chunking.confinement(bodies, chunking.Accelerations(bodies, G), G, 1, 0)
    room = home.periapsis - R_EARTH - 5.0
    held = home.holds(room)
    sim = rebound.Simulation()
    sim.G = G
    for k, (m, r, x, v) in enumerate(bodies):
        add_named_particle(sim, f"b{k}", m=m, r=r, x=x[0], y=x[1], z=x[2], vx=v[0], vy=v[1], vz=v[2])
    for s in range(1, 200):
        sim.integrate(held * s / 200)
        c, e = sim.particles[1], sim.particles[0]
        el = orbits.state_to_elements((c.x - e.x, c.y - e.y, c.z - e.z), (c.vx - e.vx, c.vy - e.vy, c.vz - e.vz), MU)
        assert abs(el.periapsis - home.periapsis) < 0.1 * room and abs(el.apoapsis - home.apoapsis) < 0.1 * room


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
