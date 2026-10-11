// Backend and AI status. Polled gently: every 30 s while online, every 15 s while offline, never
// while the tab is hidden, and once more when the window regains focus.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../services/api";
import type { AIState, HealthStatus } from "../types/workspace";

const ONLINE_INTERVAL = 30_000;
const OFFLINE_INTERVAL = 15_000;

interface HealthValue {
  health: HealthStatus;
  refresh: () => Promise<void>;
}

const HealthContext = createContext<HealthValue | null>(null);

export function HealthProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<HealthStatus>(
    { api: "checking", ai: "unknown", version: null, aiHealth: null, checkedAt: null });
  const inFlight = useRef<Promise<void> | null>(null);

  const refresh = useCallback(() => {
    if (inFlight.current) return inFlight.current;
    const run = (async () => {
      try {
        const [status, ai] = await Promise.all([api.health(), api.aiHealth().catch(() => null)]);
        const aiState: AIState = !ai ? "unknown" : !ai.configured ? "not_configured" : ai.available ? "ready" : "unavailable";
        setHealth({ api: "online", ai: aiState, version: status.version, aiHealth: ai, checkedAt: Date.now() });
      } catch {
        setHealth((current) => ({ ...current, api: "offline", ai: "unknown", checkedAt: Date.now() }));
      } finally {
        inFlight.current = null;
      }
    })();
    inFlight.current = run;
    return run;
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const interval = health.api === "offline" ? OFFLINE_INTERVAL : ONLINE_INTERVAL;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, interval);
    const onFocus = () => void refresh();
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [health.api, refresh]);

  const value = useMemo(() => ({ health, refresh }), [health, refresh]);
  return <HealthContext.Provider value={value}>{children}</HealthContext.Provider>;
}

export function useHealth(): HealthValue {
  const value = useContext(HealthContext);
  if (!value) throw new Error("useHealth outside HealthProvider");
  return value;
}
