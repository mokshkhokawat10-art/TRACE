// The design's overlays: repository switcher, context menu, dialogs (open repository, re-analyze,
// keyboard shortcuts), toasts and tooltips.

import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { Button, IconButton } from "../components/controls";
import { Icon } from "../components/Icon";
import { pathError, useAnalysisActions } from "../state/analysisActions";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi, type ConfirmRequest, type Tone } from "../state/ui";
import { useWorkspace } from "../state/workspace";
import { describeError } from "../utils/errors";
import { formatNumber, relativeTime } from "../utils/format";
import { MOD, SHORTCUTS } from "./nav";

export function RepoMenu() {
  const { repoMenu, toggleRepoMenu, setDialog } = useUi();
  const { repositories, runtime, select, selected, job } = useWorkspace();
  const { navigate } = useRouter();
  const analysis = useAnalysisActions();
  if (!repoMenu) return null;
  const closeMenu = () => toggleRepoMenu(null);
  return (
    <div data-menu="1" role="menu" aria-label="Repositories" className="menu" style={{ left: repoMenu.x, top: repoMenu.y, width: 300 }}>
      <div className="menu__title eyebrow eyebrow--xs">SWITCH REPOSITORY</div>
      {repositories.length === 0 && <div className="menu__empty">No repositories yet.</div>}
      {repositories.map((repository) => {
        const status = runtime(repository.repository_id).status;
        const running = job?.repository_id === repository.repository_id;
        const dot = running ? "var(--t5)" : status === "ready" ? "var(--t97)" : status === "missing" || status === "error" ? "var(--t24)" : "var(--t7)";
        const meta = running ? "Analyzing" : status === "missing" ? "Not loaded" : status === "error" ? "Unavailable" : relativeTime(repository.analyzed_at);
        return (
          <button key={repository.repository_id} type="button" role="menuitem" className="menu__repo"
                  style={{ background: selected?.repository_id === repository.repository_id ? "var(--t123)" : undefined }}
                  onClick={() => { closeMenu(); select(repository.repository_id); navigate("overview"); }}>
            <span className="dot dot--7" style={{ background: dot }} />
            <span className="menu__repo-text">
              <span className="menu__repo-name">{repository.name}</span>
              <span className="menu__repo-path">{repository.path}</span>
            </span>
            <span className="menu__meta">{meta}</span>
          </button>
        );
      })}
      <div className="menu__sep" />
      <button type="button" role="menuitem" className="menu__item" onClick={() => { closeMenu(); setDialog({ kind: "openRepo" }); }}>
        <Icon name="folder-plus" size={15} style={{ color: "var(--t8)" }} />Open repository…
      </button>
      {selected && (
        <button type="button" role="menuitem" className="menu__item" onClick={() => { closeMenu(); analysis.close(); }}>
          <Icon name="x" size={15} style={{ color: "var(--t8)" }} />Close repository
        </button>
      )}
    </div>
  );
}

export function ContextMenuView() {
  const { ctx, closeContext } = useUi();
  const first = useRef<HTMLButtonElement | null>(null);
  useEffect(() => { first.current?.focus(); }, [ctx]);
  if (!ctx) return null;
  let firstItem = true;
  return (
    <div data-menu="1" role="menu" aria-label={ctx.title} className="menu menu--ctx" style={{ left: ctx.x, top: ctx.y, width: 248 }}
         onKeyDown={(event) => {
           if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
           event.preventDefault();
           const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>("[role=menuitem]")];
           const index = items.indexOf(document.activeElement as HTMLButtonElement);
           items[(index + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length]?.focus();
         }}>
      <div className="menu__ctx-title">{ctx.title}</div>
      {ctx.items.map((item, index) => {
        if (item.sep) return <div key={index} className="menu__sep" />;
        const ref = firstItem ? first : undefined;
        firstItem = false;
        return (
          <button key={index} ref={ref} type="button" role="menuitem" className="menu__item menu__item--ctx"
                  style={{ color: item.violet ? "var(--t197)" : undefined }}
                  onClick={() => { closeContext(); item.run(); }}>
            <Icon name={item.icon} size={15} style={{ flex: "none", opacity: 0.85 }} />
            <span className="menu__label">{item.label}</span>
            {item.kbd && <span className="menu__kbd">{item.kbd}</span>}
          </button>
        );
      })}
    </div>
  );
}

export function Dialogs() {
  const { dialog, setDialog } = useUi();
  if (!dialog) return null;
  const close = () => setDialog(null);
  return (
    <>
      <div className="dlg-scrim" onClick={close} />
      <div className="dlg-wrap">
        <div role="dialog" aria-modal="true" aria-labelledby="dlg-title" className="dlg" style={{ width: dialog.kind === "shortcuts" ? 780 : 500 }}
             onKeyDown={(event) => trapFocus(event)}>
          {dialog.kind === "openRepo" && <OpenRepositoryDialog close={close} />}
          {dialog.kind === "reanalyze" && <ReanalyzeDialog close={close} />}
          {dialog.kind === "shortcuts" && <ShortcutsDialog close={close} />}
          {dialog.kind === "confirm" && <ConfirmDialog request={dialog} close={close} />}
        </div>
      </div>
    </>
  );
}

function trapFocus(event: ReactKeyboardEvent<HTMLDivElement>) {
  if (event.key !== "Tab") return;
  const focusable = [...event.currentTarget.querySelectorAll<HTMLElement>("button, input, [tabindex='0']")].filter((el) => !el.hasAttribute("disabled"));
  if (!focusable.length) return;
  const first = focusable[0]!;
  const last = focusable[focusable.length - 1]!;
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
}

function OpenRepositoryDialog({ close }: { close: () => void }) {
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const analysis = useAnalysisActions();
  const { job } = useWorkspace();
  const input = useRef<HTMLInputElement | null>(null);
  useEffect(() => { window.setTimeout(() => input.current?.focus(), 30); }, []);
  const submit = () => {
    const problem = pathError(path);
    if (problem) { setError(problem); return; }
    if (job) { setError("An analysis is already running. Wait for it to finish or cancel it."); return; }
    close();
    void analysis.open(path.trim());
  };
  return (
    <>
      <div className="dlg__head">
        <span className="dlg__tile dlg__tile--blue"><Icon name="folder-plus" size={18} /></span>
        <div>
          <div id="dlg-title" className="dlg__title">Open a repository</div>
          <div className="dlg__text">Enter an absolute path on the machine that runs the TRACE backend. TRACE reads it; it never runs or changes the code.</div>
        </div>
      </div>
      <div className="dlg__body">
        <label htmlFor="dlg-path" className="dlg__label">Repository path</label>
        <input ref={input} id="dlg-path" value={path} onChange={(event) => { setPath(event.target.value); setError(""); }}
               onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); submit(); } }}
               placeholder="C:\Projects\app  or  /Users/you/code/project" autoComplete="off" spellCheck={false}
               aria-invalid={!!error} aria-describedby={error ? "dlg-path-error" : undefined} className={`dlg__input ${error ? "is-invalid" : ""}`} />
        {error && <div id="dlg-path-error" role="alert" className="field-error"><Icon name="alert" size={13} />{error}</div>}
      </div>
      <div className="dlg__foot">
        <Button onClick={close}>Cancel</Button>
        <Button variant="primary" onClick={submit}>Analyze</Button>
      </div>
    </>
  );
}

function ReanalyzeDialog({ close }: { close: () => void }) {
  const repo = useRepoState();
  const analysis = useAnalysisActions();
  const repository = repo.repository;
  const files = repo.model?.metadata.total_files ?? repo.model?.files.length ?? null;
  return (
    <>
      <div className="dlg__head">
        <span className="dlg__tile dlg__tile--cyan"><Icon name="refresh" size={18} /></span>
        <div>
          <div id="dlg-title" className="dlg__title">Re-analyze {repository?.name ?? "repository"}?</div>
          <div className="dlg__text">TRACE re-reads {files !== null ? `the ${formatNumber(files)} files of` : ""} <span className="mono" style={{ color: "var(--t0)" }}>{repository?.path}</span> and
            rebuilds the graph. The current graph stays available until the new analysis finishes.</div>
        </div>
      </div>
      <div className="dlg__foot">
        <Button onClick={close}>Cancel</Button>
        <Button variant="primary" disabled={!repository || !!repo.job}
                onClick={() => { close(); if (repository) void analysis.reanalyze(repository.repository_id); }}>Re-analyze</Button>
      </div>
    </>
  );
}

function ConfirmDialog({ request, close }: { request: ConfirmRequest; close: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirmRef = useRef<HTMLButtonElement | null>(null);
  useEffect(() => { window.setTimeout(() => confirmRef.current?.focus(), 30); }, []);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      await request.run();
      close();
    } catch (reason) {
      const friendly = describeError(reason);
      setError(`${friendly.title}: ${friendly.reason}`);
      setBusy(false);
    }
  };
  return (
    <>
      <div className="dlg__head">
        <span className={`dlg__tile ${request.danger ? "dlg__tile--red" : "dlg__tile--cyan"}`}><Icon name={request.icon ?? (request.danger ? "alert" : "info")} size={18} /></span>
        <div>
          <div id="dlg-title" className="dlg__title">{request.title}</div>
          <div className="dlg__text">{request.body}</div>
        </div>
      </div>
      {error && <div className="dlg__body"><div role="alert" className="field-error"><Icon name="alert" size={13} />{error}</div></div>}
      <div className="dlg__foot">
        <Button onClick={close} disabled={busy}>Cancel</Button>
        <Button ref={confirmRef} variant={request.danger ? "danger" : "primary"} busy={busy} onClick={() => void run()}>{request.confirm}</Button>
      </div>
    </>
  );
}

function ShortcutsDialog({ close }: { close: () => void }) {
  return (
    <>
      <div className="dlg__head dlg__head--bar">
        <Icon name="keyboard" size={18} style={{ color: "var(--t5)" }} />
        <div id="dlg-title" className="dlg__title" style={{ flex: 1 }}>Keyboard shortcuts</div>
        <IconButton icon="x" label="Close" size={30} iconSize={16} onClick={close} />
      </div>
      <div className="shortcuts">
        {SHORTCUTS.map(([group, items]) => (
          <div key={group}>
            <div className="shortcuts__group eyebrow eyebrow--xs">{group}</div>
            {items.map(([keys, label]) => (
              <div key={`${group}${label}`} className="shortcuts__row">
                <span>{label}</span>
                <span className="shortcuts__keys">{keys.replace(/MOD/g, MOD).split(/\s+/).map((key, index) => <span key={index} className="keycap">{key}</span>)}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </>
  );
}

const TONES: Record<Tone, { fg: string; bg: string; icon: "check-circle" | "error" | "alert" | "info" | "ai" }> = {
  success: { fg: "var(--t97)", bg: "var(--t178)", icon: "check-circle" },
  error: { fg: "var(--t105)", bg: "var(--t104)", icon: "error" },
  warn: { fg: "var(--t24)", bg: "var(--t179)", icon: "alert" },
  info: { fg: "var(--t5)", bg: "var(--t171)", icon: "info" },
  ai: { fg: "var(--t23)", bg: "var(--t180)", icon: "ai" },
};

export function Toasts() {
  const { toasts, dismiss } = useUi();
  return (
    <div aria-live="polite" className="toasts">
      {toasts.map((toast) => {
        const tone = TONES[toast.tone];
        return (
          <div key={toast.id} role="status" className="toast">
            <span className="toast__icon" style={{ background: tone.bg, color: tone.fg }}><Icon name={tone.icon} size={15} /></span>
            <div className="toast__text">
              <div className="toast__title">{toast.title}</div>
              {toast.body && <div className="toast__body">{toast.body}</div>}
            </div>
            <IconButton icon="x" label="Dismiss" size={24} onClick={() => dismiss(toast.id)} />
            <span className="toast__bar" style={{ background: tone.fg, animationDuration: `${toast.ms}ms` }} />
          </div>
        );
      })}
    </div>
  );
}

/** Tooltips for any element with data-tip: after a short hover, or at once on keyboard focus. */
export function Tooltip() {
  const [tip, setTip] = useState<{ text: string; x: number; y: number; transform: string } | null>(null);
  useEffect(() => {
    let element: Element | null = null;
    let timer = 0;
    const show = (target: Element) => {
      const text = target.getAttribute("data-tip");
      if (!text || !target.isConnected) return;
      const rect = target.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      if (rect.left < 80 && rect.width < 90) {
        setTip({ text, x: Math.round(rect.right + 10), y: Math.round(rect.top + rect.height / 2), transform: "translateY(-50%)" });
      } else {
        const x = Math.max(150, Math.min(vw - 150, rect.left + rect.width / 2));
        const above = rect.bottom > vh - 70;
        setTip({ text, x: Math.round(x), y: Math.round(above ? rect.top - 8 : rect.bottom + 8),
                 transform: above ? "translate(-50%, -100%)" : "translateX(-50%)" });
      }
    };
    const over = (event: MouseEvent) => {
      const target = (event.target as Element | null)?.closest?.("[data-tip]") ?? null;
      if (target === element) return;
      element = target;
      window.clearTimeout(timer);
      setTip(null);
      if (target?.getAttribute("data-tip")) timer = window.setTimeout(() => { if (element === target) show(target); }, 420);
    };
    const focus = (event: FocusEvent) => {
      const target = (event.target as Element | null)?.closest?.("[data-tip]") ?? null;
      let visible = false;
      try { visible = !!target && (event.target as Element).matches(":focus-visible"); } catch { visible = false; }
      if (target && visible) { element = target; show(target); }
    };
    const hide = () => { element = null; window.clearTimeout(timer); setTip(null); };
    document.addEventListener("mouseover", over);
    document.addEventListener("focusin", focus);
    document.addEventListener("focusout", hide);
    document.addEventListener("pointerdown", hide);
    window.addEventListener("scroll", hide, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("mouseover", over);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("pointerdown", hide);
      window.removeEventListener("scroll", hide, true);
    };
  }, []);
  if (!tip) return null;
  return <div role="tooltip" className="tooltip" style={{ left: tip.x, top: tip.y, transform: tip.transform }}>{tip.text}</div>;
}
