// Interface state shared by the shell and the screens: toasts, the command palette, dialogs, the
// context and repository menus, the viewport breakpoints of the design (its layout()), and the
// overlay state of the side panels on narrow screens.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { IconName } from "../components/Icon";
import { useSettings } from "./settings";

export type Tone = "success" | "error" | "warn" | "info" | "ai";

export interface Toast {
  id: string;
  tone: Tone;
  title: string;
  body: string;
  ms: number;
}

export interface ConfirmRequest {
  kind: "confirm";
  title: string;
  body: string;
  confirm: string;
  danger?: boolean;
  icon?: IconName;
  /** Runs on confirm; a rejection is shown in the dialog. */
  run: () => Promise<void> | void;
}

export type Dialog = { kind: "openRepo" } | { kind: "reanalyze" } | { kind: "shortcuts" } | ConfirmRequest | null;

export type MenuItem =
  | { sep: true }
  | { sep?: false; label: string; icon: IconName; kbd?: string; violet?: boolean; run: () => void };

export interface ContextMenu {
  x: number;
  y: number;
  title: string;
  items: MenuItem[];
}

export interface Layout {
  vw: number;
  sm: boolean;
  md: boolean;
  xl: boolean;
  /** Right panels dock beside the content (≥ 1100 px); otherwise they slide over it. */
  dock: boolean;
  /** Left panels dock (≥ 900 px). */
  leftDock: boolean;
  sideFull: boolean;
}

interface UiValue {
  toasts: Toast[];
  toast: (tone: Tone, title: string, body?: string, ms?: number) => void;
  dismiss: (id: string) => void;
  paletteOpen: boolean;
  setPaletteOpen: (open: boolean) => void;
  dialog: Dialog;
  setDialog: (dialog: Dialog) => void;
  ctx: ContextMenu | null;
  openContext: (menu: ContextMenu) => void;
  closeContext: () => void;
  repoMenu: { x: number; y: number } | null;
  toggleRepoMenu: (anchor: DOMRect | null) => void;
  mobileNav: boolean;
  setMobileNav: (open: boolean) => void;
  leftOpen: boolean;
  setLeftOpen: (open: boolean) => void;
  rightOpen: boolean;
  setRightOpen: (open: boolean) => void;
  layout: Layout;
  toggleSidebar: () => void;
  /** Close the topmost overlay (Escape). Returns whether something was closed. */
  closeTop: () => boolean;
}

const UiContext = createContext<UiValue | null>(null);

function useViewportWidth(): number {
  const [vw, setVw] = useState(() => window.innerWidth || 1440);
  useEffect(() => {
    const onResize = () => setVw(window.innerWidth || 1440);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return vw;
}

export function UiProvider({ children }: { children: ReactNode }) {
  const { settings, update } = useSettings();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [ctx, setCtx] = useState<ContextMenu | null>(null);
  const [repoMenu, setRepoMenu] = useState<{ x: number; y: number } | null>(null);
  const [mobileNav, setMobileNav] = useState(false);
  const [leftOpen, setLeftOpen] = useState(false);
  const [rightOpen, setRightOpen] = useState(false);
  const timers = useRef(new Map<string, number>());
  const vw = useViewportWidth();

  const dismiss = useCallback((id: string) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
    const timer = timers.current.get(id);
    if (timer) window.clearTimeout(timer);
    timers.current.delete(id);
  }, []);

  const toast = useCallback((tone: Tone, title: string, body = "", ms = 4200) => {
    const id = `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    setToasts((current) => [...current.slice(-3), { id, tone, title, body, ms }]);
    timers.current.set(id, window.setTimeout(() => dismiss(id), ms));
  }, [dismiss]);

  useEffect(() => () => timers.current.forEach((timer) => window.clearTimeout(timer)), []);

  const layout = useMemo<Layout>(() => {
    const sm = vw < 760;
    const md = vw >= 760 && vw < 1100;
    const xl = vw >= 1380;
    const sideFull = sm ? true : settings.sidebar === "expanded" ? true : settings.sidebar === "collapsed" ? false : xl;
    return { vw, sm, md, xl, dock: vw >= 1100, leftDock: vw >= 900, sideFull };
  }, [vw, settings.sidebar]);

  const toggleSidebar = useCallback(() => {
    if (layout.sm) {
      setMobileNav((open) => !open);
      return;
    }
    update({ sidebar: layout.sideFull ? "collapsed" : "expanded" });
  }, [layout.sm, layout.sideFull, update]);

  const openContext = useCallback((menu: ContextMenu) => {
    const height = menu.items.length * 31 + 50;
    setRepoMenu(null);
    setCtx({ ...menu, x: Math.round(Math.min(menu.x, window.innerWidth - 256)),
             y: Math.round(Math.max(8, Math.min(menu.y, window.innerHeight - height - 8))) });
  }, []);
  const closeContext = useCallback(() => setCtx(null), []);

  const toggleRepoMenu = useCallback((anchor: DOMRect | null) => {
    setRepoMenu((current) => {
      if (current || !anchor) return null;
      const x = Math.max(8, Math.min(anchor.left, window.innerWidth - 308));
      const below = anchor.bottom + 6;
      return { x: Math.round(x), y: Math.round(below + 300 > window.innerHeight ? Math.max(8, anchor.top - 306) : below) };
    });
    setCtx(null);
  }, []);

  const closeTop = useCallback(() => {
    if (dialog) { setDialog(null); return true; }
    if (paletteOpen) { setPaletteOpen(false); return true; }
    if (ctx || repoMenu) { setCtx(null); setRepoMenu(null); return true; }
    if (mobileNav || leftOpen || rightOpen) { setMobileNav(false); setLeftOpen(false); setRightOpen(false); return true; }
    return false;
  }, [dialog, paletteOpen, ctx, repoMenu, mobileNav, leftOpen, rightOpen]);

  const value = useMemo<UiValue>(() => ({
    toasts, toast, dismiss, paletteOpen, setPaletteOpen, dialog, setDialog, ctx, openContext, closeContext, repoMenu,
    toggleRepoMenu, mobileNav, setMobileNav, leftOpen, setLeftOpen, rightOpen, setRightOpen, layout, toggleSidebar, closeTop,
  }), [toasts, toast, dismiss, paletteOpen, dialog, ctx, openContext, closeContext, repoMenu, toggleRepoMenu, mobileNav, leftOpen,
       rightOpen, layout, toggleSidebar, closeTop]);
  return <UiContext.Provider value={value}>{children}</UiContext.Provider>;
}

export function useUi(): UiValue {
  const value = useContext(UiContext);
  if (!value) throw new Error("useUi outside UiProvider");
  return value;
}

/** Whether a keyboard event comes from a text field (single-key shortcuts must not fire there). */
export function isTyping(event: KeyboardEvent): boolean {
  const target = event.target as HTMLElement | null;
  if (!target) return false;
  return target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable;
}
