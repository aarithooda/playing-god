"""The arithmetic of a vehicle in stages (backend/spaceflight/drive.py), against closed forms: the rocket equation stage by stage."""
import math

import pytest

from backend.spaceflight.craft import Spacecraft, Stage
from backend.spaceflight.drive import Drive
from backend.spaceflight.dynamics import burn_window, plan_impulse
from backend.spaceflight.propulsion import G0

LOWER = Stage("Lower", dry_mass_kg=10_000.0, propellant_kg=60_000.0, propellant_capacity_kg=60_000.0, thrust_n=900_000.0, isp_s=420.0)
MIDDLE = Stage("Middle", dry_mass_kg=2_000.0, propellant_kg=9_000.0, propellant_capacity_kg=9_000.0, thrust_n=110_000.0, isp_s=450.0)


def craft(*stages, dry=5_000.0, propellant=4_000.0, thrust=30_000.0, isp=320.0):
    return Spacecraft(id="craft-1", dry_mass_kg=dry, propellant_kg=propellant, propellant_capacity_kg=propellant, thrust_n=thrust, isp_s=isp,
                      home_body_id=None, created_at_s=0.0, stages=tuple(stages))


def test_the_total_propellant_decides_which_stage_burns_and_what_the_vehicle_weighs():
    d = Drive.of(craft(LOWER, MIDDLE))
    full = 73_000.0
    assert d.propellant == full
    assert d.mass(full) == 90_000.0
    assert d.mass(full - 59_999.0) == pytest.approx(30_001.0)  # one kilogram left below: still attached
    assert d.mass(13_000.0) == 20_000.0  # empty: gone, with its dry mass
    assert d.mass(4_000.0) == 9_000.0
    assert d.mass(0.0) == 5_000.0
    assert [d.part(p).name for p in (full, 13_000.1, 13_000.0, 4_000.1, 4_000.0, 0.0)] == ["Lower", "Lower", "Middle", "Middle", "", ""]


def test_delta_v_is_the_sum_of_the_rocket_equation_over_the_stages():
    d = Drive.of(craft(LOWER, MIDDLE))
    expected = G0 * (420.0 * math.log(90.0 / 30.0) + 450.0 * math.log(20.0 / 11.0) + 320.0 * math.log(9.0 / 5.0))
    assert d.capacity(d.propellant) == pytest.approx(expected, rel=1e-14)
    assert [round(x, 6) for x in d.shares()] == [round(G0 * x, 6) for x in (420.0 * math.log(3.0), 450.0 * math.log(20.0 / 11.0), 320.0 * math.log(1.8))]


def test_an_impulse_larger_than_the_first_stage_continues_on_the_next():
    d = Drive.of(craft(LOWER, MIDDLE))
    first = G0 * 420.0 * math.log(3.0)
    res = d.impulse((0.0, first + 1_000.0, 0.0), d.propellant)
    assert res.delivered == pytest.approx(first + 1_000.0, rel=1e-13) and res.shortfall == pytest.approx(0.0, abs=1e-9)
    assert res.propellant_used_kg == pytest.approx(60_000.0 + 20_000.0 * (1.0 - math.exp(-1_000.0 / (G0 * 450.0))), rel=1e-13)
    assert res.delta_v == pytest.approx((0.0, first + 1_000.0, 0.0), rel=1e-13)


def test_an_impulse_beyond_every_stage_is_shortened_to_what_there_is():
    d = Drive.of(craft(LOWER, MIDDLE))
    res = d.impulse((20_000.0, 0.0, 0.0), d.propellant)
    assert res.delivered == pytest.approx(d.capacity(d.propellant), rel=1e-13) and res.propellant_used_kg == pytest.approx(73_000.0, rel=1e-14)
    assert res.shortfall == pytest.approx(20_000.0 - res.delivered)


def test_a_finite_burn_has_one_leg_per_stage_without_a_gap():
    d = Drive.of(craft(LOWER, MIDDLE))
    first = G0 * 420.0 * math.log(3.0)
    w = d.window(first + 1_000.0, 5_000.0, True, d.propellant)
    t1, t2 = 60_000.0 * G0 * 420.0 / 900_000.0, 20_000.0 * (1.0 - math.exp(-1_000.0 / (G0 * 450.0))) * G0 * 450.0 / 110_000.0
    assert [leg.end_s - leg.start_s for leg in w.legs] == pytest.approx([t1, t2], rel=1e-12)
    assert w.legs[0].end_s == w.legs[1].start_s and (w.start_s, w.end_s) == (w.legs[0].start_s, w.legs[-1].end_s)
    assert 0.5 * (w.start_s + w.end_s) == pytest.approx(5_000.0, abs=1e-9)
    assert w.feasible and w.delivered == pytest.approx(first + 1_000.0, rel=1e-13)
    assert [leg.mass_kg for leg in w.legs] == [90_000.0, 20_000.0] and [leg.thrust_n for leg in w.legs] == [900_000.0, 110_000.0]


def test_without_stages_nothing_changes_not_even_a_rounding():
    c = craft()
    d = Drive.of(c)
    for p in (4_000.0, 1_234.5, 0.1):
        assert d.mass(p) == c.dry_mass_kg + p
        assert d.impulse((3.0, 4.0, 50.0), p) == plan_impulse((3.0, 4.0, 50.0), c.dry_mass_kg + p, p, c.isp_s)
        old = burn_window(51.0, 1.0e7 / 3.0, True, c.dry_mass_kg + p, p, c.thrust_n, c.isp_s)
        new = d.window(51.0, 1.0e7 / 3.0, True, p)
        assert (new.start_s, new.end_s, new.propellant_kg, new.feasible, new.delivered) == (old.start_s, old.end_s, old.propellant_kg, old.feasible, old.delivered)


def test_a_payload_without_an_engine_is_carried_by_its_stages():
    c = craft(LOWER, propellant=0.0, thrust=0.0, isp=0.0)
    d = Drive.of(c)
    assert c.has_engine and d.capacity(d.propellant) == pytest.approx(G0 * 420.0 * math.log(75.0 / 15.0), rel=1e-14)
    res = d.impulse((9_000.0, 0.0, 0.0), d.propellant)
    assert res.delivered == pytest.approx(d.capacity(d.propellant), rel=1e-13) and d.mass(d.propellant - res.propellant_used_kg) == 5_000.0
    w = d.window(9_000.0, 0.0, False, d.propellant)
    assert not w.feasible and w.end_s == pytest.approx(60_000.0 * G0 * 420.0 / 900_000.0)


def test_separating_a_stage_leaves_its_propellant_behind():
    d = Drive.of(craft(LOWER, MIDDLE))
    assert d.separated(50_000.0) == 13_000.0
    assert d.separated(13_000.0) == 4_000.0  # the lower stage went when it was empty: the next one is the one that goes
    assert d.separated(4_000.0) == 4_000.0  # the craft itself cannot be separated from itself


def test_the_record_follows_the_propellant():
    c = craft(LOWER, MIDDLE)
    half = c.spent(43_000.0)
    assert [s.name for s in half.stages] == ["Lower", "Middle"] and half.stages[0].propellant_kg == 30_000.0 and half.mass_kg == 60_000.0
    assert half.stages[0].propellant_capacity_kg == 60_000.0
    second = half.spent(10_000.0)
    assert [s.name for s in second.stages] == ["Middle"] and second.stages[0].propellant_kg == 6_000.0 and second.mass_kg == 17_000.0
    alone = second.spent(1_500.0)
    assert alone.stages == () and alone.propellant_kg == 1_500.0 and alone.propellant_capacity_kg == 4_000.0 and alone.mass_kg == 6_500.0
    assert c.spent(c.total_propellant_kg) == c
