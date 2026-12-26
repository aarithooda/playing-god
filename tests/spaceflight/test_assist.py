"""Orbit changes by goal (backend/spaceflight/assist.py). Expected costs are the textbook two-body formulas, written out here; what the burns
give is read from the simulation that flew them."""
import math

import pytest

from backend.spaceflight.engine import SpaceflightError
from backend.spaceflight.requests import OrbitChangeRequest
from tests.spaceflight.helpers import (D_MOON, G, M_EARTH, MU_EARTH, R_EARTH, add_craft, craft_of, earth_moon_service, earth_service, node)

KM = 1000.0


def vis(r, a):
    return math.sqrt(MU_EARTH * (2.0 / r - 1.0 / a))


def change(svc, craft, execute=False, **kw):
    return svc.change_orbit(craft.id, OrbitChangeRequest(execute=execute, **kw))


def fly(svc, out, margin=5.0):
    """Schedule-and-run to after the last burn; returns the craft's published orbit."""
    end = max(b.endS for b in out.burns) + margin
    while svc.snapshot().simulationTimeS < end - 1e-6:
        svc.step(min(20000.0, end - svc.snapshot().simulationTimeS))
    return craft_of(svc.snapshot(), out_craft(svc)).spacecraft.orbit


def out_craft(svc):
    return next(iter(svc._flight.craft))


def test_a_circle_to_a_higher_circle_costs_what_hohmann_says():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, propellant=9000.0)
    r1, r2 = R_EARTH + 400 * KM, R_EARTH + 35786 * KM
    a = 0.5 * (r1 + r2)
    expected = (vis(r1, a) - math.sqrt(MU_EARTH / r1)) + (math.sqrt(MU_EARTH / r2) - vis(r2, a))
    out = change(svc, c, goal="orbit", altitudeM=35786 * KM)
    assert len(out.burns) == 2 and not out.scheduled and svc.snapshot().spaceflight is None  # a proposal changes nothing
    assert out.totalDeltaVMPerS == pytest.approx(expected, rel=1e-6)
    assert out.burns[1].epochS - out.burns[0].epochS == pytest.approx(math.pi * math.sqrt(a ** 3 / MU_EARTH), rel=1e-6)
    done = change(svc, c, True, goal="orbit", altitudeM=35786 * KM)
    assert done.scheduled and len(done.maneuverIds) == 2
    orbit = fly(svc, done)
    assert orbit.periapsisAltitudeM == pytest.approx(35786 * KM, abs=10.0) and orbit.apoapsisAltitudeM == pytest.approx(35786 * KM, abs=10.0)


def test_an_elliptical_target_and_the_way_down():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 1000 * KM, propellant=5000.0, eccentricity=0.2, trueAnomalyDeg=40.0)
    out = change(svc, c, True, goal="orbit", altitudeM=300 * KM, apoapsisAltitudeM=1500 * KM)
    orbit = fly(svc, out)
    assert orbit.periapsisAltitudeM == pytest.approx(300 * KM, abs=10.0) and orbit.apoapsisAltitudeM == pytest.approx(1500 * KM, abs=10.0)
    # the cheapest of the four orders of two apsis burns, by brute force
    rp, ra = R_EARTH + 1000 * KM, (R_EARTH + 1000 * KM) * 1.2 / 0.8
    lo, hi = R_EARTH + 300 * KM, R_EARTH + 1500 * KM
    speed = lambda r, x: vis(r, 0.5 * (r + x))  # noqa: E731
    costs = [abs(speed(r, x) - speed(r, o)) + abs(speed(x, y) - speed(x, r)) for r, o in ((rp, ra), (ra, rp)) for x, y in ((lo, hi), (hi, lo))]
    assert out.totalDeltaVMPerS == pytest.approx(min(costs), rel=1e-6)


@pytest.mark.parametrize("goal, altitude, moved, kept", [("apoapsis", 5000 * KM, "apoapsisAltitudeM", "periapsisAltitudeM"),
                                                        ("periapsis", 700 * KM, "periapsisAltitudeM", "apoapsisAltitudeM")])
def test_one_apsis_moves_and_the_other_stays(goal, altitude, moved, kept):
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, propellant=3000.0, eccentricity=0.1, trueAnomalyDeg=200.0, inclinationDeg=30.0)
    before = craft_of(svc.snapshot(), c.id).spacecraft.orbit
    out = change(svc, c, True, goal=goal, altitudeM=altitude)
    orbit = fly(svc, out)
    assert len(out.burns) == 1
    assert getattr(orbit, moved) == pytest.approx(altitude, abs=10.0)
    assert getattr(orbit, kept) == pytest.approx(getattr(before, kept), abs=10.0)
    assert orbit.inclinationDeg == pytest.approx(30.0, abs=1e-6)


@pytest.mark.parametrize("at", ["periapsis", "apoapsis", "best", "now"])
def test_circularise(at):
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, propellant=3000.0, eccentricity=0.2, trueAnomalyDeg=70.0)
    rp = R_EARTH + 400 * KM
    ra = rp * 1.2 / 0.8
    out = change(svc, c, True, goal="circularize", at=at)
    orbit = fly(svc, out)
    assert orbit.eccentricity < 1e-6
    if at == "now":
        assert rp < orbit.radiusM < ra and out.burns[0].epochS < 120.0 and abs(out.burns[0].radialMPerS) > 1.0
        return
    r = rp if at == "periapsis" else ra
    assert orbit.radiusM == pytest.approx(r, abs=10.0)
    assert out.totalDeltaVMPerS == pytest.approx(abs(math.sqrt(MU_EARTH / r) - vis(r, 0.5 * (rp + ra))), rel=1e-6)


def test_capture_from_an_escape_trajectory():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 500 * KM, propellant=9000.0, eccentricity=1.4, trueAnomalyDeg=-100.0)
    out = change(svc, c, True, goal="apoapsis", altitudeM=20000 * KM)
    orbit = fly(svc, out)
    assert orbit.regime == "bound" and orbit.apoapsisAltitudeM == pytest.approx(20000 * KM, abs=100.0)
    assert orbit.periapsisAltitudeM == pytest.approx(500 * KM, abs=10.0)


def test_plane_change_costs_two_v_sin_half_angle_and_keeps_the_shape():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, propellant=9000.0, inclinationDeg=10.0, raanDeg=50.0)
    out = change(svc, c, True, goal="inclination", inclinationDeg=35.0)
    orbit = fly(svc, out)
    v = math.sqrt(MU_EARTH / (R_EARTH + 400 * KM))
    assert out.totalDeltaVMPerS == pytest.approx(2 * v * math.sin(math.radians(12.5)), rel=1e-6)
    assert orbit.inclinationDeg == pytest.approx(35.0, abs=1e-5) and orbit.raanDeg == pytest.approx(50.0, abs=1e-4)
    assert orbit.eccentricity < 1e-6


def test_an_eccentric_orbit_turns_at_its_slower_node():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, propellant=9000.0, eccentricity=0.5, inclinationDeg=20.0, argPeriapsisDeg=30.0)
    out = change(svc, c, goal="inclination", inclinationDeg=25.0)
    p = (R_EARTH + 400 * KM) * 1.5
    horizontal = math.sqrt(MU_EARTH / p) * (1 + 0.5 * math.cos(math.pi - math.radians(30.0)))  # descending node: anomaly 150 degrees
    assert out.totalDeltaVMPerS == pytest.approx(2 * horizontal * math.sin(math.radians(2.5)), rel=1e-5)
    assert out.after.inclinationDeg == pytest.approx(25.0, abs=1e-5) and out.after.eccentricity == pytest.approx(0.5, abs=1e-6)


def test_match_the_moons_plane_in_the_perturbed_universe():
    svc = earth_moon_service()
    c = add_craft(svc, "body-earth", 400 * KM, propellant=9000.0, inclinationDeg=23.0, raanDeg=120.0)
    out = change(svc, c, True, goal="plane", planeOfBodyId="body-moon")
    assert fly(svc, out).inclinationDeg < 1e-3  # the Moon moves in the x-y plane


def test_escape_leaves_with_the_requested_excess_speed():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 300 * KM, propellant=9000.0)
    out = change(svc, c, True, goal="escape", excessSpeedMPerS=3000.0)
    r = R_EARTH + 300 * KM
    assert out.totalDeltaVMPerS == pytest.approx(math.sqrt(9.0e6 + 2 * MU_EARTH / r) - math.sqrt(MU_EARTH / r), rel=1e-6)
    orbit = fly(svc, out)
    assert orbit.regime == "escape" and math.sqrt(2 * orbit.specificEnergyJPerKg) == pytest.approx(3000.0, rel=1e-6)


@pytest.mark.parametrize("kw, check", [
    (dict(goal="orbit", altitudeM=2000 * KM), lambda o: (o.periapsisAltitudeM, o.apoapsisAltitudeM)),
    (dict(goal="apoapsis", altitudeM=8000 * KM), lambda o: (o.apoapsisAltitudeM,)),
])
def test_finite_burns_are_tuned_for_their_gravity_losses(kw, check):
    """Ten-minute burns at 0.1 g: an untuned centred burn misses by many kilometres; the tuned one hits, and what was predicted is what flies."""
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, dry=1000.0, propellant=3000.0, thrust=4000.0)
    out = change(svc, c, True, mode="finite", **kw)
    assert out.burns[0].endS - out.burns[0].startS > 300.0
    predicted, orbit = out.after, fly(svc, out, margin=1.0)
    assert check(orbit) == pytest.approx(check(predicted), abs=200.0)
    assert orbit.apoapsisAltitudeM == pytest.approx(kw["altitudeM"], abs=30 * KM)
    if kw["goal"] == "apoapsis":
        assert orbit.apoapsisAltitudeM == pytest.approx(8000 * KM, abs=200.0)


def test_the_prediction_holds_in_an_n_body_universe():
    """A high transfer that the Moon perturbs: the design sees the perturbation (it is flown), so the simulated orbit agrees with it."""
    svc = earth_moon_service(interval=1.0e6)
    c = add_craft(svc, "body-earth", 400 * KM, propellant=9000.0)
    out = change(svc, c, True, goal="orbit", altitudeM=100000 * KM)
    orbit = fly(svc, out, margin=0.0)
    assert orbit.semiMajorAxisM == pytest.approx(out.after.semiMajorAxisM, abs=1.0)
    assert orbit.radiusM == pytest.approx(R_EARTH + 100000 * KM, rel=2e-3)


@pytest.mark.parametrize("craft, kw, why", [
    ({}, dict(goal="apoapsis", altitudeM=100 * KM), "cannot be below the periapsis"),
    (dict(eccentricity=0.1), dict(goal="periapsis", altitudeM=9000 * KM), "cannot be above the apoapsis"),
    ({}, dict(goal="circularize"), "already as requested"),
    ({}, dict(goal="inclination", inclinationDeg=180.0), "reversing"),
    (dict(thrust=0.0), dict(goal="orbit", altitudeM=900 * KM, mode="finite"), "thrust"),
    (dict(propellant=0.0), dict(goal="orbit", altitudeM=900 * KM), "no usable propulsion"),
    (dict(eccentricity=1.3, trueAnomalyDeg=50.0), dict(goal="circularize"), "already passed"),
])
def test_impossible_requests_say_why(craft, kw, why):
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, **craft)
    revision = svc.revision
    with pytest.raises(SpaceflightError, match=why) as caught:
        change(svc, c, True, **kw)
    assert caught.value.status == 422 and svc.revision == revision


def test_outside_the_sphere_of_influence_is_refused():
    svc = earth_moon_service()
    c = add_craft(svc, "body-moon", 200 * KM)
    with pytest.raises(SpaceflightError, match="sphere of influence"):
        change(svc, c, goal="orbit", altitudeM=0.9 * D_MOON)


def test_too_little_propellant_is_shown_but_never_scheduled():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM, dry=1000.0, propellant=100.0)
    out = change(svc, c, goal="orbit", altitudeM=35786 * KM)
    assert not out.feasible and out.totalDeltaVMPerS > out.availableDeltaVMPerS
    with pytest.raises(SpaceflightError) as caught:
        change(svc, c, True, goal="orbit", altitudeM=35786 * KM)
    assert caught.value.code == "insufficient_propellant" and svc.snapshot().spaceflight is None


def test_pending_nodes_must_go_first():
    svc, earth = earth_service()
    c = add_craft(svc, earth, 400 * KM)
    svc.add_maneuver(c.id, node(at="now", delayS=500.0, progradeMPerS=10.0))
    with pytest.raises(SpaceflightError) as caught:
        change(svc, c, goal="orbit", altitudeM=900 * KM)
    assert caught.value.code == "maneuver_conflict"


@pytest.mark.parametrize("bad", [
    dict(goal="orbit"), dict(goal="plane"), dict(goal="inclination"), dict(goal="circularize", altitudeM=1.0), dict(goal="escape", at="now"),
    dict(goal="apoapsis", altitudeM=1.0, excessSpeedMPerS=5.0), dict(goal="orbit", altitudeM=2.0, apoapsisAltitudeM=1.0),
])
def test_requests_that_make_no_sense_are_rejected(bad):
    with pytest.raises(ValueError):
        OrbitChangeRequest(**bad)
