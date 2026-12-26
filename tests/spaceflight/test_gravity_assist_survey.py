"""The survey of routes past a third body (backend/spaceflight/gravity_assist.py). Every route is checked by flying its two arcs with Kepler's equation
(orbits.propagate_kepler), which shares nothing with the Lambert solver that found them."""
import math

import pytest

from backend.presets.loader import load_preset
from backend.simulation import SimulationService
from backend.spaceflight import gravity_assist, orbits, windows
from backend.spaceflight.gravity_assist import RouteRequest

DAY, YEAR = 86400.0, 365.25 * 86400.0


def solar_system(preset="solar-system-j2000"):
    service, data = SimulationService(), load_preset(preset)
    service.load_bodies(data.bodies, history_mode=data.history_mode, sample_interval_s=1e9)
    return service


@pytest.fixture(scope="module")
def sim():
    return solar_system()._sim


def request(origin, destination, via=None, **kwargs) -> RouteRequest:
    return RouteRequest(f"body-{origin}", f"body-{destination}", 300e3, kwargs.pop("altitude", 300e3), via_id=None if via is None else f"body-{via}", **kwargs)


def test_a_passage_turns_as_its_hyperbola_says():
    mu, speed = 3.248e14, 6000.0
    for e in (1.2, 2.0, 5.0):  # the turn of a hyperbola is 2 asin(1/e), its periapsis (e - 1) mu / v^2
        turn = 2.0 * math.asin(1.0 / e)
        found, periapsis = gravity_assist.passage((speed, 0.0, 0.0), (speed * math.cos(turn), speed * math.sin(turn), 0.0), mu)
        assert found == pytest.approx(turn, rel=1e-12)
        assert periapsis == pytest.approx((e - 1.0) * mu / speed ** 2, rel=1e-9)


@pytest.fixture(scope="module")
def mercury(sim):
    request_ = request("earth", "mercury", "venus", capture="elliptical", apoapsis_altitude_m=5.0e7, departure_span_s=4.0 * YEAR)
    survey = gravity_assist.RouteSurvey(sim, set(), request_)
    return survey, survey.routes("body-venus"), survey.direct


def test_every_route_is_one_that_two_body_flight_really_takes(mercury):
    survey, routes, _ = mercury
    assert routes
    for route in routes:
        for start, end, begins, ends, out, into in (
                (survey.origin.id, "body-venus", route.departure_s, route.flyby_s, route.first.out, route.first.into),
                ("body-venus", survey.destination.id, route.flyby_s, route.arrival_s, route.second.out, route.second.into)):
            r1, u1 = survey.ephemeris.state(start, begins)
            r2, u2 = survey.ephemeris.state(end, ends)
            r, v = orbits.propagate_kepler(r1, orbits.add(u1, out), survey.mu, ends - begins)
            assert math.dist(r, r2) < 1.0e-6 * orbits.norm(r2)
            assert math.dist(v, orbits.add(u2, into)) < 1.0e-3
        came, left = orbits.norm(route.first.into), orbits.norm(route.second.out)
        assert left == pytest.approx(came, abs=0.01)  # no burn at the flyby
        assert route.periapsis_m >= survey.lowest("body-venus") * (1.0 - 1e-9)
        assert route.turn_rad == pytest.approx(2.0 * math.asin(1.0 / (1.0 + route.periapsis_m * came * left / survey.mu_of("body-venus"))), rel=1e-6)
        assert route.total == pytest.approx(windows.departure_delta_v(survey.mu_origin, survey.parking_radius, orbits.norm(route.first.out))
                                            + windows.insertion_delta_v(survey.mu_destination, survey.periapsis, survey.apoapsis, orbits.norm(route.second.into)))


def test_routes_come_cheapest_first_and_differ(mercury):
    _, routes, _ = mercury
    assert [r.total for r in routes] == sorted(r.total for r in routes)
    for k, a in enumerate(routes):
        assert all(abs(a.departure_s - b.departure_s) > 10 * DAY or abs(a.arrival_s - b.arrival_s) > 10 * DAY for b in routes[:k])


def test_no_neighbour_of_a_route_is_cheaper(mercury):
    survey, routes, _ = mercury
    best = routes[0]
    for days_out, days_by in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
        other = survey.route("body-venus", best.departure_s + days_out * DAY, best.flyby_s + days_by * DAY, best.arrival_s)
        assert other is None or other.total > best.total - 0.5


def test_venus_makes_the_way_to_mercury_cheaper(mercury):
    _, routes, direct = mercury
    assert routes[0].total < direct.total - 1000.0


def test_new_horizons_window_is_found_for_a_flight_past_jupiter(sim):
    """New Horizons left for Jupiter on 2006-01-19. Towards Uranus the same weeks are the best of eight years."""
    survey = gravity_assist.RouteSurvey(sim, set(), request("earth", "uranus", "jupiter", capture="none", altitude=1e8, departure_span_s=8.0 * YEAR))
    best = survey.routes("body-jupiter")[0]
    assert abs(best.departure_s - 2210 * DAY) < 40 * DAY  # 2006-01-19 is day 2210
    assert best.total < survey.direct.total - 1000.0


def test_the_answer_ranks_the_ways_and_says_what_they_save(sim):
    found = gravity_assist.analyse(sim, set(), request("earth", "mars", departure_span_s=3.0 * YEAR))
    assert found["direct"]["totalDeltaVMPerS"] < min((r["totalDeltaVMPerS"] for r in found["routes"]), default=math.inf)  # to Mars nothing beats going there
    assert set(found["searchedBodyIds"]) | set(found["tooFarBodyIds"]) == {f"body-{x}" for x in ("mercury", "venus", "jupiter", "saturn", "uranus", "neptune")}
    totals = [r["totalDeltaVMPerS"] for r in found["routes"]]
    assert totals == sorted(totals)
    for r in found["routes"]:
        assert r["savesMPerS"] == pytest.approx(found["direct"]["totalDeltaVMPerS"] - r["totalDeltaVMPerS"])
        assert r["flyby"]["altitudeM"] > 0.0


def test_the_speed_won_is_what_energy_conservation_says(mercury):
    """V_out^2 - V_in^2 = 2 U . (v_out - v_in) for a planet moving with U: the planet's motion pays, not the engine."""
    survey, routes, _ = mercury
    for route in routes:
        told = survey.describe_route(route)["flyby"]
        _, u = survey.ephemeris.state("body-venus", route.flyby_s)
        before, after = orbits.norm(orbits.add(u, route.first.into)), orbits.norm(orbits.add(u, route.second.out))
        change = orbits.sub(route.second.out, route.first.into)
        assert told["speedGainMPerS"] == pytest.approx(after - before, abs=0.1)
        assert after ** 2 - before ** 2 == pytest.approx(2.0 * orbits.dot(u, change), rel=1e-3)
        assert told["velocityChangeMPerS"] == pytest.approx(orbits.norm(change), rel=1e-6)


def test_moons_of_jupiter_are_surveyed_in_their_own_time():
    sim = solar_system("solar-system-moons-j2000")._sim
    found = gravity_assist.analyse(sim, set(), request("io", "callisto", "ganymede", altitude=200e3))
    assert found["primaryBodyId"] == "body-jupiter"
    assert found["direct"]["flightTimeS"] < 30 * DAY
    assert all(r["arrivalS"] - r["departureS"] < 60 * DAY for r in found["routes"])


@pytest.mark.parametrize("bad, text", [(dict(via="earth"), "between"), (dict(via="sun"), "does not circle"), (dict(via="nowhere"), "does not exist")])
def test_a_body_that_cannot_lie_on_the_way_is_refused(sim, bad, text):
    with pytest.raises(windows.WindowError, match=text):
        gravity_assist.RouteSurvey(sim, set(), request("earth", "mars", **bad))


def test_the_survey_does_not_touch_the_universe(sim):
    before = [(p.x, p.vx, p.m) for p in sim.particles]
    gravity_assist.analyse(sim, set(), request("earth", "mercury", "venus", departure_span_s=1.0 * YEAR))
    assert [(p.x, p.vx, p.m) for p in sim.particles] == before


def test_a_survey_that_takes_too_long_stops():
    ticks = iter(range(10 ** 9))
    with pytest.raises(windows.WindowTimeout):
        gravity_assist.analyse(solar_system()._sim, set(), request("earth", "uranus"), clock=lambda: float(next(ticks)), time_budget_s=30.0)
