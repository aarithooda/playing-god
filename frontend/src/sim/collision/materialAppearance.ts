/** How a material appearance (a renderer hint of the material profile, never a property of the physics) is drawn for debris. */
export interface AppearanceStyle {
  colorHex: string;
}

const STYLES: Record<string, AppearanceStyle> = {
  rock: { colorHex: "#b5a48a" },
  metal: { colorHex: "#c9ced6" },
  ice: { colorHex: "#d9eefc" },
  molten: { colorHex: "#ff8a3d" },
  gas: { colorHex: "#cfd8e8" },
  dust: { colorHex: "#9c9488" },
};

export const DEFAULT_APPEARANCE: AppearanceStyle = STYLES.dust!;

export function appearanceStyle(appearance: string | undefined): AppearanceStyle {
  return (appearance !== undefined ? STYLES[appearance] : undefined) ?? DEFAULT_APPEARANCE;
}
