// Navigation of the design (groups, icons, G-key shortcuts), plus the Phase 7 query console under
// Analyze. Screens that need an analyzed repository are disabled until one is ready.

import type { IconName } from "../components/Icon";
import type { Page } from "../state/router";

export interface NavItem {
  page: Page;
  label: string;
  icon: IconName;
  key: string;
}

export const NAV: Array<{ group: string; items: NavItem[] }> = [
  { group: "Workspace", items: [
    { page: "overview", label: "Overview", icon: "overview", key: "o" },
    { page: "repos", label: "Repositories", icon: "repo", key: "r" },
    { page: "source", label: "Source", icon: "code", key: "s" },
  ] },
  { group: "Analyze", items: [
    { page: "arch", label: "Architecture", icon: "graph", key: "a" },
    { page: "symbols", label: "Symbols", icon: "symbol", key: "y" },
    { page: "deps", label: "Dependencies", icon: "deps", key: "d" },
    { page: "queries", label: "Queries", icon: "terminal", key: "q" },
  ] },
  { group: "Investigate", items: [
    { page: "ai", label: "AI Investigation", icon: "ai", key: "i" },
  ] },
  { group: "System", items: [
    { page: "history", label: "Analysis History", icon: "history", key: "h" },
    { page: "settings", label: "Settings", icon: "settings", key: "," },
  ] },
];

export const TITLES: Record<Page, string> = {
  overview: "Overview", repos: "Repositories", source: "Source", arch: "Architecture Explorer", symbols: "Symbol Explorer",
  deps: "Dependency Explorer", ai: "AI Investigation", queries: "Query Console", history: "Analysis History", settings: "Settings",
};

/** Screens that read the analyzed graph. */
export const NEEDS_REPOSITORY: ReadonlySet<Page> = new Set<Page>(["source", "arch", "symbols", "deps", "ai", "queries"]);

export const SHORTCUTS: Array<[string, Array<[string, string]>]> = [
  ["General", [["MOD K", "Open command palette"], ["?", "Show keyboard shortcuts"], ["[", "Collapse or expand the sidebar"],
               ["/", "Focus search in the current view"], ["Esc", "Close overlay · clear selection"]]],
  ["Navigation", [["G O", "Overview"], ["G R", "Repositories"], ["G S", "Source"], ["G A", "Architecture"], ["G Y", "Symbols"],
                  ["G D", "Dependencies"], ["G Q", "Queries"], ["G I", "AI Investigation"], ["G H", "Analysis history"],
                  ["G ,", "Settings"]]],
  ["Graph canvas", [["F", "Fit graph to view"], ["+ −", "Zoom in · out"], ["0", "Reset zoom"], ["← ↑ → ↓", "Pan the canvas"],
                    ["Enter", "Open selection in source"]]],
  ["Lists & investigation", [["↑ ↓", "Move selection"], ["Enter", "Open selected item"], ["MOD F", "Find in file"],
                             ["Enter", "Send question"], ["Shift ↵", "New line in a question"]]],
];

export const MOD = /Mac|iPhone|iPad/.test(`${navigator.platform || ""} ${navigator.userAgent || ""}`) ? "⌘" : "Ctrl";
