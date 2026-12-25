// The state of the launch-window explorer: what is asked for, the backend's survey and the transfer chosen in it. It outlives the panel
// (closing and opening it keeps the survey) and one universe never sees another's.
import { useCallback, useRef, useState } from "react";
import type { TransferWindowRequestDto, TransferWindowsDto } from "../../api/types";
import { transferOf, type ChosenTransfer } from "./porkchop";
import type { SpaceflightApi } from "./useSpaceflight";

export interface WindowForm {
  originId: string;
  destinationId: string;
  parkingKm: string;
  periapsisKm: string;
  apoapsisKm: string;
  capture: "circular" | "elliptical" | "none";
  search: "next" | "custom";
  afterDays: string;
  spanDays: string;
  minDays: string;
  maxDays: string;
}

const DEFAULTS: WindowForm = {
  originId: "", destinationId: "", parkingKm: "300", periapsisKm: "400", apoapsisKm: "20000", capture: "circular", search: "next",
  afterDays: "0", spanDays: "800", minDays: "100", maxDays: "400",
};

export function useWindowExplorer(api: Pick<SpaceflightApi, "surveyWindows">) {
  const [isOpen, setOpen] = useState(false);
  const [form, setForm] = useState(DEFAULTS);
  const [survey, setSurvey] = useState<TransferWindowsDto | null>(null);
  const [chosen, choose] = useState<ChosenTransfer | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ticket = useRef(0);

  const set = useCallback((patch: Partial<WindowForm>) => setForm((old) => ({ ...old, ...patch })), []);
  const search = useCallback(async (request: TransferWindowRequestDto) => {
    const mine = ++ticket.current;
    setSearching(true);
    setError(null);
    const result = await api.surveyWindows(request);
    if (mine !== ticket.current) return; // a later search was started
    setSearching(false);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    setSurvey(result.value);
    choose(result.value.opportunities.length ? transferOf(result.value, 0) : null);
  }, [api.surveyWindows]);
  const open = useCallback((preset?: Partial<WindowForm>) => {
    if (preset) setForm((old) => ({ ...old, ...preset }));
    setOpen(true);
  }, []);
  const close = useCallback(() => setOpen(false), []);

  return { isOpen, open, close, form, set, survey, chosen, choose, searching, error, search };
}

export type WindowExplorerState = ReturnType<typeof useWindowExplorer>;
