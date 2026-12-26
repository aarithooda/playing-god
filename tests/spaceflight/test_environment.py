"""Flattened planets and air (environment.py): the formulas against theory, what they do to an orbit in the live engine, that nothing else feels them,
and that the search for contacts knows how much they can do.

Expected numbers are first-order perturbation theory (Vallado, Fundamentals of Astrodynamics, chapter 9) written out here, figures everybody can look
up (the five degrees a day of the ISS, the sun-synchronous orbit, the tilt of the planets), or the potential itself.
"""
import math
import random

import pytest

from backend.chunking import ClosedOrbits, Accelerations, chunk_limit
from backend.models import BodyUpdate
from backend.presets.loader import load_preset
from backend.simulation import STOP_ON_CONTACT_CONFIG, SimulationService
from backend.spaceflight import environment, orbits
from backend.spaceflight.engine import SpaceflightError
from backend.spaceflight.environment import AREA_M2, DRAG_COEFFICIENT, Bounds, Forces, Surroundings
from backend.spaceflight.requests import (ForcesUpdate, MissionCreate, MissionObjective, MissionPlanRequest, OrbitChangeRequest, SpacecraftUpdate)
from tests.spaceflight.helpers import G, add_craft, body, craft_of

DAY = 86400.0
EARTH = environment.table()["earth"]
MU, R = EARTH.gm, EARTH.equatorial_radius_m


def lone_planet(key="earth", **forces) -> SimulationService:
    """A universe with one real planet, at rest."""
    figure = environment.table()[key]
    svc = SimulationService(collision_config=STOP_ON_CONTACT_CONFIG)
    svc.add_body(body(figure.name, figure.gm / G, figure.mean_radius_m, kind="planet", assetKey=key))
    if forces:
        svc.set_flight_forces(ForcesUpdate(**forces))
    return svc


def earth_and_moon() -> SimulationService:
    return preset("earth-moon-j2000")


def preset(name) -> SimulationService:
    svc, loaded = SimulationService(STOP_ON_CONTACT_CONFIG), load_preset(name)
    svc.load_bodies(loaded.bodies, history_mode="grid", sample_interval_s=loaded.sample_interval_s)
    return svc


def planet_id(svc) -> str:
    return svc.snapshot().bodies[0].id


def orbit(svc, craft):
    return craft_of(svc.snapshot(), craft.id).spacecraft.orbit


def about(state, craft):
    """(position, velocity) of a spacecraft from the first body of the universe."""
    body, probe = state.bodies[0], craft_of(state, craft.id)
    return tuple(tuple(getattr(getattr(probe, q), k) - getattr(getattr(body, q), k) for k in "xyz") for q in ("positionM", "velocityMPerS"))


def turned(after: float, before: float) -> float:
    return (after - before + 180.0) % 360.0 - 180.0


# ------------------------------------------------------------------------------------------------ the table
def test_the_axes_are_tilted_against_the_orbits_as_they_are_known_to_be():
    """The poles come from one table, the orbits from the states of another source: between them lies the obliquity (NASA fact sheets)."""
    bodies = {b.id: b for b in load_preset("solar-system-j2000").bodies}
    sun = bodies["body-sun"]
    for key, tilt in dict(mercury=0.034, venus=2.64, earth=23.44, mars=25.19, jupiter=3.13, saturn=26.73, uranus=82.23, neptune=28.32).items():
        b = bodies[f"body-{key}"]
        r, v = orbits.sub(b.positionM, sun.positionM), orbits.sub(b.velocityMPerS, sun.velocityMPerS)
        normal = orbits.unit(orbits.cross(r, v))
        assert math.degrees(math.acos(orbits.dot(normal, environment.table()[key].pole))) == pytest.approx(tilt, abs=0.12), key


def test_the_equator_of_the_earth_counts_nodes_from_the_vernal_equinox():
    x, y, z = EARTH.equator()
    assert x == pytest.approx((1.0, 0.0, 0.0), abs=1e-12)
    assert z == pytest.approx((0.0, math.sin(math.radians(23.4392911)), math.cos(math.radians(23.4392911))), abs=1e-8)
    assert orbits.cross(x, y) == pytest.approx(z, abs=1e-12)


def test_only_the_real_planet_has_a_shape():
    assert environment.figure_of("earth", MU, EARTH.mean_radius_m) is EARTH
    assert environment.figure_of("earth", 1.0123 * MU, EARTH.mean_radius_m) is EARTH  # with the mass of the Moon: the Earth-Moon barycentre of a preset
    for key, gm, radius in (("earth", 1.05 * MU, EARTH.mean_radius_m), ("earth", MU, 1.05 * EARTH.mean_radius_m), (None, MU, EARTH.mean_radius_m),
                            ("moon", 4.9028e12, 1737.4e3), ("sun", 1.327e20, 6.957e8)):
        assert environment.figure_of(key, gm, radius) is None


def test_the_density_is_that_of_the_standard_atmosphere():
    air = EARTH.air
    for km, density in ((0.0, 1.225), (100.0, 5.6044e-7), (400.0, 2.8028e-12), (999.9, 3.5611e-15)):
        assert air.density(1e3 * km) == pytest.approx(density, rel=1e-3)
    assert air.density(1.0e6) == 0.0 and air.density(-5.0) == pytest.approx(1.225)
    heights = [1e3 * k for k in range(0, 1000, 3)]
    assert all(air.density(a) > air.density(b) for a, b in zip(heights, heights[1:]))


# ------------------------------------------------------------------------------------------------ the formulas
@pytest.mark.parametrize("key", ["earth", "saturn", "uranus"])
def test_flattening_is_the_slope_of_its_potential(key):
    """U = -(GM / r) (1 - J2 (R / r)^2 (3 s^2 - 1) / 2): differentiated numerically, about an axis that points anywhere."""
    f, rnd = environment.table()[key], random.Random(1)

    def potential(r):
        d = orbits.norm(r)
        s = orbits.dot(r, f.pole) / d
        return f.gm / d * f.j2 * (f.equatorial_radius_m / d) ** 2 * 0.5 * (3.0 * s * s - 1.0)

    for _ in range(40):
        r = tuple(rnd.gauss(0.0, 1.0) for _ in range(3))
        r = orbits.scale(orbits.unit(r), rnd.uniform(1.0, 5.0) * f.equatorial_radius_m)
        h = 1e-4 * f.equatorial_radius_m
        slope = tuple((potential(tuple(x - h * (i == k) for i, x in enumerate(r))) - potential(tuple(x + h * (i == k) for i, x in enumerate(r)))) / (2 * h)
                      for k in range(3))
        assert environment.flattening(f, r) == pytest.approx(slope, rel=1e-5, abs=1e-7 * orbits.norm(slope))


def test_the_air_turns_with_the_planet():
    """A satellite over the equator, moving east, meets air that comes 0.5 km/s slower; one moving west, faster."""
    x, y, _ = EARTH.equator()
    r, v = orbits.scale(x, R + 400e3), orbits.scale(y, 7.67e3)
    wind = 2.0 * math.pi / (23.9345 * 3600.0) * (R + 400e3)
    assert orbits.norm(environment.through_air(EARTH, r, v)) == pytest.approx(7.67e3 - wind, rel=1e-9)
    assert orbits.norm(environment.through_air(EARTH, r, orbits.scale(v, -1.0))) == pytest.approx(7.67e3 + wind, rel=1e-9)
    assert orbits.dot(environment.drag(EARTH, r, v, EARTH.mean_radius_m, 0.01), v) < 0.0


# ------------------------------------------------------------------------------------------------ what they do to an orbit
@pytest.mark.parametrize("inclination, altitude, expected", [
    (51.64, 420e3, -4.95),  # the ISS: about five degrees west a day
    (98.2, 712e3, 0.9856),  # Landsat, 705 km above the equator, sun-synchronous: as fast as the Earth goes round the Sun
    (90.0, 800e3, 0.0)])
def test_the_node_turns_as_theory_and_real_satellites_say(inclination, altitude, expected):
    svc = lone_planet(oblateness=True)
    craft = add_craft(svc, planet_id(svc), altitude, inclinationDeg=inclination, raanDeg=40.0, anglesFrom="equator")
    before = orbit(svc, craft)
    a = before.semiMajorAxisM
    assert before.equatorInclinationDeg == pytest.approx(inclination, abs=1e-9) and before.equatorRaanDeg == pytest.approx(40.0, abs=1e-9)
    time = round(3.0 * DAY / before.periodS) * before.periodS
    svc.step(time)
    rate = turned(orbit(svc, craft).equatorRaanDeg, 40.0) / (time / DAY)
    theory = math.degrees(-1.5 * math.sqrt(MU / a ** 3) * EARTH.j2 * (R / a) ** 2 * math.cos(math.radians(inclination))) * DAY
    assert rate == pytest.approx(theory, rel=0.01, abs=0.002)
    assert rate == pytest.approx(expected, rel=0.02, abs=0.002)
    assert before.nodeDriftDegPerDay == pytest.approx(theory, abs=1e-9)  # what the inspector says


@pytest.mark.parametrize("inclination", [28.5, 63.435, 80.0])
def test_the_perigee_turns_and_stands_still_at_the_critical_inclination(inclination):
    svc = lone_planet(oblateness=True)
    craft = add_craft(svc, planet_id(svc), 600e3, eccentricity=0.5, inclinationDeg=inclination, argPeriapsisDeg=270.0, anglesFrom="equator")
    a, e = (EARTH.mean_radius_m + 600e3) / 0.5, 0.5

    def perigee():
        state = svc.snapshot()
        earth, probe = state.bodies[0], craft_of(state, craft.id)
        r = [getattr(probe.positionM, k) - getattr(earth.positionM, k) for k in "xyz"]
        v = [getattr(probe.velocityMPerS, k) - getattr(earth.velocityMPerS, k) for k in "xyz"]
        axes = EARTH.equator()
        r, v = (tuple(orbits.dot(w, axis) for axis in axes) for w in (r, v))
        return math.degrees(orbits.state_to_elements(r, v, MU).argp)

    period = orbits.orbital_period(MU, a)
    first, said = perigee(), orbit(svc, craft).periapsisDriftDegPerDay
    svc.step(40 * period)
    p = a * (1.0 - e * e)
    theory = math.degrees(0.75 * math.sqrt(MU / a ** 3) * EARTH.j2 * (R / p) ** 2 * (5.0 * math.cos(math.radians(inclination)) ** 2 - 1.0)) * 40 * period
    assert turned(perigee(), first) == pytest.approx(theory, rel=0.02, abs=0.05)
    assert said * 40 * period / DAY == pytest.approx(theory, rel=1e-6, abs=1e-6)
    svc.set_flight_forces(ForcesUpdate(oblateness=False))
    assert orbit(svc, craft).periapsisDriftDegPerDay is None and orbit(svc, craft).equatorInclinationDeg is not None


def test_energy_with_the_potential_of_the_bulge_is_kept():
    svc = lone_planet("saturn", oblateness=True)
    f = environment.table()["saturn"]
    craft = add_craft(svc, planet_id(svc), 5.0e6, eccentricity=0.3, inclinationDeg=50.0, anglesFrom="equator")

    def energy():
        state = svc.snapshot()
        planet, probe = state.bodies[0], craft_of(state, craft.id)
        r = [getattr(probe.positionM, k) - getattr(planet.positionM, k) for k in "xyz"]
        v = [getattr(probe.velocityMPerS, k) - getattr(planet.velocityMPerS, k) for k in "xyz"]
        d = orbits.norm(r)
        s = orbits.dot(r, f.pole) / d
        point = 0.5 * orbits.dot(v, v) - f.gm / d
        return point, point + f.gm / d * f.j2 * (f.equatorial_radius_m / d) ** 2 * 0.5 * (3.0 * s * s - 1.0)

    start, points = energy(), []
    for _ in range(12):
        svc.step(7000.0)
        points.append(energy())
    assert all(e == pytest.approx(start[1], rel=1e-10) for _, e in points)
    assert max(abs(p / start[0] - 1.0) for p, _ in points) > 1e-3  # that of a point alone is not


def test_drag_lowers_a_circle_as_fast_as_theory_says():
    """da per revolution = -2 pi (Cd A / m) rho a^2, less what the air turns along (over the poles: nothing to first order)."""
    svc = lone_planet(drag=True)
    craft = add_craft(svc, planet_id(svc), 300e3, inclinationDeg=90.0, anglesFrom="equator", dry=900.0, propellant=100.0)
    before = craft_of(svc.snapshot(), craft.id).spacecraft
    a = before.orbit.semiMajorAxisM
    revolution = 2.0 * math.pi * (DRAG_COEFFICIENT * AREA_M2 / 1000.0) * EARTH.air.density(300e3) * a * a
    assert before.air.sizeLostPerRevolutionM == pytest.approx(revolution, rel=0.01)
    svc.step(10 * before.orbit.periodS)
    lost = a - orbit(svc, craft).semiMajorAxisM
    height = 1e5 / math.log(EARTH.air.density(250e3) / EARTH.air.density(350e3))
    assert lost == pytest.approx(10 * revolution * (1.0 + 5 * revolution / height), rel=0.01)


def test_a_satellite_as_low_as_the_station_sinks_some_kilometres_a_month():
    """The ISS (420 t, some 1,600 m^2 with its panels) loses about 2 km a month between its boosts, in a quiet year less, in an active one more."""
    svc = lone_planet(drag=True)
    craft = add_craft(svc, planet_id(svc), 415e3, inclinationDeg=51.64, anglesFrom="equator", dry=420.0e3, propellant=0.0, thrust=0.0, isp=0.0)
    svc.update_spacecraft(craft.id, SpacecraftUpdate(dragAreaM2=1600.0))
    a = orbit(svc, craft).semiMajorAxisM
    svc.step(3.0 * DAY)
    assert 0.7e3 < (a - orbit(svc, craft).semiMajorAxisM) * 10.0 < 6e3


def test_what_comes_down_is_slowed_by_the_air_and_stops_at_the_ground():
    svc = lone_planet(oblateness=True, drag=True)
    craft = add_craft(svc, planet_id(svc), 130e3, dry=900.0, propellant=100.0)
    for _ in range(60):
        if svc.step(3600.0).halt is not None:
            break
    state = svc.snapshot()
    assert state.halt is not None and craft.id in state.halt.bodyIds
    assert 60.0 < state.halt.relativeSpeedMPerS < 700.0  # it falls at the terminal speed; the ground moves along with half a kilometre a second at most
    assert craft_of(state, craft.id).spacecraft.orbit.altitudeM == pytest.approx(5.0, abs=2.0)
    air = craft_of(state, craft.id).spacecraft.air
    assert air.densityKgPerM3 == pytest.approx(1.225, rel=0.01) and air.sizeLostPerRevolutionM is None  # there is no next revolution


@pytest.mark.parametrize("area", [10.0, 1.0e4])
def test_even_a_sail_comes_down_without_holding_up_the_simulation(area):
    """100 kg behind 10,000 m^2 would float down at a metre a second in millions of steps. Nothing falls slower than 98 m/s here (STOPPING), and only
    what has lost its orbital speed already meets that limit."""
    svc = lone_planet(drag=True)
    craft = add_craft(svc, planet_id(svc), 130e3, inclinationDeg=90.0, anglesFrom="equator", dry=100.0, propellant=0.0, thrust=0.0, isp=0.0)
    svc.update_spacecraft(craft.id, SpacecraftUpdate(dragAreaM2=area))
    limited, state = 0.0, svc.snapshot()
    while state.halt is None and state.simulationTimeS < 2.0 * DAY:
        svc.step(20.0 if state.simulationTimeS > 0.0 and height < 120e3 else 1000.0)
        state = svc.snapshot()
        r, v = about(state, craft)
        height, through = orbits.norm(r) - EARTH.mean_radius_m, orbits.norm(environment.through_air(EARTH, r, v))
        if craft_of(state, craft.id).spacecraft.air.dragMPerS2 > 0.999 * environment.STOPPING * through:
            limited = max(limited, through)
    assert state.halt is not None and svc._sim.steps_done < 20_000
    assert -orbits.dot(v, orbits.unit(r)) == pytest.approx(9.8 / environment.STOPPING, rel=0.05)
    assert 0.0 < limited < 1.1e3


@pytest.mark.parametrize("dt", [10.0, 50.0, 200.0, 1000.0])
def test_the_moment_it_touches_the_ground_does_not_depend_on_the_steps(dt):
    """The engine goes back from the first overlap to the touch, through the air it came through."""
    svc = lone_planet(oblateness=True, drag=True)
    earth = planet_id(svc)
    falling = add_craft(svc, earth, 130e3, name="Falling", inclinationDeg=30.0, dry=100.0, propellant=0.0, thrust=0.0, isp=0.0)
    svc.update_spacecraft(falling.id, SpacecraftUpdate(dragAreaM2=1.0e4))
    other = add_craft(svc, earth, 900e3, name="Other", inclinationDeg=80.0)
    while (halt := svc.step(dt).halt) is None:
        assert svc.snapshot().simulationTimeS < 2000.0
    r, v = about(svc.snapshot(), falling)
    assert halt.refined and orbits.norm(r) - EARTH.mean_radius_m == pytest.approx(5.0, abs=0.01)
    # the other satellite is where it would be if nothing had happened
    alone = lone_planet(oblateness=True, drag=True)
    same = add_craft(alone, planet_id(alone), 900e3, name="Other", inclinationDeg=80.0)
    alone.step(halt.simulationTimeS)
    (r1, v1), (r2, v2) = about(svc.snapshot(), other), about(alone.snapshot(), same)
    assert math.dist(r1, r2) < 0.05 and math.dist(v1, v2) < 1e-4


# ------------------------------------------------------------------------------------------------ and to nothing else
def test_without_a_spacecraft_nothing_changes_to_the_last_bit():
    def moved(forces):
        svc = preset("solar-system-moons-j2000")
        if forces:
            svc.set_flight_forces(ForcesUpdate(oblateness=True, drag=True))
        svc.step(20.0 * DAY)
        return [(b.id, b.positionM, b.velocityMPerS) for b in svc.snapshot().bodies]

    assert moved(True) == moved(False)


def test_the_bodies_do_not_feel_the_forces_on_a_spacecraft():
    def moon(forces):
        svc = earth_and_moon()
        add_craft(svc, "body-earth", 400e3)
        if forces:
            svc.set_flight_forces(ForcesUpdate(oblateness=True, drag=True))
        svc.step(5.0 * DAY)
        b = next(b for b in svc.snapshot().bodies if b.id == "body-moon")
        return b.positionM.x, b.positionM.y, b.positionM.z

    assert math.dist(moon(True), moon(False)) < 1e-3  # the integrator's steps differ, the forces on the Moon do not


def test_an_edited_planet_is_a_point_again():
    svc = lone_planet(oblateness=True, drag=True)
    earth = planet_id(svc)
    craft = add_craft(svc, earth, 400e3)
    assert svc.flight_forces().flattenedBodyIds == [earth] == svc.flight_forces().airBodyIds
    svc.update_body(earth, BodyUpdate(massKg=2.0 * MU / G))
    assert svc.flight_forces().flattenedBodyIds == []
    assert craft_of(svc.snapshot(), craft.id).spacecraft.air is None and orbit(svc, craft).equatorInclinationDeg is None


def test_angles_from_an_equator_nobody_knows_are_refused():
    svc = earth_and_moon()
    with pytest.raises(SpaceflightError, match="equator of this body is not known"):
        add_craft(svc, "body-moon", 100e3, inclinationDeg=90.0, anglesFrom="equator")


# ------------------------------------------------------------------------------------------------ state
def test_the_choice_is_part_of_the_state_and_outdates_plans():
    svc = earth_and_moon()
    assert svc.snapshot().spaceflight is None
    craft = add_craft(svc, "body-earth", 300e3, dry=3000.0, propellant=40000.0, thrust=2.0e5, isp=450.0, matchPlaneOfBodyId="body-moon")
    mission = svc.create_mission(MissionCreate(name="Moon", spacecraftId=craft.id, destinationBodyId="body-moon",
                                               objective=MissionObjective(periapsisAltitudeM=100e3)))
    svc.plan_mission(mission.id, MissionPlanRequest())
    out = svc.set_flight_forces(ForcesUpdate(oblateness=True))
    assert (out.oblateness, out.drag) == (True, False)
    flight = svc.snapshot().spaceflight
    assert flight.missions[0].planStale and flight.forces.oblateness and not flight.forces.drag
    svc.set_flight_forces(ForcesUpdate(oblateness=False))
    assert svc.snapshot().spaceflight.forces is None


# ------------------------------------------------------------------------------------------------ missions
@pytest.mark.parametrize("burn_mode", ["impulsive", "finite"])
def test_a_flight_to_the_moon_planned_with_them_arrives_as_planned(burn_mode):
    svc = earth_and_moon()
    craft = add_craft(svc, "body-earth", 300e3, dry=3000.0, propellant=40000.0, thrust=2.0e5, isp=450.0, matchPlaneOfBodyId="body-moon")
    svc.set_flight_forces(ForcesUpdate(oblateness=True, drag=True))
    mission = svc.create_mission(MissionCreate(name="Moon", spacecraftId=craft.id, destinationBodyId="body-moon",
                                               objective=MissionObjective(periapsisAltitudeM=100e3, toleranceM=2e3)))
    planned = svc.plan_mission(mission.id, MissionPlanRequest(burnMode=burn_mode))
    svc.commit_mission(mission.id)
    svc.step(planned.plan["arrival"]["epochS"] + 10.0 - svc.snapshot().simulationTimeS)
    for _ in range(6):
        svc.step(2.0 * 3600.0)
        done = svc.snapshot().spaceflight.missions[0]
        if done.status != "in_progress":
            break
    assert done.status == "completed", done.reasons
    assert all(row["positionDifferenceM"] < 50.0 for row in done.agreement)


def test_a_plan_made_without_them_misses_when_they_are_switched_on():
    """The forces are not decoration: flown as if the Earth were a point, the same burns pass the Moon at another height."""
    svc = earth_and_moon()
    craft = add_craft(svc, "body-earth", 300e3, dry=3000.0, propellant=40000.0, thrust=2.0e5, isp=450.0, matchPlaneOfBodyId="body-moon")
    mission = svc.create_mission(MissionCreate(name="Moon", spacecraftId=craft.id, destinationBodyId="body-moon",
                                               objective=MissionObjective(periapsisAltitudeM=100e3, toleranceM=2e3)))
    planned = svc.plan_mission(mission.id, MissionPlanRequest())
    svc.commit_mission(mission.id)
    svc.set_flight_forces(ForcesUpdate(oblateness=True))
    svc.step(planned.plan["arrival"]["epochS"] + 10.0 - svc.snapshot().simulationTimeS)
    assert max(row["positionDifferenceM"] for row in svc.snapshot().spaceflight.missions[0].agreement) > 1e4


def test_an_orbit_change_ends_where_it_says():
    svc = lone_planet(oblateness=True, drag=True)
    craft = add_craft(svc, planet_id(svc), 300e3, inclinationDeg=30.0, dry=1000.0, propellant=3000.0)
    found = svc.change_orbit(craft.id, OrbitChangeRequest(goal="orbit", altitudeM=600e3, apoapsisAltitudeM=900e3, execute=True))
    svc.step(found.durationS + 1.0)
    now = orbit(svc, craft)
    assert now.periapsisAltitudeM == pytest.approx(found.after.periapsisAltitudeM, abs=300.0)
    assert now.apoapsisAltitudeM == pytest.approx(found.after.apoapsisAltitudeM, abs=300.0)


# ------------------------------------------------------------------------------------------------ the search for contacts
def flown_shell(figure, orbit_, revolutions):
    """(lowest, highest) distance of an orbit about a flattened planet, integrated here."""
    r, v = orbits.elements_to_state(orbit_, figure.gm)

    def rate(r, v):
        d = orbits.norm(r)
        return v, orbits.add(orbits.scale(r, -figure.gm / d ** 3), environment.flattening(figure, r))

    low = high = orbits.norm(r)
    t, end = 0.0, revolutions * orbits.orbital_period(figure.gm, orbit_.a)
    while t < end:
        h = 0.03 * math.sqrt(orbits.norm(r) ** 3 / figure.gm)
        k1 = rate(r, v)
        k2 = rate(orbits.add(r, orbits.scale(k1[0], h / 2)), orbits.add(v, orbits.scale(k1[1], h / 2)))
        k3 = rate(orbits.add(r, orbits.scale(k2[0], h / 2)), orbits.add(v, orbits.scale(k2[1], h / 2)))
        k4 = rate(orbits.add(r, orbits.scale(k3[0], h)), orbits.add(v, orbits.scale(k3[1], h)))
        r, v = (orbits.add(x, orbits.scale(orbits.add(orbits.add(a, orbits.scale(b, 2.0)), orbits.add(orbits.scale(c, 2.0), d)), h / 6.0))
                for x, a, b, c, d in ((r, k1[0], k2[0], k3[0], k4[0]), (v, k1[1], k2[1], k3[1], k4[1])))
        t += h
        low, high = min(low, orbits.norm(r)), max(high, orbits.norm(r))
    return low, high


def test_the_shell_of_an_orbit_is_widened_by_more_than_flattening_moves_it():
    """... and not by ten times more, or it would be of no use."""
    rnd, most = random.Random(5), [0.0, 0.0]
    for _ in range(60):
        figure = environment.table()[rnd.choice(["earth", "saturn"])]
        e, periapsis = rnd.choice([0.0, 0.01, 0.1, 0.4, 0.7]), rnd.choice([1.03, 1.2, 2.0]) * figure.equatorial_radius_m
        el = orbits.Elements(periapsis / (1.0 - e), e, math.acos(rnd.uniform(-1, 1)), rnd.uniform(0, 6.28), rnd.uniform(0, 6.28), rnd.uniform(0, 6.28))
        bounds = Bounds(Surroundings(Forces(oblateness=True), {"p": figure}, {"c": 1.0}), ["p", "c"], [])
        below, above = bounds.shell(1, 0, el.periapsis, el.apoapsis)
        low, high = flown_shell(figure, el, 6)
        assert below < low and high < above
        most = [max(most[0], (el.periapsis - low) / (el.periapsis - below)), max(most[1], (high - el.apoapsis) / (above - el.apoapsis))]
    assert min(most) > 0.25


def test_the_bounds_are_never_below_the_forces():
    rnd = random.Random(7)
    earth = (MU / G, EARTH.mean_radius_m, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    for _ in range(300):
        direction = orbits.unit(tuple(rnd.gauss(0.0, 1.0) for _ in range(3)))
        r = orbits.scale(direction, EARTH.mean_radius_m + rnd.uniform(1e3, 9e5))
        v = orbits.scale(orbits.unit(tuple(rnd.gauss(0.0, 1.0) for _ in range(3))), math.sqrt(2.0 * MU / orbits.norm(r)))
        bounds = Bounds(Surroundings(Forces(True, True), {"p": EARTH}, {"c": 22.0}), ["p", "c"], [earth, (1000.0, 5.0, r, v)])
        pull, brake = orbits.norm(environment.flattening(EARTH, r)), orbits.norm(environment.drag(EARTH, r, v, EARTH.mean_radius_m, 0.022))
        assert bounds.flattened(1, 0, orbits.norm(r)) >= pull and bounds.braked(1, 0, orbits.norm(r)) >= brake
        assert bounds.now(1) == pytest.approx(pull + brake)
        assert bounds.flattened(0, 1, 1.0) == bounds.braked(0, 1, 1.0) == bounds.now(0) == 0.0


def low_orbit(altitude, forces, area=22.0):
    """What the search for contacts says about a spacecraft in a circle at this altitude. (the limit, the time its orbit is sure to hold)"""
    a = EARTH.mean_radius_m + altitude
    bodies = [(MU / G, EARTH.mean_radius_m, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)), (1000.0, 5.0, (a, 0.0, 0.0), (0.0, math.sqrt(MU / a), 0.0))]
    beyond = Bounds(Surroundings(forces, {"p": EARTH}, {"c": area}), ["p", "c"], bodies) if forces else None
    closed = ClosedOrbits(bodies, Accelerations(bodies, G), [0.0, 0.0], G, {0, 1}, beyond)
    return chunk_limit(bodies, G, 1e-3, frozenset({0, 1}), beyond), closed.clear(0, 1, EARTH.mean_radius_m + 5.0)


def test_the_limit_follows_from_how_fast_the_orbit_can_sink():
    """Drag cannot take away a tenth of the height within the time allowed, whatever the altitude."""
    assert low_orbit(400e3, None)[0] == math.inf and low_orbit(400e3, Forces(oblateness=True))[0] == math.inf  # it moves to and fro, not away
    for altitude in (110e3, 130e3, 160e3, 220e3, 300e3):
        limit, holds = low_orbit(altitude, Forces(True, True))
        lowest = EARTH.mean_radius_m + 0.75 * altitude
        sinking = 2.0 * math.sqrt(lowest ** 3 / MU) * 0.5 * EARTH.air.density(0.75 * altitude) * 0.022 * (MU / lowest)  # da/dt = 2 a^2 v (drag) / mu
        assert 0.0 < holds <= limit < math.inf
        assert sinking * holds < 0.25 * altitude
    assert low_orbit(5e3, Forces(True, True))[1] == 0.0  # the shell reaches the ground: nothing can be promised
