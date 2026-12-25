"""Vehicles to start a spacecraft from (sourced figures), and what a spacecraft can do, told before it is created."""
import math

import pytest

from backend.spaceflight.requests import OrbitPreviewRequest, SpacecraftCreate
from backend.spaceflight.vehicles import get_vehicles
from tests.spaceflight.helpers import G, M_EARTH, R_EARTH, earth_moon_service

G0 = 9.80665
FIGURES = ("dryMassKg", "propellantKg", "thrustN", "ispS")
# Independent unit table (exact definitions): the test must not reuse the module's factors.
FACTOR = {"kg": 1.0, "lb": 0.45359237, "N": 1.0, "kN": 1000.0, "lbf": 4.4482216152605, "s": 1.0}


def test_every_figure_has_a_source_and_follows_from_the_number_printed_there():
    entries = get_vehicles()["entries"]
    assert len({e["id"] for e in entries}) == len(entries) >= 4
    for e in entries:
        assert e["name"] and e["summary"] and e["kind"] in ("spacecraft", "upper-stage")
        for key in FIGURES:
            p = e["properties"][key]
            assert p["value"] == pytest.approx(p["sourceNumber"] * FACTOR[p["sourceUnit"]], rel=1e-12) and p["value"] > 0
            assert p["basis"] in ("measured", "nominal", "estimated") and p["sources"]
            assert all(s["citation"] and s["url"].startswith("https://") and s["retrieved"] for s in p["sources"])
        # what the UI fills in is what the API accepts
        SpacecraftCreate(name=e["name"], orbit={"centralBodyId": "x", "periapsisAltitudeM": 3e5}, **{k: e["properties"][k]["value"] for k in FIGURES})


@pytest.mark.parametrize("vehicle, published", [("apollo-csm", 9200 * 0.3048), ("cassini", 2352.0)])
def test_the_figures_give_the_delta_v_published_for_the_vehicle(vehicle, published):
    """The rocket equation on the four figures against the total delta-v the sources state on their own (which keeps some reserve)."""
    p = {k: v["value"] for k, v in next(e for e in get_vehicles()["entries"] if e["id"] == vehicle)["properties"].items()}
    assert p["ispS"] * G0 * math.log(1 + p["propellantKg"] / p["dryMassKg"]) == pytest.approx(published, rel=0.06)


def test_the_list_is_a_copy():
    get_vehicles()["entries"][0]["name"] = "changed"
    assert get_vehicles()["entries"][0]["name"] != "changed"


ORBIT = {"centralBodyId": "body-earth", "periapsisAltitudeM": 300e3}


@pytest.fixture
def earth_moon():
    return earth_moon_service()


def preview(svc, **kw):
    req = OrbitPreviewRequest(**kw)
    return svc.preview_orbit(req.orbit, req.massKg, req.radiusM, state=req.state, propulsion=req.propulsion, required_delta_v=req.requiredDeltaVMPerS)


def test_a_preview_tells_what_the_propulsion_can_do(earth_moon):
    out = preview(earth_moon, orbit=ORBIT, propulsion=dict(dryMassKg=3000, propellantKg=12000, thrustN=50000, ispS=450), requiredDeltaVMPerS=4000)
    p, ve = out.performance, 450 * G0
    assert p.deltaVMPerS == pytest.approx(ve * math.log(5), rel=1e-12)
    assert p.massFlowKgPerS == pytest.approx(50000 / ve, rel=1e-12)
    assert p.burnTimeS == pytest.approx(12000 * ve / 50000, rel=1e-12)
    assert p.accelerationMPerS2 == pytest.approx(50000 / 15000, rel=1e-12)
    assert p.thrustToWeight == pytest.approx(50000 / 15000 / (G * (M_EARTH + 15000) / (R_EARTH + 300e3) ** 2), rel=1e-9)
    assert p.propellantForRequiredKg == pytest.approx(3000 * (math.exp(4000 / ve) - 1), rel=1e-12)
    assert out.orbit.speedMPerS == pytest.approx(math.sqrt(G * M_EARTH / (R_EARTH + 300e3)), rel=1e-9)


def test_without_an_engine_or_a_question_the_answers_are_absent_not_infinite(earth_moon):
    p = preview(earth_moon, orbit=ORBIT, propulsion=dict(dryMassKg=100, propellantKg=0, thrustN=0, ispS=0), requiredDeltaVMPerS=10).performance
    assert (p.deltaVMPerS, p.massFlowKgPerS, p.burnTimeS, p.thrustToWeight, p.propellantForRequiredKg) == (0.0, 0.0, None, 0.0, None)
    assert preview(earth_moon, orbit=ORBIT).performance is None
    # a delta-v no tank could give is refused by the numbers, not by an overflow
    assert preview(earth_moon, orbit=ORBIT, propulsion=dict(dryMassKg=1, propellantKg=1, thrustN=1, ispS=0.001), requiredDeltaVMPerS=1e6).performance.propellantForRequiredKg is None


def test_a_state_vector_is_previewed_as_the_orbit_it_is(earth_moon):
    by_orbit = preview(earth_moon, orbit={**ORBIT, "eccentricity": 0.2, "inclinationDeg": 40, "trueAnomalyDeg": 75})
    earth = earth_moon._sim.particles[0]
    rel = {"positionM": {a: getattr(by_orbit.positionM, a) - getattr(earth, a) for a in "xyz"},
           "velocityMPerS": {a: getattr(by_orbit.velocityMPerS, a) - getattr(earth, "v" + a) for a in "xyz"}, "relativeToBodyId": "body-earth"}
    for key in ("positionM", "velocityMPerS"):  # the preview names the same state itself, to go from one way of placing to the other
        named = getattr(by_orbit, "relative" + key[0].upper() + key[1:])
        assert [getattr(named, a) for a in "xyz"] == pytest.approx(list(rel[key].values()), rel=1e-9)
    by_state = preview(earth_moon, state=rel)
    assert by_state.orbit.eccentricity == pytest.approx(0.2, abs=1e-9) and by_state.orbit.inclinationDeg == pytest.approx(40, abs=1e-7)
    assert by_state.orbit.referenceBodyId == "body-earth" and by_state.warnings == []
    before = earth_moon._sim.N
    body, _ = earth_moon.add_spacecraft(SpacecraftCreate(name="S", dryMassKg=1000, state=rel))
    assert earth_moon._sim.N == before + 1 and body.spacecraft.orbit.eccentricity == pytest.approx(0.2, abs=1e-9)


def test_a_state_inside_a_body_or_on_an_impact_course_is_said_so(earth_moon):
    from backend.simulation import ConflictError

    falling = preview(earth_moon, state={"positionM": {"x": R_EARTH + 1e6, "y": 0, "z": 0}, "velocityMPerS": {"x": 0, "y": 100.0, "z": 0}, "relativeToBodyId": "body-earth"})
    assert falling.orbit.regime == "suborbital" and falling.warnings == ["periapsis_below_surface"]
    with pytest.raises(ConflictError):
        preview(earth_moon, state={"positionM": {"x": 1e6, "y": 0, "z": 0}, "velocityMPerS": {"x": 0, "y": 0, "z": 0}, "relativeToBodyId": "body-earth"})


def test_the_vehicles_and_the_performance_are_served():
    from fastapi.testclient import TestClient

    from backend.main import app

    with TestClient(app) as c:
        listed = c.get("/api/v1/catalogue/vehicles").json()
        assert [e["id"] for e in listed["entries"]] == [e["id"] for e in get_vehicles()["entries"]]
        assert "entries" in c.get("/api/v1/catalogue").json()
        bad = c.post("/api/v1/universes/uni-default/spacecraft/orbit-preview", json={"requiredDeltaVMPerS": 5, "orbit": ORBIT})
        assert bad.status_code == 422
