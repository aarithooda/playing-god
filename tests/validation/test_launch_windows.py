"""Launch windows against published values.

Reference: JPL Publication 82-43, "Interplanetary Mission Design Handbook, Volume I, Part 2: Earth to Mars Ballistic Mission Opportunities,
1990-2005" (Sergeyevsky, Snyder, Cunniff, 1983), "Energy minima" tables (https://ntrs.nasa.gov/citations/19840010158). Those tables give the
launch and arrival DAY of each minimum, so the values are compared at noon of those days. Nothing here was tuned: the bodies move as the
universe's own N-body integration from J2000 says.
"""
import datetime as dt
import math

import pytest

from backend.presets.loader import load_preset
from backend.simulation import SimulationService
from backend.spaceflight import orbits
from backend.spaceflight.windows import Survey, WindowRequest, analyse

DAY = 86400.0
J2000 = dt.datetime(2000, 1, 1, 12)


def seconds(year, month, day) -> float:
    return (dt.datetime(year, month, day, 12) - J2000).total_seconds()


@pytest.fixture(scope="module")
def solar_system():
    preset = load_preset("solar-system-j2000")
    svc = SimulationService()
    svc.load_bodies(preset.bodies, history_mode=preset.history_mode, sample_interval_s=preset.sample_interval_s)
    return svc._sim


def mars(first, span_days, **kwargs) -> WindowRequest:
    return WindowRequest("body-earth", "body-mars", 300.0e3, 300.0e3, earliest_departure_s=first, departure_span_s=span_days * DAY,
                         min_flight_s=120 * DAY, max_flight_s=440 * DAY, **kwargs)


@pytest.mark.parametrize("depart, arrive, c3, kind", [
    ((2001, 3, 19), (2001, 9, 10), 8.6342, "I"),
    ((2001, 4, 16), (2002, 1, 27), 7.8538, "II"),
    ((2003, 6, 7), (2003, 12, 25), 8.8102, "I"),
    ((2005, 8, 10), (2006, 2, 22), 15.883, "I"),
    ((2005, 9, 2), (2006, 10, 8), 15.445, "II"),
])
def test_jpl_minimum_launch_energies(solar_system, depart, arrive, c3, kind):
    t1, t2 = seconds(*depart), seconds(*arrive)
    survey = Survey(solar_system, set(), mars(t1 - DAY, 5))
    p = survey.describe(survey.point(t1, t2 - t1))
    assert p["c3M2PerS2"] / 1e6 == pytest.approx(c3, rel=2e-3)
    assert p["arcType"] == kind


@pytest.mark.parametrize("depart, arrive, v_inf", [((2003, 6, 13), (2003, 12, 31), 2.6975), ((2001, 4, 8), (2001, 10, 24), 3.4757),
                                                   ((2005, 9, 8), (2006, 4, 20), 2.3602)])
def test_jpl_minimum_arrival_speeds(solar_system, depart, arrive, v_inf):
    t1, t2 = seconds(*depart), seconds(*arrive)
    survey = Survey(solar_system, set(), mars(t1 - DAY, 5))
    assert orbits.norm(survey.point(t1, t2 - t1).v_inf_arrival) / 1e3 == pytest.approx(v_inf, rel=5e-3)


def test_the_search_finds_the_2003_window_by_itself(solar_system):
    """Minimise C3 (as the handbook does) over all of 2003: the same days and energy come out."""
    survey = Survey(solar_system, set(), mars(seconds(2003, 1, 1), 360))
    departures, flights, rows = survey.grid()
    energy = lambda p: orbits.dot(p.v_inf_departure, p.v_inf_departure)  # noqa: E731
    start = min((p for row in rows for p in row if p is not None and p.angle_rad < math.pi), key=energy)
    best = survey.refine(start, (departures[1] - departures[0], flights[1] - flights[0]), energy)
    assert energy(best) / 1e6 == pytest.approx(8.8102, rel=2e-3)
    assert abs(best.departure_s - seconds(2003, 6, 7)) < 2 * DAY
    assert abs(best.departure_s + best.flight_s - seconds(2003, 12, 25)) < 3 * DAY


def test_the_default_survey_covers_the_next_window(solar_system):
    result = analyse(solar_system, set(), WindowRequest("body-earth", "body-mars", 300.0e3, 300.0e3))
    assert result["primaryBodyId"] == "body-sun"
    assert result["synodicPeriodS"] / DAY == pytest.approx(779.9, abs=1.5)  # the well-known 780 days
    assert result["hohmannFlightTimeS"] / DAY == pytest.approx(258.9, abs=1.5)
    best = result["opportunities"][0]
    assert abs(best["departureS"] - seconds(2001, 4, 1)) < 45 * DAY  # the first window after J2000 is the one of spring 2001
    # JPL's separate minima of 2001 (C3 7.8538 km^2/s^2, arrival 3.4757 km/s; not on the same day) bound the sum from below: burns from
    # and to 300 km circular orbits, written out here. The best compromise of the two costs a little more, not much more.
    mu_earth, mu_mars, r_earth, r_mars = 3.986004e14, 4.282837e13, 6.3710e6 + 300e3, 3.3895e6 + 300e3
    bound = (math.sqrt(7.8538e6 + 2 * mu_earth / r_earth) - math.sqrt(mu_earth / r_earth)
             + math.sqrt(3475.7 ** 2 + 2 * mu_mars / r_mars) - math.sqrt(mu_mars / r_mars))
    assert 0.999 * bound < best["totalDeltaVMPerS"] < 1.05 * bound
    lowest = min(v for row in result["totalDeltaVMPerS"] for v in row if v is not None)
    assert best["totalDeltaVMPerS"] <= lowest
    assert result["model"]["computeWallTimeS"] < 20.0
