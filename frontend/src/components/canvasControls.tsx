// Controls shared by the graph screens (Architecture, Dependencies): the zoom pill and the canvas
// keyboard shortcuts (F fit, + − zoom, 0 reset, arrows pan, Enter open, Esc clear).

import { useEffect, useRef, type RefObject } from "react";
import { isTyping } from "../state/ui";
import { IconButton } from "./controls";
import type { GraphApi } from "./GraphCanvas";

export function ZoomControls({ graph, zoom }: { graph: RefObject<GraphApi | null>; zoom: number | null }) {
  return (
    <div className="zoom" data-graph-ui="1">
      <IconButton icon="minus" label="Zoom out" tip="Zoom out  −" size={30} iconSize={15} onClick={() => graph.current?.zoomBy(0.8)} />
      <button type="button" className="zoom__pct" data-tip="Reset to 100%  0" onClick={() => graph.current?.reset()}>{zoom === null ? "—" : `${Math.round(zoom * 100)}%`}</button>
      <IconButton icon="plus" label="Zoom in" tip="Zoom in  +" size={30} iconSize={15} onClick={() => graph.current?.zoomBy(1.25)} />
      <span className="zoom__sep" />
      <IconButton icon="fit" label="Fit to view" tip="Fit to view  F" size={30} iconSize={15} onClick={() => graph.current?.fit(true)} />
    </div>
  );
}

const PAN: Record<string, [number, number]> = { ArrowLeft: [90, 0], ArrowRight: [-90, 0], ArrowUp: [0, 90], ArrowDown: [0, -90] };

/** Canvas shortcuts while the screen is open. Enter and Escape return whether they did something. */
export function useCanvasKeys(graph: RefObject<GraphApi | null>, onEnter: () => boolean, onEscape: () => boolean) {
  const handlers = useRef({ onEnter, onEscape });
  handlers.current = { onEnter, onEscape };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || isTyping(event) || event.metaKey || event.ctrlKey || event.altKey) return;
      // Dialogs, the palette and menus own the keyboard while they are open.
      if (document.querySelector("[aria-modal='true'], [data-menu]")) return;
      const api = graph.current;
      if (!api) return;
      const key = event.key;
      let handled = true;
      if (key === "f" || key === "F") api.fit(true);
      else if (key === "+" || key === "=") api.zoomBy(1.25);
      else if (key === "-" || key === "_") api.zoomBy(0.8);
      else if (key === "0") api.reset();
      else if (key === "Enter") handled = handlers.current.onEnter();
      else if (key === "Escape") handled = handlers.current.onEscape();
      else if (PAN[key]) api.panBy(PAN[key][0], PAN[key][1]);
      else handled = false;
      if (handled) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [graph]);
}
