"""Vehicles in stages, flown by the live engine and planned for: against the rocket equation applied stage by stage, written out here.

The path of a burn in free space has a closed form too: with thrust F, exhaust velocity c and mass flow q = F / c, a mass m0 that burns for T is
displaced by c (T - (m1 / q) ln(m0 / m1)), m1 = m0 - q T, on top of the velocity it had.
"""
import math
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.simulation import STOP_ON_CONTACT_CONFIG, SimulationService
from backend.spaceflight import orbits
from backend.spaceflight.craft import Spacecraft
from backend.spaceflight.engine import SpaceflightError
from backend.spaceflight.requests import (ManeuverCreate, MissionCorrectionRequest, MissionCreate, MissionObjective, MissionPlanRequest, OrbitChangeRequest,
                                          OrbitSpec, SpacecraftCreate, SpacecraftUpdate, StageSpec, StateSpec)
from tests.spaceflight.test_api_design import universe
from tests.spaceflight.helpers import G, M_EARTH, M_MOON, R_EARTH, R_MOON, body, craft_of, earth_moon_service, earth_service, rel

G0 = 9.80665
LOWER = {"name": "Lower", "dryMassKg": 10_000.0, "propellantKg": 60_000.0, "thrustN": 900_000.0, "ispS": 420.0}
MIDDLE = {"name": "Middle", "dryMassKg": 2_000.0, "propellantKg": 9_000.0, "thrustN": 110_000.0, "ispS": 450.0}
OWN = {"dryMassKg": 5_000.0, "propellantKg": 4_000.0, "thrustN": 30_000.0, "ispS": 320.0}


def in_orbit(svc, *stages, central="body-earth", altitude=300.0e3, name="Stack", **own):
    created, _ = svc.add_spacecraft(SpacecraftCreate(name=name, stages=[StageSpec(**s) for s in stages], **{**OWN, **own},
                                                     orbit=OrbitSpec(centralBodyId=central, periapsisAltitudeM=altitude)))
    return created.id


def alone(*stages, **own):
    """In free space: the only other body is a kilogram, a light minute away."""
    svc = SimulationService()
    svc.add_body(body("Speck", 1.0, 1.0, x=(1.8e10, 0.0, 0.0)))
    created, _ = svc.add_spacecraft(SpacecraftCreate(name="Stack", stages=[StageSpec(**s) for s in stages], **{**OWN, **own},
                                                     state=StateSpec(positionM=dict(x=0.0, y=0.0, z=0.0), velocityMPerS=dict(x=0.0, y=0.0, z=0.0))))
    return svc, created.id


def push(dv, mode="finite", **extra):
    return ManeuverCreate(at="now", mode=mode, frame="inertial", deltaVMPerS=dict(x=dv, y=0.0, z=0.0), **extra)


def leg(m0, propellant, thrust, isp):
    """(duration, velocity gained, distance gained) of one stage in free space."""
    c, q = isp * G0, thrust / (isp * G0)
    t, m1 = propellant / q, m0 - propellant
    return t, c * math.log(m0 / m1), c * (t - m1 / q * math.log(m0 / m1))


def separations(svc):
    return [e for e in svc.events() if e.type == "separation"]


# ---------- what it is ----------
def test_the_vehicle_weighs_and_can_do_what_its_stages_add_up_to():
    svc, earth = earth_service()
    craft_id = in_orbit(svc, LOWER, MIDDLE, central=earth)
    craft = craft_of(svc.snapshot(), craft_id)
    s = craft.spacecraft
    assert craft.massKg == 90_000.0 and s.totalPropellantKg == 73_000.0
    expected = [G0 * 420.0 * math.log(3.0), G0 * 450.0 * math.log(20.0 / 11.0), G0 * 320.0 * math.log(1.8)]
    assert [x.deltaVMPerS for x in s.stages] == pytest.approx(expected[:2], rel=1e-13)
    assert s.deltaVRemainingMPerS == pytest.approx(sum(expected), rel=1e-13)
    assert [(x.name, x.propellantKg, x.thrustN) for x in s.stages] == [("Lower", 60_000.0, 900_000.0), ("Middle", 9_000.0, 110_000.0)]
    assert (s.dryMassKg, s.propellantKg, s.thrustN) == (5_000.0, 4_000.0, 30_000.0)  # the spacecraft itself


# ---------- burning through a stage ----------
def test_an_impulse_goes_through_the_first_stage_and_drops_it():
    svc, craft = alone(LOWER, MIDDLE)
    first = G0 * 420.0 * math.log(3.0)
    node = svc.add_maneuver(craft, push(first + 1_000.0, "impulsive"))
    c = craft_of(svc.snapshot(), craft)
    used = 20_000.0 * (1.0 - math.exp(-1_000.0 / (G0 * 450.0)))
    assert node.status == "executed" and node.failure is None and node.propellantUsedKg == pytest.approx(60_000.0 + used, rel=1e-12)
    assert c.velocityMPerS.x == pytest.approx(first + 1_000.0, rel=1e-13)
    assert [x.name for x in c.spacecraft.stages] == ["Middle"] and c.massKg == pytest.approx(20_000.0 - used, rel=1e-13)
    event, = separations(svc)
    assert (event.stageName, event.stageMassKg, event.propellantLeftKg, event.reason, event.maneuverId) == ("Lower", 10_000.0, 0.0, "empty", node.id)


@pytest.mark.parametrize("steps", [[1_000.0], [100.0, 137.5, 200.0, 562.5], [7.3] * 137])
def test_a_finite_burn_through_two_stages_follows_the_closed_form(steps):
    svc, craft = alone(LOWER, MIDDLE)
    t1, v1, x1 = leg(90_000.0, 60_000.0, 900_000.0, 420.0)
    used = 20_000.0 * (1.0 - math.exp(-1_000.0 / (G0 * 450.0)))
    t2, v2, x2 = leg(20_000.0, used, 110_000.0, 450.0)
    assert v2 == pytest.approx(1_000.0)
    svc.add_maneuver(craft, push(v1 + v2))
    for dt in steps:
        svc.step(dt)
    s = svc.snapshot()
    c, t = craft_of(s, craft), s.simulationTimeS
    assert t > t1 + t2
    assert c.velocityMPerS.x == pytest.approx(v1 + v2, rel=1e-11)
    assert c.positionM.x == pytest.approx(x1 + v1 * t2 + x2 + (v1 + v2) * (t - t1 - t2), rel=1e-10)
    assert c.massKg == pytest.approx(20_000.0 - used, rel=1e-12) and [x.name for x in c.spacecraft.stages] == ["Middle"]
    event, = separations(svc)
    assert event.simulationTimeS == pytest.approx(t1, abs=1e-6)
    node, = s.spaceflight.maneuvers
    assert node.status == "executed" and node.deliveredDeltaVMPerS == pytest.approx(v1 + v2, rel=1e-12) and node.endS - node.startS == pytest.approx(t1 + t2, rel=1e-12)


def test_in_the_middle_of_the_burn_the_state_shows_the_stage_that_burns():
    svc, craft = alone(LOWER, MIDDLE)
    svc.add_maneuver(craft, push(6_000.0))
    svc.step(100.0)
    q = 900_000.0 / (420.0 * G0)
    s = craft_of(svc.snapshot(), craft).spacecraft
    assert s.thrusting and s.stages[0].propellantKg == pytest.approx(60_000.0 - 100.0 * q, rel=1e-12) and s.stages[0].propellantCapacityKg == 60_000.0


def test_everything_can_be_burned_down_to_the_dry_spacecraft():
    svc, craft = alone(LOWER, MIDDLE)
    total = sum(leg(*x)[1] for x in ((90_000.0, 60_000.0, 900_000.0, 420.0), (20_000.0, 9_000.0, 110_000.0, 450.0), (9_000.0, 4_000.0, 30_000.0, 320.0)))
    node = svc.add_maneuver(craft, push(total + 500.0))
    assert not node.feasible
    svc.step(node.endS + 10.0)
    c = craft_of(svc.snapshot(), craft)
    assert c.velocityMPerS.x == pytest.approx(total, rel=1e-11) and c.massKg == 5_000.0 and c.spacecraft.stages == [] and c.spacecraft.propellantKg == 0.0
    assert "ran out" in svc.snapshot().spaceflight.maneuvers[0].failure and [e.stageName for e in separations(svc)] == ["Lower", "Middle"]


def test_a_weightless_stage_with_the_same_engine_is_just_more_propellant():
    """Cutting the propellant of one spacecraft into two tanks must not change its flight."""
    whole, a = alone(propellantKg=4_000.0)
    cut, b = alone({**OWN, "name": "Tank", "dryMassKg": 1.0e-6, "propellantKg": 2_500.0}, propellantKg=1_500.0)
    for svc, craft in ((whole, a), (cut, b)):
        svc.add_maneuver(craft, push(1_500.0))
        svc.step(2_000.0)
    p, q = craft_of(whole.snapshot(), a), craft_of(cut.snapshot(), b)
    assert q.positionM.x == pytest.approx(p.positionM.x, rel=1e-9) and q.velocityMPerS.x == pytest.approx(p.velocityMPerS.x, rel=1e-9)
    assert q.massKg == pytest.approx(p.massKg, rel=1e-9)


# ---------- separating ----------
def test_a_stage_can_be_dropped_with_what_is_in_it():
    svc, craft = alone(LOWER, MIDDLE)
    before = craft_of(svc.snapshot(), craft)
    after = svc.separate_stage(craft)
    assert after.massKg == 20_000.0 and [x.name for x in after.spacecraft.stages] == ["Middle"]
    assert after.velocityMPerS == before.velocityMPerS and after.positionM == before.positionM
    event, = separations(svc)
    assert (event.stageName, event.stageMassKg, event.propellantLeftKg, event.reason, event.maneuverId) == ("Lower", 70_000.0, 60_000.0, "asked", None)
    svc.separate_stage(craft)
    with pytest.raises(SpaceflightError) as refused:
        svc.separate_stage(craft)
    assert refused.value.code == "no_stage"


def test_a_burning_vehicle_does_not_come_apart():
    svc, craft = alone(LOWER)
    svc.add_maneuver(craft, push(1_000.0))
    svc.step(1.0)
    with pytest.raises(SpaceflightError) as refused:
        svc.separate_stage(craft)
    assert refused.value.code == "burn_in_progress"


def test_a_pending_burn_is_timed_again_for_the_lighter_vehicle():
    svc, craft = alone(LOWER, MIDDLE)
    svc.add_maneuver(craft, ManeuverCreate(at="now", delayS=5_000.0, mode="finite", frame="inertial", deltaVMPerS=dict(x=500.0, y=0.0, z=0.0)))
    svc.separate_stage(craft)
    node, = svc.snapshot().spaceflight.maneuvers
    burn = 20_000.0 * (1.0 - math.exp(-500.0 / (G0 * 450.0))) * G0 * 450.0 / 110_000.0
    assert node.endS - node.startS == pytest.approx(burn, rel=1e-9) and 0.5 * (node.startS + node.endS) == pytest.approx(5_000.0)


@pytest.mark.parametrize("mode", ["impulsive", "finite"])
def test_a_burn_can_end_with_the_separation(mode):
    svc, craft = alone(LOWER, MIDDLE)
    svc.add_maneuver(craft, push(1_000.0, mode, separateAfter=True))
    second = svc.add_maneuver(craft, ManeuverCreate(at="now", delayS=5_000.0, mode="impulsive", frame="inertial", deltaVMPerS=dict(x=500.0, y=0.0, z=0.0)))
    used = 90_000.0 * (1.0 - math.exp(-1_000.0 / (G0 * 420.0)))
    assert second.plannedPropellantKg == pytest.approx(20_000.0 * (1.0 - math.exp(-500.0 / (G0 * 450.0))), rel=1e-9)  # the schedule knows it
    svc.step(1_000.0)
    c = craft_of(svc.snapshot(), craft)
    assert c.massKg == pytest.approx(20_000.0, rel=1e-12) and c.velocityMPerS.x == pytest.approx(1_000.0, rel=1e-11)
    event, = separations(svc)
    assert event.reason == "asked" and event.propellantLeftKg == pytest.approx(60_000.0 - used, rel=1e-9)
    assert [e.phase if e.type == "maneuver" else e.type for e in svc.events()] == (["ignition"] if mode == "finite" else []) + ["cutoff" if mode == "finite" else "impulse", "separation"]
    assert svc.snapshot().spaceflight.maneuvers[0].propellantUsedKg == pytest.approx(used, rel=1e-9)  # burned, not thrown away


def test_a_stage_that_was_emptied_by_the_burn_is_not_followed_by_the_next():
    svc, craft = alone(LOWER, MIDDLE)
    svc.add_maneuver(craft, push(G0 * 420.0 * math.log(3.0) + 100.0, separateAfter=True))
    svc.step(1_000.0)
    assert [x.name for x in craft_of(svc.snapshot(), craft).spacecraft.stages] == ["Middle"] and [e.reason for e in separations(svc)] == ["empty"]


# ---------- it stays consistent ----------
def test_reset_and_snapshots_bring_the_stages_back():
    svc, craft = alone(LOWER, MIDDLE)
    snap = svc.capture_snapshot()
    svc.add_maneuver(craft, push(6_000.0))
    svc.step(1_000.0)
    assert len(craft_of(svc.snapshot(), craft).spacecraft.stages) == 1
    svc.restore_snapshot(snap)
    c = craft_of(svc.snapshot(), craft)
    assert c.massKg == 90_000.0 and [x.propellantKg for x in c.spacecraft.stages] == [60_000.0, 9_000.0]


def test_the_spacecraft_can_be_edited_below_its_stages():
    svc, craft = alone(LOWER)
    after = svc.update_spacecraft(craft, SpacecraftUpdate(dryMassKg=6_000.0))
    assert after.massKg == 80_000.0 and len(after.spacecraft.stages) == 1


# ---------- missions ----------
SIVB = {"name": "S-IVB", "dryMassKg": 13_500.0, "propellantKg": 75_000.0, "thrustN": 1_033_000.0, "ispS": 421.0}
# How far a flight may be from its plan at the insertion. The Moon is a sensitive target: a relative difference of 1e-9 in the speed after a finite burn
# (the engine integrates it in other pieces than the planner) is metres there. The same flight without stages: 6.6 m and 0.00002 m.
CLOSE = {"impulsive": 1.0, "finite": 50.0}
CSM = {"dryMassKg": 11_900.0, "propellantKg": 18_400.0, "thrustN": 91_190.0, "ispS": 314.5}


def to_the_moon(svc, craft, **plan):
    mission = svc.create_mission(MissionCreate(name="Moon", spacecraftId=craft, destinationBodyId="body-moon", objective=MissionObjective(periapsisAltitudeM=110.0e3)))
    return svc.plan_mission(mission.id, MissionPlanRequest(**plan))


def fly(svc, mission):
    svc.commit_mission(mission.id)
    end = mission.plan["arrival"]["epochS"] + 10.0
    while svc.snapshot().simulationTimeS < end:
        svc.step(min(21_600.0, end - svc.snapshot().simulationTimeS + 1.0))
    for _ in range(60):
        now = next(m for m in svc.snapshot().spaceflight.missions if m.id == mission.id)
        if now.status in ("completed", "failed"):
            break
        svc.step(1_800.0)
    return now


def apsides(svc, craft):
    r, v = rel(svc.snapshot(), craft, "body-moon")
    el = orbits.state_to_elements(r, v, G * M_MOON)
    return el.periapsis - R_MOON, el.apoapsis - R_MOON


@pytest.mark.parametrize("mode", ["impulsive", "finite"])
def test_apollo_leaves_on_the_upper_stage_and_brakes_with_the_service_module(mode):
    svc = earth_moon_service()
    craft = in_orbit(svc, SIVB, altitude=185.0e3, **CSM)
    mission = to_the_moon(svc, craft, burnMode=mode, separateAfterDeparture=True)
    assert mission.status == "planned", mission.reasons
    plan, stack = mission.plan, 13_500.0 + 75_000.0 + 11_900.0 + 18_400.0
    first = stack * (1.0 - math.exp(-plan["departure"]["deltaVMPerS"] / (G0 * 421.0)))
    second = 30_300.0 * (1.0 - math.exp(-plan["insertion"]["deltaVMPerS"] / (G0 * 314.5)))
    assert plan["departure"]["propellantKg"] == pytest.approx(first, rel=1e-6) and plan["insertion"]["propellantKg"] == pytest.approx(second, rel=1e-6)
    assert plan["departure"]["stagesDropped"] == [{"name": "S-IVB", "propellantLeftKg": pytest.approx(75_000.0 - first, rel=1e-4)}]
    assert plan["insertion"]["stagesDropped"] == [] and plan["totals"]["propellantRequiredKg"] == pytest.approx(first + second, rel=1e-6)
    flown = fly(svc, mission)
    assert flown.status == "completed", flown.reasons
    assert apsides(svc, craft) == pytest.approx((110.0e3, 110.0e3), abs=2.0e3)
    c = craft_of(svc.snapshot(), craft)
    assert c.spacecraft.stages == [] and c.massKg == pytest.approx(30_300.0 - second, rel=1e-6)
    assert max(a["positionDifferenceM"] for a in flown.agreement) < CLOSE[mode]
    event, = separations(svc)
    assert event.simulationTimeS == pytest.approx(plan["departure"]["cutoffS"], abs=1e-3) and event.reason == "asked"


def test_a_departure_that_empties_the_first_stage_goes_on_with_the_next():
    svc = earth_moon_service()
    small = {**SIVB, "propellantKg": 40_000.0}
    craft = in_orbit(svc, small, altitude=185.0e3, **{**CSM, "propellantKg": 40_000.0, "thrustN": 200_000.0})
    mission = to_the_moon(svc, craft, burnMode="finite")
    assert mission.status == "planned", mission.reasons
    plan = mission.plan
    ve1, ve2, m0 = G0 * 421.0, G0 * 314.5, 105_400.0
    by_first = ve1 * math.log(m0 / (m0 - 40_000.0))
    rest = plan["departure"]["deltaVMPerS"] - by_first
    assert rest > 300.0  # the premise: the first stage alone does not do it
    assert plan["departure"]["propellantKg"] == pytest.approx(40_000.0 + 51_900.0 * (1.0 - math.exp(-rest / ve2)), rel=1e-6)
    assert plan["departure"]["stagesDropped"] == [{"name": "S-IVB", "propellantLeftKg": 0.0}]
    flown = fly(svc, mission)
    assert flown.status == "completed", flown.reasons
    assert apsides(svc, craft) == pytest.approx((110.0e3, 110.0e3), abs=2.0e3) and max(a["positionDifferenceM"] for a in flown.agreement) < CLOSE["finite"]


def test_a_stage_that_is_kept_brakes_first():
    svc = earth_moon_service()
    craft = in_orbit(svc, {**SIVB, "propellantKg": 90_000.0}, altitude=185.0e3, **CSM)
    mission = to_the_moon(svc, craft)
    left = 90_000.0 - mission.plan["departure"]["propellantKg"]
    assert left > 1_000.0 and mission.plan["departure"]["stagesDropped"] == []
    if mission.plan["insertion"]["propellantKg"] > left:
        assert mission.plan["insertion"]["stagesDropped"] == [{"name": "S-IVB", "propellantLeftKg": 0.0}]
    assert fly(svc, mission).status == "completed"


def test_a_stage_dropped_during_the_coast_leaves_an_impulsive_plan_valid():
    svc = earth_moon_service()
    craft = in_orbit(svc, SIVB, altitude=185.0e3, **CSM)
    mission = to_the_moon(svc, craft)
    svc.commit_mission(mission.id)
    svc.step(mission.plan["departure"]["epochS"] + 3_600.0)
    svc.separate_stage(craft)
    _, insertion = svc.snapshot().spaceflight.maneuvers
    expected = 30_300.0 * (1.0 - math.exp(-mission.plan["insertion"]["deltaVMPerS"] / (G0 * 314.5)))
    assert insertion.plannedPropellantKg == pytest.approx(expected, rel=1e-9)
    svc.step(mission.plan["arrival"]["epochS"] + 10.0 - svc.snapshot().simulationTimeS)
    assert apsides(svc, craft) == pytest.approx((110.0e3, 110.0e3), abs=2.0e3)
    assert craft_of(svc.snapshot(), craft).massKg == pytest.approx(30_300.0 - expected, rel=1e-9)


def test_a_correction_is_flown_with_the_stage_that_is_still_attached():
    svc = earth_moon_service()
    craft = in_orbit(svc, {**SIVB, "propellantKg": 90_000.0}, altitude=185.0e3, **CSM)
    mission = to_the_moon(svc, craft)
    svc.commit_mission(mission.id)
    svc.step(mission.plan["departure"]["epochS"] + 7_200.0)
    svc.add_maneuver(craft, ManeuverCreate(at="now", progradeMPerS=3.0, label="Off course"))
    before = craft_of(svc.snapshot(), craft)
    found = svc.correct_mission(mission.id, MissionCorrectionRequest(execute=True))
    assert found.scheduled and found.propellantKg == pytest.approx(before.massKg * (1.0 - math.exp(-found.deltaVMPerS / (G0 * 421.0))), rel=1e-6)
    svc.step(mission.plan["arrival"]["epochS"] + 100.0 - svc.snapshot().simulationTimeS)
    assert apsides(svc, craft) == pytest.approx((110.0e3, 110.0e3), abs=2.0e3)


@pytest.mark.parametrize("mode", ["impulsive", "finite"])
def test_a_rendezvous_can_begin_on_a_stage_and_end_without_it(mode):
    svc = earth_moon_service()
    target = in_orbit(svc, altitude=420.0e3, name="Station", propellantKg=0.0, thrustN=0.0, ispS=0.0)
    kick = {"name": "Kick", "dryMassKg": 300.0, "propellantKg": 400.0, "thrustN": 40_000.0, "ispS": 300.0}
    craft = in_orbit(svc, kick, altitude=300.0e3)
    mission = svc.create_mission(MissionCreate(name="Meet", spacecraftId=craft, destinationBodyId=target, objective=MissionObjective(type="rendezvous", distanceM=1_000.0)))
    mission = svc.plan_mission(mission.id, MissionPlanRequest(burnMode=mode, separateAfterDeparture=True, withinS=2.0e5))
    assert mission.status == "planned", mission.reasons
    dropped, = mission.plan["departure"]["stagesDropped"]
    assert dropped["name"] == "Kick" and mission.plan["insertion"]["stagesDropped"] == []
    svc.commit_mission(mission.id)
    svc.step(mission.plan["trajectoryEndS"] + 100.0)
    now, = svc.snapshot().spaceflight.missions
    assert now.status == "completed", now.reasons
    c = craft_of(svc.snapshot(), craft)
    expected = 9_000.0 * math.exp(-mission.plan["insertion"]["deltaVMPerS"] / (G0 * 320.0))
    assert c.spacecraft.stages == [] and c.massKg == pytest.approx(expected, rel=1e-6)


def test_an_orbit_change_uses_the_stages_in_turn():
    svc = earth_moon_service()
    craft = in_orbit(svc, {"name": "Kick", "dryMassKg": 300.0, "propellantKg": 100.0, "thrustN": 40_000.0, "ispS": 300.0}, altitude=300.0e3)
    out = svc.change_orbit(craft, OrbitChangeRequest(goal="orbit", altitudeM=800.0e3, execute=True))
    assert out.feasible and out.scheduled
    kick = G0 * 300.0 * math.log(9_400.0 / 9_300.0)
    assert out.totalDeltaVMPerS > kick  # the premise: one tank is not enough
    svc.step(out.durationS + 10.0)
    c = craft_of(svc.snapshot(), craft)
    assert c.spacecraft.stages == [] and c.massKg == pytest.approx(9_000.0 * math.exp(-(out.totalDeltaVMPerS - kick) / (G0 * 320.0)), rel=1e-6)
    assert c.spacecraft.orbit.periapsisAltitudeM == pytest.approx(800.0e3, abs=5.0e3)


def test_two_runs_give_the_same_digest_and_the_stages_are_part_of_it():
    def run(*stages):
        svc = earth_moon_service()
        craft = in_orbit(svc, *stages)
        svc.add_maneuver(craft, ManeuverCreate(at="now", mode="finite", progradeMPerS=500.0))
        svc.step(3_000.0)
        return craft_of(svc.snapshot(), craft)
    a, b = run(LOWER, MIDDLE), run(LOWER, MIDDLE)
    assert (a.positionM, a.velocityMPerS, a.spacecraft.stages) == (b.positionM, b.velocityMPerS, b.spacecraft.stages)
    c = Spacecraft(id="x", dry_mass_kg=1.0, propellant_kg=1.0, propellant_capacity_kg=1.0, thrust_n=1.0, isp_s=1.0, home_body_id=None, created_at_s=0.0)
    staged = replace(c, stages=(StageSpec(**LOWER).record(),))
    assert len(c.to_digest()) == 4 and staged.to_digest()[:4] == c.to_digest() and staged.to_digest() != c.to_digest()


# ---------- through the API ----------
def test_the_routes():
    client = TestClient(app)
    base, epoch = universe(client, "earth-moon-j2000")
    url = f"{base}/spacecraft"
    orbit = {"centralBodyId": "body-earth", "periapsisAltitudeM": 300_000.0}
    preview = client.post(f"{url}/orbit-preview", json={"orbit": orbit, "propulsion": {**OWN, "stages": [LOWER, MIDDLE]}, "requiredDeltaVMPerS": 9_000.0}).json()["performance"]
    shares = [G0 * 420.0 * math.log(3.0), G0 * 450.0 * math.log(20.0 / 11.0), G0 * 320.0 * math.log(1.8)]
    assert preview["stageDeltaVMPerS"] == pytest.approx(shares) and preview["deltaVMPerS"] == pytest.approx(sum(shares)) and preview["propellantForRequiredKg"] is None
    assert preview["accelerationMPerS2"] == pytest.approx(10.0)  # 900 kN on 90 tonnes
    assert preview["burnTimeS"] == pytest.approx(sum(m * i * G0 / f for m, i, f in ((60_000.0, 420.0, 900_000.0), (9_000.0, 450.0, 110_000.0), (4_000.0, 320.0, 30_000.0))))
    made = client.post(f"{url}?activationEpoch={epoch}", json={"name": "Stack", **OWN, "stages": [LOWER, MIDDLE], "orbit": orbit})
    assert made.status_code == 201, made.text
    craft = made.json()["body"]
    assert craft["massKg"] == 90_000.0 and [s["name"] for s in craft["spacecraft"]["stages"]] == ["Lower", "Middle"]
    dropped = client.post(f"{url}/{craft['id']}/separate?activationEpoch={epoch}")
    assert dropped.status_code == 200 and dropped.json()["massKg"] == 20_000.0
    state = client.get(f"{base}/state").json()
    assert next(b for b in state["bodies"] if b["id"] == craft["id"])["massKg"] == 20_000.0
    client.post(f"{url}/{craft['id']}/separate?activationEpoch={epoch}")
    refused = client.post(f"{url}/{craft['id']}/separate?activationEpoch={epoch}")
    assert refused.status_code == 409 and refused.json()["code"] == "no_stage"
    bad = client.post(f"{url}?activationEpoch={epoch}", json={"name": "Stack", **OWN, "stages": [{**LOWER, "thrustN": 0}], "orbit": orbit})
    assert bad.status_code == 422


# ---------- refusals ----------
def test_there_must_be_a_stage_to_separate():
    svc = earth_moon_service()
    craft = in_orbit(svc, propellantKg=40_000.0, ispS=450.0)
    with pytest.raises(SpaceflightError) as burn:
        svc.add_maneuver(craft, ManeuverCreate(at="now", progradeMPerS=10.0, separateAfter=True))
    with pytest.raises(SpaceflightError) as plan:
        to_the_moon(svc, craft, separateAfterDeparture=True)
    assert burn.value.code == plan.value.code == "no_stage"


@pytest.mark.parametrize("bad", [{"dryMassKg": 0.0}, {"propellantKg": 0.0}, {"thrustN": 0.0}, {"ispS": 0.0}, {"name": ""}])
def test_a_stage_needs_mass_propellant_and_an_engine(bad):
    with pytest.raises(ValueError):
        StageSpec(**{**LOWER, **bad})


def test_at_most_four_stages():
    with pytest.raises(ValueError):
        SpacecraftCreate(name="X", **OWN, stages=[LOWER] * 5, orbit=OrbitSpec(centralBodyId="body-earth", periapsisAltitudeM=3e5))
