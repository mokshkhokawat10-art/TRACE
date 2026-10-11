// Primary navigation (the design's aside): logo, repository switcher, grouped screens, the backend's
// live status and the collapse control. Collapses to a 64 px rail; slides in over the page on phones.

import { useRef } from "react";
import { Icon } from "../components/Icon";
import { API_TARGET } from "../services/api";
import { useHealth } from "../state/health";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { NAV, NEEDS_REPOSITORY } from "./nav";
import { TraceLogo } from "./TraceLogo";

function initials(name: string): string {
  const parts = name.split(/[-_.\s]+/).filter(Boolean);
  const letters = parts.length > 1 ? `${parts[0]![0]}${parts[1]![0]}` : name.slice(0, 2);
  return letters.toUpperCase() || "—";
}

function shortPath(path: string): string {
  const parts = path.replace(/\\/g, "/").split("/").filter(Boolean);
  return parts.length > 2 ? `…/${parts.slice(-2).join("/")}` : path;
}

export function Sidebar() {
  const { route, navigate } = useRouter();
  const { layout, mobileNav, setMobileNav, toggleSidebar, toggleRepoMenu, toast } = useUi();
  const repo = useRepoState();
  const { health } = useHealth();
  const repoButton = useRef<HTMLButtonElement | null>(null);
  const full = layout.sideFull;
  const name = repo.repository?.name ?? "No repository";
  const sub = repo.repository ? shortPath(repo.repository.path) : "Open a repository";

  const backend = health.api === "online"
    ? { label: "Online", dot: "var(--t97)", line: `${API_TARGET.replace(/^https?:\/\//, "")} · v${health.version ?? "?"}` }
    : health.api === "offline" ? { label: "Offline", dot: "var(--t105)", line: `${API_TARGET.replace(/^https?:\/\//, "")} · not reachable` }
      : { label: "Checking", dot: "var(--t7)", line: API_TARGET.replace(/^https?:\/\//, "") };
  const ai = health.ai === "ready" ? `AI · ${health.aiHealth?.provider ?? "ready"}${health.aiHealth?.model ? ` · ${health.aiHealth.model}` : ""}`
    : health.ai === "not_configured" ? "AI · not configured" : health.ai === "unavailable" ? "AI · unavailable" : "AI · unknown";

  return (
    <aside aria-label="Primary navigation"
           className={`side ${full ? "side--full" : "side--rail"} ${layout.sm ? "side--mobile" : ""} ${layout.sm && mobileNav ? "is-open" : ""}`}>
      <div className="side__brand">
        <TraceLogo size={28} />
        {full && (
          <div className="side__word">
            <span className="side__trace">TRACE</span>
            <span className="side__tag">AI CODEBASE DETECTIVE</span>
          </div>
        )}
        {layout.sm && (
          <button type="button" className="icon-btn" style={{ width: 32, height: 32, marginLeft: "auto" }} aria-label="Close navigation"
                  onClick={() => setMobileNav(false)}><Icon name="x" size={18} /></button>
        )}
      </div>
      <div className="side__repo-wrap">
        <button ref={repoButton} type="button" className="side__repo" aria-haspopup="menu" data-menu="toggle"
                data-tip={full ? undefined : `${name} — switch repository`}
                onClick={() => toggleRepoMenu(repoButton.current?.getBoundingClientRect() ?? null)}>
          <span className="side__initial">{repo.repository ? initials(name) : "—"}
            <span className="side__initial-dot" style={{ background: repo.pill.dot }} /></span>
          {full && (
            <>
              <span className="side__repo-text">
                <span className="side__repo-name">{name}</span>
                <span className="side__repo-sub">{sub}</span>
              </span>
              <Icon name="updown" size={14} style={{ flex: "none", color: "var(--t7)" }} />
            </>
          )}
        </button>
      </div>
      <nav className="side__nav">
        {NAV.map(({ group, items }) => (
          <div key={group}>
            <div className="side__group" style={{ height: full ? 30 : 14 }}>{full ? group : ""}</div>
            <div className="side__items">
              {items.map((item) => {
                const active = route.page === item.page;
                const disabled = NEEDS_REPOSITORY.has(item.page) && !repo.ready;
                const tip = full ? (disabled ? "Available once a repository is analyzed" : undefined)
                  : `${item.label}${disabled ? " · after analysis" : ` · G ${item.key.toUpperCase()}`}`;
                return (
                  <button key={item.page} type="button" className={`side__item ${active ? "is-active" : ""}`}
                          aria-current={active ? "page" : undefined} aria-disabled={disabled || undefined} data-tip={tip}
                          onClick={() => {
                            if (disabled) {
                              toast("info", "Open a repository first", "This view becomes available once an analysis completes.");
                              return;
                            }
                            setMobileNav(false);
                            navigate(item.page);
                          }}>
                    <span className="side__item-glow" />
                    <span className="side__item-bar" />
                    <Icon name={item.icon} size={18} style={{ position: "relative", flex: "none" }} />
                    {full && <span className="side__item-label">{item.label}</span>}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
      <div className="side__foot">
        {full && (
          <div className="side__backend" data-tip={`${ai}. The browser talks to /api on this origin; the server proxies it to ${API_TARGET}.`}>
            <div className="side__backend-row">
              <span className="eyebrow eyebrow--xs">BACKEND</span>
              <span className="side__backend-state"><span className="dot" style={{ background: backend.dot }} />{backend.label}</span>
            </div>
            <div className="side__backend-line">{backend.line}</div>
            <div className="side__backend-line">{ai}</div>
          </div>
        )}
        <button type="button" className="side__collapse" aria-label="Toggle sidebar" data-tip={full ? undefined : "Expand sidebar  ["}
                onClick={toggleSidebar}>
          <Icon name="sidebar" size={18} style={{ flex: "none" }} />
          {full && <><span className="side__collapse-label">{layout.sm ? "Close" : "Collapse"}</span><span className="kbd">[</span></>}
        </button>
      </div>
    </aside>
  );
}
