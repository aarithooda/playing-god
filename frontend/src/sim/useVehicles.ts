// Real vehicles to start a spacecraft from, read once. Optional like the body catalogue: without them the form has its own figures.
import { useEffect, useState } from "react";
import type { ApiClient } from "../api/client";
import type { VehiclesDto } from "../api/types";

export const NO_VEHICLES: VehiclesDto = { notes: "", entries: [] };

export function useVehicles(client: ApiClient): VehiclesDto {
  const [vehicles, setVehicles] = useState(NO_VEHICLES);
  useEffect(() => {
    let cancelled = false;
    client.getVehicles().then((v) => !cancelled && setVehicles(v)).catch(() => undefined);
    return () => { cancelled = true; };
  }, [client]);
  return vehicles;
}
