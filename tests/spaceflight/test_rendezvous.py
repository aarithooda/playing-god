"""Rendezvous with another spacecraft (backend/spaceflight/rendezvous.py): the cost against closed forms, and the flight the engine makes of it.

The closed forms are written out here. For two spacecraft on one circular orbit, k revolutions on a phasing orbit close an angle phi when
its period is P (1 - phi / (2 pi k)), and the cost is twice the speed difference to that orbit (Kepler's third law and vis-viva). Between
two circles no two burns are cheaper than Hohmann's. Two spacecraft at rest on one circular path, d apart, still have the relative speed n d in
inertial axes, because the path turns by d / r between them; so "staying there" is tested as a distance that is the same a revolution later.
"""
import math

import pytest
from pydantic import ValidationError

from backend.spaceflight.engine import SpaceflightError
from backend.spaceflight.requests import ManeuverCreate, MissionCorrectionRequest, MissionCreate, MissionObjective, MissionPlanRequest
from tests.spaceflight.helpers import MU_EARTH, R_EARTH, R_MOON, add_craft, body, craft_of, craft_request, earth_moon_service, earth_service

R0 = R_EARTH + 400.0e3
PERIOD = 2.0 * math.pi * math.sqrt(R0 ** 3 / MU_EARTH)
SPEED = math.sqrt(MU_EARTH / R0)


def sub(a, b):
    return a.x - b.x, a.y - b.y, a.z - b.z


def separation(state, one, other):
    """(distance, relative speed) from the raw state vectors."""
    a, b = craft_of(state, one), craft_of(state, other)
    return math.hypot(*sub(a.positionM, b.positionM)), math.hypot(*sub(a.velocityMPerS, b.velocityMPerS))


def meet(svc, chaser, target, **plan):
    objective = MissionObjective(type="rendezvous", **plan.pop("objective", {}))
    mission = svc.create_mission(MissionCreate(name="Meet", spacecraftId=chaser.id, destinationBodyId=target.id, objective=objective))
    return svc.plan_mission(mission.id, MissionPlanRequest(**plan))


def fly(svc, mission, steps=40):
    """Commit and run to the end of the plan."""
    svc.commit_mission(mission.id)
    end, start = mission.plan["trajectoryEndS"], svc.snapshot().simulationTimeS
    for _ in range(steps):
        svc.step((end - start) / steps)
    svc.step(1.0)
    return next(m for m in svc.snapshot().spaceflight.missions if m.id == mission.id)


def pair(ahead_deg, target_altitude=400.0e3, **target):
    svc, earth = earth_service()
    chaser = add_craft(svc, earth, name="Chaser", dry=3000.0, propellant=3000.0, thrust=20000.0)
    other = add_craft(svc, earth, target_altitude, name="Station", trueAnomalyDeg=ahead_deg, **target)
    return svc, chaser, other


# ---------- the cost ----------
@pytest.mark.parametrize("ahead_deg, revolutions", [(40.0, 5), (-40.0, 5), (120.0, 12)])
def test_catching_up_on_one_orbit_costs_what_the_phasing_orbit_costs(ahead_deg, revolutions):
    svc, chaser, station = pair(ahead_deg)
    distance = 1000.0
    mission = meet(svc, chaser, station, withinS=(revolutions + 0.5) * PERIOD, objective={"distanceM": distance})
    assert mission.status == "planned", mission.reasons
    phi = math.radians(ahead_deg) + math.copysign(distance / R0, ahead_deg)  # it stops short of the target, seen from where it comes
    a = R0 * (1.0 - phi / (2.0 * math.pi * revolutions)) ** (2.0 / 3.0)
    closed_form = 2.0 * abs(math.sqrt(MU_EARTH * (2.0 / R0 - 1.0 / a)) - SPEED)
    assert mission.plan["totals"]["deltaVMPerS"] == pytest.approx(closed_form, rel=0.03)
    assert mission.plan["kind"] == "rendezvous" and mission.plan["arrival"]["epochS"] <= (revolutions + 0.5) * PERIOD


def test_between_two_circles_the_cost_is_hohmanns_when_there_is_time_to_wait_for_the_phase():
    r2 = R_EARTH + 800.0e3
    svc, chaser, station = pair(60.0, 800.0e3)
    synodic = 1.0 / abs(1.0 / PERIOD - 1.0 / (2.0 * math.pi * math.sqrt(r2 ** 3 / MU_EARTH)))
    mission = meet(svc, chaser, station, withinS=1.1 * synodic)
    assert mission.status == "planned", mission.reasons
    at = 0.5 * (R0 + r2)
    hohmann = (math.sqrt(MU_EARTH * (2.0 / R0 - 1.0 / at)) - SPEED) + (math.sqrt(MU_EARTH / r2) - math.sqrt(MU_EARTH * (2.0 / r2 - 1.0 / at)))
    total = mission.plan["totals"]["deltaVMPerS"]
    assert hohmann * (1.0 - 1.0e-4) <= total <= hohmann * 1.01


@pytest.mark.parametrize("ahead_deg", [20.0, 60.0, 100.0])
def test_while_the_drift_closes_the_gap_in_time_the_cost_does_not_depend_on_it(ahead_deg):
    """The lower orbit gains 9 degrees every revolution by itself: from up to 100 degrees behind, waiting (or an intermediate orbit) costs nothing."""
    svc, earth = earth_service()
    chaser = add_craft(svc, earth, 300.0e3, name="Chaser", dry=3000.0, propellant=3000.0)
    station = add_craft(svc, earth, 420.0e3, name="Station", trueAnomalyDeg=ahead_deg)
    r1, r2 = R_EARTH + 300.0e3, R_EARTH + 420.0e3
    at = 0.5 * (r1 + r2)
    hohmann = (math.sqrt(MU_EARTH * (2.0 / r1 - 1.0 / at)) - math.sqrt(MU_EARTH / r1)) + (math.sqrt(MU_EARTH / r2) - math.sqrt(MU_EARTH * (2.0 / r2 - 1.0 / at)))
    assert meet(svc, chaser, station, withinS=18.0 * 3600.0).plan["totals"]["deltaVMPerS"] == pytest.approx(hohmann, rel=2.0e-3)


def test_the_way_there_does_not_skim_the_ground():
    """A phasing orbit may dip, but not below a third of the lower orbit's altitude. The simulation has no air; a real flight would meet it."""
    svc, chaser, station = pair(150.0)
    plan = meet(svc, chaser, station, withinS=9.5 * PERIOD).plan  # nine revolutions in the lower orbit would dip to 16 km
    assert plan["rendezvous"]["lowestAltitudeM"] >= 400.0e3 / 3.0 - 100.0


def test_more_time_never_costs_more():
    costs = []
    for revolutions in (1.5, 3.5, 7.5):
        svc, chaser, station = pair(-30.0)
        costs.append(meet(svc, chaser, station, withinS=revolutions * PERIOD).plan["totals"]["deltaVMPerS"])
    assert costs[0] > costs[1] > costs[2]


# ---------- the flight ----------
@pytest.mark.parametrize("burn_mode", ["impulsive", "finite"])
@pytest.mark.parametrize("case", [
    dict(ahead_deg=35.0),
    dict(ahead_deg=-20.0, target_altitude=650.0e3, inclinationDeg=1.5, raanDeg=30.0),
    dict(ahead_deg=80.0, target_altitude=500.0e3, eccentricity=0.1, argPeriapsisDeg=50.0),
], ids=["same-orbit", "higher-and-inclined", "elliptical"])
def test_the_simulation_brings_it_to_the_target_and_leaves_it_there(case, burn_mode):
    svc, chaser, station = pair(**case)
    mission = meet(svc, chaser, station, withinS=6.0 * PERIOD, burnMode=burn_mode, objective={"distanceM": 500.0})
    assert mission.status == "planned", mission.reasons
    done = fly(svc, mission)
    assert done.status == "completed", (done.phase, done.reasons, done.checks)
    distance, speed = separation(svc.snapshot(), chaser.id, station.id)
    # the plan ends a revolution after the arrival: that it is still there, and moves no faster than the turning of the path, is the test
    assert distance == pytest.approx(500.0, abs=5.0) and speed < 1.3 * 500.0 * 2.0 * math.pi / PERIOD
    assert done.outcome["distanceM"] == pytest.approx(500.0, abs=5.0) and done.outcome["distanceAfterRevolutionM"] == pytest.approx(distance, abs=1.0)
    assert abs(done.outcome["closingSpeedMPerS"]) < 0.1
    assert all(row["ok"] for row in done.agreement)


@pytest.mark.parametrize("ahead_deg, side", [(35.0, "ahead"), (-35.0, "behind")])
def test_it_stops_on_the_side_it_comes_from_and_never_flies_past_the_target(ahead_deg, side):
    """From a lower orbit a spacecraft is slower than the target when it reaches it: it comes from ahead. From a higher one, from behind."""
    svc, chaser, station = pair(ahead_deg)
    mission = meet(svc, chaser, station, withinS=5.0 * PERIOD)
    assert mission.plan["rendezvous"]["side"] == side
    svc.commit_mission(mission.id)
    arrival = mission.plan["arrival"]["epochS"]
    svc.step(arrival - 600.0)
    nearest = math.inf
    for _ in range(300):
        svc.step(2.0)
        nearest = min(nearest, separation(svc.snapshot(), chaser.id, station.id)[0])
    svc.step(5.0)
    assert nearest > 900.0 and mission.plan["rendezvous"]["closestApproachM"] == pytest.approx(min(nearest, 1000.0), rel=0.05)
    a, b = craft_of(svc.snapshot(), chaser.id), craft_of(svc.snapshot(), station.id)
    along = sum(x * y for x, y in zip(sub(a.positionM, b.positionM), (b.velocityMPerS.x, b.velocityMPerS.y, b.velocityMPerS.z)))
    assert (along > 0.0) == (side == "ahead")


def test_it_stays_near_the_target_for_the_next_revolution_as_predicted():
    svc, chaser, station = pair(35.0)
    mission = meet(svc, chaser, station, withinS=4.0 * PERIOD, objective={"distanceM": 1000.0})
    fly(svc, mission)
    seen = []
    for _ in range(24):
        svc.step(PERIOD / 24)
        seen.append(separation(svc.snapshot(), chaser.id, station.id)[0])
    held = mission.plan["rendezvous"]
    assert held["holdMinM"] - 2.0 <= min(seen) and max(seen) <= held["holdMaxM"] + 2.0
    assert 950.0 < min(seen) and max(seen) < 1050.0


def test_on_the_way_the_mission_says_how_far_the_target_is():
    svc, chaser, station = pair(35.0)
    mission = meet(svc, chaser, station, withinS=4.0 * PERIOD)
    svc.commit_mission(mission.id)
    svc.step(mission.plan["departure"]["epochS"] + 1000.0)
    state = svc.snapshot()
    distance = separation(state, chaser.id, station.id)[0]
    assert state.spaceflight.missions[0].phase == f"on the way to Station, {distance / 1e3:,.1f} km away"


def test_with_other_bodies_pulling_the_flight_still_ends_at_the_target():
    svc = earth_moon_service()
    chaser = add_craft(svc, "body-moon", 100.0e3, name="Chaser", propellant=2000.0)
    station = add_craft(svc, "body-moon", 160.0e3, name="Station", trueAnomalyDeg=100.0, inclinationDeg=2.0)
    period = 2.0 * math.pi * math.sqrt((R_MOON + 100.0e3) ** 3 / (6.67430e-11 * 7.346e22))
    done = fly(svc, meet(svc, chaser, station, withinS=5.0 * period))
    assert done.status == "completed", (done.phase, done.reasons)
    assert separation(svc.snapshot(), chaser.id, station.id)[0] == pytest.approx(1000.0, abs=10.0)


# ---------- judged on what happens ----------
def test_a_target_that_moves_away_is_missed_and_the_mission_says_so():
    svc, chaser, station = pair(35.0)
    mission = meet(svc, chaser, station, withinS=4.0 * PERIOD)
    svc.commit_mission(mission.id)
    svc.step(mission.plan["departure"]["epochS"] + 10.0)
    svc.add_maneuver(station.id, ManeuverCreate(mode="impulsive", at="now", progradeMPerS=5.0))
    end = mission.plan["trajectoryEndS"]
    for _ in range(20):
        svc.step((end + 5.0 - svc.snapshot().simulationTimeS) / 4)
    svc.step(10.0)
    done = svc.snapshot().spaceflight.missions[0]
    assert done.status == "failed" and "Station" in done.reasons[0]
    assert not next(c for c in done.checks if c["id"] == "distance")["ok"]


def test_a_target_that_leaves_on_a_mission_of_its_own_is_noticed():
    """Committing a mission is no change of the universe for that mission's own plan, but it is one for whoever wants to meet that spacecraft."""
    svc, chaser, station = pair(35.0)
    third = add_craft(svc, svc.snapshot().bodies[0].id, 600.0e3, name="Third", trueAnomalyDeg=10.0)
    ours, theirs = meet(svc, chaser, station, withinS=5.0 * PERIOD), meet(svc, station, third, withinS=5.0 * PERIOD)
    svc.commit_mission(theirs.id)
    with pytest.raises(SpaceflightError) as refused:
        svc.commit_mission(ours.id)
    assert refused.value.code == "mission_not_planned" and "target has burns ahead" in refused.value.detail

    svc, chaser, station = pair(35.0)
    third = add_craft(svc, svc.snapshot().bodies[0].id, 600.0e3, name="Third", trueAnomalyDeg=10.0)
    ours = meet(svc, chaser, station, withinS=5.0 * PERIOD)
    svc.commit_mission(ours.id)
    svc.commit_mission(meet(svc, station, third, withinS=5.0 * PERIOD).id)
    svc.step(1.0)
    now = next(m for m in svc.snapshot().spaceflight.missions if m.id == ours.id)
    assert any("target has burns ahead" in r for r in now.reasons)


def test_a_failed_rendezvous_leaves_nothing_scheduled():
    svc, chaser, station = pair(35.0)
    mission = meet(svc, chaser, station, withinS=3.0 * PERIOD)
    svc.commit_mission(mission.id)
    svc.step(mission.plan["departure"]["epochS"] + 10.0)
    svc.add_maneuver(station.id, ManeuverCreate(mode="impulsive", at="now", progradeMPerS=20.0))
    svc.step(mission.plan["arrival"]["epochS"] + 60.0 - svc.snapshot().simulationTimeS)
    state = svc.snapshot().spaceflight
    assert state.missions[0].status == "failed"  # at the arrival, not a revolution later
    assert not [m for m in state.maneuvers if m.status == "planned"]


def test_a_target_that_no_longer_exists_fails_the_mission():
    svc, chaser, station = pair(35.0)
    mission = meet(svc, chaser, station, withinS=4.0 * PERIOD)
    svc.commit_mission(mission.id)
    svc.delete_body(station.id)
    done = svc.snapshot().spaceflight.missions[0]
    assert done.status == "failed" and "no longer exists" in done.reasons[0]


def test_a_push_on_the_way_is_corrected():
    svc, chaser, station = pair(35.0)
    mission = meet(svc, chaser, station, withinS=5.0 * PERIOD)
    svc.commit_mission(mission.id)
    svc.step(mission.plan["departure"]["epochS"] + 600.0)
    assert not svc.correct_mission(mission.id, MissionCorrectionRequest()).needed
    svc.add_maneuver(chaser.id, ManeuverCreate(mode="impulsive", at="now", progradeMPerS=0.4, normalMPerS=0.5))
    svc.step(1.0)
    checked = svc.correct_mission(mission.id, MissionCorrectionRequest(execute=True))
    assert checked.needed and checked.scheduled and checked.missDistanceM > 1.0e4
    assert checked.deltaVMPerS == pytest.approx(math.hypot(0.4, 0.5), rel=0.25)  # undone soon after it happened: about the same size
    end = checked.mission.plan["trajectoryEndS"]
    for _ in range(20):
        svc.step((end - svc.snapshot().simulationTimeS) / 2 + 0.5)
    done = svc.snapshot().spaceflight.missions[0]
    assert done.status == "completed", (done.phase, done.reasons)


# ---------- refusals ----------
def test_a_target_about_another_body_is_unsupported_with_the_reason():
    svc = earth_moon_service()
    chaser, station = add_craft(svc, "body-earth", name="Chaser"), add_craft(svc, "body-moon", 200.0e3, name="Station")
    mission = meet(svc, chaser, station)
    assert mission.status == "unsupported" and "Station" in mission.reasons[0] and "Moon" in mission.reasons[0]


def test_a_target_with_burns_ahead_is_unsupported():
    svc, chaser, station = pair(35.0)
    svc.add_maneuver(station.id, ManeuverCreate(mode="impulsive", at="now", delayS=3000.0, progradeMPerS=5.0))
    mission = meet(svc, chaser, station)
    assert mission.status == "unsupported" and "burns" in mission.reasons[0]


def test_too_little_time_or_propellant_says_what_would_help():
    svc, chaser, station = pair(170.0)
    late = meet(svc, chaser, station, withinS=300.0)
    assert late.status == "draft" and "time" in late.reasons[0]
    svc, earth = earth_service()
    chaser = add_craft(svc, earth, name="Chaser", propellant=5.0)
    station = add_craft(svc, earth, name="Station", trueAnomalyDeg=150.0)
    poor = meet(svc, chaser, station, withinS=3.0 * PERIOD)
    assert poor.status == "draft" and "propellant" in poor.reasons[0] and "time" in poor.reasons[0]


def test_a_distance_too_small_for_the_two_spacecraft_is_refused():
    svc, earth = earth_service()
    chaser = add_craft(svc, earth, name="Chaser")
    created, _ = svc.add_spacecraft(craft_request(earth, 400.0e3, name="Station", trueAnomalyDeg=30.0).model_copy(update={"radiusM": 60.0}))
    mission = meet(svc, chaser, created, objective={"distanceM": 200.0})
    assert mission.status == "unsupported" and "at least 325 m" in mission.reasons[0]  # 5 x (60 + 5)


def test_only_a_spacecraft_can_be_met_and_never_itself():
    svc, chaser, station = pair(35.0)
    rock = svc.add_body(body("Rock", 1.0e10, 100.0, x=(5.0e7, 0.0, 0.0), v=(0.0, 2800.0, 0.0)))
    for other in (rock.id, chaser.id):
        with pytest.raises(SpaceflightError) as refused:
            svc.create_mission(MissionCreate(name="Meet", spacecraftId=chaser.id, destinationBodyId=other, objective=MissionObjective(type="rendezvous")))
        assert refused.value.status == 422


def test_the_fields_of_an_objective_belong_to_its_type():
    assert MissionObjective(type="rendezvous").distanceM == 1000.0 and MissionObjective(type="rendezvous", distanceM=500.0).toleranceM == 100.0
    assert MissionObjective(periapsisAltitudeM=1.0e5).toleranceM == 50_000.0
    for bad in (dict(type="orbit"), dict(type="flyby"), dict(type="rendezvous", periapsisAltitudeM=1.0e5), dict(type="orbit", periapsisAltitudeM=1e5, distanceM=500.0),
                dict(type="rendezvous", distanceM=5.0), dict(type="rendezvous", direction="retrograde")):
        with pytest.raises(ValidationError):
            MissionObjective(**bad)
