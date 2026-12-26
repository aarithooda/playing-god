"""The collision policy of every universe (owner decision D-072, supersedes D-071): collisions have real outcomes.

When two bodies touch, the collision-outcome engine decides what happens (merge, hit-and-run, accretion with debris, disruption) and the
simulation goes on. This holds for every universe the application creates: the startup `uni-default`, every new sandbox, every preset,
the Orbit Lab runs, and every engine derived from one. A body without a chosen material gets one assumed from its type at the contact.
A sandbox can ask for `stop-on-contact`; `legacy-merge` exists only when named in code. A contact with a spacecraft always stops the
simulation (tests/spaceflight/test_collision_stop.py).
"""
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import orbit_lab, universes
from backend.api_universes import create_preset_universe
from backend.impact.config import DEFAULT_MODE, DEFAULT_SANDBOX_MODE, CollisionConfig
from backend.main import app
from backend.models import BodyCreate
from backend.presets.loader import PRESET_FILES
from backend.simulation import LEGACY_MERGE_CONFIG, OUTCOME_V1_CONFIG, STOP_ON_CONTACT_CONFIG, SimulationService

EXPERIMENT = "exp01-sun-emb-j2000"
PRESET = "solar-system-j2000"
STOP = "stop-on-contact"
REAL = "outcome-v1"


def mode(universe) -> str:
    return universe.engine.collision_config.mode


def real(engine) -> bool:
    """The engine resolves contacts with the outcome models."""
    return engine.collision_config.mode == REAL and engine._deferred and not engine._stop_mode


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def lab(registry):
    return orbit_lab.OrbitLab(registry)


def body(name, x, vx, material=None):
    data = {"name": name, "massKg": 1.0e22, "radiusM": 1.0e5, "positionM": {"x": x, "y": 0.0, "z": 0.0},
            "velocityMPerS": {"x": vx, "y": 0.0, "z": 0.0}, "colorHex": "#aaaaaa"}
    if material:
        data["material"] = {"profileId": material}
    return BodyCreate(**data)


# ---------------------------------------------------------------------------------------------------------------
# The constant and the engine default
# ---------------------------------------------------------------------------------------------------------------
def test_the_default_is_real_outcomes_and_the_other_configs_are_explicit():
    assert DEFAULT_MODE == REAL and DEFAULT_SANDBOX_MODE == REAL
    assert CollisionConfig().mode == REAL and real(SimulationService())
    assert SimulationService.DEFAULT_CONFIG is OUTCOME_V1_CONFIG and SimulationService.ASSUME_MATERIALS
    assert SimulationService(LEGACY_MERGE_CONFIG).collision_config.mode == "legacy-merge"
    assert SimulationService(STOP_ON_CONTACT_CONFIG)._stop_mode


# ---------------------------------------------------------------------------------------------------------------
# Sandbox
# ---------------------------------------------------------------------------------------------------------------
def test_the_startup_uni_default_has_real_outcomes(registry):
    assert registry.active_id == universes.DEFAULT_UNIVERSE_ID
    default = registry.get(universes.DEFAULT_UNIVERSE_ID)
    assert default.role == "sandbox" and real(default.engine)


def test_a_new_sandbox_through_the_registry_and_the_api_has_real_outcomes(registry, client):
    assert real(registry.create("direct").engine)
    r = client.post("/api/v1/universes", json={"name": "via api", "source": {"kind": "empty"}})
    assert r.status_code == 201 and r.json()["role"] == "sandbox" and r.json()["collisionMode"] == REAL
    assert real(registry.get(r.json()["id"]).engine)


def test_a_sandbox_can_ask_to_stop_on_contact(registry, client):
    r = client.post("/api/v1/universes", json={"name": "x", "source": {"kind": "empty"}, "collisionMode": STOP})
    assert r.status_code == 201 and r.json()["collisionMode"] == STOP and registry.get(r.json()["id"]).engine._stop_mode


@pytest.mark.parametrize("dormant", ["outcome-v1", "legacy-merge", "merge"])
def test_no_request_can_select_another_mode(registry, client, dormant):
    before = len(registry.list())
    r = client.post("/api/v1/universes", json={"name": "x", "source": {"kind": "empty"}, "collisionMode": dormant})
    assert r.status_code == 422 and len(registry.list()) == before
    r = client.post("/api/v1/universes", json={"name": "x", "source": {"kind": "preset", "presetId": PRESET}, "collisionMode": dormant})
    assert r.status_code == 422 and len(registry.list()) == before


@pytest.mark.parametrize("material", [None, "silicate-rock"])
def test_a_sandbox_pair_collides_the_same_with_an_assumed_and_a_chosen_material(registry, material):
    """The bodies are of type "default", for which silicate rock is assumed: the outcome is that of a pair the user gave that material."""
    engine = registry.get(universes.DEFAULT_UNIVERSE_ID).engine
    a = engine.add_body(body("a", 0.0, 0.0, material))
    b = engine.add_body(body("b", 1.0e6, -1.0e4, material))
    state = engine.step(150.0)
    (event,) = engine.events()
    assert event.type == "collision" and set(event.bodyIds) == {a.id, b.id} and event.estimatedContactTimeS == pytest.approx(79.0, abs=0.5)
    assert state.halt is None and state.advancedS == 150.0
    assert sum(x.massKg for x in state.bodies) + (state.diagnostics.escaped.massKg if state.diagnostics.escaped else 0.0) == pytest.approx(2.0e22, rel=1e-14)
    reference = SimulationService()
    for name, x, vx in (("a", 0.0, 0.0), ("b", 1.0e6, -1.0e4)):
        reference.add_body(body(name, x, vx, "silicate-rock"))
    reference.step(150.0)
    assert reference.events()[0].outcome == event.outcome


def test_a_lopsided_first_draw_of_the_fragments_does_not_turn_a_disruption_into_a_merge(monkeypatch):
    """The ids seed where the fragments start. With these two the first ring was too lopsided to close the momentum, and a 10 km/s head-on hit ended as
    a perfect merge: one pair in a few hundred, whatever its energy."""
    ids = iter(["2c3484b6e549", "9b2ccff98414"])
    with monkeypatch.context() as m:
        m.setattr(uuid, "uuid4", lambda: SimpleNamespace(hex=next(ids) + "0" * 20))
        engine = SimulationService()
        for name, x, vx in (("a", 0.0, 0.0), ("b", 1.0e6, -1.0e4)):
            engine.add_body(body(name, x, vx, "silicate-rock"))
    assert [b.id for b in engine.snapshot().bodies] == ["body-2c3484b6e549", "body-9b2ccff98414"]
    engine.step(150.0)
    (event,) = engine.events()
    assert event.outcome == "super_catastrophic_disruption" and "model_failed_fallback" not in event.warnings
    assert abs(event.massResidualRel) < 1e-12 and abs(event.momentumResidualRel) < 1e-9


def _post_pair(client, material):
    """The pair of the original report ("bodies always merge"): a 30 km/s head-on hit created through the API, as the create form
    sends it. Stepped until something is reported."""
    uid = client.post("/api/v1/universes", json={"source": {"kind": "empty"}, "activate": True}).json()["id"]
    epoch = client.get("/api/v1/universes").json()["activationEpoch"]
    for name, m, r, x, vx in (("target", 6.0e24, 6.4e6, 0.0, 0.0), ("impactor", 6.0e23, 3.4e6, -2.0e8, 3.0e4)):
        data = {"name": name, "massKg": m, "radiusM": r, "positionM": {"x": x, "y": 0.0, "z": 0.0},
                "velocityMPerS": {"x": vx, "y": 0.0, "z": 0.0}, "colorHex": "#aaaaaa", "bodyType": "rocky-planet"}
        if material:
            data["material"] = {"profileId": material, "layers": None}
        r = client.post(f"/api/v1/universes/{uid}/bodies?activationEpoch={epoch}", json=data)
        assert r.status_code == 201
        assert r.json().get("material") == ({"profileId": material, "layers": None} if material else None)
    last = None
    for _ in range(20):
        last = client.post(f"/api/v1/universes/{uid}/step?activationEpoch={epoch}", json={"dtS": 1000.0})
        assert last.status_code == 200
        events = client.get(f"/api/v1/universes/{uid}/events").json()["events"]
        if events:
            return uid, epoch, events, last.json()
    return uid, epoch, [], last.json()


@pytest.mark.parametrize("material", [None, "silicate-rock"])
def test_the_pair_of_the_original_report_breaks_up_through_the_api_and_the_simulation_goes_on(client, material):
    uid, epoch, events, state = _post_pair(client, material)
    assert [e["type"] for e in events] == ["collision"] and events[0]["outcome"] not in ("perfect_merge", "merger")
    assert "halt" not in state and state["advancedS"] == 1000.0
    assert any(b.get("representation") for b in state["bodies"])  # there is debris
    assert client.get(f"/api/v1/universes/{uid}/collisions").json()["total"] == 1
    after = client.post(f"/api/v1/universes/{uid}/step?activationEpoch={epoch}", json={"dtS": 1000.0})
    assert after.status_code == 200 and after.json()["advancedS"] == 1000.0


# ---------------------------------------------------------------------------------------------------------------
# Presets and Orbit Lab
# ---------------------------------------------------------------------------------------------------------------
def test_a_preset_universe_has_real_outcomes_through_both_entry_points(registry, client):
    direct = create_preset_universe(registry, PRESET, None, False)
    assert direct.role == "preset" and real(direct.engine)
    r = client.post("/api/v1/universes", json={"source": {"kind": "preset", "presetId": PRESET}})
    assert r.status_code == 201 and r.json()["collisionMode"] == REAL
    assert real(registry.get(r.json()["id"]).engine)


@pytest.mark.parametrize("preset_id", sorted(PRESET_FILES))
def test_every_offered_preset_has_real_outcomes(registry, preset_id):
    assert real(create_preset_universe(registry, preset_id, None, False).engine)


def test_orbit_lab_baseline_and_modified_runs_have_real_outcomes(registry, lab):
    experiment = lab.create_experiment(EXPERIMENT)
    modified = lab.create_modified_run(experiment["id"], "body-earth", 1.05, False)
    runs = [u for u in registry.list() if u.role in ("baseline", "modified")]
    assert {u.role for u in runs} == {"baseline", "modified"} and modified
    assert all(real(u.engine) for u in runs)


def test_every_universe_of_a_mixed_registry_has_the_same_policy(registry, lab):
    create_preset_universe(registry, PRESET, None, False)
    registry.create("sandbox next to a preset")
    lab.create_experiment(EXPERIMENT)
    assert len(registry.list()) >= 4 and {mode(u) for u in registry.list()} == {REAL}


# ---------------------------------------------------------------------------------------------------------------
# The mode is fixed for the life of a universe
# ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("role", ["sandbox", "preset"])
def test_step_reset_and_snapshot_restore_keep_the_mode(registry, role):
    u = registry.create("s") if role == "sandbox" else create_preset_universe(registry, PRESET, None, False)
    snap = u.engine.capture_snapshot()
    u.engine.step(3600.0)
    u.engine.restore_snapshot(snap)
    assert real(u.engine)
    u.engine.reset()
    assert real(u.engine)


def test_a_derived_engine_has_real_outcomes_unless_a_dormant_configuration_is_named(registry):
    source = registry.get(universes.DEFAULT_UNIVERSE_ID).engine
    source.add_body(body("a", 0.0, 0.0))
    snap = source.capture_snapshot()
    assert real(SimulationService.from_snapshot(snap, history_mode="step"))
    assert SimulationService.from_snapshot(snap, history_mode="step", collision_config=LEGACY_MERGE_CONFIG).collision_config.mode == "legacy-merge"
