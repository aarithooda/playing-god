/**
 * Missions are switched off (owner's decision, D-083): they do not work well enough yet. Their button stays where it is, faded, and nothing leads to them.
 * `VITE_MISSIONS=on` when Vite starts brings them back, for the mission tests and for whoever repairs them.
 */
export const missionsEnabled = (): boolean => import.meta.env.VITE_MISSIONS === "on";
export const MISSIONS_OFF = "Missions are switched off for now.";
/** The preset made for missions; without them it is not offered. */
export const MISSION_PRESET_ID = "earth-moon-j2000";
