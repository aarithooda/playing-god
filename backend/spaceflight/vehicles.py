"""Real vehicles to start a spacecraft from: published masses, thrust and specific impulse, each with its source.

Like the body catalogue (backend/catalogue.py) the entries are copies to start from, never live references, and every figure keeps the number
and unit it was printed with. The simulation makes one stage with one engine of each; what that leaves out is said in the file's `notes`.
"""
import copy
import json
import math
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent / "vehicles_data.json"
FIGURES = ("dryMassKg", "propellantKg", "thrustN", "ispS")
BASES = ("measured", "nominal", "estimated")
UNITS = {"kg": 1.0, "lb": 0.45359237, "N": 1.0, "kN": 1000.0, "lbf": 4.4482216152605, "s": 1.0}


class VehicleDataError(Exception):
    pass


@lru_cache(maxsize=1)
def _load() -> dict:
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VehicleDataError(f"cannot read the vehicles: {exc}") from exc
    seen = set()
    for e in data["entries"]:
        if e["id"] in seen or e["kind"] not in ("spacecraft", "upper-stage"):
            raise VehicleDataError(f"bad vehicle {e.get('id')}")
        seen.add(e["id"])
        for key in FIGURES:
            p = e["properties"][key]
            if not (math.isfinite(p["value"]) and p["value"] > 0 and math.isclose(p["value"], p["sourceNumber"] * UNITS[p["sourceUnit"]], rel_tol=1e-12)):
                raise VehicleDataError(f"{e['id']}.{key}: the value does not follow from the source")
            if p["basis"] not in BASES or not p["sources"] or not all(s.get("citation") and s.get("url") for s in p["sources"]):
                raise VehicleDataError(f"{e['id']}.{key}: basis and sources are required")
    return data


def get_vehicles() -> dict:
    return copy.deepcopy(_load())
