// Hash routes, one per screen of the design: #/overview, #/repos, #/source?file=…&sym=…, #/arch?sel=…,
// #/symbols?sel=…, #/deps?sel=…, #/ai/conv_…, #/queries, #/history?run=…, #/settings?sec=…
// Hash routing keeps the app a static bundle with working reloads and shareable deep links.
// Phase 7 links (#/chat, #/repository, #/graph) still open the matching screen.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export const PAGES = ["overview", "repos", "source", "arch", "symbols", "deps", "ai", "queries", "history", "settings"] as const;
export type Page = (typeof PAGES)[number];

const LEGACY: Record<string, Page> = { chat: "ai", repository: "repos", graph: "arch" };

export interface Route {
  page: Page;
  conversationId: string | null;
  params: URLSearchParams;
}

const CONVERSATION_ID = /^conv_[0-9a-f]{24}$/;

function parse(hash: string): Route {
  const [path = "", search = ""] = hash.replace(/^#\/?/, "").split("?");
  const [first = "", second = ""] = path.split("/");
  const name = LEGACY[first] ?? first;
  const page = (PAGES as readonly string[]).includes(name) ? (name as Page) : "overview";
  const conversationId = page === "ai" && CONVERSATION_ID.test(second) ? second : null;
  return { page, conversationId, params: new URLSearchParams(search) };
}

export interface NavigateOptions {
  conversationId?: string | null;
  params?: Record<string, string | null | undefined>;
  replace?: boolean;
}

export function href(page: Page, options: NavigateOptions = {}): string {
  const path = page === "ai" && options.conversationId ? `ai/${options.conversationId}` : page;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options.params ?? {})) if (value) params.set(key, value);
  const search = params.toString();
  return `#/${path}${search ? `?${search}` : ""}`;
}

interface RouterValue {
  route: Route;
  navigate: (page: Page, options?: NavigateOptions) => void;
}

const RouterContext = createContext<RouterValue | null>(null);

export function RouterProvider({ children }: { children: ReactNode }) {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash));

  useEffect(() => {
    const onChange = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  const navigate = useCallback((page: Page, options: NavigateOptions = {}) => {
    const target = href(page, options);
    if (window.location.hash === target) return;
    if (options.replace) {
      window.history.replaceState(null, "", target);
      setRoute(parse(target));
    } else {
      window.location.hash = target;
    }
  }, []);

  const value = useMemo(() => ({ route, navigate }), [route, navigate]);
  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export function useRouter(): RouterValue {
  const value = useContext(RouterContext);
  if (!value) throw new Error("useRouter outside RouterProvider");
  return value;
}
