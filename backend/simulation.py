"""Authoritative in-memory simulation service backed by REBOUND (IAS15), SI units throughout.

Model (decisions D-007, D-008, D-010; evidence in context/PHYSICS_SPIKE.md):
- One persistent `rebound.Simulation` owns the physical state. Each public body id is the REBOUND particle `name`;
  array indices are never used as identity because merges shift them. Display metadata (name, colour) lives beside it.
- G = 6.67430e-11 is set explicitly (REBOUND's own SI constant differs by 3.3e-5 relative). Integrator IAS15,
  `collision = "line"`, fixed `rand_seed` (simultaneous collisions resolve in a reproducible order), merger layer in
  backend/collisions.py. No second integrator exists.
- The server never advances time by itself: `step(dtS)` is the only operation that moves time, so `status` is
  always "paused". Play is a client loop of bounded step requests.
- Every step is integrated in chunks small enough that the path curvature inside one chunk (a_rel*dt^2/8) is
  <= 1% of the pair's contact distance, which is the condition under which `line` detection is reliable.
- A step is transactional: state is captured first and restored if the engine raises, a collision callback fails or a
  non-finite value appears, so a failed step never leaves corrupted state.
- A step also has a wall-clock budget (`step_time_limit_s`), checked between chunks and, through REBOUND's
  heartbeat, after every internal step, so even a stalled `integrate` is stopped. Exceeding it raises
  StepTimeoutError and takes the same rollback path, so a timed-out step advances nothing. The engine is rebuilt from
  the saved state, so the replay uses a different internal step grid (same physics, not bitwise identical).
- Structural edits (add/remove/patch) re-select IAS15 so no stale predictor state survives.
- State is in memory, single process; backend/storage.py saves it to disk and loads it at the next start. Every mutation (and every step) is serialized by one lock.
- One instance is one universe's engine (backend/universes.py owns many). A mutation takes an optional `guard`
  callable, invoked right after the lock is taken and again immediately before the change is published; it raises to
  refuse (universe inactive, stale activation epoch, stale revision). A refusal at the second point rolls the
  mutation back, so a late request can never change the wrong universe. `request_cancel()` additionally stops a
  running `integrate` through the heartbeat when the universe is deactivated.
- Reads never wait for that lock: `snapshot()` returns the last *committed* state, published at the end of every
  successful mutation or step, so a long or stuck step can neither block nor tear a read. Mutations wait for the
  lock only a bounded time (`lock_wait_s`) and then fail with SimulationBusyError (HTTP 503) instead of hanging.
- Collision resolution has three modes (backend/impact/config.py). "outcome-v1" (default for every universe, D-072) only RECORDS
  contacts in the callback, stops integration, and resolves them between `integrate` calls (backend/impact/engine.py): the
  callback must never add or remove particles. "legacy-merge" merges inside the REBOUND callback; only code can name it.
- Spacecraft (backend/spaceflight/engine.py, the `SpaceflightMixin` base of this class) are particles of the same REBOUND simulation.
  Their propulsion state, manoeuvre nodes and missions live in one more side table, the spaceflight book, copied with every
  checkpoint, capture and snapshot like the others. Manoeuvre nodes are integration targets (the engine lands exactly on them); a
  finite burn adds a thrust force for its duration. The mode "stop-on-contact" resolves nothing: it stops the
  simulation at the contact (also what happens to ANY contact of a spacecraft, in every mode).
Known limits: see context/API_CONTRACT.md ("Physics limitations") and docs/SPACE_MISSION_DESIGN.md.
"""
import contextlib
import hashlib
import json
import logging
import math
import os
import tempfile
import threading
import time
import uuid
import warnings
from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple

import rebound

from backend.collisions import MergeResolver, StepCollapseGuard, add_named_particle, select_ias15
from backend.impact import lifecycle
from backend.impact.config import CollisionConfig
from backend.impact.contact import refine_contact  # noqa: F401 - used by the stop-on-contact halt (backend/spaceflight/engine.py)
from backend.impact.detection import ContactRecorder, order_key  # noqa: F401 - order_key: same use
from backend.impact import rotation as rot
from backend.impact.applier import ApplyState
from backend.impact.contracts import CollisionEvent, ContractError, MaterialRef, RotationState
from backend.impact.contracts import Vec3 as ContractVec3
from backend.impact.engine import CollisionEngine
from backend.impact.materials import assumed_material, moment_of_inertia_factor, resolve_material
from backend.impact.records import trim as trim_collision_records
from backend.diagnostics import compute_diagnostics
from backend.errors import CodedError, StepCancelled
from backend.history import HistoryBuffer
from backend.models import (MAX_BODIES, Body, BodyCreate, BodyUpdate, CollisionEventOut, ContactFrame, DebrisSpec, DetectionSummary, Event, MaterialSpec, MotionPoint,
                            OrientationSpec, Position3, SimulationState, StepResponse, Vec3, check_kind_body_type, default_body_type)
from backend.spaceflight.craft import SpaceflightBook
from backend.spaceflight.dynamics import ThrustForce
from backend.spaceflight.engine import SpaceflightError, SpaceflightMixin

logger = logging.getLogger(__name__)

G_SI = 6.67430e-11  # m^3 kg^-1 s^-2
RAND_SEED = 12345
CURVATURE_FRACTION = 0.01  # max chord deviation per chunk as a fraction of the contact distance
MAX_CHUNKS_PER_STEP = 2000  # bounds wall time; if reached, chunks are longer than the 1% criterion asks
MAX_EVENTS_KEPT = 1000
MAX_CONTACT_FRAMES_PER_STEP = 8  # contact frames are for drawing; a longer cascade in one step shows its first ones
# Detection summary of one step (D-063). degradedChunks / worstCurvatureRatio judge the INTERNAL IAS15 steps (what `line` detection
# sweeps); chunksAboveLimit counts chunks the MAX_CHUNKS_PER_STEP floor made longer than the limit, whatever IAS15 did inside them.
EMPTY_DETECTION = {"degradedChunks": 0, "worstCurvatureRatio": 1.0, "chunksAboveLimit": 0}
# Wall-clock budget for one step request (seconds), checked between chunks; override with PG_STEP_TIME_LIMIT_S.
DEFAULT_STEP_TIME_LIMIT_S = 10.0
# A mutation waits this much longer than the step budget for the lock before answering 503 "busy".
LOCK_WAIT_MARGIN_S = 5.0
# Wall-clock budget of one transfer design (seconds); override with PG_PLAN_TIME_LIMIT_S. It runs on a copy, outside the lock.
DEFAULT_PLAN_TIME_LIMIT_S = 60.0  # a year of waiting in a low parking orbit takes 5 to 30 s to fly on the copy


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


class SimulationBusyError(Exception):
    """Another request holds the simulation (normally a step in progress); nothing was changed."""


class SimulationFailure(Exception):
    """The engine failed during a step; state was restored to what it was before the step."""


class StepTimeoutError(SimulationFailure):
    """The step exceeded its wall-clock budget; state was restored to what it was before the step."""


class BodyMeta(NamedTuple):
    name: str
    color: str
    kind: str = "planet"
    catalogue_id: str | None = None
    body_type: str = "default"
    asset_key: str | None = None
    primary_id: str | None = None  # relationship metadata (a moon's planet); the physics never reads it


# A commit guard raises (a CodedError) to refuse a mutation; see the module docstring.
CommitGuard = Callable[[], None]


@dataclass
class InitialBody:
    """One body of a preset / experiment initial state (SI units). `basis` and `sources` are provenance only."""
    id: str
    name: str
    kind: str
    massKg: float
    radiusM: float
    positionM: tuple[float, float, float]
    velocityMPerS: tuple[float, float, float]
    colorHex: str
    bodyType: str | None = None  # None: derived from `kind`
    assetKey: str | None = None
    primaryId: str | None = None  # id of the body this one orbits; display/inspection metadata only
    basis: dict | None = None
    sources: tuple = ()


@dataclass
class EngineSnapshot:
    """Everything needed to continue a universe exactly (plan section 8.1). `sim` is a private REBOUND copy that is
    never integrated itself; restore and derive always copy it again. `owner` ties it to the engine that made it."""
    owner: object
    sim: Any
    meta: dict
    events: list
    heat_J: float
    spin: dict
    history: HistoryBuffer
    controlled: bool
    first_uncontrolled_at_s: float | None
    simulation_time_s: float
    revision: int
    digest: str
    body_count: int = 0
    records: list = field(default_factory=list)  # collision records (backend/impact/records.py)
    materials: dict = field(default_factory=dict)  # body id -> MaterialRef (empty for every pre-Stage-2 state)
    rotations: dict = field(default_factory=dict)  # body id -> RotationState
    products: dict = field(default_factory=dict)  # body id -> (representation, origin event id, DebrisDescriptor | None)
    sites: dict = field(default_factory=dict)  # body id -> tuple of body-local ImpactSite (Stage 6)
    escaped: dict = field(default_factory=dict)  # escaped-material ledger (Stage 7); empty = nothing has escaped
    flight: SpaceflightBook = field(default_factory=SpaceflightBook)  # spacecraft, manoeuvre nodes, missions, collision halt
    saved_bytes: bytes | None = field(default=None, repr=False, compare=False)  # its serialised form, once saved (backend/storage.py)

    def __getstate__(self) -> dict:
        return {**self.__dict__, "sim": _sim_to_bytes(self.sim), "owner": None, "saved_bytes": None}

    def __setstate__(self, state: dict) -> None:
        self.__dict__.update(state)
        self.sim = _sim_from_bytes(state["sim"])


def _copy_escaped(ledger: dict) -> dict:
    if not ledger:
        return {}
    return {"massKg": ledger["massKg"], "momentumKgMPerS": list(ledger["momentumKgMPerS"]),
            "angularMomentumKgM2PerS": list(ledger["angularMomentumKgM2PerS"]), "bodies": list(ledger["bodies"])}


def _copy_sim(sim: rebound.Simulation) -> rebound.Simulation:
    """`Simulation.copy()` plus silencing REBOUND's notice that function pointers must be re-registered (we do)."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="You have to reset function pointers", category=RuntimeWarning)
        return sim.copy()


def _sim_to_bytes(sim: rebound.Simulation) -> tuple[bytes, list[str]]:
    """REBOUND's own binary archive (it only writes to a file): positions, velocities and the integrator's internal state, exactly; and the
    particle names in order. The archive holds the names too, but REBOUND 5.2.2 mixes them up on reading: it finds them by their old
    memory addresses, which the new names may reuse (10 of 12 reads in one process; tests/test_storage.py)."""
    with tempfile.TemporaryDirectory(prefix="playing-god-", ignore_cleanup_errors=True) as d:
        path = os.path.join(d, "sim.bin")
        sim.save_to_file(path)
        with open(path, "rb") as f:
            return f.read(), [p.name for p in sim.particles]


def _sim_from_bytes(saved: tuple[bytes, list[str]]) -> rebound.Simulation:
    raw, names = saved
    with tempfile.TemporaryDirectory(prefix="playing-god-", ignore_cleanup_errors=True) as d, warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="You have to reset function pointers", category=RuntimeWarning)
        path = os.path.join(d, "sim.bin")
        with open(path, "wb") as f:
            f.write(raw)
        sim = rebound.Simulation(path)
    if sim.N != len(names):
        raise ValueError(f"the archive holds {sim.N} particles, not {len(names)}")
    for p, name in zip(sim.particles, names):
        p.name = name
    return sim


def _digest(sim: rebound.Simulation, meta: dict, history_mode: str, sample_interval_s: float | None,
            materials: dict | None = None, rotations: dict | None = None, products: dict | None = None, sites: dict | None = None,
            craft: dict | None = None) -> str:
    """SHA-256 over canonical JSON of the physical initial state and configuration (colour excluded; plan 8.3)."""
    by_id = {p.name: p for p in sim.particles}
    bodies = []
    for body_id, m in meta.items():
        p = by_id[body_id]
        row = [body_id, m.name, m.kind] + [float(v).hex() for v in (p.m, p.r, p.x, p.y, p.z, p.vx, p.vy, p.vz)]
        if materials and body_id in materials or rotations and body_id in rotations or products and body_id in products or sites and body_id in sites:
            # only non-default state is added: the digests of universes without it are unchanged
            row.append({"material": materials[body_id].to_dict() if materials and body_id in materials else None,
                        "rotation": rotations[body_id].to_dict() if rotations and body_id in rotations else None,
                        "product": None if not products or body_id not in products else [
                            products[body_id][0], products[body_id][1],
                            None if products[body_id][2] is None else products[body_id][2].to_dict()]})
            if sites and body_id in sites:  # only when present: universes without surface records keep their digest
                row[-1]["sites"] = [s.to_dict() for s in sites[body_id]]
        if craft and body_id in craft:  # a spacecraft's propulsion state is part of the physical state (other digests are unchanged)
            row.append({"spacecraft": craft[body_id].to_digest()})
        bodies.append(row)
    doc = {"bodies": bodies, "t": float(sim.t).hex(), "G": float(sim.G).hex(), "integrator": "ias15",
           "adaptive": "global", "collision": "line", "randSeed": RAND_SEED, "historyMode": history_mode,
           "sampleIntervalS": None if sample_interval_s is None else float(sample_interval_s).hex()}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# Every universe the application creates (D-072): a contact is resolved by the collision-outcome engine and the simulation goes on.
OUTCOME_V1_CONFIG = CollisionConfig(mode="outcome-v1")
# On request (`collisionMode`): every contact stops the simulation and is reported (D-070).
STOP_ON_CONTACT_CONFIG = CollisionConfig(mode="stop-on-contact")
# Every contact is a plain merger. No request can select it; the retry after a collision-engine failure behaves like this for one step.
LEGACY_MERGE_CONFIG = CollisionConfig(mode="legacy-merge")


class SimulationService(SpaceflightMixin):
    # A collision-engine failure inside a step is retried once with merge-only collisions instead of failing the step.
    FALLBACK_TO_MERGE = True
    # The collision configuration of an engine created without one: every universe the application creates (D-072).
    DEFAULT_CONFIG = OUTCOME_V1_CONFIG
    # A body without a material collides as the material its body type suggests (D-072). False: it resolves as a plain merger.
    ASSUME_MATERIALS = True

    def __init__(self, collision_config: CollisionConfig | None = None) -> None:
        # The mode is fixed when the engine is created (D-033). The default is outcome-v1 (D-072).
        self.collision_config = collision_config or self.DEFAULT_CONFIG
        self._deferred = self.collision_config.mode == "outcome-v1"
        self._stop_mode = self.collision_config.mode == "stop-on-contact"
        self.plan_time_limit_s = float(os.getenv("PG_PLAN_TIME_LIMIT_S", DEFAULT_PLAN_TIME_LIMIT_S))
        self._lock = threading.RLock()
        self.revision = 0  # +1 per committed change (step, add, patch, delete, reset)
        self._cancel = threading.Event()  # set when this universe is deactivated: stops a running integrate
        self.last_failure: dict | None = None  # the most recent failed mutation; cleared by the next success
        self._owner = object()  # snapshots remember it, so one universe's snapshot cannot restore another
        self.audit_edits = False  # Orbit Lab's modified run: physical edits are logged and flag the run uncontrolled
        self.controlled = True
        self.first_uncontrolled_at_s: float | None = None
        self.audit: list[dict] = []  # append-only; never part of a snapshot
        self._event_seq = 0  # never reset, so event ids are never reused
        self.step_time_limit_s = float(os.getenv("PG_STEP_TIME_LIMIT_S", DEFAULT_STEP_TIME_LIMIT_S))
        # How long a mutation waits for a running step before answering 503; None = step budget + LOCK_WAIT_MARGIN_S.
        self.lock_wait_s: float | None = None
        self._clock = time.monotonic  # injectable for tests
        self._init_state()

    # ---------- construction / reset ----------
    def _init_state(self) -> None:
        self._meta: dict[str, BodyMeta] = {}  # id -> display metadata, creation order
        self._events: list[Event] = []
        self._pending: list[Event] = []  # events recorded since the last step started
        self._deadline = math.inf  # monotonic time at which the running step must stop
        self._timed_out = False
        self._resolver = MergeResolver(self._record_merge)  # holds the booked heat / spin ledgers in both modes
        self._recorder = ContactRecorder()
        self._collision_engine = CollisionEngine(self.collision_config, G_SI)
        self._collision_records: list = []  # CollisionRecord, newest last, at most MAX_COLLISION_RECORDS
        self._materials: dict[str, MaterialRef] = {}  # side tables keyed by body id; absent = unspecified / not rotating
        self._rotations: dict[str, RotationState] = {}
        self._products: dict[str, tuple] = {}  # bodies created by a collision: (representation, origin event, DebrisDescriptor | None)
        self._sites: dict[str, tuple] = {}  # body id -> body-local ImpactSites (Stage 6); absent = no recorded impact
        self._escaped: dict = {}  # escaped-material ledger (Stage 7): massKg, momentum, angularMomentum, bodies [(id, massKg)]
        self._step_resolutions = 0  # collision resolutions of the current step (DQ-10)
        self._contact_frames: list[ContactFrame] = []  # of the current step attempt (D-072)
        self._collision_engine_failed = False  # set when contact detection/resolution raised during the current step attempt (H1)
        self._step_material_dropped = False  # a legacy merger of two different materials happened in the current step attempt (H2)
        self._budget_hit = False
        self._flight = SpaceflightBook()  # spacecraft, manoeuvre nodes, missions, collision halt (backend/spaceflight)
        self._thrust = ThrustForce()  # the additional force while an engine burns
        self._plan_slot = threading.Lock()  # held while a transfer is being designed (outside the simulation lock)
        self._step_guard = StepCollapseGuard()  # hands a collapsed PRS23 step to GLOBAL (backend/collisions.py)
        self._halted_now = False  # a contact stopped the simulation during the current step attempt
        self._chunk_satisfied = True  # did the internal steps of the chunk just integrated respect the curvature criterion?
        self._chunk_max_dt = 0.0  # longest internal IAS15 step of the chunk being integrated (heartbeat)
        self.last_detection: dict = dict(EMPTY_DETECTION)  # of the latest step
        self._sim = self._new_sim([], 0.0)
        self._history = HistoryBuffer("step")
        self._record_history()  # sample 0: the empty start
        self._pub = (self._snapshot(), self.revision)  # last committed state, served to readers without the lock
        self._pub_hist = self._history
        self._pub_flight = self._flight.copy()
        self._history.commit()
        self._initial = self._take_snapshot()  # what reset returns to

    @property
    def history(self) -> HistoryBuffer:
        """The last committed history (what readers see); never a half-finished step."""
        return self._pub_hist

    @property
    def history_mode(self) -> str:
        return self._pub_hist.mode

    @property
    def initial_snapshot(self) -> EngineSnapshot:
        return self._initial

    @property
    def initial_state_digest(self) -> str:
        return self._initial.digest

    @contextlib.contextmanager
    def _guard(self):
        """Holds the simulation lock for a mutation, but never indefinitely."""
        wait = self.lock_wait_s if self.lock_wait_s is not None else self.step_time_limit_s + LOCK_WAIT_MARGIN_S
        if not self._lock.acquire(timeout=max(wait, 0.0)):
            logger.warning("simulation busy: a request waited %.1f s for the lock and gave up", wait)
            self._fail("busy", "the simulation is busy (a step is still running); nothing was changed")
            raise SimulationBusyError(
                "the simulation is busy (a step is still running); nothing was changed, try again shortly")
        try:
            yield
        finally:
            self._lock.release()

    locked = _guard  # for callers that must read `revision` together with the result of one mutation

    def is_busy(self) -> bool:
        """True while another thread holds the lock (a mutation or step is running). Never blocks."""
        if self._lock.acquire(blocking=False):
            self._lock.release()
            return False
        return True

    def request_cancel(self) -> None:
        """Deactivation: stop a running integrate at its next internal step (the commit guard also blocks it)."""
        self._cancel.set()

    def clear_cancel(self) -> None:
        self._cancel.clear()

    def _fail(self, kind: str, message: str) -> None:
        self.last_failure = {"kind": kind, "message": message, "atSimulationTimeS": self._sim.t,
                             "atIso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def _publish(self) -> None:
        """Call under the lock after a committed change: bumps the revision and publishes state + revision together."""
        self.revision += 1
        self.last_failure = None
        self._history.commit()
        self._pub_hist = self._history
        self._pub = (self._snapshot(), self.revision)
        self._pub_flight = self._flight.copy()

    def _checkpoint(self) -> dict:
        """Cheap exact rollback point for CRUD, reset and restore (a REBOUND copy, so rollback is bitwise)."""
        return {"sim": _copy_sim(self._sim), "meta": dict(self._meta), "events": list(self._events),
                "heat": self._resolver.heat_J, "spin": {k: list(v) for k, v in self._resolver.spin.items()},
                "history": self._history, "controlled": self.controlled,
                "first_unc": self.first_uncontrolled_at_s, "audit_len": len(self.audit),
                "collision_records": list(self._collision_records),
                "materials": dict(self._materials), "rotations": dict(self._rotations),
                "products": dict(self._products), "sites": dict(self._sites),
                "escaped": _copy_escaped(self._escaped), "flight": self._flight.copy(), "event_seq": self._event_seq}

    def _rollback(self, cp: dict) -> None:
        self._meta, self._events, self._pending = cp["meta"], cp["events"], []
        self._flight = cp["flight"]  # before the simulation is adopted: the collision callback depends on it
        self._event_seq = cp["event_seq"]  # ids of events of a rolled-back mutation were never seen
        self._collision_records = cp["collision_records"]
        self._materials, self._rotations, self._products = cp["materials"], cp["rotations"], cp["products"]
        self._sites = cp["sites"]
        self._escaped = cp["escaped"]
        self._resolver = MergeResolver(self._record_merge)
        self._resolver.heat_J, self._resolver.spin = cp["heat"], cp["spin"]
        self._adopt_sim(cp["sim"])
        self._history = cp["history"]
        self._history.rollback()
        self.controlled, self.first_uncontrolled_at_s = cp["controlled"], cp["first_unc"]
        del self.audit[cp["audit_len"]:]

    @contextlib.contextmanager
    def _mutation(self, guard: "CommitGuard | None", record: bool = True):
        """One committed mutation: lock, guard, (caller mutates), guard again, publish. Anything that goes wrong after
        the engine was touched restores the pre-mutation state; refusals raised before any change (ConflictError,
        NotFoundError) change nothing and need no restore. In step mode a committed change also records one history
        sample (`record=False` for reset/restore, which bring their own history)."""
        with self._guard():
            if guard is not None:
                guard()
            before = self._checkpoint()
            try:
                yield
                if guard is not None:
                    guard()  # last chance to refuse: the universe may have been deactivated while we worked
                if record and self._history.mode == "step":
                    self._record_history()
            except (ConflictError, NotFoundError):
                raise
            except SpaceflightError:
                self._rollback(before)  # a refusal: state exactly as before, and not a failure of the universe
                raise
            except BaseException as exc:
                self._rollback(before)
                if isinstance(exc, CodedError):
                    self._fail(exc.code, exc.detail)
                raise
            self._publish()

    def _adopt_sim(self, sim: rebound.Simulation) -> None:
        """Make `sim` the live simulation and (re-)register the Python callbacks, which are not part of a REBOUND copy."""
        sim.collision_resolve = self._collision_callback()
        sim.heartbeat = self._heartbeat
        self._recorder.reset()
        self._sim = sim

    def _adopt_history(self, history: HistoryBuffer) -> None:
        """Replace live history with a private copy of `history` under a new generation (invalidates client caches)."""
        fresh = history.copy()
        fresh.new_generation()
        self._history = fresh

    def _record_history(self) -> bool:
        by_id = self._particles_by_id()
        positions, meta = [], {}
        for body_id, m in self._meta.items():
            p = by_id[body_id]
            positions.append((body_id, p.x, p.y, p.z))
            meta[body_id] = {"name": m.name, "colorHex": m.color, "radiusM": p.r, "kind": m.kind,
                             "bodyType": m.body_type, "assetKey": m.asset_key,
                             "primaryId": m.primary_id}
        return self._history.record(self._sim.t, positions, meta)

    def _audit(self, op: str, body_id: str, changes: dict, physical: bool) -> None:
        if not self.audit_edits:
            return
        t = self._sim.t
        self.audit.append({"atSimulationTimeS": t, "atIso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "op": op, "bodyId": body_id, "changes": changes, "physical": physical})
        if physical and self.controlled:
            self.controlled, self.first_uncontrolled_at_s = False, t

    # ---------- snapshots ----------
    def _take_snapshot(self, revision: int | None = None) -> EngineSnapshot:
        return EngineSnapshot(
            owner=self._owner, sim=_copy_sim(self._sim), meta=dict(self._meta), events=list(self._events),
            heat_J=self._resolver.heat_J, spin={k: list(v) for k, v in self._resolver.spin.items()},
            history=self._history.copy(), controlled=self.controlled,
            first_uncontrolled_at_s=self.first_uncontrolled_at_s, simulation_time_s=self._sim.t,
            revision=self.revision if revision is None else revision,
            digest=_digest(self._sim, self._meta, self._history.mode, self._history.sample_interval_s, self._materials, self._rotations, self._products, self._sites,
                           self._flight.craft),
            body_count=len(self._meta), records=list(self._collision_records), materials=dict(self._materials),
            rotations=dict(self._rotations), products=dict(self._products), sites=dict(self._sites),
            escaped=_copy_escaped(self._escaped), flight=self._flight.copy())

    def capture_snapshot(self) -> EngineSnapshot:
        """A restorable copy of the current state; the live simulation is not touched or advanced."""
        with self._guard():
            return self._take_snapshot()

    def _apply_snapshot(self, snap: EngineSnapshot) -> None:
        """Make the live state a copy of `snap` (callers hold the lock and a rollback point)."""
        self._resolver = MergeResolver(self._record_merge)
        self._resolver.heat_J = snap.heat_J
        self._resolver.spin = {k: list(v) for k, v in snap.spin.items()}
        self._meta, self._events, self._pending = dict(snap.meta), list(snap.events), []
        self._collision_records = list(snap.records)
        self._materials, self._rotations, self._products = dict(snap.materials), dict(snap.rotations), dict(snap.products)
        self._sites = dict(snap.sites)
        self._escaped = _copy_escaped(snap.escaped)
        seq = self._flight.seq
        self._flight = snap.flight.copy()
        # ids of manoeuvre nodes and missions are never reused in one engine, also across a reset or a snapshot restore (a client
        # that cached a planned trajectory by mission id and plan revision must not be shown it for a different mission)
        self._flight.seq = max(self._flight.seq, seq)
        self._adopt_sim(_copy_sim(snap.sim))  # never reselect IAS15 here: that would discard its predictor state
        self._adopt_history(snap.history)
        self.controlled, self.first_uncontrolled_at_s = snap.controlled, snap.first_uncontrolled_at_s

    # ---------- saving (backend/storage.py) ----------
    def export_state(self, wait_s: float) -> dict | None:
        """The committed state and everything a snapshot leaves out, or None if the engine stays busy for `wait_s`."""
        if not self._lock.acquire(timeout=wait_s):
            return None
        try:
            return {"config": self.collision_config, "current": self._take_snapshot(), "initial": self._initial, "revision": self.revision,
                    "eventSeq": self._event_seq, "auditEdits": self.audit_edits, "audit": [dict(a) for a in self.audit],
                    "detection": dict(self.last_detection)}
        finally:
            self._lock.release()

    @classmethod
    def from_state(cls, state: dict, snapshots: list[EngineSnapshot]) -> "SimulationService":
        """The engine `export_state` described, at the same revision. `snapshots` are the user's: they become restorable here."""
        engine = cls(state["config"])
        with engine._guard():
            engine._apply_snapshot(state["current"])
            engine._initial = state["initial"]
            for snap in (engine._initial, *snapshots):
                snap.owner = engine._owner
            engine._event_seq, engine.audit_edits, engine.audit = state["eventSeq"], state["auditEdits"], state["audit"]
            engine.last_detection = state["detection"]
            engine.revision = state["revision"] - 1
            engine._publish()
        return engine

    def restore_snapshot(self, snap: EngineSnapshot, guard: "CommitGuard | None" = None) -> SimulationState:
        if snap.owner is not self._owner:
            raise ConflictError("this snapshot was taken in another universe and cannot be restored here")
        with self._mutation(guard, record=False):
            try:
                self._apply_snapshot(snap)
            except Exception as exc:  # noqa: BLE001 - reported as one coded failure; the checkpoint restores state
                raise CodedError(f"restore failed, nothing was changed: {exc}", code="restore_failed",
                                 status=500) from exc
        return self.snapshot()

    def load_bodies(self, bodies: list[InitialBody], *, history_mode: str = "grid",
                    sample_interval_s: float | None = None, max_history_points: int | None = None) -> None:
        """Install a preset/experiment initial state into an empty, unstarted engine, record history sample 0 and
        capture the initial snapshot that `reset` returns to."""
        with self._mutation(None, record=False):
            if self._sim.N != 0 or self._sim.t != 0.0 or self.revision != 0:
                raise ConflictError("bodies can only be loaded into an empty universe that has not been started")
            if len(bodies) > MAX_BODIES:
                raise ConflictError(f"body limit exceeded ({MAX_BODIES})")
            for b in bodies:
                values = (b.massKg, b.radiusM, *b.positionM, *b.velocityMPerS)
                if not all(math.isfinite(v) for v in values) or b.massKg <= 0 or b.radiusM <= 0:
                    raise ConflictError(f"invalid initial state for {b.id}")
                if b.id in self._meta:
                    raise ConflictError(f"duplicate body id {b.id}")
                add_named_particle(self._sim, b.id, m=b.massKg, r=b.radiusM, x=b.positionM[0], y=b.positionM[1], z=b.positionM[2],
                                   vx=b.velocityMPerS[0], vy=b.velocityMPerS[1], vz=b.velocityMPerS[2])
                self._meta[b.id] = BodyMeta(b.name, b.colorHex, b.kind, None, b.bodyType or default_body_type(b.kind),
                                            b.assetKey, b.primaryId)
            select_ias15(self._sim)
            kwargs = {} if max_history_points is None else {"max_points": max_history_points}
            self._history = HistoryBuffer(history_mode, sample_interval_s, **kwargs)
            self._record_history()
        self._initial = self._take_snapshot()

    @classmethod
    def from_snapshot(cls, snap: EngineSnapshot, *, transform: Callable | None = None, history_mode: str = "grid",
                      sample_interval_s: float | None = None,
                      collision_config: CollisionConfig | None = None) -> "SimulationService":
        """A new, fully independent engine that starts from a copy of `snap` (optionally `transform`ed: a function
        that edits the private REBOUND copy), with its own initial snapshot and history sample 0."""
        if history_mode == "grid" and snap.simulation_time_s != 0.0:
            raise ConflictError("a grid-history run must start at t = 0")
        engine = cls(collision_config)
        with engine._guard():
            engine._resolver = MergeResolver(engine._record_merge)
            engine._resolver.heat_J = snap.heat_J
            engine._resolver.spin = {k: list(v) for k, v in snap.spin.items()}
            engine._meta, engine._events = dict(snap.meta), list(snap.events)
            engine._collision_records = list(snap.records)
            engine._materials, engine._rotations, engine._products = dict(snap.materials), dict(snap.rotations), dict(snap.products)
            engine._sites = dict(snap.sites)
            engine._escaped = _copy_escaped(snap.escaped)
            engine._flight = snap.flight.copy()
            sim = _copy_sim(snap.sim)
            if transform is not None:
                transform(sim)
            select_ias15(sim)
            engine._adopt_sim(sim)
            engine._history = HistoryBuffer(history_mode, sample_interval_s)
            engine._record_history()
            engine._publish()
            engine._initial = engine._take_snapshot()
        return engine

    def _collision_callback(self):
        """The REBOUND collision callback of this engine's mode: resolve in place (legacy) or only record (deferred, stop-on-contact).
        A legacy universe that holds a spacecraft records that spacecraft's contacts instead of merging them."""
        if self._deferred or self._stop_mode:
            return self._recorder.resolve
        return self._flight_legacy_callback if self._flight.craft else self._resolver.resolve

    def _new_sim(self, records: list[dict], t: float) -> rebound.Simulation:
        sim = rebound.Simulation()
        sim.units = ("m", "s", "kg")
        sim.G = G_SI  # after `units`, which would otherwise set REBOUND's 6.67408e-11
        sim.rand_seed = RAND_SEED
        select_ias15(sim)
        sim.t = t
        for r in records:
            add_named_particle(sim, r["name"], **{k: v for k, v in r.items() if k != "name"})
        sim.collision = "line"
        sim.collision_resolve = self._collision_callback()
        self._recorder.reset()
        sim.heartbeat = self._heartbeat  # watchdog: runs once per internal step, may stop a stalled integrate
        return sim

    def reset(self, guard: "CommitGuard | None" = None) -> SimulationState:
        """Return to the initial state: empty for a sandbox, the loaded preset/experiment state otherwise. History
        goes back to sample 0 under a new generation. Event ids keep counting (never reused)."""
        with self._mutation(guard, record=False):
            self._apply_snapshot(self._initial)
        return self.snapshot()

    # ---------- reads ----------
    def snapshot(self) -> SimulationState:
        """The last committed state. Never waits for a running step and never shows a half-advanced state."""
        return self._pub[0].model_copy(deep=True)

    def published(self) -> tuple[SimulationState, int]:
        """The last committed state together with its revision, read as one unit."""
        state, revision = self._pub
        return state.model_copy(deep=True), revision

    def events(self) -> list[Event]:
        return list(self._events)  # one atomic list copy; steps only append/trim after they succeed

    def _particle(self, body_id: str):
        """Look a body up by scanning, not through REBOUND's name hash table: after a removal (every merger) the
        table is stale and REBOUND emits "Name hash table needs repairs" on the next by-name access."""
        for p in self._sim.particles:
            if p.name == body_id:
                return p
        raise NotFoundError(f"unknown body id: {body_id}")

    def _particles_by_id(self) -> dict:
        return {p.name: p for p in self._sim.particles}

    def _body(self, body_id: str, p, classes: dict | None = None, flight: tuple | None = None) -> Body:
        meta = self._meta[body_id]
        extra = {}
        if body_id in self._flight.craft:
            hierarchy, names = flight if flight is not None else (self._flight_hierarchy(), self._flight_names())
            extra["spacecraft"] = self._flight_spacecraft_out(body_id, p, hierarchy, names)
        if classes and body_id in classes:
            extra["fragmentClass"] = classes[body_id]
        material = self._materials.get(body_id)
        if material is not None:
            extra["material"] = MaterialSpec.model_validate(material.to_dict())
        rotation = self._rotations.get(body_id)
        if rotation is not None:
            t = self._sim.t
            extra["spinRadPerS"] = Vec3(**rotation.omega_rad_per_s.to_dict())
            extra["orientation"] = OrientationSpec(quaternion=list(rot.orientation_at(rotation, t)), epochS=t)
        product = self._products.get(body_id)
        if product is not None:
            representation, origin, descriptor = product
            if representation != "body":
                extra["representation"] = representation
            if origin is not None:
                extra["originEventId"] = origin
            if descriptor is not None:
                extra["debris"] = DebrisSpec.model_validate(descriptor.to_dict())
        return Body(id=body_id, name=meta.name, massKg=p.m, radiusM=p.r,
                    positionM=Vec3(x=p.x, y=p.y, z=p.z), velocityMPerS=Vec3(x=p.vx, y=p.vy, z=p.vz),
                    colorHex=meta.color, kind=meta.kind, catalogueEntryId=meta.catalogue_id,
                    bodyType=meta.body_type, assetKey=meta.asset_key, primaryId=meta.primary_id, **extra)

    def _snapshot(self) -> SimulationState:
        by_id = self._particles_by_id()
        # Bodies are returned in creation order regardless of REBOUND's internal array order.
        classes = self._classify(by_id) if self._deferred else {}
        book = self._flight
        flight = (self._flight_hierarchy(), self._flight_names()) if (book.craft or book.missions) else None
        bodies = [self._body(i, by_id[i], classes, flight) for i in self._meta]
        # Same particle read as `bodies`, under the caller's lock: the diagnostics describe exactly this state.
        diagnostics = compute_diagnostics(
            [(b.massKg, (b.positionM.x, b.positionM.y, b.positionM.z),
              (b.velocityMPerS.x, b.velocityMPerS.y, b.velocityMPerS.z)) for b in bodies],
            [self._resolver.spin[i] for i in self._meta if i in self._resolver.spin], G_SI,
            [rot.spin_angular_momentum(self._rotations[i]) for i in self._meta if i in self._rotations],
            self._escaped or None)
        return SimulationState(status="paused", simulationTimeS=self._sim.t, bodies=bodies, diagnostics=diagnostics,
                               spaceflight=self._flight_state_out(flight[0] if flight else None), halt=self._flight_halt_out())

    # ---------- debris lifecycle (collision engine, Stage 7) ----------
    def _lifecycle_bodies(self, by_id: dict) -> list:
        return [lifecycle.Mass(i, by_id[i].m, (by_id[i].x, by_id[i].y, by_id[i].z), (by_id[i].vx, by_id[i].vy, by_id[i].vz), by_id[i].r)
                for i in self._meta]

    def _product_ids(self) -> set:
        return {i for i, v in self._products.items() if v[0] in ("fragment", "debris-parcel") and i in self._meta}

    def _remnant_of(self, product_ids: set) -> dict:
        """product id -> id of the largest remnant its event produced (if that body still exists)."""
        by_event = {r.event_id: r for r in self._collision_records if r.result is not None}
        out = {}
        for pid in product_ids:
            record = by_event.get(self._products[pid][1])
            if record is None:
                continue
            bodies = [b for b in (*record.result.transformed, *record.result.created) if b.representation == "body" and b.id in self._meta]
            if bodies:
                out[pid] = max(bodies, key=lambda b: (b.mass_kg, b.id)).id
        return out

    def _classify(self, by_id: dict) -> dict:
        """Dynamical class of every fragment and parcel (computed from the present state; BE-DYN)."""
        products = self._product_ids()
        if not products:
            return {}
        return lifecycle.classify_all(self._lifecycle_bodies(by_id), products, self._remnant_of(products), G_SI)

    def _event_lineage(self, event_id: str):
        for r in reversed(self._collision_records):
            if r.event_id == event_id:
                return r.root_event_id, r.generation
        return None

    def _remove_escaped(self) -> None:
        """The explicit escape rule: an escaping product farther than the removal radius leaves the simulation; its mass, momentum and
        angular momentum (orbital about the origin, plus spin) go to the escaped-material ledger (conserved totals)."""
        products = self._product_ids()
        if not products:
            return
        by_id = self._particles_by_id()
        bodies = self._lifecycle_bodies(by_id)
        classes = lifecycle.classify_all(bodies, products, self._remnant_of(products), G_SI)
        gone = lifecycle.removal_candidates(bodies, products, classes, self.collision_config.escape_removal_radius_factor)
        if not gone:
            return
        ledger = self._escaped or {"massKg": 0.0, "momentumKgMPerS": [0.0] * 3, "angularMomentumKgM2PerS": [0.0] * 3, "bodies": []}
        for body_id in gone:
            p = by_id[body_id]
            ledger["massKg"] += p.m
            for a, (v) in enumerate((p.vx, p.vy, p.vz)):
                ledger["momentumKgMPerS"][a] += p.m * v
            r, v = (p.x, p.y, p.z), (p.vx, p.vy, p.vz)
            cross = (r[1] * v[2] - r[2] * v[1], r[2] * v[0] - r[0] * v[2], r[0] * v[1] - r[1] * v[0])
            extra = [0.0] * 3
            rotation = self._rotations.pop(body_id, None)
            if rotation is not None:
                extra = list(rot.spin_angular_momentum(rotation))
            booked = self._resolver.spin.pop(body_id, [0.0] * 3)
            for a in range(3):
                ledger["angularMomentumKgM2PerS"][a] += p.m * cross[a] + extra[a] + booked[a]
            ledger["bodies"].append((body_id, p.m))
            self._sim.remove(self._particle(body_id).index)
            del self._meta[body_id]
            self._materials.pop(body_id, None)
            self._products.pop(body_id, None)
            self._sites.pop(body_id, None)
        self._escaped = ledger
        select_ias15(self._sim)
        self._history.bump_segment()

    # ---------- materials and rotation (collision engine, Stage 2) ----------
    @staticmethod
    def _rotation_problem(code: str, detail: str) -> CodedError:
        return CodedError(detail, code=code, status=422)

    def _make_rotation(self, ref: MaterialRef | None, spin, orientation, mass_kg: float, radius_m: float) -> RotationState:
        """A rotation state for a body. Only a body whose material profile supplies a sourced moment-of-inertia factor can
        have one (DQ-2: no spin state otherwise, in any mode). Validated, never repaired."""
        k = moment_of_inertia_factor(ref)
        if k is None:
            why = ("has no material" if ref is None
                   else f"has material profile {ref.profile_id}, which has no sourced moment of inertia factor")
            raise self._rotation_problem(
                "rotation_requires_material", f"a spin or orientation needs a material with a moment of inertia: the body {why}")
        omega = (0.0, 0.0, 0.0) if spin is None else (spin.x, spin.y, spin.z)
        q0, t0 = rot.IDENTITY, self._sim.t
        if orientation is not None:
            q0, t0 = tuple(orientation.quaternion), orientation.epochS
        try:
            return RotationState(omega_rad_per_s=ContractVec3.of(omega), q0=q0, t0_s=t0,
                                 moment_of_inertia_kg_m2=k * mass_kg * radius_m * radius_m)
        except ContractError as exc:
            raise self._rotation_problem("rotation_invalid", f"invalid orientation or spin: {exc}") from exc

    # ---------- CRUD ----------
    def add_body(self, data: BodyCreate, guard: "CommitGuard | None" = None) -> Body:
        with self._mutation(guard):
            if len(self._meta) >= MAX_BODIES:
                raise ConflictError(f"body limit reached ({MAX_BODIES})")
            self._require_free(data.positionM, data.radiusM, ignore_id=None)
            ref = resolve_material(data.material.model_dump() if data.material is not None else None)
            new_rotation = None
            if data.spinRadPerS is not None or data.orientation is not None:
                new_rotation = self._make_rotation(ref, data.spinRadPerS, data.orientation, data.massKg, data.radiusM)
            body_id = f"body-{uuid.uuid4().hex[:12]}"
            while body_id in self._meta:
                body_id = f"body-{uuid.uuid4().hex[:12]}"
            add_named_particle(self._sim, body_id, m=data.massKg, r=data.radiusM, x=data.positionM.x, y=data.positionM.y,
                               z=data.positionM.z, vx=data.velocityMPerS.x, vy=data.velocityMPerS.y,
                               vz=data.velocityMPerS.z)
            self._meta[body_id] = BodyMeta(data.name, data.colorHex, data.kind, data.catalogueEntryId,
                                            data.bodyType or default_body_type(data.kind), data.assetKey)
            if ref is not None:
                self._materials[body_id] = ref
            if new_rotation is not None:
                self._rotations[body_id] = new_rotation
            select_ias15(self._sim)  # reset integrator state after a structural change
            self._history.bump_segment()
            self._flight.physics_epoch += 1
            self._flight_evaluate()
            self._audit("add", body_id, {"name": data.name, "massKg": data.massKg, "radiusM": data.radiusM,
                                          "positionM": [data.positionM.x, data.positionM.y, data.positionM.z],
                                          "velocityMPerS": [data.velocityMPerS.x, data.velocityMPerS.y,
                                                            data.velocityMPerS.z]}, True)
        return self._body(body_id, self._particle(body_id))

    def update_body(self, body_id: str, patch: BodyUpdate, guard: "CommitGuard | None" = None) -> Body:
        with self._mutation(guard):
            self._require_known(body_id)
            p = self._particle(body_id)
            fields = patch.model_fields_set
            if body_id in self._flight.craft:
                blocked = sorted(fields & {"massKg", "kind", "bodyType", "assetKey", "material", "spinRadPerS"})
                if blocked:  # refused before anything changed
                    raise ConflictError(f"{', '.join(blocked)} cannot be edited on a spacecraft through the body route "
                                        "(its mass is dry mass + propellant: edit those through the spacecraft route)")
            new_pos = patch.positionM if "positionM" in fields else Position3(x=p.x, y=p.y, z=p.z)
            new_radius = patch.radiusM if "radiusM" in fields else p.r
            if "positionM" in fields or "radiusM" in fields:
                self._require_free(new_pos, new_radius, ignore_id=body_id)  # validate before mutating anything
            changes: dict = {}
            old_meta = self._meta[body_id]
            try:  # the merged kind/bodyType must stay consistent; omitted fields keep their current value
                check_kind_body_type(patch.kind if "kind" in fields else old_meta.kind,
                                     patch.bodyType if "bodyType" in fields else old_meta.body_type)
            except ValueError as exc:
                raise ConflictError(str(exc)) from exc
            old_ref = self._materials.get(body_id)
            new_ref = old_ref
            if "material" in fields:
                new_ref = resolve_material(patch.material.model_dump() if patch.material is not None else None)
            old_rot = self._rotations.get(body_id)
            new_rot = old_rot
            mass_after = patch.massKg if "massKg" in fields else p.m
            if "spinRadPerS" in fields:
                new_rot = (None if patch.spinRadPerS is None
                           else self._make_rotation(new_ref, patch.spinRadPerS, None, mass_after, new_radius))
            elif old_rot is not None and ("massKg" in fields or "radiusM" in fields or "material" in fields):
                k = moment_of_inertia_factor(new_ref)
                if k is None:
                    raise self._rotation_problem(
                        "rotation_requires_material",
                        "this material change would leave a rotating body without a moment of inertia; clear its spin in the same request")
                new_rot = rot.with_inertia(old_rot, self._sim.t, k * mass_after * new_radius * new_radius)
            if "massKg" in fields:
                changes["massKg"] = [p.m, patch.massKg]
            if "radiusM" in fields:
                changes["radiusM"] = [p.r, patch.radiusM]
            if "positionM" in fields:
                changes["positionM"] = [[p.x, p.y, p.z], [patch.positionM.x, patch.positionM.y, patch.positionM.z]]
            if "velocityMPerS" in fields:
                changes["velocityMPerS"] = [[p.vx, p.vy, p.vz], [patch.velocityMPerS.x, patch.velocityMPerS.y,
                                                                 patch.velocityMPerS.z]]
            physical = bool(changes)
            for key, old in (("name", old_meta.name), ("colorHex", old_meta.color), ("kind", old_meta.kind),
                             ("bodyType", old_meta.body_type), ("assetKey", old_meta.asset_key)):
                if key in fields:
                    changes[key] = [old, getattr(patch, key)]
            if "material" in fields:
                changes["material"] = [None if old_ref is None else old_ref.to_dict(), None if new_ref is None else new_ref.to_dict()]
            if "spinRadPerS" in fields:
                changes["spinRadPerS"] = [None if old_rot is None else list(old_rot.omega_rad_per_s.as_tuple()),
                                          None if new_rot is None else list(new_rot.omega_rad_per_s.as_tuple())]
            for table, value in ((self._materials, new_ref), (self._rotations, new_rot)):
                if value is None:
                    table.pop(body_id, None)
                else:
                    table[body_id] = value
            if "massKg" in fields:
                p.m = patch.massKg
            if "radiusM" in fields:
                p.r = patch.radiusM
            if "positionM" in fields:
                p.x, p.y, p.z = patch.positionM.x, patch.positionM.y, patch.positionM.z
            if "velocityMPerS" in fields:
                p.vx, p.vy, p.vz = patch.velocityMPerS.x, patch.velocityMPerS.y, patch.velocityMPerS.z
            meta = self._meta[body_id]
            self._meta[body_id] = meta._replace(
                name=patch.name if "name" in fields else meta.name,
                color=patch.colorHex if "colorHex" in fields else meta.color,
                kind=patch.kind if "kind" in fields else meta.kind,
                body_type=patch.bodyType if "bodyType" in fields else meta.body_type,
                asset_key=patch.assetKey if "assetKey" in fields else meta.asset_key)
            if physical:
                select_ias15(self._sim)
                self._history.bump_segment()
                self._flight_body_edited(body_id)
                self._flight_evaluate()
            self._audit("update", body_id, changes, physical)
        return self._body(body_id, self._particle(body_id))

    def delete_body(self, body_id: str, guard: "CommitGuard | None" = None) -> None:
        with self._mutation(guard):
            self._require_known(body_id)
            self._sim.remove(self._particle(body_id).index)
            del self._meta[body_id]
            self._materials.pop(body_id, None)
            self._rotations.pop(body_id, None)
            self._products.pop(body_id, None)
            self._sites.pop(body_id, None)
            self._resolver.spin.pop(body_id, None)
            self._flight_body_removed(body_id)
            self._flight_evaluate()
            select_ias15(self._sim)
            self._history.bump_segment()
            self._audit("delete", body_id, {}, True)

    def _require_known(self, body_id: str) -> None:
        if body_id not in self._meta:
            raise NotFoundError(f"unknown body id: {body_id}")

    def _require_free(self, pos: Position3, radius: float, ignore_id: str | None) -> None:
        """Reject a body whose sphere would overlap another one (a zero-separation start corrupts the engine)."""
        for other_id, q in self._particles_by_id().items():
            if other_id == ignore_id:
                continue
            d = math.dist((pos.x, pos.y, pos.z), (q.x, q.y, q.z))
            if d < radius + q.r:
                raise ConflictError(f"body would overlap {other_id} (centre distance {d:.6g} m < {radius + q.r:.6g} m)")

    # ---------- stepping ----------
    def step(self, dt_s: float, guard: "CommitGuard | None" = None) -> StepResponse:
        with self._guard():
            if guard is not None:
                guard()
            if self._flight.halt is not None:  # stop-on-contact: nothing advances until the contact is removed
                raise SpaceflightError(self._flight_halt_out().message, code="simulation_halted")
            before = self._capture()
            self._pending = []
            self.last_detection = dict(EMPTY_DETECTION)
            t0 = self._sim.t
            fell_back = False
            for _attempt in (0, 1):
                self._collision_engine_failed = False
                self._step_material_dropped = False
                try:
                    self._timed_out = False
                    self._step_resolutions = 0
                    self._contact_frames = []
                    self._budget_hit = False
                    self._halted_now = False
                    self._deadline = self._clock() + self.step_time_limit_s
                    self._advance(t0 + dt_s)
                    if self._deferred:
                        self._remove_escaped()
                    self._verify_finite()
                    self._flight_evaluate()  # missions are judged on the state this step produced
                    if guard is not None:
                        try:
                            guard()  # commit point: refuse (and roll back) if the universe was deactivated meanwhile
                        except CodedError as refused:
                            raise StepCancelled() from refused
                    if self._history.mode == "step":
                        self._record_history()  # one sample per committed step
                except Exception as exc:  # noqa: BLE001 - restore, then report as one failure type
                    self._restore(before)
                    self._history.rollback()
                    if isinstance(exc, StepTimeoutError):
                        logger.warning("%s", exc)
                        self._fail("step_timeout", str(exc))
                        raise
                    if isinstance(exc, StepCancelled):
                        self._fail(exc.code, exc.detail)
                        raise
                    if self.FALLBACK_TO_MERGE and self._deferred and _attempt == 0 and self._collision_engine_failed:
                        # The collision engine failed: never surface that. Redo THIS step from the restored state with the
                        # plain merge resolver (every contact merges) and tell the caller through a warning. The configured
                        # mode is restored when the step ends (H1): the retry never outlives the step it repairs.
                        logger.exception("collision engine failed; retrying the step with merge-only collisions")
                        self._deferred = False
                        self._sim.collision_resolve = self._collision_callback()
                        fell_back = True
                        continue
                    if fell_back:  # the merge-only retry failed too: this was not the collision engine's fault
                        self._deferred = True
                        self._sim.collision_resolve = self._collision_callback()
                    logger.exception("simulation step failed; state restored")
                    self._fail("step_failed", str(exc))
                    raise SimulationFailure(f"simulation step failed and was rolled back: {exc}") from exc
                break
            if fell_back:  # the merge-only retry succeeded: later steps resolve contacts in the configured mode again (H1)
                self._deferred = True
                self._sim.collision_resolve = self._collision_callback()
            events = self._pending
            self._pending = []
            self._events.extend(events)
            del self._events[:-MAX_EVENTS_KEPT]
            self._publish()
            state = self._snapshot()
            warnings = ["collision_budget_reached"] if self._budget_hit else []
            if fell_back:
                warnings.append("collisions_merged_fallback")
            if self._step_material_dropped:
                warnings.append("product_material_unspecified")
            if self._halted_now:
                warnings.append("collision_stopped")
            detection = None
            if self.last_detection["degradedChunks"] > 0:  # M3: a possible missed contact is reported, never silent
                warnings.append("collision_detection_degraded")
                detection = DetectionSummary(**self.last_detection)
            return StepResponse(**state.model_dump(), advancedS=self._sim.t - t0, events=events, warnings=warnings, detection=detection,
                                contactFrames=self._contact_frames)

    def _heartbeat(self, sim_ptr) -> None:
        """REBOUND calls this after every internal step. Past the deadline it stops `integrate`, which is the only
        way to interrupt an engine stall (a step-size collapse never returns on its own)."""
        dt = abs(sim_ptr.contents.dt_last_done)
        if dt > self._chunk_max_dt:
            self._chunk_max_dt = dt  # the detection criterion is judged on internal steps (_note_chunk)
        self._step_guard.beat(sim_ptr.contents)
        if self._cancel.is_set():
            sim_ptr.contents.stop()
        elif self._clock() > self._deadline:
            self._timed_out = True
            sim_ptr.contents.stop()

    def _check_deadline(self) -> None:
        if self._cancel.is_set():
            raise StepCancelled()
        if self._timed_out or self._clock() > self._deadline:
            raise StepTimeoutError(
                f"step exceeded its {self.step_time_limit_s:g} s wall-clock budget; "
                "state was not advanced (retry with a smaller dtS)")

    def _advance(self, target: float) -> None:
        """Advance to `target`. In grid-history mode every k * interval inside the step is an integration target, so
        the engine lands exactly on it and the state there is recorded."""
        history = self._history
        if self._flight_touching():
            return  # stop-on-contact: a pair is already in contact and closing; nothing advances
        while True:
            grid = history.next_grid_time()
            sub = grid if (grid is not None and grid <= target) else target
            self._flight_advance(sub)  # == _advance_to(sub) unless a manoeuvre node lies on the way
            if self._budget_hit or self._halted_now:
                break  # DQ-10 (a) / stop-on-contact: the step ends at the current time, committed, advancedS < dtS
            if grid is not None and sub == grid:
                self._record_history()
            if sub >= target:
                break

    def _advance_to(self, target: float) -> None:
        sim = self._sim
        if sim.N == 0:
            sim.t = target  # nothing to integrate; time still advances
            return
        floor = (target - sim.t) / MAX_CHUNKS_PER_STEP
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            while sim.t < target:
                self._check_deadline()
                if sim.N == 1 and not (self._flight.maneuvers and self._flight.executing()):
                    self._drift_lone_body(target)  # no force acts: exact, and IAS15 would warn spuriously
                    break
                remaining = target - sim.t
                limit = self._chunk_limit()
                chunk = max(limit, floor)
                nxt = target if chunk >= remaining * (1 - 1e-9) else sim.t + chunk
                self._chunk_max_dt = 0.0
                self._flight_integrate(nxt)  # sim.integrate(nxt), plus the thrust of any burning engine
                self._check_deadline()  # an integrate stopped by the watchdog returns early
                self._note_chunk(limit, chunk)
                if self._flight_halt_contacts():
                    break  # stop-on-contact: the step ends here, at the contact
                if self._deferred:
                    self._resolve_contacts(nxt)
                    if self._budget_hit or self._halted_now:
                        break
                if self._resolver.errors:
                    raise RuntimeError("collision resolver failed:\n" + self._resolver.errors[-1])
        for w in caught:
            logger.warning("REBOUND warning during step: %s", w.message)

    def _note_chunk(self, limit: float, chunk: float) -> None:
        """Record whether the chunk just integrated respected the curvature criterion `line` detection relies on (D-063).

        REBOUND's `line` mode sweeps a straight segment over each INTERNAL IAS15 step, so the criterion applies to those steps; the
        chunk length is only an upper bound on them. A chunk the MAX_CHUNKS_PER_STEP floor made longer than the limit is counted in
        `chunksAboveLimit`, but detection is degraded (counted in `degradedChunks`, flagged in the impact state, never silent) only
        when an internal step itself exceeded the limit. Before D-063 every such chunk was reported degraded although IAS15 had taken
        steps far below the limit (measured: 37.7 s against a 455 s limit for two Earths at contact). The curvature error scales with
        the step length squared, so the achieved ratio is (step / limit)^2."""
        longest = min(chunk, self._chunk_max_dt) if self._chunk_max_dt > 0.0 else chunk
        if chunk > limit * (1.0 + 1e-12):
            self.last_detection["chunksAboveLimit"] += 1
        self._chunk_satisfied = longest <= limit * (1.0 + 1e-12)
        if not self._chunk_satisfied:
            ratio = math.inf if limit <= 0.0 else (longest / limit) ** 2
            self.last_detection["degradedChunks"] += 1
            self.last_detection["worstCurvatureRatio"] = max(self.last_detection["worstCurvatureRatio"], ratio)

    def _resolve_contacts(self, nxt: float) -> None:
        """Mode "outcome-v1": `integrate` was stopped by the contact recorder (or finished). Resolve every recorded pair,
        then resume integrating to the same target until no new contact is recorded. Each pass removes at least one body or
        drops only stale pairs, so the pass count is bounded; the bound is a safety net against an engine stall (probe P2)."""
        sim = self._sim
        passes = 0
        while True:
            try:
                if self._recorder.errors:
                    raise RuntimeError("contact detection failed:\n" + self._recorder.errors[-1])
                pending = self._recorder.take()
                if not pending:
                    return
                passes += 1
                if passes > MAX_BODIES + 8:
                    raise RuntimeError("collision resolution did not converge")
                masses = {p.name: p.m for p in sim.particles}
                queued = len(self._pending)
                report = self._collision_engine.resolve_batch(
                    sim, pending, ledger=self._resolver, on_merge=self._record_merge, event_seq=lambda: self._event_seq,
                    chunk_criterion_satisfied=self._chunk_satisfied,
                    extras=lambda body_id: (self._contact_material(body_id), self._rotations.get(body_id)),
                    emit_collision=self._emit_collision, apply_state=self._apply_state,
                    parcel_count=lambda: sum(1 for v in self._products.values() if v[0] == "debris-parcel"),
                    lineage=self._event_lineage, representation=lambda body_id: self._products.get(body_id, ("body",))[0])
            except Exception:
                # H1: only a failure of contact detection/resolution may be retried with merge-only collisions (step())
                self._collision_engine_failed = True
                raise
            self._note_contact_frame(report, masses, [e.id for e in self._pending[queued:]])
            self._collision_records.extend(report.records)
            trim_collision_records(self._collision_records)
            self._step_resolutions += report.resolved
            if self._step_resolutions >= self.collision_config.max_resolutions_per_step and sim.t < nxt:
                self._budget_hit = True  # DQ-10 (a), D-051: stop here; anything still touching is detected at the start of the next step
                return
            if sim.N < 2 or sim.t >= nxt:
                return
            # M3: the rest of this chunk is integrated after a structural change; judge its internal steps against the curvature limit
            # of the changed system (diagnostic only: the integration itself is unchanged)
            limit, start = self._chunk_limit(), sim.t
            self._chunk_max_dt = 0.0
            self._flight_integrate(nxt)
            self._check_deadline()
            self._note_chunk(limit, sim.t - start)
            if self._flight_halt_contacts():
                return

    def _note_contact_frame(self, report, masses: dict[str, float], event_ids: list[str]) -> None:
        """Keep the system just before and just after the contacts resolved in one detection pass, for drawing (D-072). Read-only."""
        contact = report.first_contact
        if contact is None or not event_ids or len(self._contact_frames) >= MAX_CONTACT_FRAMES_PER_STEP:
            return
        def point(body_id, mass, r, v):
            return MotionPoint(id=body_id, massKg=mass, positionM=Vec3(x=r[0], y=r[1], z=r[2]), velocityMPerS=Vec3(x=v[0], y=v[1], z=v[2]))
        self._contact_frames.append(ContactFrame(
            eventIds=event_ids, contactTimeS=contact.time_s, before=[point(i, masses[i], r, v) for i, (r, v) in contact.states.items() if i in masses],
            resolvedTimeS=self._sim.t, after=[point(p.name, p.m, (p.x, p.y, p.z), (p.vx, p.vy, p.vz)) for p in self._sim.particles]))

    def _contact_material(self, body_id: str) -> MaterialRef | None:
        """The material a contact uses: the body's own, else the one assumed from its body type (never stored on the body, D-072)."""
        own = self._materials.get(body_id)
        if own is not None or not self.ASSUME_MATERIALS:
            return own
        meta = self._meta.get(body_id)
        return None if meta is None else assumed_material(meta.body_type)

    def _emit_collision(self, event: CollisionEvent) -> None:
        """Called by the engine while the step lock is held: number and queue a `collision` event (ids share the counter with `evt-`)."""
        self._event_seq += 1
        if event.id != f"col-{self._event_seq}":
            raise RuntimeError(f"collision event id {event.id} does not match the event counter {self._event_seq}")
        self._pending.append(CollisionEventOut.model_validate(event.to_dict()))

    def _apply_state(self) -> ApplyState:
        def make_meta(parent: BodyMeta, new_id: str, role: str) -> BodyMeta:
            if role == "parcel":
                return BodyMeta(f"Debris of {parent.name}", parent.color, "planet", None, "asteroid", None, None)
            if role == "fragment":
                return BodyMeta(f"{parent.name} fragment", parent.color, "planet", None, "asteroid", None, None)
            return BodyMeta(f"{parent.name} remnant", parent.color, parent.kind, None, parent.body_type, None, None)

        return ApplyState(sim=self._sim, meta=self._meta, materials=self._materials, rotations=self._rotations, products=self._products, sites=self._sites,
                          ledger=self._resolver, make_meta=make_meta, bump_segment=self._history.bump_segment)

    def surface(self, body_id: str) -> tuple[float, float, tuple]:
        """(body radius [m], simulation time [s], the body's impact sites) from the last committed state (read-only, Stage 6)."""
        state, _ = self.published()
        body = next((b for b in state.bodies if b.id == body_id), None)
        if body is None:
            raise NotFoundError(f"unknown body id: {body_id}")
        return body.radiusM, state.simulationTimeS, tuple(self._sites.get(body_id, ()))

    def collision_state(self):
        """The versioned `CollisionState` of this universe (D-054): a read-only value with a canonical JSON form. Nothing is written
        anywhere and no loader exists: OD-5 (no persistence across restarts) stands."""
        from backend.impact.collision_state import build_collision_state

        with self._guard():
            return build_collision_state(self.collision_config, self._event_seq, self._materials, self._rotations, self._products, self._sites,
                                         self._collision_records, self._escaped, self._resolver.spin, self._resolver.heat_J)

    def collision_records(self) -> list:
        """Committed collision records, oldest first (mode "outcome-v1" only; empty in "legacy-merge")."""
        return list(self._collision_records)

    def _drift_lone_body(self, target: float) -> None:
        """A single body feels no force, so uniform motion is exact. REBOUND's IAS15 convergence test divides by
        the acceleration norm, which is zero here, and then always reports non-convergence (context/WORKLOG.md)."""
        sim = self._sim
        dt = target - sim.t
        p = sim.particles[0]
        p.x, p.y, p.z = p.x + p.vx * dt, p.y + p.vy * dt, p.z + p.vz * dt
        sim.t = target

    def _chunk_limit(self) -> float:
        """Longest chunk keeping a_rel*dt^2/8 <= CURVATURE_FRACTION * contact distance for every pair, except that a
        pair which provably cannot reach contact within a longer chunk (current gap, closing speed and relative
        acceleration, with a factor-2 margin) is allowed that longer chunk instead. Without this relief a system of
        moons, whose pairs are tiny in contact distance but never approach, is forced into ~500 s chunks."""
        ps = [(p.m, p.r, (p.x, p.y, p.z), (p.vx, p.vy, p.vz)) for p in self._sim.particles]
        n = len(ps)
        if n < 2:
            return math.inf
        acc = [[0.0, 0.0, 0.0] for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                d = [ps[j][2][k] - ps[i][2][k] for k in range(3)]
                r2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
                if r2 == 0.0:
                    return 0.0  # coincident centres: caught by the finiteness check / floor
                f = G_SI / (r2 * math.sqrt(r2))
                for k in range(3):
                    acc[i][k] += f * ps[j][0] * d[k]
                    acc[j][k] -= f * ps[i][0] * d[k]
        limit = math.inf
        for i in range(n):
            for j in range(i + 1, n):
                a_rel = math.dist(acc[i], acc[j])
                if a_rel > 0.0:
                    contact = ps[i][1] + ps[j][1]
                    pair = math.sqrt(8.0 * CURVATURE_FRACTION * contact / a_rel)
                    gap = math.dist(ps[i][2], ps[j][2]) - contact
                    if gap > 0.0:
                        v_rel = math.dist(ps[i][3], ps[j][3])
                        # latest time before which gap - v_rel*t - a_rel*t^2/2 stays positive, halved for margin
                        clear = 0.5 * (-v_rel + math.sqrt(v_rel * v_rel + 2.0 * a_rel * gap)) / a_rel
                        pair = max(pair, clear)
                    limit = min(limit, pair)
        return limit

    def _verify_finite(self) -> None:
        for p in self._sim.particles:
            if not all(math.isfinite(v) for v in (p.x, p.y, p.z, p.vx, p.vy, p.vz, p.m, p.r)):
                raise ArithmeticError(f"non-finite state for {p.name}")
        if not math.isfinite(self._sim.t):
            raise ArithmeticError("non-finite simulation time")

    def _record_merge(self, ev: dict) -> None:
        """Called from inside the collision callback while the step lock is held."""
        self._event_seq += 1
        event = Event(id=f"evt-{self._event_seq}", type="merger", spinAddedKgM2PerS=Vec3(
            x=ev["spinAddedKgM2PerS"][0], y=ev["spinAddedKgM2PerS"][1], z=ev["spinAddedKgM2PerS"][2]),
            **{k: v for k, v in ev.items() if k != "spinAddedKgM2PerS"})
        self._pending.append(event)
        self._meta.pop(event.bodyIds[1], None)  # absorbed body no longer exists
        self._merge_collision_state(event.resultBodyId, event.bodyIds[1])
        survivor = self._meta.get(event.resultBodyId)
        if survivor is not None:  # a merger product is a new body: no inherited asset, generic type (kind is kept)
            self._meta[event.resultBodyId] = survivor._replace(body_type=default_body_type(survivor.kind),
                                                               asset_key=None, primary_id=None)
        self._history.bump_segment()  # the path is discontinuous here

    def _merge_collision_state(self, survivor_id: str, absorbed_id: str) -> None:
        """What a legacy merger does with the Stage 2 side tables (only bodies that HAVE such state are affected, so every
        pre-Stage-2 universe is unchanged). The remnant has no rotation model: the spin angular momentum I*omega of both
        bodies is booked into the existing booked-spin ledger (nothing vanishes) and their rotation states end. The remnant
        keeps a material only if both bodies had the same one; otherwise its composition is unknown and it has none."""
        rotations = [r for r in (self._rotations.pop(survivor_id, None), self._rotations.pop(absorbed_id, None)) if r is not None]
        if rotations:
            booked = list(self._resolver.spin.get(survivor_id, [0.0, 0.0, 0.0]))
            for r in rotations:
                booked = [a + b for a, b in zip(booked, rot.spin_angular_momentum(r))]
            self._resolver.spin[survivor_id] = booked
        self._products.pop(survivor_id, None)  # a merged body is a new body: it no longer is a parcel or a recorded product
        self._products.pop(absorbed_id, None)
        self._sites.pop(absorbed_id, None)  # the absorbed body no longer has a surface
        kept, gone = self._materials.pop(survivor_id, None), self._materials.pop(absorbed_id, None)
        if kept is not None and kept == gone:
            self._materials[survivor_id] = kept
        elif kept is not None and gone is not None:
            # D-035 applied to two DIFFERENT materials: the remnant has none. The `merger` event stays byte-exact (D-033), so the loss is
            # reported on the step (warning `product_material_unspecified`, D-069 H2 decision)
            self._step_material_dropped = True

    # ---------- transactional capture / restore ----------
    def _capture(self) -> dict:
        s = self._sim
        return {
            "t": s.t,
            "event_seq": self._event_seq,  # ids of events from a rolled-back step were never seen: reuse them
            "records": [dict(m=p.m, r=p.r, x=p.x, y=p.y, z=p.z, vx=p.vx, vy=p.vy, vz=p.vz, name=p.name)
                        for p in s.particles],
            "meta": dict(self._meta),
            "events": list(self._events),
            "heat": self._resolver.heat_J,
            "spin": {k: list(v) for k, v in self._resolver.spin.items()},
            "collision_records": list(self._collision_records),
            "materials": dict(self._materials),
            "rotations": dict(self._rotations),
            "products": dict(self._products),
            "sites": dict(self._sites),
            "escaped": _copy_escaped(self._escaped),
            "flight": self._flight.copy(),
        }

    def _restore(self, cap: dict) -> None:
        self._meta = cap["meta"]
        self._flight = cap["flight"].copy()  # a copy: the merge-only retry restores from the same capture again
        self._events = cap["events"]
        self._collision_records = cap["collision_records"]
        self._materials, self._rotations, self._products = cap["materials"], cap["rotations"], cap["products"]
        self._sites = cap["sites"]
        self._escaped = cap["escaped"]
        self._event_seq = cap["event_seq"]
        self._resolver.errors.clear()
        self._resolver.heat_J = cap["heat"]
        self._resolver.spin = cap["spin"]
        self._pending = []
        self._sim = self._new_sim(cap["records"], cap["t"])  # re-registers the collision resolver


def get_service() -> SimulationService:
    """The default universe's engine (the legacy single-simulation routes act on it)."""
    from backend.universes import DEFAULT_UNIVERSE_ID, get_registry  # local: universes imports this module
    return get_registry().get(DEFAULT_UNIVERSE_ID).engine
