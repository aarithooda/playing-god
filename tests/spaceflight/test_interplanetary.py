"""Transfers between bodies with the same primary (interplanetary.py): closed forms, the design, and flying it in the live engine.

The system is small on purpose (a Sun and two planets, circular tilted orbits), so every test flies the real thing in about a second.
"""
import math
import random

import pytest

from backend.collisions import select_ias15
from backend.simulation import InitialBody, SimulationService, _copy_sim
from backend.spaceflight import interplanetary, orbits
from backend.spaceflight.dynamics import particle_index
from backend.spaceflight.engine import SpaceflightError
from backend.spaceflight.planner import TransferRequest
from backend.spaceflight.requests import (ManeuverCreate, MissionCorrectionRequest, MissionCreate, MissionPlanRequest, SpacecraftCreate,
                                          TransferWindowRequest)
from tests.spaceflight.helpers import G, M_EARTH, R_EARTH

DAY = 86400.0
M_SUN, AU = 1.98847e30, 1.495978707e11
M_MARS, R_MARS = 6.4171e23, 3.3895e6


def planet(name, m, r, a, phase, tilt=0.0) -> InitialBody:
    v = math.sqrt(G * M_SUN / a)
    c, s, ct, st = math.cos(phase), math.sin(phase), math.cos(tilt), math.sin(tilt)
    return InitialBody(id=f"body-{name.lower()}", name=name, kind="planet", massKg=m, radiusM=r, positionM=(a * c, a * s * ct, a * s * st),
                       velocityMPerS=(-v * s, v * c * ct, v * c * st), colorHex="#ffffff")


def service(mars_phase=math.radians(44.0)) -> SimulationService:
    """Earth and Mars on circular orbits, Mars tilted by its real 1.85 degrees and placed so that a window opens within weeks."""
    svc = SimulationService()
    sun = InitialBody(id="body-sun", name="Sun", kind="star", massKg=M_SUN, radiusM=6.957e8, positionM=(0.0, 0.0, 0.0), velocityMPerS=(0.0, 0.0, 0.0),
                      colorHex="#ffffff")
    svc.load_bodies([sun, planet("Earth", M_EARTH, R_EARTH, AU, 0.0), planet("Mars", M_MARS, R_MARS, 1.523679 * AU, mars_phase, math.radians(1.85))],
                    history_mode="grid", sample_interval_s=DAY)
    return svc


SURVEY = dict(originBodyId="body-earth", destinationBodyId="body-mars", parkingAltitudeM=300e3, periapsisAltitudeM=400e3, departures=24, flights=24)
# A chosen window: leave on day 12, arrive on day 252 (flight 240 days).
WINDOW = dict(departureS=12 * DAY, arrivalS=252 * DAY)


def ready(svc=None, *, objective=None, aligned=True, propellant=40000.0, thrust=8.0e5, name="Probe", **orbit):
    """(service, craft id, mission id) with the parking orbit in the departure plane of WINDOW."""
    svc = svc or service()
    if aligned:
        from backend.spaceflight.windows import Survey, WindowRequest

        survey = Survey(svc._sim, set(svc._flight.craft), WindowRequest("body-earth", "body-mars", 300e3, 400e3, earliest_departure_s=WINDOW["departureS"],
                                                                        departure_span_s=DAY))
        plane = survey.describe(survey.point(WINDOW["departureS"], WINDOW["arrivalS"] - WINDOW["departureS"]))["parkingPlane"]
        orbit = {**plane, **orbit}
    craft, _ = svc.add_spacecraft(SpacecraftCreate(name=name, dryMassKg=4000.0, propellantKg=propellant, thrustN=thrust, ispS=450.0,
                                                   orbit={"centralBodyId": "body-earth", "periapsisAltitudeM": 300e3, **orbit}))
    mission = svc.create_mission(MissionCreate(name="To Mars", spacecraftId=craft.id, destinationBodyId="body-mars",
                                               objective=objective or {"periapsisAltitudeM": 400e3}))
    return svc, craft.id, mission.id


def fly(svc, until, dt=5.0e5):
    while svc._sim.t < until:
        svc.step(min(dt, until - svc._sim.t))


def finish(svc, mission_id, steps=60):
    """Fly to the arrival and until the mission is decided."""
    mission = svc._flight.missions[mission_id]
    fly(svc, mission.plan["arrival"]["epochS"] + 10.0)
    for _ in range(steps):
        if svc._flight.missions[mission_id].status in ("completed", "failed"):
            break
        svc.step(2000.0)
    return next(m for m in svc.snapshot().spaceflight.missions if m.id == mission_id)


# ---------- closed forms ----------
def test_escape_velocity_leads_to_the_requested_excess_velocity():
    """Flown out with the two-body propagator, the craft ends up with that velocity VECTOR."""
    mu, rng = G * M_EARTH, random.Random(7)
    for _ in range(50):
        r = orbits.scale(orbits.unit(tuple(rng.gauss(0, 1) for _ in range(3))), rng.uniform(6.6e6, 5e7))
        v_inf = orbits.scale(orbits.unit(tuple(rng.gauss(0, 1) for _ in range(3))), rng.uniform(500.0, 9000.0))
        if orbits.dot(orbits.unit(r), orbits.unit(v_inf)) < -0.95:
            continue
        v = interplanetary.escape_velocity(r, v_inf, mu)
        assert 0.5 * orbits.dot(v, v) - mu / orbits.norm(r) == pytest.approx(0.5 * orbits.dot(v_inf, v_inf), rel=1e-9)
        # far out the velocity still turns by ~mu / (v^2 d): compare at a distance where that is below the tolerance
        _, far = orbits.propagate_kepler(r, v, mu, 1.0e14 / orbits.norm(v_inf))
        assert orbits.norm(orbits.sub(far, v_inf)) < 2e-3 * orbits.norm(v_inf)


def test_the_approach_plane_and_aim_point_give_the_requested_periapsis_and_sense():
    mu, periapsis, pole = G * M_MARS, 3.8e6, (0.0, 0.2, 1.0)
    for sign in (1.0, -1.0):
        s, v_inf = orbits.unit((1.0, -0.4, 0.1)), 3000.0
        b = interplanetary.aim_point(s, v_inf, mu, periapsis, orbits.scale(pole, sign))
        assert orbits.dot(b, s) == pytest.approx(0.0, abs=1e-3)
        start = orbits.sub(b, orbits.scale(s, 1.0e11))  # far out on the asymptote, moving along it
        el = orbits.state_to_elements(start, orbits.scale(s, math.sqrt(v_inf ** 2 + 2 * mu / orbits.norm(start))), mu)
        assert el.periapsis == pytest.approx(periapsis, rel=1e-3)
        r, v = orbits.propagate_kepler(start, orbits.scale(s, math.sqrt(v_inf ** 2 + 2 * mu / orbits.norm(start))), mu, 1.0e11 / v_inf - 2.0e4)
        assert orbits.dot(orbits.cross(r, v), pole) * sign > 0.0  # turns the requested way
        direction, b2, speed, to_periapsis = interplanetary.approach(r, v, mu)
        assert speed == pytest.approx(v_inf, rel=1e-3) and orbits.norm(orbits.sub(b2, b)) < 2e-3 * orbits.norm(b)
        rp, vp = orbits.propagate_kepler(r, v, mu, to_periapsis)
        assert abs(orbits.dot(orbits.unit(rp), orbits.unit(vp))) < 1e-6  # the time to periapsis is right


# ---------- the design ----------
def test_a_plan_is_a_proposal_that_hits_the_chosen_window():
    svc, craft_id, mission_id = ready()
    before = [(p.x, p.vx) for p in svc._sim.particles]
    mission = svc.plan_mission(mission_id, MissionPlanRequest(**WINDOW))
    assert mission.status == "planned" and not mission.committed and mission.plan["kind"] == "interplanetary"
    assert [(p.x, p.vx) for p in svc._sim.particles] == before and not svc._flight.maneuvers
    plan = mission.plan
    assert abs(plan["departure"]["epochS"] - WINDOW["departureS"]) < plan["parkingOrbit"]["periodS"]
    assert plan["arrival"]["epochS"] == pytest.approx(WINDOW["arrivalS"], abs=0.1)
    assert plan["arrival"]["periapsisAltitudeM"] == pytest.approx(400e3, abs=20.0)
    assert plan["parkingOrbit"]["planeMismatchDeg"] < 0.1
    # independent check of the size of both burns: energy of the hyperbolas from the plan's own window
    window, mu_e, mu_m = plan["window"], G * M_EARTH, G * M_MARS
    r, rp = R_EARTH + 300e3, R_MARS + 400e3
    out = math.sqrt(window["departureExcessSpeedMPerS"] ** 2 + 2 * mu_e / r) - math.sqrt(mu_e / r)
    into = math.sqrt(window["arrivalExcessSpeedMPerS"] ** 2 + 2 * mu_m / rp) - math.sqrt(mu_m / rp)
    assert plan["departure"]["deltaVMPerS"] == pytest.approx(out, rel=0.01)
    assert plan["insertion"]["deltaVMPerS"] == pytest.approx(into, rel=0.01)
    assert plan["predictedOrbit"]["minAltitudeM"] == pytest.approx(400e3, abs=100.0)
    path = svc.mission_trajectory(mission_id)
    times = path.timesS
    assert times == sorted(times) and len(set(times)) == len(times)
    assert path.viaM is None and len(path.primaryM) == len(times)
    assert all(1.45e11 < math.dist(p, o) < 1.55e11 for p, o in zip(path.primaryM, path.originM))  # Earth circles the Sun at 0.98 to 1.02 AU
    # The planned line starts with the last parking revolutions before the burn, close enough together to be a circle: the 12 days
    # (190 revolutions) of waiting are the present orbit, and spread over them the points made chords through the planet.
    period, burn = plan["parkingOrbit"]["periodS"], plan["departure"]["epochS"]
    assert 0.5 * period < burn - times[0] < 2.5 * period
    about = [[c - o for c, o in zip(p, q)] for t, p, q in zip(times, path.spacecraftM, path.originM) if t <= burn]
    for a, b in zip(about, about[1:]):
        assert math.degrees(math.acos(min(1.0, sum(x * y for x, y in zip(a, b)) / math.hypot(*a) / math.hypot(*b)))) < 12.0


def test_without_a_window_the_cheapest_one_is_chosen():
    svc, _, mission_id = ready()
    best = svc.transfer_windows(TransferWindowRequest(**{**SURVEY, "departures": 72, "flights": 48})).opportunities[0]
    plan = svc.plan_mission(mission_id, MissionPlanRequest()).plan
    assert plan["window"]["totalDeltaVMPerS"] == pytest.approx(best["totalDeltaVMPerS"], abs=1.0)
    assert plan["window"]["departureS"] == pytest.approx(best["departureS"], abs=DAY)


def test_a_window_at_180_degrees_is_not_recommended_and_asking_for_it_says_what_it_really_costs():
    """At 179.5 degrees the two-body table shows the cheapest transfer of all, but the plane of the transfer turns with every perturbation: the flown
    departure leaves far out of the parking plane. The survey does not recommend it, and a plan for it says so."""
    from backend.spaceflight.windows import MAX_FRAGILITY, Survey, WindowRequest

    svc, _, mission_id = ready()
    survey = Survey(svc._sim, set(svc._flight.craft), WindowRequest("body-earth", "body-mars", 300e3, 400e3))
    ridge = survey.point(0.24 * DAY, 258.76 * DAY)
    best = survey.opportunities(*survey.grid())
    assert ridge.fragility > MAX_FRAGILITY and ridge.total < best[0].total and all(p.fragility < MAX_FRAGILITY for p in best)
    mission = svc.plan_mission(mission_id, MissionPlanRequest(departureS=0.24 * DAY, arrivalS=259.0 * DAY))
    assert mission.status == "planned" and any("180 degrees" in r for r in mission.reasons)
    assert mission.plan["totals"]["deltaVMPerS"] > ridge.total + 1000.0


def test_a_tilted_parking_orbit_pays_for_the_plane_change():
    svc, _, aligned = ready()
    cheap = svc.plan_mission(aligned, MissionPlanRequest(**WINDOW)).plan
    svc, _, tilted = ready(aligned=False, inclinationDeg=35.0, raanDeg=90.0)
    plan = svc.plan_mission(tilted, MissionPlanRequest(**WINDOW)).plan
    assert plan["parkingOrbit"]["planeMismatchDeg"] > 5.0
    assert plan["departure"]["deltaVMPerS"] > cheap["departure"]["deltaVMPerS"] + 100.0
    assert plan["patchedConic"]["coplanarDepartureDeltaVMPerS"] == pytest.approx(cheap["patchedConic"]["coplanarDepartureDeltaVMPerS"], rel=1e-3)
    assert plan["arrival"]["periapsisAltitudeM"] == pytest.approx(400e3, abs=50.0)


# ---------- flying it ----------
@pytest.mark.parametrize("mode", ["impulsive", "finite"])
def test_the_live_simulation_flies_the_plan_and_verifies_the_orbit(mode):
    svc, craft_id, mission_id = ready()
    plan = svc.plan_mission(mission_id, MissionPlanRequest(burnMode=mode, **WINDOW)).plan
    committed = svc.commit_mission(mission_id)
    nodes = [svc._flight.maneuvers[i] for i in committed.maneuverIds]
    assert [n.role for n in nodes] == ["departure", "insertion"]
    assert orbits.norm(nodes[0].dv) == pytest.approx(plan["departure"]["deltaVMPerS"])
    fly(svc, WINDOW["departureS"] + 5 * DAY)
    now = svc.snapshot().spaceflight.missions[0]
    assert (now.status, now.phase) == ("in_progress", "coasting to Mars")
    mission = finish(svc, mission_id)
    assert mission.status == "completed", mission.reasons
    assert all(c["ok"] for c in mission.checks)
    departure, insertion = mission.agreement
    # 240 days of flight amplify round-off; the tolerance of the published check is 1 km
    assert departure["positionDifferenceM"] < 1.0 and insertion["ok"], insertion
    assert mission.outcome["periapsisAltitudeM"] == pytest.approx(400e3, abs=2e3)
    assert mission.outcome["apoapsisAltitudeM"] == pytest.approx(400e3, abs=2e3)
    # seen from outside: the craft is at Mars, in the state the API publishes
    craft = next(b for b in svc.snapshot().bodies if b.id == craft_id)
    assert craft.spacecraft.orbit.referenceBodyId == "body-mars" and craft.spacecraft.orbit.regime == "bound"


@pytest.mark.parametrize("objective", [{"periapsisAltitudeM": 400e3}, {"periapsisAltitudeM": 400e3, "apoapsisAltitudeM": 9000e3}], ids=["circular", "elliptical"])
def test_a_long_insertion_burn_still_ends_in_the_orbit_asked_for(objective):
    """A circle takes 214 s of thrust, a tenth of a revolution: a burn along the velocity, centred on the periapsis, ends 50 km off the circle."""
    svc, _, mission_id = ready(objective=objective, thrust=1.5e5)
    plan = svc.plan_mission(mission_id, MissionPlanRequest(burnMode="finite", **WINDOW)).plan
    assert plan["insertion"]["cutoffS"] - plan["insertion"]["ignitionS"] > 120.0 and plan["warnings"] == []
    orbit = plan["predictedOrbit"]
    assert orbit["periapsisRadiusM"] - R_MARS == pytest.approx(400e3, abs=100.0)
    assert orbit["apoapsisRadiusM"] - R_MARS == pytest.approx(objective.get("apoapsisAltitudeM", 400e3), abs=100.0)


def test_a_flyby_is_observed_at_its_closest_approach():
    svc, _, mission_id = ready(objective={"type": "flyby", "periapsisAltitudeM": 900e3, "direction": "retrograde"})
    plan = svc.plan_mission(mission_id, MissionPlanRequest(**WINDOW)).plan
    assert plan["insertion"] is None and plan["arrival"]["inclinationToDestinationOrbitDeg"] > 90.0
    svc.commit_mission(mission_id)
    mission = finish(svc, mission_id)
    assert mission.status == "completed", mission.reasons
    assert mission.outcome["closestApproachAltitudeM"] == pytest.approx(900e3, abs=5e3)


def test_the_way_home_from_another_planet_is_a_transfer_like_the_way_there():
    svc = service()
    survey = svc.transfer_windows(TransferWindowRequest(**{**SURVEY, "originBodyId": "body-mars", "destinationBodyId": "body-earth", "parkingAltitudeM": 400e3}))
    window = survey.opportunities[0]
    departure, flight = window["departureS"], window["flightTimeS"]
    fly(svc, departure - 2 * DAY)
    craft, _ = svc.add_spacecraft(SpacecraftCreate(name="Home", dryMassKg=4000.0, propellantKg=40000.0, thrustN=8.0e5, ispS=450.0,
                                                   orbit={"centralBodyId": "body-mars", "periapsisAltitudeM": 400e3, **window["parkingPlane"]}))
    mission = svc.create_mission(MissionCreate(name="Home", spacecraftId=craft.id, destinationBodyId="body-earth",
                                               objective={"periapsisAltitudeM": 400e3, "apoapsisAltitudeM": 35786e3}))
    planned = svc.plan_mission(mission.id, MissionPlanRequest(departureS=departure, arrivalS=departure + flight))
    assert planned.status == "planned" and planned.plan["kind"] == "interplanetary", planned.reasons
    svc.commit_mission(mission.id)
    done = finish(svc, mission.id)
    assert done.status == "completed", (done.phase, done.reasons)
    assert done.outcome["periapsisAltitudeM"] == pytest.approx(400e3, abs=2e3)


# ---------- mid-course correction ----------
def coasting(kick=0.0, objective=None):
    svc, craft_id, mission_id = ready(objective=objective)
    svc.plan_mission(mission_id, MissionPlanRequest(**WINDOW))
    svc.commit_mission(mission_id)
    fly(svc, WINDOW["departureS"] + 20 * DAY)
    if kick:  # a disturbance the plan did not foresee
        svc._particle(craft_id).vx += kick
        select_ias15(svc._sim)
    return svc, craft_id, mission_id


def test_a_correction_brings_a_disturbed_flight_back_on_course():
    svc, craft_id, mission_id = coasting(kick=1.0)
    asked = svc.correct_mission(mission_id, MissionCorrectionRequest())
    assert asked.needed and not asked.scheduled and asked.missDistanceM > 1.0e7  # 1 m/s for 220 days: tens of thousands of km
    assert 0.1 < asked.deltaVMPerS < 20.0
    assert len(asked.mission.maneuverIds) == 2  # asking changes nothing
    done = svc.correct_mission(mission_id, MissionCorrectionRequest(execute=True))
    assert done.scheduled and [svc._flight.maneuvers[i].role for i in done.mission.maneuverIds] == ["departure", "correction", "insertion"]
    assert done.mission.plan["corrections"][0]["deltaVMPerS"] == pytest.approx(asked.deltaVMPerS, rel=1e-3)
    assert done.mission.planRevision == asked.mission.planRevision + 1
    svc.step(100.0)
    after = svc.correct_mission(mission_id, MissionCorrectionRequest(execute=True))
    assert not after.needed and not after.scheduled and after.missDistanceM < 1e4
    mission = finish(svc, mission_id)
    assert mission.status == "completed", mission.reasons
    assert mission.outcome["periapsisAltitudeM"] == pytest.approx(400e3, abs=2e3)


def test_the_same_disturbance_without_a_correction_fails_the_mission():
    svc, _, mission_id = coasting(kick=1.0)
    assert finish(svc, mission_id).status == "failed"


def test_a_correction_is_refused_when_the_craft_is_not_coasting():
    svc, craft_id, mission_id = ready()
    with pytest.raises(SpaceflightError, match="coasts between") as draft:
        svc.correct_mission(mission_id, MissionCorrectionRequest())
    assert draft.value.code == "not_coasting"
    svc.plan_mission(mission_id, MissionPlanRequest(**WINDOW))
    svc.commit_mission(mission_id)
    with pytest.raises(SpaceflightError, match="coasts between"):
        svc.correct_mission(mission_id, MissionCorrectionRequest())
    fly(svc, WINDOW["departureS"] + 2 * DAY)
    svc.add_maneuver(craft_id, ManeuverCreate(at="now", delayS=1000.0, progradeMPerS=1.0))
    with pytest.raises(SpaceflightError) as other:
        svc.correct_mission(mission_id, MissionCorrectionRequest())
    assert other.value.code == "maneuver_conflict"


# ---------- refusals ----------
def plan_of(svc, mission_id, **kwargs):
    return svc.plan_mission(mission_id, MissionPlanRequest(**{**WINDOW, **kwargs}))


def test_unsuitable_situations_are_unsupported_with_the_reason():
    svc, craft_id, mission_id = ready(eccentricity=0.95)
    assert "bound parking orbit" in plan_of(svc, mission_id).reasons[0]
    svc, craft_id, mission_id = ready(eccentricity=0.3)  # eccentric parking orbits are fine
    assert plan_of(svc, mission_id).status == "planned"
    svc, craft_id, mission_id = ready(thrust=2000.0)
    assert "thrust is too low" in plan_of(svc, mission_id, burnMode="finite").reasons[0]
    svc, craft_id, mission_id = ready()
    fly(svc, 13 * DAY)
    late = plan_of(svc, mission_id)
    assert late.status == "unsupported" and "has passed" in late.reasons[0]


def test_an_infeasible_plan_says_so():
    svc, _, mission_id = ready(propellant=6500.0)  # enough to leave (4.3 km/s), not to stop
    mission = plan_of(svc, mission_id)
    assert mission.status == "planned" and not mission.plan["totals"]["feasible"] and "propellant" in mission.reasons[0]
    svc, _, mission_id = ready(propellant=3000.0)  # not even enough to leave
    mission = plan_of(svc, mission_id)
    assert mission.status == "draft" and "the departure alone needs" in mission.reasons[0]


@pytest.mark.parametrize("bad", [dict(arrivalS=5.0), dict(departureS=5.0, arrivalS=4.0), dict(departureS=5.0, earliestDepartureS=1.0),
                                 dict(departureS=5.0, arrivalS=9.0, transferTimeS=4.0)])
def test_inconsistent_windows_are_rejected(bad):
    with pytest.raises(ValueError):
        MissionPlanRequest(**bad)


def test_the_design_stops_at_its_time_budget():
    svc, craft_id, _ = ready()
    ticks = iter(range(10 ** 9))
    result = interplanetary.design(_copy_sim(svc._sim), craft_id, svc._flight.craft[craft_id], {craft_id}, TransferRequest("body-mars", 4e5),
                                   clock=lambda: 0.01 * next(ticks), time_budget_s=25.0)
    assert result.status == "no_solution" and "time budget" in result.reasons[0]


def test_the_survey_through_the_engine_changes_nothing_and_names_what_it_refuses():
    svc, craft_id, _ = ready()
    revision, index = svc.revision, particle_index(svc._sim, craft_id)
    position = svc._sim.particles[index].x
    out = svc.transfer_windows(TransferWindowRequest(**SURVEY))
    assert len(out.totalDeltaVMPerS) == 24 and len(out.totalDeltaVMPerS[0]) == 24 and out.opportunities
    assert svc.revision == revision and svc._sim.particles[index].x == position
    with pytest.raises(SpaceflightError) as refused:
        svc.transfer_windows(TransferWindowRequest(**{**SURVEY, "destinationBodyId": "body-sun"}))
    assert refused.value.code == "window_unavailable" and refused.value.status == 422 and "Sun" in refused.value.detail


def test_another_spacecraft_in_the_same_orbit_does_not_slow_the_design():
    """A neighbour a few metres to kilometres away passes twice per revolution; flying it along would take a step of milliseconds each time."""
    svc, craft_id, mission_id = ready()
    alone = svc.plan_mission(mission_id, MissionPlanRequest(**WINDOW)).plan
    first = svc._particle(craft_id)
    x, v = (first.x, first.y, first.z), (first.vx, first.vy, first.vz)
    svc.add_spacecraft(SpacecraftCreate(name="Neighbour", dryMassKg=4000.0, state={
        "positionM": dict(zip("xyz", (x[0] + 12.0, x[1], x[2]))), "velocityMPerS": dict(zip("xyz", (v[0], v[1], v[2] + 40.0)))}))
    before = [(p.x, p.vx) for p in svc._sim.particles]
    again = svc.plan_mission(mission_id, MissionPlanRequest(**WINDOW))
    assert again.status == "planned" and again.plan["totals"]["deltaVMPerS"] == pytest.approx(alone["totals"]["deltaVMPerS"], abs=0.5)
    assert [(p.x, p.vx) for p in svc._sim.particles] == before and svc._sim.N == 5  # the universe itself keeps both


@pytest.mark.parametrize("origin, destination", [("ganymede", "callisto"), ("callisto", "ganymede"), ("europa", "ganymede"), ("titan", "rhea")])
def test_every_recommended_window_between_moons_can_be_flown(origin, destination):
    """What the survey recommends the planner must be able to design. Among moons the spheres of influence are a sizeable part of the way: this
    failed for seven of twenty-four windows while a stage of the shooting measured its flights at different times."""
    from backend.presets.loader import load_preset

    preset = load_preset("solar-system-moons-j2000")
    svc = SimulationService()
    svc.load_bodies(preset.bodies, history_mode=preset.history_mode, sample_interval_s=preset.sample_interval_s)
    o, d = f"body-{origin}", f"body-{destination}"
    windows = svc.transfer_windows(TransferWindowRequest(originBodyId=o, destinationBodyId=d, parkingAltitudeM=200e3, periapsisAltitudeM=300e3)).opportunities
    assert len(windows) >= 2
    for w in windows[:3]:
        craft, _ = svc.add_spacecraft(SpacecraftCreate(name="Probe", dryMassKg=2000.0, propellantKg=20000.0, ispS=450.0, orbit={
            "centralBodyId": o, "periapsisAltitudeM": 200e3, **w["parkingPlane"]}))
        mission = svc.create_mission(MissionCreate(name="m", spacecraftId=craft.id, destinationBodyId=d, objective={"periapsisAltitudeM": 300e3}))
        out = svc.plan_mission(mission.id, MissionPlanRequest(departureS=w["departureS"], arrivalS=w["arrivalS"]))
        assert out.status == "planned", (w["departureS"], out.reasons)
        assert out.plan["totals"]["deltaVMPerS"] == pytest.approx(w["totalDeltaVMPerS"], rel=0.12)
        svc.delete_mission(mission.id)
        svc.delete_body(craft.id)
