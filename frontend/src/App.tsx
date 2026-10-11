// The TRACE workspace (the Claude Design layout): sidebar | header + screen, with the palette,
// menus, dialogs, toasts and tooltips layered above. Every screen reads the real backend.

import { lazy, Suspense, useEffect, useRef, type ReactElement } from "react";
import { Loading } from "./components/controls";
import { OverviewPage } from "./pages/OverviewPage";
import { NAV, NEEDS_REPOSITORY, TITLES } from "./shell/nav";
import { ContextMenuView, Dialogs, RepoMenu, Toasts, Tooltip } from "./shell/Overlays";
import { Palette } from "./shell/Palette";
import { RepositoryGate } from "./shell/RepositoryGate";
import { Sidebar } from "./shell/Sidebar";
import { TopBar } from "./shell/TopBar";
import { ChatProvider } from "./state/chat";
import { HealthProvider } from "./state/health";
import { ModelProvider } from "./state/model";
import { useRepoState } from "./state/repoState";
import { RouterProvider, useRouter, type Page } from "./state/router";
import { SettingsProvider, useSettings } from "./state/settings";
import { UiProvider, isTyping, useUi } from "./state/ui";
import { WorkspaceProvider } from "./state/workspace";

export function App() {
  return (
    <SettingsProvider>
      <HealthProvider>
        <RouterProvider>
          <WorkspaceProvider>
            <ChatProvider>
              <ModelProvider>
                <UiProvider>
                  <Shell />
                </UiProvider>
              </ModelProvider>
            </ChatProvider>
          </WorkspaceProvider>
        </RouterProvider>
      </HealthProvider>
    </SettingsProvider>
  );
}

// Screens other than Overview load on first visit, so the first paint stays small.
const ArchitecturePage = lazy(() => import("./pages/ArchitecturePage").then((m) => ({ default: m.ArchitecturePage })));
const DependenciesPage = lazy(() => import("./pages/DependenciesPage").then((m) => ({ default: m.DependenciesPage })));
const HistoryPage = lazy(() => import("./pages/HistoryPage").then((m) => ({ default: m.HistoryPage })));
const InvestigationPage = lazy(() => import("./pages/InvestigationPage").then((m) => ({ default: m.InvestigationPage })));
const QueriesPage = lazy(() => import("./pages/QueriesPage").then((m) => ({ default: m.QueriesPage })));
const RepositoriesPage = lazy(() => import("./pages/RepositoriesPage").then((m) => ({ default: m.RepositoriesPage })));
const SettingsPage = lazy(() => import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })));
const SourcePage = lazy(() => import("./pages/SourcePage").then((m) => ({ default: m.SourcePage })));
const SymbolsPage = lazy(() => import("./pages/SymbolsPage").then((m) => ({ default: m.SymbolsPage })));

const KEY_TO_PAGE: Record<string, Page> = Object.fromEntries(NAV.flatMap(({ items }) => items.map((item) => [item.key, item.page])));

function Shell() {
  const { settings } = useSettings();
  const { route, navigate } = useRouter();
  const ui = useUi();
  const repo = useRepoState();
  const gPressed = useRef(0);
  const theme = settings.theme;

  useEffect(() => {
    document.title = `${TITLES[route.page]} · TRACE`;
  }, [route.page]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme === "light" ? "light" : "dark");
    document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", theme === "light" ? "light" : "dark");
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "light" ? "#F3F5F9" : theme === "midnight" ? "#060A17" : "#04060A");
  }, [theme]);

  // Panels that slide over the page close when the screen changes.
  useEffect(() => {
    ui.setLeftOpen(false);
    ui.setRightOpen(false);
    ui.setMobileNav(false);
    ui.closeContext();
    // only on screen change
  }, [route.page]);

  // Global shortcuts (the design's onKey).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      const key = event.key;
      const mod = event.metaKey || event.ctrlKey;
      if (mod && (key === "k" || key === "K")) {
        event.preventDefault();
        ui.setPaletteOpen(!ui.paletteOpen);
        return;
      }
      if (key === "Escape") {
        if (ui.closeTop()) event.preventDefault();
        return;
      }
      if (ui.paletteOpen || ui.dialog || isTyping(event) || mod || event.altKey) return;
      if (gPressed.current && Date.now() - gPressed.current < 900) {
        gPressed.current = 0;
        const page = KEY_TO_PAGE[key.toLowerCase()];
        if (page) {
          event.preventDefault();
          if (NEEDS_REPOSITORY.has(page) && !repo.ready) ui.toast("info", "Open a repository first", "This view becomes available once an analysis completes.");
          else navigate(page);
        }
        return;
      }
      if (key === "g" || key === "G") { gPressed.current = Date.now(); return; }
      if (key === "?") { ui.setDialog({ kind: "shortcuts" }); return; }
      if (key === "[") { ui.toggleSidebar(); return; }
      if (key === "/") {
        const field = document.querySelector<HTMLInputElement>("main [data-search]");
        if (field) { event.preventDefault(); field.focus(); }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, repo.ready, ui]);

  // A click outside a menu closes it.
  useEffect(() => {
    if (!ui.ctx && !ui.repoMenu) return;
    const onDown = (event: PointerEvent) => {
      const target = event.target as Element | null;
      if (target?.closest("[data-menu]")) return;
      ui.closeContext();
      if (ui.repoMenu) ui.toggleRepoMenu(null);
    };
    window.addEventListener("pointerdown", onDown, true);
    return () => window.removeEventListener("pointerdown", onDown, true);
  }, [ui]);

  const scrim = (ui.layout.sm && ui.mobileNav) || (!ui.layout.dock && ui.rightOpen) || (!ui.layout.leftDock && ui.leftOpen);
  const page = route.page;
  const gated = (node: ReactElement) => <RepositoryGate>{node}</RepositoryGate>;

  return (
    <div className="app" data-theme={theme === "light" ? "light" : "dark"} data-theme-name={theme} data-motion={settings.motion}>
      <a href="#main" className="skip-link" onClick={(event) => { event.preventDefault(); document.getElementById("main")?.focus(); }}>
        Skip to content
      </a>
      <Sidebar />
      <div className="app__main">
        <TopBar />
        <main id="main" className="app__screen" tabIndex={-1}>
          <Suspense fallback={<Loading label="Opening…" />}>
          {page === "overview" && <OverviewPage />}
          {page === "repos" && <RepositoriesPage />}
          {page === "source" && gated(<SourcePage />)}
          {page === "arch" && gated(<ArchitecturePage />)}
          {page === "symbols" && gated(<SymbolsPage />)}
          {page === "deps" && gated(<DependenciesPage />)}
          {page === "ai" && gated(<InvestigationPage />)}
          {page === "queries" && gated(<QueriesPage />)}
          {page === "history" && <HistoryPage />}
          {page === "settings" && <SettingsPage />}
          </Suspense>
        </main>
      </div>
      {scrim && <div className="scrim" onClick={() => { ui.setMobileNav(false); ui.setLeftOpen(false); ui.setRightOpen(false); }} />}
      <RepoMenu />
      <ContextMenuView />
      <Palette />
      <Dialogs />
      <Toasts />
      <Tooltip />
    </div>
  );
}
