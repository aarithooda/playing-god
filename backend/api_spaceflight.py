"""Space Mission Design routes (universe-scoped; mutations carry the activation epoch like the body routes).

Spacecraft are bodies of the universe: they appear in `/state` and `/step` (kind "spacecraft", with a `spacecraft` block), and are
moved, renamed and deleted through the ordinary body routes. These routes add what is specific to them: placing one into an orbit,
its propulsion, manoeuvre nodes, and missions. Reads take no epoch.
"""
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from backend.models import Body
from backend.spaceflight.requests import (FlybyRouteRequest, ForcesUpdate, ManeuverCreate, MissionCorrectionRequest, MissionCreate, MissionPlanRequest, OrbitChangeRequest,
                                          OrbitPreviewRequest, SpacecraftCreate, SpacecraftUpdate, TransferWindowRequest)
from backend.spaceflight.schemas import (FlybyRoutesOut, ForcesOut, ManeuverOut, ManeuverPreviewOut, MissionCorrectionOut, MissionOut, OrbitChangeOut, OrbitPreviewOut,
                                         TrajectoryOut, TransferWindowsOut)
from backend.universes import UniverseRegistry, get_registry

router = APIRouter(prefix="/api/v1/universes", tags=["spaceflight"])

Epoch = Query(..., alias="activationEpoch", ge=0)


class SpacecraftCreatedOut(BaseModel):
    body: Body
    warnings: list[str]


@router.post("/{universe_id}/spacecraft", response_model=SpacecraftCreatedOut, status_code=201)
def create_spacecraft(universe_id: str, data: SpacecraftCreate, epoch: int = Epoch,
                      reg: UniverseRegistry = Depends(get_registry)) -> SpacecraftCreatedOut:
    u, guard = reg.prepare(universe_id, epoch, "body")
    body, warnings = u.engine.add_spacecraft(data, guard=guard)
    return SpacecraftCreatedOut(body=body, warnings=warnings)


@router.get("/{universe_id}/spacecraft-forces", response_model=ForcesOut)
def get_forces(universe_id: str, reg: UniverseRegistry = Depends(get_registry)) -> ForcesOut:
    """Whether flattened planets and air act on the spacecraft of this universe, and on which of its bodies they are known."""
    return reg.get(universe_id).engine.flight_forces()


@router.patch("/{universe_id}/spacecraft-forces", response_model=ForcesOut)
def set_forces(universe_id: str, req: ForcesUpdate, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> ForcesOut:
    """Switch them on or off. The bodies never feel them; plans made before are out of date."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.set_flight_forces(req, guard=guard)


@router.post("/{universe_id}/spacecraft/orbit-preview", response_model=OrbitPreviewOut)
def preview_orbit(universe_id: str, req: OrbitPreviewRequest, reg: UniverseRegistry = Depends(get_registry)) -> OrbitPreviewOut:
    """What a placement would give (state vector, period, speeds) and what the propulsion could do, without creating anything."""
    return reg.get(universe_id).engine.preview_orbit(req.orbit, req.massKg, req.radiusM, state=req.state, propulsion=req.propulsion,
                                                     required_delta_v=req.requiredDeltaVMPerS)


@router.patch("/{universe_id}/spacecraft/{craft_id}", response_model=Body)
def update_spacecraft(universe_id: str, craft_id: str, patch: SpacecraftUpdate, epoch: int = Epoch,
                      reg: UniverseRegistry = Depends(get_registry)) -> Body:
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.update_spacecraft(craft_id, patch, guard=guard)


@router.post("/{universe_id}/spacecraft/{craft_id}/separate", response_model=Body)
def separate_stage(universe_id: str, craft_id: str, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> Body:
    """Drop the stage that would burn next, with the propellant left in it. It is not followed any further."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.separate_stage(craft_id, guard=guard)


@router.post("/{universe_id}/spacecraft/{craft_id}/maneuvers", response_model=ManeuverOut, status_code=201)
def create_maneuver(universe_id: str, craft_id: str, data: ManeuverCreate, epoch: int = Epoch,
                    reg: UniverseRegistry = Depends(get_registry)) -> ManeuverOut:
    """Schedule a manoeuvre node. An impulsive node at the present time executes in this request."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.add_maneuver(craft_id, data, guard=guard)


@router.post("/{universe_id}/spacecraft/{craft_id}/maneuvers/preview", response_model=ManeuverPreviewOut)
def preview_maneuver(universe_id: str, craft_id: str, data: ManeuverCreate,
                     reg: UniverseRegistry = Depends(get_registry)) -> ManeuverPreviewOut:
    return reg.get(universe_id).engine.preview_maneuver(craft_id, data)


@router.post("/{universe_id}/spacecraft/{craft_id}/orbit-change", response_model=OrbitChangeOut)
def change_orbit(universe_id: str, craft_id: str, data: OrbitChangeRequest, epoch: int = Epoch,
                 reg: UniverseRegistry = Depends(get_registry)) -> OrbitChangeOut:
    """The burns that reach a requested orbit (circularise, move an apsis, change plane, escape). Scheduled only with `execute`."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.change_orbit(craft_id, data, guard=guard)


@router.delete("/{universe_id}/maneuvers/{maneuver_id}", status_code=204)
def delete_maneuver(universe_id: str, maneuver_id: str, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> Response:
    u, guard = reg.prepare(universe_id, epoch, "body")
    u.engine.delete_maneuver(maneuver_id, guard=guard)
    return Response(status_code=204)


@router.post("/{universe_id}/transfer-windows", response_model=TransferWindowsOut)
def transfer_windows(universe_id: str, req: TransferWindowRequest, reg: UniverseRegistry = Depends(get_registry)) -> TransferWindowsOut:
    """When to go from one body to another that orbits the same primary, and what it costs. A read: nothing is changed or scheduled."""
    return reg.get(universe_id).engine.transfer_windows(req)


@router.post("/{universe_id}/flyby-routes", response_model=FlybyRoutesOut)
def flyby_routes(universe_id: str, req: FlybyRouteRequest, reg: UniverseRegistry = Depends(get_registry)) -> FlybyRoutesOut:
    """Whether flying past a third body on the way saves fuel, when, and at what cost in time. A read: nothing is changed or scheduled."""
    return reg.get(universe_id).engine.flyby_routes(req)


@router.post("/{universe_id}/missions", response_model=MissionOut, status_code=201)
def create_mission(universe_id: str, data: MissionCreate, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> MissionOut:
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.create_mission(data, guard=guard)


@router.post("/{universe_id}/missions/{mission_id}/plan", response_model=MissionOut)
def plan_mission(universe_id: str, mission_id: str, req: MissionPlanRequest = MissionPlanRequest(), epoch: int = Epoch,
                 reg: UniverseRegistry = Depends(get_registry)) -> MissionOut:
    """Design the transfer (a prediction; nothing is scheduled). The answer's `status` says planned, unsupported, or draft (no
    transfer found), with reasons."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.plan_mission(mission_id, req, guard=guard)


@router.post("/{universe_id}/missions/{mission_id}/commit", response_model=MissionOut)
def commit_mission(universe_id: str, mission_id: str, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> MissionOut:
    """Schedule the designed manoeuvre nodes: the mission is then flown by the simulation as it advances."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.commit_mission(mission_id, guard=guard)


@router.post("/{universe_id}/missions/{mission_id}/correction", response_model=MissionCorrectionOut)
def correct_mission(universe_id: str, mission_id: str, req: MissionCorrectionRequest = MissionCorrectionRequest(), epoch: int = Epoch,
                    reg: UniverseRegistry = Depends(get_registry)) -> MissionCorrectionOut:
    """Where a coasting spacecraft is really heading, and the burn that restores its planned arrival (scheduled with `execute`)."""
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.correct_mission(mission_id, req, guard=guard)


@router.post("/{universe_id}/missions/{mission_id}/abort", response_model=MissionOut)
def abort_mission(universe_id: str, mission_id: str, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> MissionOut:
    u, guard = reg.prepare(universe_id, epoch, "body")
    return u.engine.abort_mission(mission_id, guard=guard)


@router.delete("/{universe_id}/missions/{mission_id}", status_code=204)
def delete_mission(universe_id: str, mission_id: str, epoch: int = Epoch, reg: UniverseRegistry = Depends(get_registry)) -> Response:
    u, guard = reg.prepare(universe_id, epoch, "body")
    u.engine.delete_mission(mission_id, guard=guard)
    return Response(status_code=204)


@router.get("/{universe_id}/missions/{mission_id}/trajectory", response_model=TrajectoryOut)
def mission_trajectory(universe_id: str, mission_id: str, reg: UniverseRegistry = Depends(get_registry)) -> TrajectoryOut:
    """The PLANNED trajectory (a prediction). The actual one is the recorded history of the universe."""
    return reg.get(universe_id).engine.mission_trajectory(mission_id)
