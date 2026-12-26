// The state of the launch-window explorer: what is asked for, the backend's survey and the transfer chosen in it. It outlives the panel
// (closing and opening it keeps the survey) and one universe never sees another's.
import { useCallback, useRef, useState } from "react";
import type { FlybyRouteRequestDto, FlybyRoutesDto, TransferWindowRequestDto, TransferWindowsDto } from "../../api/types";
import { transferOf, type ChosenTransfer } from "./porkchop";
import { choiceOf } from "./routes";
import type { Result, SpaceflightApi } from "./useSpaceflight";

export interface WindowForm {
  originId: string;
  destinationId: string;
  parkingKm: string;
  periapsisKm: string;
  apoapsisKm: string;
  capture: "circular" | "elliptical" | "none";
  /** Straight there, or past a third body on the way (`viaId` empty: whichever helps). */
  route: "direct" | "flyby";
  viaId: string;
  search: "next" | "custom";
  afterDays: string;
  spanDays: string;
  minDays: string;
  maxDays: string;
}

const DEFAULTS: WindowForm = {
  originId: "", destinationId: "", parkingKm: "300", periapsisKm: "400", apoapsisKm: "20000", capture: "circular", route: "direct", viaId: "", search: "next",
  afterDays: "0", spanDays: "800", minDays: "100", maxDays: "400",
};

/** What is shown: launch windows of the direct way, or routes past another body. */
type Found = { kind: "windows"; survey: TransferWindowsDto } | { kind: "routes"; survey: FlybyRoutesDto };

export function useWindowExplorer(api: Pick<SpaceflightApi, "surveyWindows" | "surveyRoutes">) {
  const [isOpen, setOpen] = useState(false);
  const [form, setForm] = useState(DEFAULTS);
  const [found, setFound] = useState<Found | null>(null);
  const [chosen, choose] = useState<ChosenTransfer | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ticket = useRef(0);

  const set = useCallback((patch: Partial<WindowForm>) => setForm((old) => ({ ...old, ...patch })), []);
  const run = useCallback(async <T,>(ask: Promise<Result<T>>, show: (survey: T) => void) => {
    const mine = ++ticket.current;
    setSearching(true);
    setError(null);
    const result = await ask;
    if (mine !== ticket.current) return; // a later search was started
    setSearching(false);
    if (result.ok) show(result.value);
    else setError(result.error);
  }, []);
  const search = useCallback((request: TransferWindowRequestDto) => run(api.surveyWindows(request), (survey) => {
    setFound({ kind: "windows", survey });
    choose(survey.opportunities.length ? transferOf(survey, 0) : null);
  }), [run, api.surveyWindows]);
  const searchRoutes = useCallback((request: FlybyRouteRequestDto) => run(api.surveyRoutes(request), (survey) => {
    setFound({ kind: "routes", survey });
    // the cheapest way there: a route when one saves something, else the direct one
    choose(choiceOf(survey, survey.routes.length && (survey.routes[0]!.savesMPerS ?? 1) > 0 ? 0 : -1) ?? choiceOf(survey, 0));
  }), [run, api.surveyRoutes]);
  const open = useCallback((preset?: Partial<WindowForm>) => {
    if (preset) setForm((old) => ({ ...old, ...preset }));
    setOpen(true);
  }, []);
  const close = useCallback(() => setOpen(false), []);

  return { isOpen, open, close, form, set, found, chosen, choose, searching, error, search, searchRoutes };
}

export type WindowExplorerState = ReturnType<typeof useWindowExplorer>;
