// Cross-screen actions (the design's openSource / reveal / showDeps / ask / copy), used by inspectors,
// context menus, the palette and graph double-clicks. They only navigate and prefill; every action
// that needs data reads it from the backend on the target screen.

import { useCallback } from "react";
import type { Entity } from "../model/repoModel";
import { useChat } from "./chat";
import { useModel } from "./model";
import { useRouter } from "./router";
import { useUi, type ContextMenu, type MenuItem } from "./ui";
import { useWorkspace } from "./workspace";

export function useActions() {
  const { navigate } = useRouter();
  const { model } = useModel();
  const { selected } = useWorkspace();
  const { requestDraft } = useChat();
  const { toast, openContext } = useUi();

  const openFile = useCallback((path: string, symbolId?: string | null, line?: number | null) => {
    navigate("source", { params: { file: path, sym: symbolId ?? null, line: line ? String(line) : null } });
  }, [navigate]);

  const openSource = useCallback((id: string) => {
    const entity = model?.byId.get(id);
    if (!entity) return;
    if (entity.kind === "external") {
      toast("info", `${entity.label} is an external package`, "Its source lives outside the repository, so TRACE doesn't index it.");
      return;
    }
    if (!entity.file) return;
    if (entity.kind === "unresolved") openFile(entity.file, null, entity.line);
    else openFile(entity.file, entity.kind === "module" ? null : entity.id);
  }, [model, openFile, toast]);

  const reveal = useCallback((id: string) => navigate("arch", { params: { sel: id } }), [navigate]);

  const showDeps = useCallback((id: string) => {
    const entity = model?.byId.get(id);
    if (!entity) return;
    const target = entity.kind === "module" || entity.kind === "external" || entity.kind === "unresolved" ? entity.id : entity.module;
    navigate("deps", { params: { sel: target ?? null } });
  }, [model, navigate]);

  const ask = useCallback((id: string, question?: string) => {
    const entity = model?.byId.get(id);
    if (!selected) return;
    const name = entity ? entity.qual : id;
    requestDraft(selected.repository_id, question ?? `Explain how ${name} works and what depends on it.`, false);
    navigate("ai", { params: { focus: entity?.id ?? null, new: "1" } });
  }, [model, navigate, requestDraft, selected]);

  const askImpact = useCallback((id: string) => {
    const entity = model?.byId.get(id);
    if (!entity) return;
    const name = entity.kind === "module" ? entity.qual : entity.label;
    ask(id, `What could break if ${name} changes? Which modules depend on it?`);
  }, [ask, model]);

  const copy = useCallback((text: string) => {
    const done = () => toast("success", "Copied to clipboard", text);
    try {
      if (navigator.clipboard) {
        navigator.clipboard.writeText(text).then(done, () => toast("error", "Couldn't copy", "The browser refused clipboard access."));
        return;
      }
    } catch {
      // fall through
    }
    toast("error", "Couldn't copy", "Clipboard access is not available here.");
  }, [toast]);

  const entityMenu = useCallback((entity: Entity, x: number, y: number) => {
    const items: MenuItem[] = [];
    if (entity.kind !== "external") items.push({ label: "Open in Source", icon: "code", kbd: "↵", run: () => openSource(entity.id) });
    if (entity.kind !== "unresolved") items.push({ label: "Reveal in Architecture", icon: "target", run: () => reveal(entity.id) });
    items.push({ label: "Show dependencies", icon: "deps", run: () => showDeps(entity.id) });
    if (entity.kind !== "unresolved") {
      items.push({ sep: true }, { label: `Ask TRACE about ${entity.kind === "method" ? entity.label : entity.kind === "module" ? entity.label : entity.qual}`,
                                  icon: "ai", violet: true, run: () => ask(entity.id) });
    }
    const where = entity.file ? `${entity.file}${entity.line && entity.kind !== "module" ? `:${entity.line}` : ""}` : entity.label;
    items.push({ sep: true }, { label: "Copy path", icon: "copy", run: () => copy(where) });
    const menu: ContextMenu = { x, y, title: `${entity.qual}${entity.file && entity.kind !== "module" ? ` · ${entity.file.split("/").pop()}` : ""}`, items };
    openContext(menu);
  }, [ask, copy, openContext, openSource, reveal, showDeps]);

  const fileMenu = useCallback((path: string, x: number, y: number) => {
    const file = model?.fileByPath.get(path);
    const items: MenuItem[] = [{ label: "Open in Source", icon: "code", run: () => openFile(path) }];
    if (file && model?.byId.has(file.id)) {
      items.push({ label: "Reveal in Architecture", icon: "target", run: () => reveal(file.id) },
                 { label: "Show dependencies", icon: "deps", run: () => showDeps(file.id) });
    }
    items.push({ sep: true }, { label: "Copy path", icon: "copy", run: () => copy(path) });
    openContext({ x, y, title: path, items });
  }, [copy, model, openContext, openFile, reveal, showDeps]);

  return { openFile, openSource, reveal, showDeps, ask, askImpact, copy, entityMenu, fileMenu };
}
