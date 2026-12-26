"""Universes on disk: they survive a restart of the backend.

One file per universe plus one index, in PG_DATA_DIR (default `<repo>/.data/universes`; "off" keeps everything in memory only). The app
saves on its own: a background thread writes what changed every few seconds, and a normal shutdown writes the rest. A killed process
loses at most those few seconds.

What is saved is the committed state, exactly: the REBOUND simulation as a REBOUND archive (it continues bit for bit on the same platform),
and the engine's own tables (names, materials, events, collision records, spacecraft, missions, history, snapshots, the state `reset`
returns to). A state in the middle of a step is never seen: a save takes the engine lock like any mutation, and skips a busy engine.

Safety: a file is written completely and then renamed, so a crash cannot leave half a file; a file that cannot be read is set aside
(`*.unreadable-<time>`), never deleted, and the rest still loads; only one backend uses a directory at a time. The files are pickles read
by an unpickler that accepts this project's own state classes and nothing else, so a file cannot run code.

When a saved class changes incompatibly, raise FORMAT: older files are then set aside instead of being misread.
"""
import io
import logging
import os
import pickle
import threading
import time
from dataclasses import replace
from pathlib import Path

from backend.orbit_lab import Experiment, get_orbit_lab
from backend.simulation import SimulationService
from backend.spaceflight.drive import Drive
from backend.universes import StoredSnapshot, Universe, UniverseRegistry

logger = logging.getLogger(__name__)

FORMAT = 1
SAVE_INTERVAL_S = 3.0
INDEX = "index.pgu"
SUFFIX = ".universe"
_PLAIN = {("array", "array"), ("array", "_array_reconstructor"), ("builtins", "set"), ("builtins", "frozenset"), ("builtins", "complex")}


def data_dir() -> Path | None:
    value = os.getenv("PG_DATA_DIR")
    if value is None:
        return Path(__file__).resolve().parent.parent / ".data" / "universes"
    return None if value.strip().lower() in ("", "off") else Path(value)


class _Unpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in _PLAIN:
            return super().find_class(module, name)
        if module.startswith("backend.") and "." not in name:
            found = super().find_class(module, name)
            if isinstance(found, type) and found.__module__ == module:  # a class defined there: not a function, not an import of it
                return found
        raise pickle.UnpicklingError(f"not a saved-state class: {module}.{name}")


def _loads(raw: bytes) -> dict:
    data = _Unpickler(io.BytesIO(raw)).load()
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"unknown save format {data.get('format') if isinstance(data, dict) else '?'} (this version reads {FORMAT})")
    return data


class Store:
    def __init__(self, registry: UniverseRegistry, directory: Path):
        self.registry, self.directory = registry, Path(directory)
        self._saved: dict[str, tuple] = {}  # universe id (or INDEX) -> signature of what is on disk
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock_file = None
        self._writing = threading.Lock()

    # ---------- life of the process ----------
    def start(self) -> bool:
        """Load what is on disk and begin saving. False (and nothing is read or written) if another backend uses the directory."""
        self.directory.mkdir(parents=True, exist_ok=True)
        if not self._take_directory():
            logger.warning("%s is in use by another backend: universes of this one are kept in memory only", self.directory)
            return False
        self.load()
        self._thread = threading.Thread(target=self._run, name="universe-autosave", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join()
        self.save(wait_s=5.0)
        self._lock_file.close()
        self._thread = None

    def _run(self) -> None:
        pause = SAVE_INTERVAL_S
        while not self._stop.wait(pause):
            started = time.monotonic()
            try:
                self.save()
            except Exception:  # noqa: BLE001 - a full disk must not end saving for good, nor touch the simulation
                logger.exception("saving the universes failed; trying again")
            pause = max(SAVE_INTERVAL_S, 20.0 * (time.monotonic() - started))  # at most ~5 % of the time is spent saving

    def _take_directory(self) -> bool:
        handle = open(self.directory / ".lock", "a+b")
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._lock_file = handle  # the system releases it when the process ends, however it ends
        return True

    # ---------- saving ----------
    def save(self, wait_s: float = 0.25) -> None:
        """Write every universe that changed, then the index, then forget deleted universes."""
        with self._writing:
            universes = self.registry.list()
            for u in universes:
                signature = (u.engine.revision, tuple(u.snapshots))
                if self._saved.get(u.id) == signature:
                    continue
                engine = u.engine.export_state(wait_s)
                if engine is None:
                    continue  # a step is running: next time
                snapshots = [(s.id, s.name, s.created_at, _blob(s.snap)) for s in list(u.snapshots.values())]
                engine["initial"] = _blob(engine["initial"])
                self._write(u.id + SUFFIX, {
                    "id": u.id, "name": u.name, "role": u.role, "presetId": u.preset_id, "experimentId": u.experiment_id,
                    "provenance": u.provenance, "createdAt": u.created_at, "snapshots": snapshots, "engine": engine})
                self._saved[u.id] = (engine["revision"], tuple(s[0] for s in snapshots))
            index = {**self.registry.export_index(), "experiments": [dict(vars(e)) for e in get_orbit_lab().experiments()]}
            if self._saved.get(INDEX) != index:
                self._write(INDEX, index)
                self._saved[INDEX] = index
            kept = {u.id for u in universes}
            for uid in [k for k in self._saved if k != INDEX and k not in kept]:
                (self.directory / (uid + SUFFIX)).unlink(missing_ok=True)  # the user deleted this universe
                del self._saved[uid]

    def _write(self, name: str, data: dict) -> None:
        temporary = self.directory / (name + ".tmp")
        with open(temporary, "wb") as f:
            f.write(pickle.dumps({"format": FORMAT, **data}, protocol=5))
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.directory / name)

    # ---------- loading ----------
    def load(self) -> None:
        index = self._read(self.directory / INDEX) or {}
        order = {uid: i for i, uid in enumerate(index.get("order", []))}
        loaded = {}
        for path in self.directory.glob("*" + SUFFIX):
            if path.name[:-len(SUFFIX)] in index.get("deleted", ()):
                path.unlink()  # deleted by the user; the process ended before its file was removed
                continue
            u = self._read(path, _universe)
            if u is not None:
                loaded[u.id] = u
        self.registry.adopt(sorted(loaded.values(), key=lambda u: order.get(u.id, len(order))), index)
        experiments = []
        for row in index.get("experiments", []):
            if row["baseline_uid"] in loaded:
                e = Experiment.__new__(Experiment)
                e.__dict__.update(row)
                if e.modified_uid not in loaded:
                    e.modified_uid = e.modification = None
                experiments.append(e)
        get_orbit_lab().adopt(experiments)
        self._saved = {u.id: (u.engine.revision, tuple(u.snapshots)) for u in loaded.values()}
        if loaded:
            logger.info("%d saved universe(s) loaded from %s", len(loaded), self.directory)

    def _read(self, path: Path, build=lambda data: data):
        if not path.exists():
            return None
        try:
            return build(_loads(path.read_bytes()))
        except Exception:  # noqa: BLE001 - whatever is wrong with one file, the others still load
            aside = path.with_name(f"{path.name}.unreadable-{int(time.time())}")
            logger.exception("%s cannot be read; set aside as %s", path.name, aside.name)
            os.replace(path, aside)
            return None


def _blob(snap) -> bytes:
    """A snapshot never changes after it was taken: it is serialised once."""
    if snap.saved_bytes is None:
        snap.saved_bytes = pickle.dumps(snap, protocol=5)
    return snap.saved_bytes


def _upgraded(snap):
    """A burn that was under way when a version without stages saved it has no legs: it is one leg, on the only engine there was. (Every other
    field that came later has a default, which a record without it takes from its class.)"""
    book = snap.flight
    for burn in book.executing():
        craft = book.craft.get(burn.craft_id)
        if craft is None or burn.legs or burn.ignition_mass_kg is None:
            continue
        propellant = burn.ignition_mass_kg - craft.dry_mass_kg
        window = Drive.of(replace(craft, propellant_kg=propellant)).window(burn.dv_magnitude, burn.started_at_s, False, propellant)  # as at the ignition
        book.amend(burn, ignition_propellant_kg=propellant, legs=window.legs)
    return snap


def _unblob(raw: bytes):
    snap = _upgraded(_Unpickler(io.BytesIO(raw)).load())
    snap.saved_bytes = raw
    return snap


def _universe(data: dict) -> Universe:
    state = data["engine"]
    snapshots = {sid: StoredSnapshot(sid, name, at, _unblob(raw)) for sid, name, at, raw in data["snapshots"]}
    engine = SimulationService.from_state({**state, "initial": _unblob(state["initial"]), "current": _upgraded(state["current"])}, [s.snap for s in snapshots.values()])
    return Universe(data["id"], data["name"], data["role"], engine, preset_id=data["presetId"], experiment_id=data["experimentId"],
                    provenance=data["provenance"], created_at=data["createdAt"], snapshots=snapshots)

