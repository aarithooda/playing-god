"""Gravity assists against missions that were flown. The only inputs are the published times at which a spacecraft was at three planets. Two arcs between
the planets' simulated positions then say with which velocity it came to the middle one and left it, and from those how closely it must have passed.

Sources (looked up 2026-12-26):
- Mariner 10: launch 1973-11-03 05:45 UT, Venus 1974-02-05 17:01 UT at 5,768 km altitude (science.nasa.gov/mission/mariner-10); Mercury 1974-03-29
  (NASA Historical Data Book SP-4012 vol. III; the hour is not given there, noon is used: six hours change the result by less than 1 %).
- Voyager 1 and 2 at Jupiter and Saturn: times and distances from the centre in planetary radii, 4.89 and 10.11 (nssdc.gsfc.nasa.gov/planetary/voyager-periapse.html);
  348,890 km for Voyager 1 (PDS mission description). Launch dates 1977-09-05 and 1977-08-20 (science.nasa.gov/mission/voyager).

What is left out explains the differences: the arcs are those of two bodies, the real spacecraft corrected their courses, and Jupiter's moons and
oblateness pull too. UTC is taken as TDB (a minute)."""
import math
from datetime import datetime

import pytest

from backend.presets.loader import load_preset
from backend.simulation import SimulationService
from backend.spaceflight import gravity_assist, orbits, windows
from backend.spaceflight.dynamics import build_hierarchy, gravitators

R_JUPITER = 71_400e3  # m, the radius the NSSDC table counts in (4.89 of them are the 349,000 km of the PDS)


def when(*date) -> float:
    """Simulation time of a date (the preset begins at J2000)."""
    return (datetime(*date) - datetime(2000, 1, 1, 12)).total_seconds()


@pytest.fixture(scope="module")
def sky():
    service, preset = SimulationService(), load_preset("solar-system-j2000")
    service.load_bodies(preset.bodies, history_mode=preset.history_mode, sample_interval_s=1e9)
    sim = service._sim
    hierarchy = build_hierarchy(gravitators(sim, set()))
    past = windows.simplified(sim, hierarchy, "body-sun")
    past.integrate(when(1973, 10, 1))  # Newton's equations run backwards as well
    ids = tuple(b.id for b in hierarchy.bodies if b.id != "body-sun")
    return windows.Ephemeris(past, "body-sun", ids, when(1982, 1, 1), 3000), {b.id: sim.G * b.mass_kg for b in hierarchy.bodies}


@pytest.mark.parametrize("name, stops, distance, tolerance", [
    ("Mariner 10", (("earth", (1973, 11, 3, 5, 45)), ("venus", (1974, 2, 5, 17, 1)), ("mercury", (1974, 3, 29, 12))), 6051.8e3 + 5768e3, 0.01),
    ("Voyager 1", (("earth", (1977, 9, 5, 12, 56)), ("jupiter", (1979, 3, 5, 12, 5)), ("saturn", (1980, 11, 12, 23, 46))), 4.89 * R_JUPITER, 0.05),
    ("Voyager 2", (("earth", (1977, 8, 20, 14, 29)), ("jupiter", (1979, 7, 9, 22, 30)), ("saturn", (1981, 8, 26, 3, 25))), 10.11 * R_JUPITER, 0.05),
])
def test_the_dates_of_a_mission_say_how_closely_it_passed(sky, name, stops, distance, tolerance):
    ephemeris, mu = sky
    (a, ta), (f, tf), (b, tb) = ((f"body-{body}", when(*date)) for body, date in stops)
    first = windows.arc_between(ephemeris, a, f, ta, tf - ta, mu["body-sun"])
    second = windows.arc_between(ephemeris, f, b, tf, tb - tf, mu["body-sun"])
    came, left = orbits.norm(first.into), orbits.norm(second.out)
    assert left == pytest.approx(came, rel=0.02)  # a flyby without a burn leaves as fast as it came: nothing in the two arcs says so
    turn, periapsis = gravity_assist.passage(first.into, second.out, mu[f])
    assert periapsis == pytest.approx(distance, rel=tolerance)
    assert math.radians(20.0) < turn < math.radians(120.0)
