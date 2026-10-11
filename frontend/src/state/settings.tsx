// Workspace preferences: appearance and graph options from the design's Settings screen, and the AI
// timeout and answer details. Kept in browser storage (never secrets) and sanitized when read.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { setAiTimeout } from "../services/api";
import type { WorkspaceSettings } from "../types/workspace";
import { readJson, writeJson } from "../utils/storage";

export const DEFAULT_SETTINGS: WorkspaceSettings = {
  showClaims: true,
  showUsage: true,
  sourceContextLines: 6,
  aiTimeoutSeconds: 300,
  theme: "obsidian",
  motion: "system",
  graphLabels: "smart",
  graphEdges: "curved",
  graphSizing: "degree",
  graphFlow: true,
  graphHulls: true,
  graphMinimap: true,
  sidebar: "auto",
};

function isSettings(value: unknown): value is Partial<WorkspaceSettings> & Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.round(value)));
}

const pick = <T extends string>(value: unknown, options: readonly T[], fallback: T): T =>
  (options as readonly unknown[]).includes(value) ? (value as T) : fallback;
const bool = (value: unknown, fallback: boolean) => (typeof value === "boolean" ? value : fallback);

function sanitize(stored: Partial<WorkspaceSettings> & Record<string, unknown>): WorkspaceSettings {
  const d = DEFAULT_SETTINGS;
  // Phase 7 stored motion "reduce"; the design calls it "reduced".
  const motion = (stored.motion as unknown) === "reduce" ? "reduced" : stored.motion;
  return {
    showClaims: bool(stored.showClaims, d.showClaims),
    showUsage: bool(stored.showUsage, d.showUsage),
    sourceContextLines: typeof stored.sourceContextLines === "number" ? clamp(stored.sourceContextLines, 0, 40) : d.sourceContextLines,
    aiTimeoutSeconds: typeof stored.aiTimeoutSeconds === "number" ? clamp(stored.aiTimeoutSeconds, 30, 900) : d.aiTimeoutSeconds,
    theme: pick(stored.theme, ["obsidian", "midnight", "light"] as const, d.theme),
    motion: pick(motion, ["system", "reduced", "full"] as const, d.motion),
    graphLabels: pick(stored.graphLabels, ["smart", "all", "none"] as const, d.graphLabels),
    graphEdges: pick(stored.graphEdges, ["curved", "straight"] as const, d.graphEdges),
    graphSizing: pick(stored.graphSizing, ["degree", "uniform"] as const, d.graphSizing),
    graphFlow: bool(stored.graphFlow, d.graphFlow),
    graphHulls: bool(stored.graphHulls, d.graphHulls),
    graphMinimap: bool(stored.graphMinimap, d.graphMinimap),
    sidebar: pick(stored.sidebar, ["auto", "expanded", "collapsed"] as const, d.sidebar),
  };
}

/** Whether animations should be skipped right now (motion setting, or the OS preference for "system"). */
export function prefersReducedMotion(motion: WorkspaceSettings["motion"]): boolean {
  if (motion === "reduced") return true;
  if (motion === "full") return false;
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

interface SettingsValue {
  settings: WorkspaceSettings;
  update: (changes: Partial<WorkspaceSettings>) => void;
  /** Restore appearance and graph defaults (the design's "Reset preferences"). */
  resetAppearance: () => void;
  reset: () => void;
}

const SettingsContext = createContext<SettingsValue | null>(null);

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<WorkspaceSettings>(() => sanitize(readJson("settings", {}, isSettings)));

  useEffect(() => {
    writeJson("settings", settings);
    setAiTimeout(settings.aiTimeoutSeconds);
  }, [settings]);

  const update = useCallback((changes: Partial<WorkspaceSettings>) => {
    setSettings((current) => sanitize({ ...current, ...changes }));
  }, []);
  const resetAppearance = useCallback(() => {
    setSettings((current) => ({
      ...current, theme: DEFAULT_SETTINGS.theme, motion: DEFAULT_SETTINGS.motion, graphLabels: DEFAULT_SETTINGS.graphLabels,
      graphEdges: DEFAULT_SETTINGS.graphEdges, graphSizing: DEFAULT_SETTINGS.graphSizing, graphFlow: DEFAULT_SETTINGS.graphFlow,
      graphHulls: DEFAULT_SETTINGS.graphHulls, graphMinimap: DEFAULT_SETTINGS.graphMinimap, sidebar: DEFAULT_SETTINGS.sidebar,
    }));
  }, []);
  const reset = useCallback(() => setSettings(DEFAULT_SETTINGS), []);
  const value = useMemo(() => ({ settings, update, resetAppearance, reset }), [settings, update, resetAppearance, reset]);
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): SettingsValue {
  const value = useContext(SettingsContext);
  if (!value) throw new Error("useSettings outside SettingsProvider");
  return value;
}
