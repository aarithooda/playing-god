"""The design routes over HTTP: launch windows, a transfer between two moons flown to the end with a course correction, orbit changes."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

DAY = 86400.0


@pytest.fixture
def client():
    return TestClient(app)


def universe(client, preset):
    r = client.post("/api/v1/universes", json={"source": {"kind": "preset", "presetId": preset}, "activate": True})
    assert r.status_code == 201
    return f"/api/v1/universes/{r.json()['id']}", client.get("/api/v1/universes").json()["activationEpoch"]


def add_craft(client, base, epoch, orbit, **extra):
    r = client.post(f"{base}/spacecraft?activationEpoch={epoch}", json={"name": "Probe", "dryMassKg": 2000, "propellantKg": 6000, "thrustN": 40000,
                                                                        "ispS": 450, "orbit": orbit, **extra})
    assert r.status_code == 201, r.text
    return r.json()["body"]["id"]


def advance(client, base, epoch, until, dt=20000.0):
    t = client.get(f"{base}/state").json()["simulationTimeS"]
    while t < until - 1e-6:
        r = client.post(f"{base}/step?activationEpoch={epoch}", json={"dtS": min(dt, until - t)})
        assert r.status_code == 200, r.text
        t = client.get(f"{base}/state").json()["simulationTimeS"]


def test_flattening_and_drag_are_switched_on_read_and_forgotten_by_a_reset(client):
    base, epoch = universe(client, "solar-system-moons-j2000")
    seen = client.get(f"{base}/spacecraft-forces").json()
    assert not seen["oblateness"] and not seen["drag"] and seen["airBodyIds"] == ["body-earth"]
    assert set(seen["flattenedBodyIds"]) == {f"body-{p}" for p in ("mercury", "venus", "earth", "mars", "jupiter", "saturn", "uranus", "neptune")}
    craft = add_craft(client, base, epoch, {"centralBodyId": "body-earth", "periapsisAltitudeM": 200e3, "inclinationDeg": 51.6, "anglesFrom": "equator"},
                      dragAreaM2=20.0, dragCoefficient=2.0)

    def probe():
        state = client.get(f"{base}/state").json()
        return next(b for b in state["bodies"] if b["id"] == craft)["spacecraft"], state.get("spaceflight")

    before, flight = probe()
    assert flight is None and before["air"] is None and (before["dragAreaM2"], before["dragCoefficient"]) == (20.0, 2.0)
    assert before["orbit"]["equatorInclinationDeg"] == pytest.approx(51.6)
    r = client.patch(f"{base}/spacecraft-forces?activationEpoch={epoch}", json={"drag": True})
    assert r.status_code == 200 and r.json()["drag"] and not r.json()["oblateness"]
    after, flight = probe()
    assert flight["forces"] == r.json() and after["air"]["bodyId"] == "body-earth"
    assert after["air"]["dragMPerS2"] == pytest.approx(0.5 * 2.5407e-10 * 40.0 / 8000.0 * 7784.0 ** 2, rel=0.1)  # less the wind
    assert client.patch(f"{base}/spacecraft/{craft}?activationEpoch={epoch}", json={"dragAreaM2": 40.0}).json()["spacecraft"]["air"]["dragMPerS2"] == pytest.approx(
        2.0 * after["air"]["dragMPerS2"])
    assert client.patch(f"{base}/spacecraft-forces?activationEpoch={epoch}", json={}).status_code == 422
    client.post(f"{base}/reset?activationEpoch={epoch}")
    assert not client.get(f"{base}/spacecraft-forces").json()["drag"]


def test_from_the_window_survey_to_a_corrected_arrival(client):
    base, epoch = universe(client, "solar-system-moons-j2000")
    ask = {"originBodyId": "body-ganymede", "destinationBodyId": "body-callisto", "parkingAltitudeM": 200e3, "periapsisAltitudeM": 300e3,
           "departures": 40, "flights": 32}
    r = client.post(f"{base}/transfer-windows", json=ask)
    assert r.status_code == 200, r.text
    survey = r.json()
    assert survey["primaryBodyId"] == "body-jupiter" and len(survey["departuresS"]) == 40 and len(survey["totalDeltaVMPerS"]) == 32
    assert all(len(row) == 40 for row in survey["totalDeltaVMPerS"])
    window = survey["opportunities"][0]
    assert window["totalDeltaVMPerS"] <= min(x for row in survey["totalDeltaVMPerS"] for x in row if x is not None) * 1.25
    craft = add_craft(client, base, epoch, {"centralBodyId": "body-ganymede", "periapsisAltitudeM": 200e3, **window["parkingPlane"]})
    mission = client.post(f"{base}/missions?activationEpoch={epoch}", json={
        "name": "To Callisto", "spacecraftId": craft, "destinationBodyId": "body-callisto", "objective": {"periapsisAltitudeM": 300e3}}).json()
    path = f"{base}/missions/{mission['id']}"
    early = client.post(f"{path}/correction?activationEpoch={epoch}", json={})
    assert early.status_code == 409 and early.json()["code"] == "not_coasting"
    r = client.post(f"{path}/plan?activationEpoch={epoch}", json={"departureS": window["departureS"], "arrivalS": window["arrivalS"]})
    assert r.status_code == 200 and r.json()["status"] == "planned", r.text
    plan = r.json()["plan"]
    assert plan["kind"] == "interplanetary" and plan["request"]["departureS"] == window["departureS"]
    assert plan["totals"]["deltaVMPerS"] == pytest.approx(window["totalDeltaVMPerS"], rel=0.05)
    assert client.post(f"{path}/commit?activationEpoch={epoch}").status_code == 200
    advance(client, base, epoch, plan["departure"]["epochS"] + 0.4 * (plan["arrival"]["epochS"] - plan["departure"]["epochS"]))
    # push it off course by hand, look, correct, arrive
    body = next(b for b in client.get(f"{base}/state").json()["bodies"] if b["id"] == craft)
    v = {**body["velocityMPerS"], "x": body["velocityMPerS"]["x"] + 1.5}
    assert client.patch(f"{base}/bodies/{craft}?activationEpoch={epoch}", json={"velocityMPerS": v}).status_code == 200
    look = client.post(f"{path}/correction?activationEpoch={epoch}", json={}).json()
    assert look["needed"] and not look["scheduled"] and look["missDistanceM"] > 1e5 and 0.1 < look["deltaVMPerS"] < 50.0
    done = client.post(f"{path}/correction?activationEpoch={epoch}", json={"execute": True}).json()
    assert done["scheduled"] and done["deltaVMPerS"] == pytest.approx(look["deltaVMPerS"], rel=1e-3)
    assert len(done["mission"]["maneuverIds"]) == len(mission["maneuverIds"]) + len(plan["nodes"]) + 1
    advance(client, base, epoch, plan["arrival"]["epochS"] + 5 * 3600.0)
    final = client.get(f"{base}/state").json()["spaceflight"]["missions"][0]
    assert final["status"] == "completed", (final["reasons"], final["checks"])


def test_window_survey_refusals(client):
    base, _ = universe(client, "earth-moon-j2000")
    ask = {"originBodyId": "body-earth", "destinationBodyId": "body-moon", "parkingAltitudeM": 300e3, "periapsisAltitudeM": 100e3}
    r = client.post(f"{base}/transfer-windows", json=ask)
    assert r.status_code == 422 and r.json()["code"] == "window_unavailable" and "Moon" in r.json()["detail"]
    assert client.post(f"{base}/transfer-windows", json={**ask, "originBodyId": "body-nothing"}).status_code == 404
    assert client.post(f"{base}/transfer-windows", json={**ask, "capture": "elliptical"}).status_code == 422


def test_an_orbit_change_is_proposed_then_scheduled_and_flown(client):
    base, epoch = universe(client, "earth-moon-j2000")
    craft = add_craft(client, base, epoch, {"centralBodyId": "body-earth", "periapsisAltitudeM": 300e3})
    path = f"{base}/spacecraft/{craft}/orbit-change?activationEpoch={epoch}"
    proposal = client.post(path, json={"goal": "orbit", "altitudeM": 1000e3})
    assert proposal.status_code == 200, proposal.text
    p = proposal.json()
    assert not p["scheduled"] and p["feasible"] and p["maneuverIds"] == [] and [b["label"] for b in p["burns"]] == ["Transfer burn", "Arrival burn"]
    assert p["before"]["periapsisAltitudeM"] == pytest.approx(300e3, abs=1.0) and p["after"]["periapsisAltitudeM"] == pytest.approx(1000e3, abs=50.0)
    assert p["burns"][0]["after"]["apoapsisAltitudeM"] == pytest.approx(1000e3, abs=50.0)
    assert "spaceflight" not in client.get(f"{base}/state").json()
    done = client.post(path, json={"goal": "orbit", "altitudeM": 1000e3, "execute": True}).json()
    assert done["scheduled"] and len(done["maneuverIds"]) == 2
    advance(client, base, epoch, done["burns"][1]["endS"] + 1.0, dt=3000.0)
    orbit = next(b for b in client.get(f"{base}/state").json()["bodies"] if b["id"] == craft)["spacecraft"]["orbit"]
    assert orbit["periapsisAltitudeM"] == pytest.approx(1000e3, abs=100.0) and orbit["apoapsisAltitudeM"] == pytest.approx(1000e3, abs=100.0)


def test_orbit_change_refusals_carry_codes(client):
    base, epoch = universe(client, "earth-moon-j2000")
    craft = add_craft(client, base, epoch, {"centralBodyId": "body-earth", "periapsisAltitudeM": 300e3})
    path = f"{base}/spacecraft/{craft}/orbit-change"
    assert client.post(f"{path}?activationEpoch={epoch}", json={"goal": "orbit"}).status_code == 422
    r = client.post(f"{path}?activationEpoch={epoch}", json={"goal": "circularize"})
    assert r.status_code == 422 and r.json()["code"] == "orbit_change_unavailable" and "already" in r.json()["detail"]
    r = client.post(f"{path}?activationEpoch={epoch}", json={"goal": "plane", "planeOfBodyId": "body-nothing"})
    assert r.status_code == 404
    assert client.post(f"{path}?activationEpoch={epoch + 5}", json={"goal": "escape"}).status_code == 409
    assert client.post(f"{base}/spacecraft/craft-none/orbit-change?activationEpoch={epoch}", json={"goal": "escape"}).status_code == 404


def test_a_rendezvous_from_the_request_to_the_verdict(client):
    base, epoch = universe(client, "earth-moon-j2000")
    chaser = add_craft(client, base, epoch, {"centralBodyId": "body-earth", "periapsisAltitudeM": 400e3}, name="Chaser")
    station = add_craft(client, base, epoch, {"centralBodyId": "body-earth", "periapsisAltitudeM": 500e3, "trueAnomalyDeg": 25.0}, name="Station")
    ask = {"name": "Meet", "spacecraftId": chaser, "destinationBodyId": station, "objective": {"type": "rendezvous", "distanceM": 2000.0}}
    missions = f"{base}/missions?activationEpoch={epoch}"
    for wrong in ({**ask, "destinationBodyId": "body-moon"}, {**ask, "destinationBodyId": chaser},
                  {**ask, "objective": {"type": "rendezvous", "periapsisAltitudeM": 1e5}}, {**ask, "objective": {"type": "orbit"}}):
        assert client.post(missions, json=wrong).status_code == 422
    assert client.post(missions, json={**ask, "destinationBodyId": "body-nowhere"}).status_code == 404
    mission = client.post(missions, json=ask).json()
    assert mission["objective"] == {"type": "rendezvous", "distanceM": 2000.0, "toleranceM": 400.0}
    path = f"{base}/missions/{mission['id']}"
    refused = client.post(f"{path}/plan?activationEpoch={epoch}", json={"transferTimeS": 5000.0})
    assert refused.status_code == 422 and refused.json()["code"] == "invalid_request"
    r = client.post(f"{path}/plan?activationEpoch={epoch}", json={"withinS": 40000.0})
    assert r.status_code == 200 and r.json()["status"] == "planned", r.text
    plan = r.json()["plan"]
    assert plan["kind"] == "rendezvous" and plan["destinationBodyId"] == station and plan["originBodyId"] == "body-earth"
    assert [n["role"] for n in plan["nodes"]] == ["departure", "arrival", "observation", "observation"]
    path_out = client.get(f"{path}/trajectory").json()
    assert path_out["timesS"] == sorted(path_out["timesS"]) and path_out["timesS"][-1] == pytest.approx(plan["trajectoryEndS"])
    assert client.post(f"{path}/commit?activationEpoch={epoch}").status_code == 200
    advance(client, base, epoch, plan["trajectoryEndS"] + 1.0)
    done = client.get(f"{base}/state").json()["spaceflight"]["missions"][0]
    assert done["status"] == "completed", (done["phase"], done["reasons"])
    assert [c["id"] for c in done["checks"]] == ["distance", "stays"] and done["outcome"]["distanceM"] == pytest.approx(2000.0, abs=5.0)


def test_from_the_route_survey_to_mercury_past_venus(client):
    """The survey names a route, its parking plane builds the craft, its dates design the flight, and the flight goes past Venus into the orbit asked for."""
    base, epoch = universe(client, "solar-system-j2000")
    ask = {"originBodyId": "body-earth", "destinationBodyId": "body-mercury", "parkingAltitudeM": 300e3, "periapsisAltitudeM": 400e3,
           "viaBodyId": "body-venus", "departureSpanS": 1.5 * 365.25 * DAY}
    before = client.get(f"{base}/state").json()
    r = client.post(f"{base}/flyby-routes", json=ask)
    assert r.status_code == 200, r.text
    survey = r.json()
    assert client.get(f"{base}/state").json() == before  # a survey changes nothing
    assert survey["primaryBodyId"] == "body-sun" and survey["searchedBodyIds"] == ["body-venus"]
    route = survey["routes"][0]
    assert route["savesMPerS"] == pytest.approx(survey["direct"]["totalDeltaVMPerS"] - route["totalDeltaVMPerS"]) and route["savesMPerS"] > 500.0
    assert set(survey["orbitsM"]) == {"body-earth", "body-venus", "body-mercury"} and len(route["pathM"]) == 2
    advance(client, base, epoch, route["departureS"] - 0.2 * DAY, dt=20 * DAY)
    craft = add_craft(client, base, epoch, {"centralBodyId": "body-earth", "periapsisAltitudeM": 300e3, **route["parkingPlane"]}, propellantKg=60000)
    mission = client.post(f"{base}/missions?activationEpoch={epoch}", json={
        "name": "To Mercury", "spacecraftId": craft, "destinationBodyId": "body-mercury", "objective": {"periapsisAltitudeM": 400e3, "toleranceM": 50e3}}).json()
    path = f"{base}/missions/{mission['id']}"
    r = client.post(f"{path}/plan?activationEpoch={epoch}", json={"viaBodyId": "body-venus", **{k: route[k] for k in ("departureS", "flybyS", "arrivalS")}})
    assert r.status_code == 200 and r.json()["status"] == "planned", r.text
    plan = r.json()["plan"]
    assert plan["kind"] == "assist" and plan["flyby"]["bodyId"] == "body-venus" and plan["request"]["viaBodyId"] == "body-venus"
    planned = client.get(f"{path}/trajectory").json()
    assert len(planned["viaM"]) == len(planned["timesS"])
    assert client.post(f"{path}/commit?activationEpoch={epoch}").status_code == 200
    advance(client, base, epoch, plan["flyby"]["epochS"] - DAY, dt=20 * DAY)
    under_way = next(m for m in client.get(f"{base}/state").json()["spaceflight"]["missions"] if m["id"] == mission["id"])
    assert under_way["phase"] == "coasting to Venus, past it to Mercury"
    advance(client, base, epoch, plan["arrival"]["epochS"] + 60.0, dt=20 * DAY)
    advance(client, base, epoch, plan["arrival"]["epochS"] + 5 * 3600.0, dt=1800.0)  # the orbit is watched for one revolution
    done = next(m for m in client.get(f"{base}/state").json()["spaceflight"]["missions"] if m["id"] == mission["id"])
    assert done["status"] == "completed", done["reasons"]


@pytest.mark.parametrize("change, status, says", [
    ({"originBodyId": "body-nothing"}, 404, "body-nothing"),
    ({"viaBodyId": "body-nothing"}, 404, "body-nothing"),
    ({"viaBodyId": "body-earth"}, 422, "one end of the journey"),
    ({"viaBodyId": "body-sun"}, 422, "does not circle"),
    ({"capture": "elliptical"}, 422, "apoapsisAltitudeM"),
    ({"lowestFlybyAltitudeM": -1.0}, 422, "lowestFlybyAltitudeM"),
    ({"departureS": 0.0}, 422, "departureS"),
])
def test_route_surveys_that_make_no_sense_are_refused_with_the_reason(client, change, status, says):
    base, _ = universe(client, "solar-system-j2000")
    r = client.post(f"{base}/flyby-routes", json={"originBodyId": "body-earth", "destinationBodyId": "body-mercury", "parkingAltitudeM": 300e3,
                                                  "periapsisAltitudeM": 400e3, "departureSpanS": 30 * DAY, **change})
    assert r.status_code == status and says in r.text
