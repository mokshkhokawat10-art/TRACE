// Tiny app-wide signals between distant components (e.g. any page asking the sidebar to open the
// "Add repository" dialog). Not for data: state lives in the contexts under state/.

type Signal = "add-repository" | "graph-fit";

const target = new EventTarget();

export function emit(signal: Signal): void {
  target.dispatchEvent(new Event(signal));
}

export function on(signal: Signal, handler: () => void): () => void {
  target.addEventListener(signal, handler);
  return () => target.removeEventListener(signal, handler);
}
