"""A mission past a third body, designed with the gravity of every body and flown by the engine: Earth, Venus, Mercury. What counts is the simulated
state: how closely the spacecraft passed Venus and where it ended is recomputed here from positions and velocities."""
import math

import pytest

from backend.presets.loader import load_preset
from backend.simulation import SimulationService
from backend.spaceflight import gravity_assist, lambert, orbits
from backend.spaceflight.requests import MissionCorrectionRequest, MissionCreate, MissionPlanRequest
from tests.spaceflight.helpers import add_craft, craft_of, rel

DAY, YEAR = 86400.0, 365.25 * 86400.0
R_VENUS_ALTITUDE_TOLERANCE = 2.0e3  # m


def solar_system(preset="solar-system-j2000") -> SimulationService:
    service, data = SimulationService(), load_preset(preset)
    service.step_time_limit_s = 600.0
    service.load_bodies(data.bodies, history_mode=data.history_mode, sample_interval_s=1e9)
    return service


def at_the_window(origin="body-earth", destination="body-mercury", via="body-venus", *, span=1.5 * YEAR, preset="solar-system-j2000", lead_h=6.0, **craft):
    """(service, spacecraft id, the route chosen): a craft in the plane the route needs, `lead_h` hours before it leaves."""
    service = solar_system(preset)
    found = gravity_assist.analyse(service._sim, set(), gravity_assist.RouteRequest(origin, destination, 300e3, 400e3, via_id=via, departure_span_s=span))
    route = found["routes"][0]
    service.step(route["departureS"] - lead_h * 3600.0 - service._sim.t)
    plane = route["parkingPlane"]
    made = add_craft(service, origin, 300e3, inclinationDeg=plane["inclinationDeg"], raanDeg=plane["raanDeg"], isp=450.0, propellant=200000.0, dry=2000.0, **craft)
    return service, made.id, route


def mission(service, craft_id, destination="body-mercury", **objective):
    return service.create_mission(MissionCreate(name="Past Venus", spacecraftId=craft_id, destinationBodyId=destination,
                                                objective={"type": "orbit", "periapsisAltitudeM": 400e3, "toleranceM": 50e3, **objective})).id


def finish(service, mission_id):
    """Fly to the arrival and on until the mission is decided: an orbit is watched for one revolution."""
    now = lambda: next(m for m in service.snapshot().spaceflight.missions if m.id == mission_id)  # noqa: E731
    service.step(now().plan["arrival"]["epochS"] + 10.0 - service._sim.t)
    for _ in range(60):
        if now().status in ("completed", "failed"):
            break
        service.step(600.0)
    return now()


def ask(route, **kwargs) -> MissionPlanRequest:
    return MissionPlanRequest(viaBodyId=route["viaBodyId"], departureS=route["departureS"], flybyS=route["flybyS"], arrivalS=route["arrivalS"], **kwargs)


@pytest.fixture(scope="module")
def flown():
    """The whole journey once: (service, craft id, route, plan as proposed, closest approach to Venus as flown, mission at the end)."""
    service, craft_id, route = at_the_window()
    mission_id = mission(service, craft_id)
    proposed = service.plan_mission(mission_id, ask(route))
    assert proposed.status == "planned", proposed.reasons
    service.commit_mission(mission_id)
    flyby = proposed.plan["flyby"]["epochS"]
    service.step(flyby - 600.0 - service._sim.t)
    closest = (math.inf, None, None)
    for _ in range(120):  # ten seconds at a time through the closest approach
        r, v = rel(service.snapshot(), craft_id, "body-venus")
        closest = min(closest, (orbits.norm(r), r, v))
        service.step(10.0)
    return service, craft_id, route, proposed.plan, closest, finish(service, mission_id)


def test_the_plan_says_what_happens_at_the_flyby(flown):
    _, _, route, plan, _, _ = flown
    assert plan["kind"] == "assist"
    assert [n["role"] for n in plan["nodes"]] == ["departure", "assist", "trim", "insertion"]
    assert plan["flyby"]["bodyId"] == "body-venus"
    assert plan["departure"]["epochS"] < plan["flyby"]["epochS"] < plan["arrival"]["epochS"]
    # The gravity of every body changes the survey's two-body numbers a little, not much.
    assert plan["departure"]["deltaVMPerS"] == pytest.approx(route["departureDeltaVMPerS"], rel=0.02)
    assert plan["flyby"]["altitudeM"] == pytest.approx(route["flyby"]["altitudeM"], rel=0.15)
    assert plan["flyby"]["turnAngleDeg"] == pytest.approx(route["flyby"]["turnAngleDeg"], rel=0.05)
    assert abs(plan["arrival"]["epochS"] - route["arrivalS"]) < 5 * DAY


def test_it_passes_venus_where_the_plan_says(flown):
    service, _, _, plan, (distance, r, v), _ = flown
    radius = next(b.radiusM for b in service.snapshot().bodies if b.id == "body-venus")
    mass = next(b.massKg for b in service.snapshot().bodies if b.id == "body-venus")
    el = orbits.state_to_elements(r, v, service._sim.G * mass)
    assert el.e > 1.0
    assert el.periapsis - radius == pytest.approx(plan["flyby"]["altitudeM"], abs=R_VENUS_ALTITUDE_TOLERANCE)
    assert distance - radius == pytest.approx(plan["flyby"]["altitudeM"], abs=R_VENUS_ALTITUDE_TOLERANCE)
    assert math.degrees(2.0 * math.asin(1.0 / el.e)) == pytest.approx(plan["flyby"]["turnAngleDeg"], abs=0.05)


def test_it_ends_in_the_orbit_asked_for_without_any_correction(flown):
    service, craft_id, _, _, _, result = flown
    assert result.status == "completed", result.reasons
    mercury = next(b for b in service.snapshot().bodies if b.id == "body-mercury")
    r, v = rel(service.snapshot(), craft_id, "body-mercury")
    el = orbits.state_to_elements(r, v, service._sim.G * (mercury.massKg + craft_of(service.snapshot(), craft_id).massKg))
    assert el.e < 1.0
    for apsis in (el.periapsis, el.apoapsis):
        assert apsis - mercury.radiusM == pytest.approx(400e3, abs=50e3)


def test_plan_and_flight_are_compared_at_the_flyby_too(flown):
    *_, result = flown
    assert [a["role"] for a in result.agreement] == ["departure", "assist", "trim", "insertion"]
    assert result.agreement[1]["ok"]


def test_the_trajectory_carries_the_flyby_body(flown):
    service, craft_id, _, plan, _, result = flown
    path = service.mission_trajectory(result.id)
    assert len(path.viaM) == len(path.timesS)
    k = min(range(len(path.timesS)), key=lambda i: abs(path.timesS[i] - plan["flyby"]["epochS"]))
    assert math.dist(path.spacecraftM[k], path.viaM[k]) == pytest.approx(plan["flyby"]["periapsisRadiusM"], rel=0.01)
    assert math.dist(path.viaM[k], path.primaryM[k]) == pytest.approx(1.082e11, rel=0.01)  # Venus is 0.72 AU from the Sun


@pytest.mark.parametrize("preset", ["solar-system-j2000", "solar-system-moons-j2000"])
def test_pushed_off_course_before_venus_it_is_corrected_and_still_arrives(preset):
    """A metre per second after the departure is a miss of 10,000 km at Venus, and one of tens of millions at Mercury."""
    service, craft_id, route = at_the_window(preset=preset)
    mission_id = mission(service, craft_id, type="flyby", toleranceM=100e3)
    plan = service.plan_mission(mission_id, ask(route)).plan
    service.commit_mission(mission_id)
    service.step(plan["departure"]["cutoffS"] + 5 * DAY - service._sim.t)
    p = service._particles_by_id()[craft_id]
    p.vx += 1.0
    before = service.correct_mission(mission_id, MissionCorrectionRequest(execute=False))
    assert before.needed and before.missDistanceM > 5.0e6
    done = service.correct_mission(mission_id, MissionCorrectionRequest(execute=True))
    assert done.scheduled and done.deltaVMPerS < 5.0
    assert [n.role for n in service.snapshot().spaceflight.maneuvers if n.status == "planned"] == ["correction", "assist", "trim", "observation"]
    result = finish(service, mission_id)
    assert result.status == "completed", result.reasons


def test_the_plan_aims_for_the_altitude_asked_for_not_only_for_within_the_tolerance():
    """The route of November 2005, planned a day ahead. The flight that becomes the plan stops at other times than the ones that aimed; the flyby magnified
    that round-off to 10 km, inside the mission's tolerance and still not what was asked for. The plan trims its own course now."""
    service, craft_id, route = at_the_window(span=6.0 * YEAR, lead_h=24.0)
    assert 2100 * DAY < route["departureS"] < 2200 * DAY
    plan = service.plan_mission(mission(service, craft_id), ask(route)).plan
    assert plan["arrival"]["periapsisAltitudeM"] == pytest.approx(400e3, abs=1.5e3)


def test_without_dates_the_cheapest_route_past_the_body_is_taken():
    service, craft_id, route = at_the_window(span=1.2 * YEAR)
    mission_id = mission(service, craft_id)
    planned = service.plan_mission(mission_id, MissionPlanRequest(viaBodyId="body-venus"))
    assert planned.status == "planned", planned.reasons
    assert planned.plan["flyby"]["bodyId"] == "body-venus"


@pytest.mark.parametrize("fields, text", [
    (dict(viaBodyId="body-mercury"), "one end of the journey"), (dict(viaBodyId="body-sun"), "does not circle"), (dict(viaBodyId="body-gone"), "does not exist")])
def test_a_flyby_that_makes_no_sense_is_not_supported_and_says_why(fields, text):
    service = solar_system()
    craft = add_craft(service, "body-earth", 300e3)
    planned = service.plan_mission(mission(service, craft.id), MissionPlanRequest(**fields))
    assert planned.status == "unsupported" and text in " ".join(planned.reasons)


def test_a_flyby_on_the_way_to_the_moon_is_refused():
    service = solar_system("solar-system-moons-j2000")
    craft = add_craft(service, "body-earth", 300e3)
    planned = service.plan_mission(mission(service, craft.id, "body-moon"), MissionPlanRequest(viaBodyId="body-venus"))
    assert planned.status == "unsupported" and "orbit the same" in " ".join(planned.reasons)


@pytest.mark.parametrize("fields", [dict(flybyS=1.0e7), dict(viaBodyId="body-venus", flybyS=1.0e7), dict(viaBodyId="body-venus", departureS=2.0e7, flybyS=1.0e7),
                                    dict(viaBodyId="body-venus", departureS=1.0e6, flybyS=1.0e7, arrivalS=0.9e7), dict(viaBodyId="body-venus", transferTimeS=1.0e7),
                                    dict(viaBodyId="body-venus", departureS=1.0e6)])
def test_dates_that_contradict_each_other_are_invalid(fields):
    with pytest.raises(ValueError):
        MissionPlanRequest(**fields)


# ---------- the trim after the flyby ----------
def test_steering_puts_a_displaced_flight_back_on_its_arrival_point():
    """Checked by Kepler's equation: from the displaced state, with the burn, the flight meets the planned one at the arrival time."""
    mu = 1.327e20
    r0, v0 = (1.1e11, 2.0e10, 1.0e9), (-8.0e3, 3.4e4, 1.5e3)
    flight = 9.0e6
    there, _ = orbits.propagate_kepler(r0, v0, mu, flight)
    r1, v1 = orbits.add(r0, (3.0e6, -2.0e6, 1.0e6)), orbits.add(v0, (0.4, -0.3, 0.2))
    burn = lambert.steer((r0, v0), (r1, v1), there, flight, mu)
    end, _ = orbits.propagate_kepler(r1, orbits.add(v1, burn), mu, flight)
    adrift, _ = orbits.propagate_kepler(r1, v1, mu, flight)
    assert math.dist(end, there) < 1.0e-4 * math.dist(adrift, there)


def test_a_flight_on_its_course_needs_no_steering():
    r, v = (1.1e11, 2.0e10, 1.0e9), (-8.0e3, 3.4e4, 1.5e3)
    assert orbits.norm(lambert.steer((r, v), (r, v), (-9.0e10, 1.0e11, 0.0), 9.0e6, 1.327e20)) == 0.0


def test_the_trim_takes_back_what_the_flyby_magnified(flown):
    service, _, _, plan, _, result = flown
    trim = next(n for n in service.snapshot().spaceflight.maneuvers if n.role == "trim")
    assert plan["flyby"]["epochS"] < trim.epochS < plan["arrival"]["epochS"]
    assert trim.status == "executed" and 0.0 < trim.deliveredDeltaVMPerS < 0.5
    arrival = next(a for a in result.agreement if a["role"] == "insertion")
    assert arrival["positionDifferenceM"] < 5.0e3 and arrival["ok"]


def test_the_moons_of_all_planets_do_not_spoil_the_arrival():
    """With 21 bodies the clock's resolution at the departure (a millimetre) became 112 km at Mercury, and the mission failed, before there was a trim."""
    service, craft_id, route = at_the_window(preset="solar-system-moons-j2000")
    mission_id = mission(service, craft_id)
    planned = service.plan_mission(mission_id, ask(route))
    assert planned.status == "planned", planned.reasons
    service.commit_mission(mission_id)
    result = finish(service, mission_id)
    assert result.status == "completed", result.reasons


def test_past_jupiter_the_plan_knows_where_its_moons_and_ours_are():
    """Fourteen years to Saturn. With the Moon merged into Earth the plan was 414 km off at the departure; with Jupiter's moons merged into Jupiter,
    100 km beside it, which took more than the trim may do. Flown here to behind the trim, three years with 21 bodies."""
    service, craft_id, route = at_the_window("body-earth", "body-saturn", "body-jupiter", span=YEAR, preset="solar-system-moons-j2000")
    mission_id = mission(service, craft_id, "body-saturn", type="flyby", periapsisAltitudeM=1.0e8, toleranceM=2.0e6)
    planned = service.plan_mission(mission_id, ask(route))
    assert planned.status == "planned", planned.reasons
    assert "Rhea" in " ".join(planned.reasons) and "Jupiter" not in " ".join(planned.reasons)  # what is not followed is said
    service.commit_mission(mission_id)
    trim = next(n for n in service.snapshot().spaceflight.maneuvers if n.role == "trim")
    service.step(trim.epochS + 10.0 - service._sim.t)
    trim = next(n for n in service.snapshot().spaceflight.maneuvers if n.role == "trim")
    assert trim.status == "executed" and trim.failure is None and trim.deliveredDeltaVMPerS < 0.1
    now = next(m for m in service.snapshot().spaceflight.missions if m.id == mission_id)
    apart = {a["role"]: a["positionDifferenceM"] for a in now.agreement}
    assert apart["departure"] < 1.0 and apart["assist"] < 5.0e3 and apart["trim"] < 1.0e5
    # Behind Jupiter it is on its way out to Saturn (9.0 to 10.1 AU), which the departure alone did not reach.
    r, v = rel(service.snapshot(), craft_id, "body-sun")
    el = orbits.state_to_elements(r, v, service._sim.G * 1.98841e30)
    assert el.e >= 1.0 or el.apoapsis > 9.0 * 1.495978707e11


def test_far_off_its_course_a_flight_is_not_trimmed_but_told_to_be_checked():
    service, craft_id, route = at_the_window()
    mission_id = mission(service, craft_id)
    plan = service.plan_mission(mission_id, ask(route)).plan
    service.commit_mission(mission_id)
    trim = next(n for n in service.snapshot().spaceflight.maneuvers if n.role == "trim")
    service.step(plan["flyby"]["epochS"] + 3600.0 - service._sim.t)
    service._particles_by_id()[craft_id].vx += 200.0
    service.step(trim.epochS + 10.0 - service._sim.t)
    trim = next(n for n in service.snapshot().spaceflight.maneuvers if n.role == "trim")
    assert trim.status == "executed" and trim.deliveredDeltaVMPerS == 0.0
    now = next(m for m in service.snapshot().spaceflight.missions if m.id == mission_id)
    assert now.status == "in_progress" and "check the course" in " ".join(now.reasons)
