// The design's header: breadcrumbs, the repository status pill, the palette trigger and the actions
// of the current screen. The design's "SAMPLE DATA" badge marked its fake data; this workspace shows
// real data, so the slot is used only to flag the backend's offline mock AI provider.

import { Icon } from "../components/Icon";
import { useActions } from "../state/actions";
import { useChat } from "../state/chat";
import { useHealth } from "../state/health";
import { useRepoState } from "../state/repoState";
import { useRouter, type Page } from "../state/router";
import { useUi } from "../state/ui";
import { MOD, TITLES } from "./nav";

interface Action {
  label: string;
  icon: "refresh" | "folder-plus" | "target" | "ai" | "plus";
  ai?: boolean;
  run: () => void;
}

export function TopBar() {
  const { route, navigate } = useRouter();
  const { layout, setMobileNav, setPaletteOpen, setDialog } = useUi();
  const repo = useRepoState();
  const { health } = useHealth();
  const actions = useActions();
  const chat = useChat();
  const page = route.page;
  const sel = route.params.get(page === "source" ? "sym" : "sel");
  const entity = sel && repo.model ? repo.model.byId.get(sel) ?? null : null;

  const extra = (() => {
    if (page === "source") return route.params.get("file");
    if ((page === "arch" || page === "symbols" || page === "deps") && entity) return entity.qual;
    if (page === "history") return route.params.get("run");
    if (page === "ai" && route.conversationId) return chat.record(route.conversationId)?.title ?? null;
    return null;
  })();

  const crumbs: Array<{ label: string; page: Page | null; mono: boolean }> = [];
  if (repo.repository) crumbs.push({ label: repo.repository.name, page: "repos", mono: true });
  else crumbs.push({ label: "TRACE", page: "overview", mono: false });
  crumbs.push({ label: TITLES[page], page, mono: false });
  if (extra) crumbs.push({ label: extra, page: null, mono: true });
  const visible = layout.sm ? crumbs.slice(-1) : crumbs;

  const secondary: Action[] = [];
  const ai: Action[] = [];
  if (repo.ready || page === "repos") {
    if (page === "overview" && !repo.job && repo.ready) secondary.push({ label: "Re-analyze", icon: "refresh", run: () => setDialog({ kind: "reanalyze" }) });
    if (page === "repos") secondary.push({ label: "Open repository", icon: "folder-plus", run: () => setDialog({ kind: "openRepo" }) });
    if (page === "source" && entity) {
      secondary.push({ label: "Reveal in graph", icon: "target", run: () => actions.reveal(entity.id) });
      ai.push({ label: "Ask TRACE", icon: "ai", run: () => actions.ask(entity.id) });
    }
    if (page === "arch" && entity) ai.push({ label: "Ask about selection", icon: "ai", run: () => actions.ask(entity.id) });
    if (page === "symbols" && entity) ai.push({ label: "Ask TRACE", icon: "ai", run: () => actions.ask(entity.id) });
    if (page === "deps" && entity) ai.push({ label: "Ask about impact", icon: "ai", run: () => actions.askImpact(entity.id) });
    if (page === "ai") secondary.push({ label: "New investigation", icon: "plus", run: () => navigate("ai", { params: { new: "1" } }) });
  }
  const showLabels = !layout.sm && !layout.md;
  const mock = health.aiHealth?.provider === "mock";

  return (
    <header className="top">
      {layout.sm && (
        <button type="button" className="icon-btn" style={{ width: 34, height: 34 }} aria-label="Open navigation" onClick={() => setMobileNav(true)}>
          <Icon name="menu" size={18} />
        </button>
      )}
      <nav aria-label="Breadcrumb" className="top__crumbs">
        {visible.map((crumb, index) => (
          <span key={`${crumb.label}${index}`} className="top__crumb-wrap">
            {index > 0 && <Icon name="chev-r" size={12} style={{ flex: "none", color: "var(--t27)" }} />}
            <button type="button" className={`top__crumb ${crumb.mono ? "mono" : ""} ${index === visible.length - 1 ? "is-last" : ""}`}
                    onClick={() => crumb.page && navigate(crumb.page)} disabled={!crumb.page}>{crumb.label}</button>
          </span>
        ))}
      </nav>
      <div className="pill" data-tip={repo.pill.tip} style={{ borderColor: repo.pill.border, background: repo.pill.bg }}>
        <span className="pill__dot">
          <span style={{ background: repo.pill.dot }} />
          {repo.pill.ring && <span className="pill__ring" style={{ borderColor: repo.pill.dot }} />}
        </span>
        {!layout.sm && <span>{repo.pill.label}</span>}
        {repo.pill.progress && !layout.sm && <span className="pill__bar"><span /></span>}
      </div>
      <div className="top__spacer" />
      <button type="button" className={`top__search ${layout.sm ? "is-icon" : layout.md ? "is-md" : ""}`} aria-label="Search and commands"
              onClick={() => setPaletteOpen(true)}>
        <Icon name="search" size={15} style={{ flex: "none" }} />
        {!layout.sm && <><span className="top__search-text">Search files, symbols, commands</span><span className="kbd kbd--top">{MOD} K</span></>}
      </button>
      {mock && !layout.sm && (
        <span className="top__badge" data-tip="The backend's AI provider is the offline mock: its answers list TRACE's evidence, they are not model reasoning. Set TRACE_AI_PROVIDER=anthropic for real answers.">MOCK AI</span>
      )}
      {secondary.map((action) => (
        <button key={action.label} type="button" className="top__action" aria-label={action.label} data-tip={showLabels ? undefined : action.label}
                style={{ padding: showLabels ? "0 12px 0 10px" : "0 8px" }} onClick={action.run}>
          <Icon name={action.icon} size={15} style={{ flex: "none" }} />{showLabels && <span>{action.label}</span>}
        </button>
      ))}
      {ai.map((action) => (
        <button key={action.label} type="button" className="top__action top__action--ai" aria-label={action.label}
                data-tip={showLabels ? undefined : action.label} style={{ padding: showLabels ? "0 12px 0 10px" : "0 8px" }} onClick={action.run}>
          <Icon name={action.icon} size={15} style={{ flex: "none" }} />{showLabels && <span>{action.label}</span>}
        </button>
      ))}
    </header>
  );
}
