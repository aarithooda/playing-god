"""The way back from a satellite to the body it orbits (homeward.py): closed forms, the design, and flying it in the live engine.

Expected numbers come from two-body theory written out here: an ellipse from the Moon's distance down to the periapsis asked for, patched to a
hyperbola out of a circular lunar orbit. Theory leaves out the pull of the other body at each end, so it is met within a few per cent; what the
flight must hit exactly is the orbit asked for, recomputed from the raw state vectors.
"""
import math

import pytest

from backend.presets.loader import load_preset
from backend.simulation import STOP_ON_CONTACT_CONFIG, SimulationService
from backend.spaceflight import orbits
from backend.spaceflight.planner import insertion_remarks
from backend.spaceflight.requests import ManeuverCreate, MissionCorrectionRequest, MissionCreate, MissionObjective, MissionPlanRequest
from tests.spaceflight.helpers import D_MOON, G, M_EARTH, M_MOON, R_EARTH, R_MOON, add_craft, craft_of, earth_moon_service, rel

DAY = 86400.0
MU = G * (M_EARTH + M_MOON)
MONTH = 2.0 * math.pi * math.sqrt(D_MOON ** 3 / MU)
HOME_ALTITUDE = 400.0e3


def home(svc, craft, *, to="body-earth", objective=None, **plan):
    mission = svc.create_mission(MissionCreate(name="Home", spacecraftId=craft.id, destinationBodyId=to,
                                               objective=MissionObjective(**(objective or {"periapsisAltitudeM": HOME_ALTITUDE}))))
    return svc.plan_mission(mission.id, MissionPlanRequest(**plan))


def at_the_moon(altitude=100.0e3, svc=None, **kwargs):
    svc = svc or earth_moon_service()
    kwargs = {"dry": 3000.0, "propellant": 40000.0, "thrust": 60000.0, "isp": 450.0, **kwargs}
    return svc, add_craft(svc, "body-moon", altitude, **kwargs)


def run(svc, until, chunk=6.0 * 3600.0):
    while svc.snapshot().simulationTimeS < until - 1.0e-6:
        svc.step(min(chunk, until - svc.snapshot().simulationTimeS))


def fly(svc, mission):
    """Commit, fly to the arrival, and on until the mission is decided."""
    svc.commit_mission(mission.id)
    return finish(svc, mission.id, mission.plan["arrival"]["epochS"])


def finish(svc, mission_id, arrival):
    run(svc, arrival + 10.0)
    for _ in range(80):
        mission = next(m for m in svc.snapshot().spaceflight.missions if m.id == mission_id)
        if mission.status in ("completed", "failed"):
            break
        svc.step(1800.0)
    return mission


def two_body(altitude=100.0e3, home_altitude=HOME_ALTITUDE):
    """(departure, insertion, flight time) of the cheapest way down in the plane of the Moon's orbit."""
    rp, r0, mu_m, mu_e = R_EARTH + home_altitude, R_MOON + altitude, G * M_MOON, G * M_EARTH
    a = 0.5 * (rp + D_MOON)
    slow = math.sqrt(mu_e * (2.0 / D_MOON - 1.0 / a))
    excess = math.sqrt(MU / D_MOON) - slow
    return (math.sqrt(excess ** 2 + 2.0 * mu_m / r0) - math.sqrt(mu_m / r0),
            math.sqrt(mu_e * (2.0 / rp - 1.0 / a)) - math.sqrt(mu_e / rp), math.pi * math.sqrt(a ** 3 / mu_e))


# ---------- the cost ----------
def test_the_way_home_costs_what_two_body_theory_says():
    svc, craft = at_the_moon()
    mission = home(svc, craft)
    assert mission.status == "planned", mission.reasons
    departure, insertion, flight = two_body()
    plan = mission.plan
    assert plan["kind"] == "return" and plan["originBodyId"] == "body-moon" and plan["destinationBodyId"] == "body-earth"
    assert plan["departure"]["deltaVMPerS"] == pytest.approx(departure, rel=0.03)
    assert plan["insertion"]["deltaVMPerS"] == pytest.approx(insertion, rel=0.01)
    assert plan["arrival"]["transferTimeS"] == pytest.approx(flight, rel=0.15)
    assert plan["patchedConic"]["departureDeltaVMPerS"] == pytest.approx(departure, rel=0.01)
    assert plan["departure"]["epochS"] < 0.1 * MONTH  # an orbit in the plane of the Moon's can leave at any time: no reason to wait


def test_out_of_a_polar_orbit_it_waits_until_the_way_home_lies_in_the_plane_of_the_orbit():
    """The plane of the orbit keeps its direction in space while the Moon goes round Earth: twice a month the way back lies in it."""
    svc, craft = at_the_moon(inclinationDeg=90.0, raanDeg=0.0)  # it contains the line to Earth now: the way back is across it
    now = home(svc, craft, transferTimeS=4.0 * DAY)
    assert now.status == "planned", now.reasons
    wait = now.plan["departure"]["epochS"]
    assert 0.15 * MONTH < wait < 0.45 * MONTH  # a quarter of a month later the Moon's motion, and with it the way back, lies in the plane
    assert now.plan["departure"]["deltaVMPerS"] < 1.1 * two_body()[0]


def test_a_shorter_flight_is_flown_in_the_time_asked_for_and_costs_more():
    svc, craft = at_the_moon()
    slow = home(svc, craft)
    svc.delete_mission(slow.id)
    fast = home(svc, craft, transferTimeS=2.5 * DAY)
    assert fast.status == "planned", fast.reasons
    assert fast.plan["arrival"]["transferTimeS"] == pytest.approx(2.5 * DAY, abs=2.0 * 3600.0)
    assert fast.plan["departure"]["deltaVMPerS"] > slow.plan["departure"]["deltaVMPerS"] + 50.0


# ---------- the flight ----------
@pytest.mark.parametrize("burn_mode", ["impulsive", "finite"])
def test_the_simulation_brings_it_into_the_orbit_asked_for(burn_mode):
    svc, craft = at_the_moon()
    mission = home(svc, craft, burnMode=burn_mode)
    assert mission.status == "planned", mission.reasons
    done = fly(svc, mission)
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    el = orbits.state_to_elements(*rel(svc.snapshot(), craft.id, "body-earth"), G * M_EARTH)
    assert el.periapsis - R_EARTH == pytest.approx(HOME_ALTITUDE, abs=5.0e3) and el.apoapsis - R_EARTH == pytest.approx(HOME_ALTITUDE, abs=5.0e3)
    assert all(row["ok"] for row in done.agreement)


@pytest.mark.parametrize("direction, sense", [("prograde", 1.0), ("retrograde", -1.0)])
def test_it_turns_about_the_planet_the_way_asked_for(direction, sense):
    svc, craft = at_the_moon()
    mission = home(svc, craft, objective={"periapsisAltitudeM": HOME_ALTITUDE, "apoapsisAltitudeM": 35786.0e3, "direction": direction})
    assert mission.status == "planned", mission.reasons
    done = fly(svc, mission)
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    r, v = rel(svc.snapshot(), craft.id, "body-earth")
    el = orbits.state_to_elements(r, v, G * M_EARTH)
    assert el.apoapsis - R_EARTH == pytest.approx(35786.0e3, abs=5.0e4)
    assert orbits.unit(orbits.cross(r, v))[2] * sense > 0.99  # the Moon goes round counter-clockwise in the x-y plane


def test_a_pass_without_a_burn_reaches_the_altitude_asked_for():
    svc, craft = at_the_moon(propellant=2000.0)
    mission = home(svc, craft, objective={"type": "flyby", "periapsisAltitudeM": 120.0e3})
    assert mission.status == "planned" and mission.plan["insertion"] is None, mission.reasons
    done = fly(svc, mission)
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    assert done.outcome["closestApproachAltitudeM"] == pytest.approx(120.0e3, abs=1.0e3)
    assert done.outcome["eccentricity"] < 1.0  # it falls back from the Moon's distance: never faster than escape


def test_one_spacecraft_flies_to_the_moon_and_back():
    svc = earth_moon_service()
    craft = add_craft(svc, "body-earth", 300.0e3, dry=3000.0, propellant=60000.0, thrust=2.0e5, isp=450.0)
    out = svc.create_mission(MissionCreate(name="Out", spacecraftId=craft.id, destinationBodyId="body-moon", objective=MissionObjective(periapsisAltitudeM=100.0e3)))
    there = fly(svc, svc.plan_mission(out.id, MissionPlanRequest()))
    assert there.status == "completed", there.reasons
    back = home(svc, craft)
    assert back.status == "planned", back.reasons
    done = fly(svc, back)
    assert done.status == "completed", (done.phase, done.reasons, done.checks)


def test_a_push_on_the_way_is_corrected():
    svc, craft = at_the_moon()
    mission = home(svc, craft)
    svc.commit_mission(mission.id)
    run(svc, mission.plan["departure"]["epochS"] + DAY)
    svc.add_maneuver(craft.id, ManeuverCreate(at="now", progradeMPerS=2.0, normalMPerS=1.0))
    svc.step(60.0)
    checked = svc.correct_mission(mission.id, MissionCorrectionRequest())
    assert checked.needed and not checked.scheduled and checked.missDistanceM > 1.0e5
    assert checked.deltaVMPerS == pytest.approx(math.hypot(2.0, 1.0), rel=0.5)
    assert svc.correct_mission(mission.id, MissionCorrectionRequest(execute=True)).scheduled
    after = next(m for m in svc.snapshot().spaceflight.missions if m.id == mission.id)
    done = finish(svc, mission.id, after.plan["arrival"]["epochS"])
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    assert done.outcome["periapsisAltitudeM"] == pytest.approx(HOME_ALTITUDE, abs=5.0e3)


@pytest.mark.parametrize("push, when", [((2.0, 0.0, 0.0), 0.2), ((0.0, 3.0, 0.0), 0.4), ((3.0, 3.0, 3.0), 0.95)])
def test_on_the_way_out_to_the_moon_the_course_is_corrected_too(push, when):
    svc = earth_moon_service()
    craft = add_craft(svc, "body-earth", 300.0e3, dry=3000.0, propellant=12000.0, thrust=50000.0, isp=450.0)
    mission = home(svc, craft, to="body-moon", objective={"periapsisAltitudeM": 100.0e3})
    svc.commit_mission(mission.id)
    leaving, arriving = mission.plan["departure"]["cutoffS"], mission.plan["arrival"]["epochS"]
    run(svc, leaving + when * (arriving - leaving))
    svc.add_maneuver(craft.id, ManeuverCreate(at="now", **dict(zip(("progradeMPerS", "normalMPerS", "radialMPerS"), push))))
    svc.step(30.0)
    corrected = svc.correct_mission(mission.id, MissionCorrectionRequest(execute=True))
    assert corrected.scheduled and corrected.missDistanceM > 5.0e4
    assert corrected.deltaVMPerS == pytest.approx(math.hypot(*push), rel=0.05)  # undone half a minute later: the same size
    done = finish(svc, mission.id, corrected.mission.plan["arrival"]["epochS"])
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    assert done.outcome["periapsisAltitudeM"] == pytest.approx(100.0e3, abs=100.0)


@pytest.mark.parametrize("moon, planet, altitude, target", [
    ("Moon", "Earth", 100.0e3, 400.0e3), ("Io", "Jupiter", 200.0e3, 100.0e6), ("Titan", "Saturn", 1500.0e3, 100.0e6)])
def test_among_all_bodies_of_the_solar_system_it_comes_home_too(moon, planet, altitude, target):
    preset = load_preset("solar-system-moons-j2000")
    svc = SimulationService(STOP_ON_CONTACT_CONFIG)
    svc.load_bodies(preset.bodies, history_mode="grid", sample_interval_s=DAY)
    a, b = (next(x for x in preset.bodies if x.name.startswith(n)) for n in (moon, planet))
    craft = add_craft(svc, a.id, altitude, dry=3000.0, propellant=3.0e5, thrust=1.0e6, isp=450.0)
    mission = home(svc, craft, to=b.id, objective={"type": "flyby", "periapsisAltitudeM": target})
    assert mission.status == "planned", mission.reasons
    done = fly(svc, mission)
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    assert done.outcome["closestApproachAltitudeM"] == pytest.approx(target, abs=2.0e3)


# ---------- what it refuses ----------
def test_what_cannot_be_designed_is_refused_with_the_reason():
    svc, craft = at_the_moon()
    long = home(svc, craft, transferTimeS=30.0 * DAY)
    assert long.status == "unsupported" and "days" in long.reasons[0]
    svc.delete_mission(long.id)
    window = home(svc, craft, departureS=5.0 * DAY)
    assert window.status == "unsupported" and "launch window" in window.reasons[0]
    svc.delete_mission(window.id)
    outwards = earth_moon_service()
    probe = add_craft(outwards, "body-earth", 300.0e3)
    pinned = home(outwards, probe, to="body-moon", objective={"periapsisAltitudeM": 100.0e3}, departureS=5.0 * DAY)
    assert pinned.status == "unsupported" and "launch window" in pinned.reasons[0]  # it used to be ignored without a word
    beyond = home(svc, craft, objective={"periapsisAltitudeM": 5.0e8})
    assert beyond.status == "unsupported" and "inside" in beyond.reasons[0]


def test_a_burn_of_almost_an_hour_ends_in_the_circle_without_dipping_below_it_and_the_plan_says_what_it_costs():
    svc, craft = at_the_moon(thrust=30000.0)
    plan = home(svc, craft, burnMode="finite").plan
    burn = plan["insertion"]
    assert burn["cutoffS"] - burn["ignitionS"] > 3000.0 and burn["deltaVMPerS"] > two_body()[1] + 1000.0
    assert len(plan["warnings"]) == 1 and "more than an instant one" in plan["warnings"][0]
    assert plan["predictedOrbit"]["minAltitudeM"] == pytest.approx(HOME_ALTITUDE, abs=1.0e3)
    assert plan["predictedOrbit"]["maxAltitudeM"] == pytest.approx(HOME_ALTITUDE, abs=1.0e3)
    svc.commit_mission(svc.snapshot().spaceflight.missions[0].id)
    run(svc, burn["ignitionS"])
    lowest = math.inf
    for _ in range(100):
        svc.step((burn["cutoffS"] - burn["ignitionS"]) / 100.0)
        lowest = min(lowest, orbits.norm(rel(svc.snapshot(), craft.id, "body-earth")[0]) - R_EARTH)
    assert lowest > HOME_ALTITUDE - 1.0e3


def test_a_plan_whose_insertion_misses_the_orbit_says_so():
    orbit = {"bound": True, "periapsisRadiusM": R_EARTH - 300.0e3, "apoapsisRadiusM": R_EARTH + 1100.0e3}
    said = insertion_remarks(orbit, R_EARTH + 400.0e3, R_EARTH + 400.0e3, R_EARTH, (0.0, 1400.0), 3100.0, 3080.0)
    assert len(said) == 1 and "below the surface" in said[0] and "1,100 km" in said[0]


def test_too_little_propellant_is_said_with_what_it_takes():
    svc, craft = at_the_moon(propellant=200.0)
    mission = home(svc, craft)
    assert mission.status == "draft" and mission.plan is None
    assert "km/s" in mission.reasons[0]


def test_the_craft_is_untouched_by_the_design():
    svc, craft = at_the_moon()
    before = craft_of(svc.snapshot(), craft.id)
    home(svc, craft)
    after = craft_of(svc.snapshot(), craft.id)
    assert (before.positionM, before.velocityMPerS) == (after.positionM, after.velocityMPerS)
