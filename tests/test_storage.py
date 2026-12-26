"""Universes survive a restart (backend/storage.py): exactly, safely, and without touching the simulation."""
import io
import os
import pickle

import pytest

from backend import orbit_lab, storage, universes
from backend.api_universes import create_preset_universe
from backend.models import BodyCreate
from backend.simulation import STOP_ON_CONTACT_CONFIG, SimulationService
from backend.spaceflight.requests import ForcesUpdate, ManeuverCreate, MissionCreate, MissionObjective, StageSpec
from tests.spaceflight.helpers import craft_request, earth_moon_service


def make(name, m, r, x=(0.0, 0.0, 0.0), v=(0.0, 0.0, 0.0), **extra):
    return BodyCreate(name=name, massKg=m, radiusM=r, positionM=dict(zip("xyz", x)), velocityMPerS=dict(zip("xyz", v)), colorHex="#aabbcc", **extra)


def impact_pair(engine, distance=5.0e7):
    engine.add_body(make("planet", 5.97e24, 6.371e6, bodyType="rocky-planet"))
    engine.add_body(make("impactor", 6.4e23, 3.39e6, (distance, 4.0e6, 0.0), (-9.0e3, 0.0, 0.0), bodyType="rocky-planet"))


def restart(monkeypatch, directory, before=None):
    """Save `before` (a registry), then load the directory into a new process's empty registry."""
    if before is not None:
        storage.Store(before, directory).save()
    fresh = universes.UniverseRegistry()
    monkeypatch.setattr(universes, "_registry", fresh)
    storage.Store(fresh, directory).load()
    return fresh


def same(a: SimulationService, b: SimulationService):
    assert a.snapshot() == b.snapshot()  # every float equal, not approximately
    assert a.events() == b.events() and a.collision_records() == b.collision_records()
    assert a.revision == b.revision and a.collision_config == b.collision_config


def test_a_universe_comes_back_exactly_and_continues_bit_for_bit_through_an_impact(registry, monkeypatch, tmp_path):
    u = registry.create("Mine", activate=True)
    impact_pair(u.engine)
    for _ in range(3):
        u.engine.step(600.0)
    fresh = restart(monkeypatch, tmp_path, registry)
    again = fresh.get(u.id)
    assert (again.name, again.role, again.created_at) == ("Mine", "sandbox", u.created_at)
    assert fresh.active_id == u.id and fresh.epoch == registry.epoch + 1  # a browser tab of the old process must re-read first
    same(u.engine, again.engine)
    for _ in range(6):  # the impact happens in these steps
        one, two = u.engine.step(600.0), again.engine.step(600.0)
        # bodies an impact creates are numbered per universe, so even their ids agree
        assert one.model_dump(exclude={"diagnostics"}) == two.model_dump(exclude={"diagnostics"})
    assert [e.type for e in again.engine.events()] == ["collision"]


def test_the_aftermath_of_an_impact_and_reset_survive(registry, monkeypatch, tmp_path):
    u = registry.get(universes.DEFAULT_UNIVERSE_ID)
    impact_pair(u.engine)
    for _ in range(8):
        u.engine.step(600.0)
    assert u.engine.collision_records() and any(b.representation for b in u.engine.snapshot().bodies)
    again = restart(monkeypatch, tmp_path, registry).get(u.id)
    same(u.engine, again.engine)
    assert u.engine.reset().model_dump() == again.engine.reset().model_dump()


def test_names_stay_with_their_bodies_however_often_a_state_is_loaded(registry, tmp_path):
    """REBOUND's archive alone mixes the names up; a body would get another body's mass and place."""
    engine = registry.get(universes.DEFAULT_UNIVERSE_ID).engine
    impact_pair(engine)
    for _ in range(8):
        engine.step(600.0)
    want = [(p.name, p.m, p.x) for p in engine._sim.particles]
    for _ in range(10):
        loaded = pickle.loads(pickle.dumps(engine.capture_snapshot()))
        assert [(p.name, p.m, p.x) for p in loaded.sim.particles] == want


def test_user_snapshots_can_be_restored_after_a_restart_and_only_in_their_universe(registry, monkeypatch, tmp_path):
    u = registry.create("s", activate=True)
    impact_pair(u.engine)
    stored = registry.add_snapshot(u, "before", u.engine.capture_snapshot())
    at_snapshot = u.engine.snapshot()
    u.engine.step(5000.0)
    fresh = restart(monkeypatch, tmp_path, registry)
    again = fresh.get(u.id)
    kept = fresh.get_snapshot(again, stored.id)
    assert (kept.name, kept.created_at) == ("before", stored.created_at)
    assert again.engine.restore_snapshot(kept.snap).bodies == at_snapshot.bodies
    with pytest.raises(Exception, match="another universe"):
        fresh.get(universes.DEFAULT_UNIVERSE_ID).engine.restore_snapshot(kept.snap)


def test_spacecraft_missions_and_the_collision_mode_survive(registry, monkeypatch, tmp_path):
    engine = earth_moon_service(STOP_ON_CONTACT_CONFIG)
    craft, _ = engine.add_spacecraft(craft_request("body-earth", 300e3))
    engine.create_mission(MissionCreate(name="Moon", spacecraftId=craft.id, destinationBodyId="body-moon", objective=MissionObjective(periapsisAltitudeM=100e3)))
    u = registry.create("flight", engine=engine)
    engine.step(1000.0)
    again = restart(monkeypatch, tmp_path, registry).get(u.id)
    same(engine, again.engine)
    assert again.engine._stop_mode and again.engine._flight.missions == engine._flight.missions and engine._flight.missions
    assert engine.step(3000.0).bodies == again.engine.step(3000.0).bodies


STACK = {"name": "Upper stage", "dryMassKg": 2_000.0, "propellantKg": 9_000.0, "thrustN": 300_000.0, "ispS": 420.0}


def burning(stages=()):
    """An engine stopped 60 s into a finite burn. It takes 517 s, or with STACK 124 s on the stage and 127 s on the spacecraft's own engine."""
    engine = earth_moon_service()
    request = craft_request("body-earth", 300e3, dry=3_000.0, propellant=9_000.0, thrust=40_000.0, isp=320.0)
    craft, _ = engine.add_spacecraft(request.model_copy(update={"stages": [StageSpec(**s) for s in stages]}))
    node = engine.add_maneuver(craft.id, ManeuverCreate(at="epoch", epochS=500.0, mode="finite", centered=False, progradeMPerS=2_500.0))
    engine.step(560.0)
    assert engine._flight.maneuvers[node.id].status == "executing"
    return engine


def test_a_vehicle_in_stages_is_saved_in_the_middle_of_a_burn(registry, monkeypatch, tmp_path):
    engine = burning([STACK])
    u = registry.create("flight", engine=engine)
    again = restart(monkeypatch, tmp_path, registry).get(u.id)
    same(engine, again.engine)
    for _ in range(4):
        assert engine.step(100.0) == again.engine.step(100.0)
    assert [e.type for e in again.engine.events()] == ["maneuver", "separation", "maneuver"]


def test_a_burn_saved_before_there_were_stages_goes_on(registry, monkeypatch, tmp_path):
    """A record of 2026-12-26 or older knows one engine: no `stages`, no `legs`, and the mass flow in the manoeuvre itself."""
    engine = burning()
    u = registry.create("flight", engine=engine)
    stored = registry.add_snapshot(u, "mid-burn", engine.capture_snapshot())
    records = [r for book in (engine._flight, stored.snap.flight) for r in (*book.craft.values(), *book.maneuvers.values())]
    kept = [dict(r.__dict__) for r in records]
    for r in records:
        for new in ("stages", "legs", "separate_after", "ignition_propellant_kg", "ignition_stages"):
            r.__dict__.pop(new, None)
    storage.Store(registry, tmp_path).save()
    for r, attributes in zip(records, kept):
        r.__dict__.update(attributes)
    again = restart(monkeypatch, tmp_path).get(u.id)
    for _ in range(5):
        assert engine.step(100.0) == again.engine.step(100.0)
    assert [m.status for m in engine._flight.maneuvers.values()] == ["executed"]
    assert again.engine._flight.maneuvers == engine._flight.maneuvers
    again.engine.restore_snapshot(next(iter(again.snapshots.values())).snap)
    engine.restore_snapshot(stored.snap)
    assert engine.step(400.0).bodies == again.engine.step(400.0).bodies


def test_the_forces_on_spacecraft_survive_and_a_universe_saved_before_them_has_none(registry, monkeypatch, tmp_path):
    (tmp_path / "now").mkdir(), (tmp_path / "old").mkdir()
    u = create_preset_universe(registry, "earth-moon-j2000", None, True)
    engine = u.engine
    engine.add_spacecraft(craft_request("body-earth", 200e3))
    engine.set_flight_forces(ForcesUpdate(oblateness=True, drag=True))
    engine.step(3000.0)
    again = restart(monkeypatch, tmp_path / "now", registry).get(u.id)
    same(engine, again.engine)
    assert again.engine.flight_forces().drag and engine.step(20000.0).bodies == again.engine.step(20000.0).bodies
    # a file of 2026-12-26 or older: the book knows no forces, the spacecraft no area
    engine.set_flight_forces(ForcesUpdate(oblateness=False, drag=False))
    books = [engine._flight, engine._initial.flight, engine._pub_flight]
    records = [(r, dict(r.__dict__)) for r in (*books, *(c for b in books for c in b.craft.values()))]
    for r, _ in records:
        for new in ("forces", "drag_area_m2", "drag_coefficient"):
            r.__dict__.pop(new, None)
    storage.Store(registry, tmp_path / "old").save()
    for r, attributes in records:
        r.__dict__.update(attributes)
    old = restart(monkeypatch, tmp_path / "old").get(u.id)
    assert old.engine.step(5000.0).bodies == engine.step(5000.0).bodies and not old.engine.flight_forces().oblateness


def test_the_tests_do_not_use_the_universes_saved_on_this_machine():
    assert storage.data_dir() is None


def test_history_survives_under_a_new_generation(registry, monkeypatch, tmp_path):
    u = create_preset_universe(registry, "earth-moon-j2000", None, True)
    for _ in range(3):
        u.engine.step(86400.0)
    again = restart(monkeypatch, tmp_path, registry).get(u.id)
    old, new = u.engine.history.page(None, 0, None, 5000), again.engine.history.page(None, 0, None, 5000)
    assert old.pop("generation") != new.pop("generation") and old == new and len(old["samples"]) > 3
    assert again.preset_id == "earth-moon-j2000" and again.provenance == u.provenance


def test_orbit_lab_experiments_survive(registry, monkeypatch, tmp_path):
    lab = orbit_lab.get_orbit_lab()
    exp = lab.create_experiment("exp01-sun-emb-j2000")
    exp = lab.create_modified_run(exp["id"], _planet(lab), 1.05, False)
    for run in ("baseline", "modified"):
        uid = lab.experiments()[0].baseline_uid if run == "baseline" else lab.experiments()[0].modified_uid
        registry.get(uid).engine.step(10 * 86400.0)
    def seen(which):  # everything but the activation number, which a restart advances on purpose
        return {k: v for k, v in which.get(exp["id"]).items() if k != "activationEpoch"}

    before = (seen(lab), lab.initial_differences(exp["id"]), lab.comparison(exp["id"], _planet(lab)))
    restart(monkeypatch, tmp_path, registry)
    again = orbit_lab.get_orbit_lab()
    assert again is not lab
    assert (seen(again), again.initial_differences(exp["id"]), again.comparison(exp["id"], _planet(lab))) == before


def _planet(lab):
    return next(b for b in lab.list_systems()[0]["bodyIds"] if "sun" not in b)


def test_deleted_universes_stay_deleted_and_only_changes_are_written(registry, monkeypatch, tmp_path):
    store = storage.Store(registry, tmp_path)
    u = registry.create("gone")
    store.save()
    path = tmp_path / f"{u.id}.universe"
    stamp = os.stat(path).st_mtime_ns
    store.save()
    assert os.stat(path).st_mtime_ns == stamp  # nothing changed: nothing written
    orphan = path.read_bytes()
    registry.delete(u.id)
    store.save()
    assert not path.exists()
    path.write_bytes(orphan)  # as if the process had ended between the index and the file's removal
    fresh = restart(monkeypatch, tmp_path)
    assert [x.id for x in fresh.list()] == [universes.DEFAULT_UNIVERSE_ID] and not path.exists()


def test_a_damaged_file_is_set_aside_not_deleted_and_the_rest_loads(registry, monkeypatch, tmp_path):
    good, bad = registry.create("good"), registry.create("bad")
    storage.Store(registry, tmp_path).save()
    (tmp_path / f"{bad.id}.universe").write_bytes(b"half a file")
    (tmp_path / "index.pgu").write_bytes(b"")
    fresh = restart(monkeypatch, tmp_path)
    assert {u.id for u in fresh.list()} == {universes.DEFAULT_UNIVERSE_ID, good.id}
    aside = [p for p in tmp_path.iterdir() if ".unreadable-" in p.name]
    assert len(aside) == 2 and b"half a file" in [p.read_bytes() for p in aside]


def test_a_busy_engine_is_skipped_and_saved_later(registry, monkeypatch, tmp_path):
    import threading
    u = registry.create("busy")
    held, release = threading.Event(), threading.Event()

    def hold():
        with u.engine.locked():
            held.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    held.wait(10)
    store = storage.Store(registry, tmp_path)
    store.save(wait_s=0.0)
    assert not (tmp_path / f"{u.id}.universe").exists() and u.engine.last_failure is None
    release.set()
    t.join()
    store.save()
    assert (tmp_path / f"{u.id}.universe").exists()


class _Evil:
    def __reduce__(self):
        return os.system, ("echo should never run",)


@pytest.mark.parametrize("payload", [_Evil(), storage.data_dir, Exception("x")])
def test_a_file_cannot_name_anything_but_the_projects_state_classes(payload):
    with pytest.raises(pickle.UnpicklingError):
        storage._Unpickler(io.BytesIO(pickle.dumps(payload))).load()


def test_only_one_backend_uses_a_directory(registry, tmp_path):
    first = storage.Store(registry, tmp_path)
    assert first.start()
    try:
        assert not storage.Store(universes.UniverseRegistry(), tmp_path).start()
    finally:
        first.stop()
    second = storage.Store(registry, tmp_path)
    assert second.start()
    second.stop()


@pytest.mark.parametrize("value, off", [("off", True), ("", True), ("some/where", False), (None, False)])
def test_where_universes_are_kept(monkeypatch, value, off):
    monkeypatch.delenv("PG_DATA_DIR", raising=False) if value is None else monkeypatch.setenv("PG_DATA_DIR", value)
    assert (storage.data_dir() is None) == off
