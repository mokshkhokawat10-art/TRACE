// Settings: appearance and graph preferences (the design's sections), the backend connection and AI
// status as the backend reports them, answer details, and this browser's workspace data. Preferences
// live in browser storage; no secret is ever stored or shown here (the backend holds AI credentials).
// URL: #/settings?sec=appearance|graph|backend|data|about

import { useState, type ReactNode } from "react";
import { Button, Segmented, Spinner, Switch } from "../components/controls";
import { Icon, type IconName } from "../components/Icon";
import { API_TARGET } from "../services/api";
import { useChat } from "../state/chat";
import { useHealth } from "../state/health";
import { useRouter } from "../state/router";
import { clamp, useSettings } from "../state/settings";
import { useUi } from "../state/ui";
import { useWorkspace } from "../state/workspace";
import type { WorkspaceSettings } from "../types/workspace";
import { relativeTime } from "../utils/format";
import { clearWorkspaceStorage } from "../utils/storage";

type Section = "appearance" | "graph" | "backend" | "data" | "about";
const SECTIONS: Array<{ key: Section; label: string; icon: IconName }> = [
  { key: "appearance", label: "Appearance", icon: "contrast" },
  { key: "graph", label: "Graph", icon: "graph" },
  { key: "backend", label: "Backend", icon: "plug" },
  { key: "data", label: "Workspace data", icon: "db" },
  { key: "about", label: "About", icon: "info" },
];

function Row({ title, text, children, last = false }: { title: string; text?: ReactNode; children?: ReactNode; last?: boolean }) {
  return (
    <div className={`set-row ${last ? "is-last" : ""}`}>
      <div className="set-row__text">
        <div className="set-row__title">{title}</div>
        {text && <div className="set-row__sub">{text}</div>}
      </div>
      {children}
    </div>
  );
}

export function SettingsPage() {
  const { route, navigate } = useRouter();
  const { layout } = useUi();
  const param = route.params.get("sec");
  const section: Section = SECTIONS.some((item) => item.key === param) ? (param as Section) : "appearance";
  return (
    <div className="page" data-screen-label="Settings">
      <div className="page__inner page__inner--narrow">
        <div className="page-head">
          <div>
            <div className="eyebrow">SYSTEM</div>
            <h1 className="page-head__title">Settings</h1>
          </div>
        </div>
        <div className={`settings ${layout.sm ? "settings--stack" : ""}`}>
          <nav className="settings__nav" aria-label="Settings sections">
            {SECTIONS.map((item) => (
              <button key={item.key} type="button" className="settings__tab" aria-current={section === item.key ? "page" : undefined}
                      onClick={() => navigate("settings", { params: { sec: item.key === "appearance" ? null : item.key }, replace: true })}>
                <Icon name={item.icon} size={15} />{item.label}
              </button>
            ))}
          </nav>
          <div className="card settings__body">
            {section === "appearance" && <Appearance />}
            {section === "graph" && <GraphPrefs />}
            {section === "backend" && <Backend />}
            {section === "data" && <WorkspaceData />}
            {section === "about" && <About />}
          </div>
        </div>
      </div>
    </div>
  );
}

function Appearance() {
  const { settings, update, resetAppearance } = useSettings();
  const { toast } = useUi();
  return (
    <>
      <Row title="Theme" text="Obsidian is the neutral default, Midnight adds a deeper blue cast, Light is for bright rooms.">
        <Segmented label="Theme" value={settings.theme} onChange={(theme) => update({ theme })}
                   options={[{ value: "obsidian", label: "Obsidian" }, { value: "midnight", label: "Midnight" }, { value: "light", label: "Light" }]} />
      </Row>
      <Row title="Motion" text="Reduced disables edge flow, pulses and camera easing. System follows your operating system.">
        <Segmented label="Motion" value={settings.motion} onChange={(motion) => update({ motion })}
                   options={[{ value: "system", label: "System" }, { value: "reduced", label: "Reduced" }, { value: "full", label: "Full" }]} />
      </Row>
      <Row title="Sidebar" text="Auto expands it on wide screens. The [ key toggles it anywhere.">
        <Segmented label="Sidebar" value={settings.sidebar} onChange={(sidebar) => update({ sidebar })}
                   options={[{ value: "auto", label: "Auto" }, { value: "expanded", label: "Expanded" }, { value: "collapsed", label: "Collapsed" }]} />
      </Row>
      <Row title="Reset preferences" text="Restore appearance and graph defaults." last>
        <Button variant="ghost" className="btn--outline" onClick={() => { resetAppearance(); toast("success", "Preferences reset", "Appearance and graph settings are back to their defaults."); }}>Reset</Button>
      </Row>
    </>
  );
}

function GraphPrefs() {
  const { settings, update } = useSettings();
  const toggle = (key: keyof Pick<WorkspaceSettings, "graphFlow" | "graphHulls" | "graphMinimap">, label: string) => (
    <Switch checked={settings[key]} label={label} onChange={(value) => update({ [key]: value })} />
  );
  return (
    <>
      <Row title="Node labels" text="Smart shows modules and classes, and functions once zoomed in.">
        <Segmented label="Node labels" value={settings.graphLabels} onChange={(graphLabels) => update({ graphLabels })}
                   options={[{ value: "smart", label: "Smart" }, { value: "all", label: "All" }, { value: "none", label: "None" }]} />
      </Row>
      <Row title="Edges">
        <Segmented label="Edges" value={settings.graphEdges} onChange={(graphEdges) => update({ graphEdges })}
                   options={[{ value: "curved", label: "Curved" }, { value: "straight", label: "Straight" }]} />
      </Row>
      <Row title="Node size" text="By degree sizes nodes by how many relationships they have.">
        <Segmented label="Node size" value={settings.graphSizing} onChange={(graphSizing) => update({ graphSizing })}
                   options={[{ value: "degree", label: "By degree" }, { value: "uniform", label: "Uniform" }]} />
      </Row>
      <Row title="Animated edge flow" text="Pulses travel along the selection’s relationships.">{toggle("graphFlow", "Animated edge flow")}</Row>
      <Row title="Cluster outlines" text="Group modules by directory.">{toggle("graphHulls", "Cluster outlines")}</Row>
      <Row title="Minimap" last>{toggle("graphMinimap", "Minimap")}</Row>
    </>
  );
}

function Backend() {
  const { health, refresh } = useHealth();
  const { settings, update } = useSettings();
  const [testing, setTesting] = useState(false);
  const [tested, setTested] = useState(false);
  const ai = health.aiHealth;
  const test = async () => {
    setTesting(true);
    await refresh();
    setTesting(false);
    setTested(true);
  };
  const aiLabel = { ready: "Ready", not_configured: "Not configured", unavailable: "Unavailable", unknown: "Unknown" }[health.ai];
  const aiColor = health.ai === "ready" ? "var(--t97)" : health.ai === "unknown" ? "var(--t7)" : "var(--t24)";
  return (
    <>
      <div className="set-block">
        <label className="set-block__label" htmlFor="backend-url">Backend URL</label>
        <div className="set-block__row">
          <div id="backend-url" className="readonly-field mono" data-tip="Set VITE_TRACE_API_URL before starting the frontend to change it">{API_TARGET || "same origin"}</div>
          <Button onClick={() => void test()} disabled={testing}>{testing && <Spinner size={12} />}{testing ? "Testing…" : "Test connection"}</Button>
        </div>
        <div className="set-block__hint">The browser calls this origin's <span className="mono">/api</span>; the frontend server forwards it to the backend above.</div>
        {health.api === "online" && (tested || health.checkedAt) && (
          <div className="set-status set-status--ok"><Icon name="check-circle" size={14} />Connected · TRACE backend {health.version ?? ""} · checked {relativeTime(health.checkedAt ? new Date(health.checkedAt).toISOString() : null)}</div>
        )}
        {health.api === "offline" && (
          <div role="alert" className="set-status set-status--err"><Icon name="error" size={14} />Couldn’t reach {API_TARGET || "the backend"}. Start it (python -m app serve) and test again.</div>
        )}
        {health.api === "checking" && <div className="set-status"><Spinner size={12} />Checking…</div>}
      </div>

      <Row title="AI provider" text={ai?.reason ?? (health.ai === "ready" ? "Configured on the backend. Credentials stay there; the browser never sees them." : "Reported by GET /api/ai/health.")}>
        <span className="set-pill" style={{ color: aiColor }}><span className="dot dot--6" style={{ background: aiColor }} />{aiLabel}{ai?.provider ? ` · ${ai.provider}` : ""}{ai?.model ? ` · ${ai.model}` : ""}</span>
      </Row>
      <Row title="AI answer timeout" text="How long the browser waits for an answer before giving up. The backend has its own limits.">
        <span className="num-field">
          <input type="number" className="input input--num" min={30} max={900} step={30} value={settings.aiTimeoutSeconds} aria-label="AI answer timeout in seconds"
                 onChange={(event) => { const value = Number(event.target.value); if (Number.isFinite(value)) update({ aiTimeoutSeconds: clamp(value, 30, 900) }); }} />
          <span className="dim">s</span>
        </span>
      </Row>
      <Row title="Show claim verification" text="TRACE's claim-by-claim check of each answer, in the investigation context panel.">
        <Switch checked={settings.showClaims} label="Show claim verification" onChange={(showClaims) => update({ showClaims })} />
      </Row>
      <Row title="Show provider and token usage" text="Provider, model, model calls and tokens of each answer.">
        <Switch checked={settings.showUsage} label="Show provider and token usage" onChange={(showUsage) => update({ showUsage })} />
      </Row>
      <Row title="Source context around citations" text="Lines shown above and below a cited range in evidence previews." last>
        <span className="num-field">
          <input type="number" className="input input--num" min={0} max={40} value={settings.sourceContextLines} aria-label="Context lines"
                 onChange={(event) => { const value = Number(event.target.value); if (Number.isFinite(value)) update({ sourceContextLines: clamp(value, 0, 40) }); }} />
          <span className="dim">lines</span>
        </span>
      </Row>
    </>
  );
}

function WorkspaceData() {
  const workspace = useWorkspace();
  const chat = useChat();
  const ui = useUi();
  const { reset } = useSettings();
  const conversations = workspace.repositories.reduce((sum, repository) => sum + chat.recordsFor(repository.repository_id).length, 0);
  return (
    <>
      <Row title="What this browser keeps" text={<>The repositories you opened ({workspace.repositories.length}), the investigations you started ({conversations}),
        the analysis history ({workspace.runs.length} runs) and your preferences. Graphs and conversations themselves live in the backend's memory.</>} />
      <Row title="Clear analysis history" text="Forget the list of past runs. Repositories stay.">
        <Button disabled={!workspace.runs.length} onClick={() => ui.setDialog({ kind: "confirm", title: "Clear analysis history?", confirm: "Clear history", danger: true,
                                                                                  body: "This removes the list of past runs from this browser.", run: () => workspace.clearHistory() })}>Clear</Button>
      </Row>
      <Row title="Forget everything" text="Remove all repositories, investigation ids, history and preferences from this browser. Nothing on the backend or on disk is changed." last>
        <Button variant="danger" onClick={() => ui.setDialog({
          kind: "confirm", title: "Forget this workspace?", confirm: "Forget everything", danger: true,
          body: "Repositories, investigation links, analysis history and preferences are removed from this browser. The backend keeps its graphs and conversations until it restarts.",
          run: () => { chat.forgetAll(); workspace.forgetAll(); reset(); clearWorkspaceStorage(); ui.toast("success", "Workspace cleared", "This browser no longer remembers any repository."); },
        })}>Forget</Button>
      </Row>
    </>
  );
}

function About() {
  const { health } = useHealth();
  const { setDialog } = useUi();
  return (
    <div className="set-about">
      <div className="set-about__row"><span>Frontend</span><span className="mono">trace-frontend {__TRACE_VERSION__}</span></div>
      <div className="set-about__row"><span>Backend</span><span className="mono">{health.version ? `TRACE ${health.version}` : health.api === "offline" ? "offline" : "—"}</span></div>
      <div className="set-about__row"><span>Prompt version</span><span className="mono">{health.aiHealth?.prompt_version ?? "—"}</span></div>
      <div className="set-about__row"><span>Guarantees</span><span>Read-only: TRACE reads repositories, it never runs or changes them.</span></div>
      <div className="set-about__row"><span>Keyboard shortcuts</span><Button variant="ghost" className="btn--outline" size="sm" onClick={() => setDialog({ kind: "shortcuts" })}>View all  ?</Button></div>
    </div>
  );
}
