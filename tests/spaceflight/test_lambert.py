"""Lambert's problem (backend/spaceflight/lambert.py).

The solver is checked against things it does not use: the repository's universal two-body propagation (a solution must arrive), orbits
built from elements (the velocity that made the arc must be recovered), closed forms (Hohmann, parabola) and a published textbook case.
"""
import math
import random

import pytest

from backend.spaceflight import lambert, orbits

MU_SUN = 1.32712440018e20
MU_EARTH = 3.986004418e14
AU = 1.495978707e11
Z = (0.0, 0.0, 1.0)


def test_textbook_case():
    """Curtis, Orbital Mechanics for Engineering Students, example 5.2 (km, mu = 398600 km^3/s^2, one hour, prograde)."""
    v1, v2 = lambert.solve((5000.0, 10000.0, 2100.0), (-14600.0, 2500.0, 7000.0), 3600.0, 398600.0, Z)
    assert v1 == pytest.approx((-5.9925, 1.9254, 3.2456), abs=1e-4)
    assert v2 == pytest.approx((-3.3125, -4.1966, -0.38529), abs=1e-4)


def test_solutions_arrive_when_propagated_independently():
    """Random geometries of every kind (short and long way, elliptic and hyperbolic): the arc is flown with the two-body propagator."""
    rng = random.Random(20261225)
    kinds = set()
    for _ in range(300):
        r1 = tuple(rng.uniform(-1.6, 1.6) * AU for _ in range(3))
        r2 = tuple(rng.uniform(-1.6, 1.6) * AU for _ in range(3))
        normal = tuple(rng.gauss(0.0, 1.0) for _ in range(3))
        chord = orbits.norm(orbits.sub(r2, r1))
        semi = 0.5 * (orbits.norm(r1) + orbits.norm(r2) + chord)
        parabolic = math.sqrt(2.0 / MU_SUN) / 3.0 * (semi ** 1.5 - (semi - chord) ** 1.5)  # Euler: the parabolic flight time, short way
        tof = parabolic * 10.0 ** rng.uniform(-0.6, 1.0)
        v1, v2 = lambert.solve(r1, r2, tof, MU_SUN, normal)
        kinds.add(0.5 * orbits.dot(v1, v1) - MU_SUN / orbits.norm(r1) < 0.0)
        r, v = orbits.propagate_kepler(r1, v1, MU_SUN, tof)
        assert orbits.norm(orbits.sub(r, r2)) < 1e-8 * orbits.norm(r2)
        assert orbits.norm(orbits.sub(v, v2)) < 1e-8 * orbits.norm(v2)
        assert orbits.dot(orbits.cross(r1, v1), normal) > 0.0  # travels in the requested sense
    assert kinds == {True, False}  # both ellipses and hyperbolas were exercised


@pytest.mark.parametrize("a, e, nu1, nu2", [(1.2, 0.2, 10.0, 130.0), (1.2, 0.2, 200.0, 170.0), (3.0, 0.7, -40.0, 100.0), (-2.0, 1.6, -60.0, 70.0)])
def test_recovers_the_orbit_that_made_the_arc(a, e, nu1, nu2):
    el1 = orbits.Elements(a * AU, e, 0.3, 1.1, 0.4, math.radians(nu1))
    el2 = orbits.Elements(a * AU, e, 0.3, 1.1, 0.4, math.radians(nu2))
    r1, v1 = orbits.elements_to_state(el1, MU_SUN)
    r2, v2 = orbits.elements_to_state(el2, MU_SUN)
    tof = orbits.time_since_periapsis(el2, MU_SUN) - orbits.time_since_periapsis(el1, MU_SUN)
    if e < 1.0:
        tof %= orbits.orbital_period(MU_SUN, el1.a)
    s1, s2 = lambert.solve(r1, r2, tof, MU_SUN, orbits.cross(r1, v1))
    assert orbits.norm(orbits.sub(s1, v1)) < 1e-9 * orbits.norm(v1)
    assert orbits.norm(orbits.sub(s2, v2)) < 1e-9 * orbits.norm(v2)


def test_near_hohmann_limit_matches_the_closed_form():
    """Just short of 180 degrees the speeds tend to the Hohmann transfer's."""
    r1, r2 = AU, 1.523679 * AU
    h = orbits.hohmann(MU_SUN, r1, r2)
    angle = math.radians(179.9)
    v1, v2 = lambert.solve((r1, 0.0, 0.0), (r2 * math.cos(angle), r2 * math.sin(angle), 0.0), h.transfer_time, MU_SUN, Z)
    assert orbits.norm(v1) - orbits.circular_speed(MU_SUN, r1) == pytest.approx(h.dv1, abs=1.0)
    assert orbits.circular_speed(MU_SUN, r2) - orbits.norm(v2) == pytest.approx(h.dv2, abs=1.0)


def test_parabolic_flight_time_gives_a_parabola():
    r1, r2 = (AU, 0.0, 0.0), (0.0, 1.4 * AU, 0.0)
    chord = orbits.norm(orbits.sub(r2, r1))
    semi = 0.5 * (AU + 1.4 * AU + chord)
    tof = math.sqrt(2.0 / MU_SUN) / 3.0 * (semi ** 1.5 - (semi - chord) ** 1.5)
    v1, _ = lambert.solve(r1, r2, tof, MU_SUN, Z)
    assert orbits.norm(v1) == pytest.approx(orbits.escape_speed(MU_SUN, AU), rel=1e-10)


def test_multi_revolution_solutions_arrive_and_are_the_pair():
    r1 = (AU, 0.0, 0.0)
    r2 = (1.3 * AU * math.cos(2.0), 1.3 * AU * math.sin(2.0), 0.0)
    tof = 3.2 * orbits.orbital_period(MU_SUN, 1.1 * AU)
    arcs = lambert.solve_all(r1, r2, tof, MU_SUN, Z, max_revolutions=2)
    assert [a.revolutions for a in arcs] == [0, 1, 1, 2, 2]
    for arc in arcs:
        r, _ = orbits.propagate_kepler(r1, arc.v1, MU_SUN, tof)
        assert orbits.norm(orbits.sub(r, r2)) < 1e-7 * AU
        a = 1.0 / (2.0 / AU - orbits.dot(arc.v1, arc.v1) / MU_SUN)
        turns = tof / orbits.orbital_period(MU_SUN, a)
        assert arc.revolutions < turns < arc.revolutions + 1.0
    assert lambert.solve_all(r1, r2, 0.1 * tof, MU_SUN, Z, max_revolutions=3)[-1].revolutions == 0  # too short to go round


@pytest.mark.parametrize("r2", [(-1.5 * AU, 0.0, 0.0), (2.0 * AU, 0.0, 0.0)])
def test_collinear_positions_are_refused(r2):
    """0 or 180 degrees: the transfer plane is undefined. Refused, not answered with an arbitrary plane."""
    with pytest.raises(lambert.LambertError):
        lambert.solve((AU, 0.0, 0.0), r2, 2.0e7, MU_SUN, Z)


@pytest.mark.parametrize("tof, r1, mu", [(0.0, (AU, 0, 0), MU_SUN), (-5.0, (AU, 0, 0), MU_SUN), (1e7, (0, 0, 0), MU_SUN), (1e7, (AU, 0, 0), 0.0),
                                         (math.nan, (AU, 0, 0), MU_SUN)])
def test_bad_input_is_refused(tof, r1, mu):
    with pytest.raises(lambert.LambertError):
        lambert.solve(r1, (0.0, AU, 0.0), tof, mu, Z)
