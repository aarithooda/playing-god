"""The launch-window survey (backend/spaceflight/windows.py): model reduction, interpolation, burns, planes and refusals."""
import math

import pytest

from backend.simulation import InitialBody, SimulationService, _copy_sim
from backend.spaceflight import orbits, windows
from backend.spaceflight.dynamics import build_hierarchy, gravitators, particle_index
from backend.spaceflight.windows import Survey, WindowError, WindowRequest, WindowTimeout, analyse
from tests.spaceflight.helpers import G, R_EARTH, add_craft

M_SUN, AU = 1.98847e30, 1.495978707e11
MU = G * M_SUN


def planet(name, m, r, a, phase, inclination=0.0, **extra) -> InitialBody:
    v = math.sqrt(MU / a)
    c, s, ci, si = math.cos(phase), math.sin(phase), math.cos(inclination), math.sin(inclination)
    return InitialBody(id=f"body-{name.lower()}", name=name, kind="planet", massKg=m, radiusM=r, positionM=(a * c, a * s * ci, a * s * si),
                       velocityMPerS=(-v * s, v * c * ci, v * c * si), colorHex="#ffffff", **extra)


def system(*bodies) -> SimulationService:
    svc = SimulationService()
    sun = InitialBody(id="body-sun", name="Sun", kind="star", massKg=M_SUN, radiusM=6.957e8, positionM=(0.0, 0.0, 0.0), velocityMPerS=(0.0, 0.0, 0.0),
                      colorHex="#ffffff")
    svc.load_bodies([sun, *bodies], history_mode="grid", sample_interval_s=432000.0)
    return svc


def two_planets(**kwargs) -> SimulationService:
    """Circular, coplanar, nearly massless: the textbook Hohmann case."""
    return system(planet("Inner", 1.0e20, 1.0e6, AU, 0.0), planet("Outer", 1.0e20, 1.0e6, 1.5 * AU, 1.0, **kwargs))


def request(**kwargs) -> WindowRequest:
    return WindowRequest(**{**dict(origin_id="body-inner", destination_id="body-outer", parking_altitude_m=1.0e5, periapsis_altitude_m=1.0e5), **kwargs})


def test_coplanar_circles_give_the_hohmann_transfer():
    """The cheapest transfer between coplanar circles is Hohmann's: excess speeds, flight time and phase are all closed forms."""
    result = analyse(two_planets()._sim, set(), request(capture="circular"))
    best = result["opportunities"][0]
    h = orbits.hohmann(MU, AU, 1.5 * AU)
    assert best["departureExcessSpeedMPerS"] == pytest.approx(h.dv1, rel=1e-3)
    assert best["arrivalExcessSpeedMPerS"] == pytest.approx(h.dv2, rel=1e-3)
    assert best["flightTimeS"] == pytest.approx(h.transfer_time, rel=0.02)
    assert best["transferAngleDeg"] == pytest.approx(180.0, abs=2.5)
    n1, n2 = math.sqrt(MU / AU ** 3), math.sqrt(MU / (1.5 * AU) ** 3)
    ahead = math.pi - n2 * h.transfer_time  # where the outer planet must be at departure
    wait, synodic = ((1.0 - ahead) % (2 * math.pi)) / (n1 - n2), 2 * math.pi / (n1 - n2)
    assert best["departureS"] == pytest.approx(wait, abs=6 * 86400.0)  # the search spans two equal windows: the earlier one is offered first
    assert result["synodicPeriodS"] == pytest.approx(synodic, rel=1e-6)
    assert any(o["departureS"] == pytest.approx(wait + synodic, abs=6 * 86400.0) for o in result["opportunities"])


def test_burns_at_both_ends_follow_from_the_excess_speeds():
    mu, r, v_inf = 3.986004418e14, 6.671e6, 3000.0
    burnout = windows.departure_delta_v(mu, r, v_inf) + orbits.circular_speed(mu, r)
    assert 0.5 * burnout ** 2 - mu / r == pytest.approx(0.5 * v_inf ** 2, rel=1e-12)  # the energy is that of the excess speed
    assert windows.insertion_delta_v(mu, r, r, v_inf) == pytest.approx(windows.departure_delta_v(mu, r, v_inf), rel=1e-12)
    assert windows.insertion_delta_v(mu, r, 10 * r, v_inf) < windows.insertion_delta_v(mu, r, r, v_inf)
    assert windows.insertion_delta_v(mu, r, None, v_inf) == 0.0


def test_the_parking_plane_contains_the_departure_direction():
    pole = (0.0, -math.sin(0.4), math.cos(0.4))
    for s in ((1.0, 2.0, 0.3), (-0.2, 0.1, 0.9), (0.0, -1.0, -0.5)):
        i, raan = windows.parking_plane(s, pole)
        normal = (math.sin(i) * math.sin(raan), -math.sin(i) * math.cos(raan), math.cos(i))
        assert orbits.dot(normal, orbits.unit(s)) == pytest.approx(0.0, abs=1e-12)
        # least inclined to the reference plane: the angle left is the latitude of the direction over that plane
        assert orbits.plane_angle(normal, pole) == pytest.approx(abs(math.asin(orbits.dot(orbits.unit(s), pole))), abs=1e-9)
    windows.parking_plane(pole, pole)  # along the pole: any plane through it, no failure


def test_moons_are_merged_into_their_planet_and_nothing_else_changes():
    moon_v = math.sqrt(G * 6.0e24 / 4.0e8)
    p = planet("Inner", 6.0e24, 6.4e6, AU, 0.0)
    moon = InitialBody(id="body-luna", name="Luna", kind="planet", massKg=7.0e22, radiusM=1.7e6, positionM=(p.positionM[0], p.positionM[1] + 4.0e8, 0.0),
                       velocityMPerS=(p.velocityMPerS[0] - moon_v, p.velocityMPerS[1], 0.0), colorHex="#ffffff")
    svc = system(p, moon, planet("Outer", 6.0e23, 3.4e6, 1.5 * AU, 1.0))
    craft = add_craft(svc, "body-inner", 400.0e3)
    other = add_craft(svc, "body-outer", 400.0e3)
    sim = svc._sim
    before = [(q.name, q.m, q.x, q.vx) for q in sim.particles]
    hierarchy = build_hierarchy(gravitators(sim, {craft.id, other.id}))
    c = windows.simplified(sim, hierarchy, "body-sun", craft_ids={craft.id, other.id}, craft_id=craft.id)
    assert {q.name for q in c.particles} == {"body-sun", "body-inner", "body-outer", craft.id}
    assert [(q.name, q.m, q.x, q.vx) for q in sim.particles] == before  # the universe itself is untouched
    kept = windows.simplified(sim, hierarchy, "body-sun", keep={"body-luna"}, craft_ids={craft.id, other.id}, craft_id=craft.id)
    assert "body-luna" in {q.name for q in kept.particles}

    def total(s, names):
        rows = [s.particles[particle_index(s, n)] for n in names]
        return [sum(q.m for q in rows)] + [sum(q.m * getattr(q, k) for q in rows) for k in ("x", "y", "vx", "vy")]

    assert total(c, ["body-inner"]) == pytest.approx(total(sim, ["body-inner", "body-luna"]), rel=1e-12)

    def about_planet(s):
        a, b = s.particles[particle_index(s, craft.id)], s.particles[particle_index(s, "body-inner")]
        return (a.x - b.x, a.y - b.y, a.vx - b.vx, a.vy - b.vy)

    assert about_planet(c) == pytest.approx(about_planet(sim), abs=1e-3)  # the parking orbit moved with its planet


def test_interpolated_positions_match_the_integration():
    svc = two_planets()
    survey = Survey(svc._sim, set(), request())
    t = 0.37 * survey.last
    c = _copy_sim(svc._sim)
    c.integrate(t)
    a, s = c.particles[particle_index(c, "body-outer")], c.particles[0]
    r, v = survey.ephemeris.state("body-outer", t)
    assert orbits.norm(orbits.sub(r, (a.x - s.x, a.y - s.y, a.z - s.z))) < 1e-7 * AU
    assert orbits.norm(orbits.sub(v, (a.vx - s.vx, a.vy - s.vy, a.vz - s.vz))) < 1e-6 * orbits.norm(v)


def test_every_transfer_of_the_grid_says_which_parking_orbit_leaves_for_it():
    """The plane tables agree with the one the same transfer gets when it is described in full."""
    sim = two_planets(inclination=0.1)._sim
    survey = Survey(sim, set(), request(departures=8, flights=8))
    departures, flights, rows = survey.grid()
    result = analyse(sim, set(), request(departures=8, flights=8))
    for j in range(8):
        for k in range(8):
            assert result["departuresS"][k] == departures[k] and result["flightTimesS"][j] == flights[j]
            if rows[j][k] is None:
                assert result["parkingInclinationDeg"][j][k] is None
                continue
            plane = survey.describe(rows[j][k])["parkingPlane"]
            assert result["parkingInclinationDeg"][j][k] == pytest.approx(plane["inclinationDeg"], abs=1e-4)
            assert (result["parkingRaanDeg"][j][k] - plane["raanDeg"] + 180.0) % 360.0 == pytest.approx(180.0, abs=1e-4)


def test_the_grid_is_rectangular_and_every_opportunity_is_a_local_optimum():
    survey = Survey(two_planets(inclination=0.05)._sim, set(), request(departures=40, flights=30))
    departures, flights, rows = survey.grid()
    assert len(rows) == 30 and all(len(row) == 40 for row in rows)
    assert departures[0] == survey.first and departures[-1] == pytest.approx(survey.last)
    best = survey.opportunities(departures, flights, rows)
    assert best and [round(p.total) for p in best] == sorted(round(p.total) for p in best)
    for p in best:
        for dt, df in ((3e4, 0.0), (-3e4, 0.0), (0.0, 3e4), (0.0, -3e4)):
            if survey.first <= p.departure_s + dt <= survey.last and survey.min_flight <= p.flight_s + df <= survey.max_flight:
                assert survey.point(p.departure_s + dt, p.flight_s + df).total >= p.total - 1e-3


@pytest.mark.parametrize("change, text", [
    (dict(destination_id="body-inner"), "same body"), (dict(destination_id="body-sun"), "orbit the same body"), (dict(destination_id="body-x"), "does not exist"),
    (dict(min_flight_s=5e7, max_flight_s=4e7), "shortest flight time"), (dict(parking_altitude_m=1e10), "sphere of influence"),
    (dict(departure_span_s=1e12), "too long"),
])
def test_refusals_say_why(change, text):
    with pytest.raises(WindowError, match=text):
        Survey(two_planets()._sim, set(), request(**change))


def test_a_far_planet_is_surveyed_by_default_with_flight_times_that_fit():
    """Neptune's distance: twice the Hohmann time (61 years) needs more samples than one survey takes, so the default range ends earlier, but still
    beyond the Hohmann time; the cheapest transfer is found. What is asked for explicitly is never shortened, and the refusal says what would help."""
    svc = system(planet("Inner", 1.0e20, 1.0e6, AU, 0.0), planet("Outer", 1.0e20, 1.0e6, 30.07 * AU, 1.0))
    h = orbits.hohmann(MU, AU, 30.07 * AU)
    survey = Survey(svc._sim, set(), request())
    assert 1.1 * h.transfer_time < survey.max_flight < 2.0 * h.transfer_time
    best = analyse(svc._sim, set(), request(capture="circular"))["opportunities"][0]
    assert best["departureExcessSpeedMPerS"] == pytest.approx(h.dv1, rel=2e-3) and best["flightTimeS"] == pytest.approx(h.transfer_time, rel=0.05)
    with pytest.raises(WindowError, match="shorter flight times"):
        Survey(svc._sim, set(), request(max_flight_s=2.0 * h.transfer_time))


def test_a_planet_and_its_moon_are_not_siblings():
    svc = system(planet("Inner", 6.0e24, R_EARTH, AU, 0.0), planet("Outer", 6.0e23, 3.4e6, 1.5 * AU, 1.0))
    with pytest.raises(WindowError, match="Sun"):
        Survey(svc._sim, set(), request(origin_id="body-sun"), names={"body-sun": "Sun"})


def test_the_time_budget_is_enforced():
    ticks = iter(range(10_000))
    with pytest.raises(WindowTimeout):
        analyse(two_planets()._sim, set(), request(), clock=lambda: float(next(ticks)), time_budget_s=10.0)
