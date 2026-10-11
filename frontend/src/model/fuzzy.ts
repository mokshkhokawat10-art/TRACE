// Fuzzy matching for the palette, graph search and symbol search (the design's matcher): a substring
// match scores highest, then letters in order, with bonuses for runs and word starts.

export interface FuzzyMatch {
  score: number;
  /** Matched character positions, for highlighting. */
  idx: number[];
}

export function fuzzy(query: string, text: string | null | undefined): FuzzyMatch | null {
  const q = query.toLowerCase();
  const s = String(text ?? "").toLowerCase();
  if (!q) return { score: 0, idx: [] };
  const sub = s.indexOf(q);
  if (sub >= 0) {
    const idx: number[] = [];
    for (let i = 0; i < q.length; i += 1) idx.push(sub + i);
    return { score: 120 - sub + (sub === 0 ? 40 : 0) - s.length * 0.2, idx };
  }
  let j = 0;
  let score = 0;
  let last = -2;
  const idx: number[] = [];
  for (let i = 0; i < s.length && j < q.length; i += 1) {
    if (s[i] === q[j]) {
      idx.push(i);
      score += (i === last + 1 ? 6 : 1) + (i === 0 || /[/_.\- ]/.test(s[i - 1] ?? "") ? 4 : 0);
      last = i;
      j += 1;
    }
  }
  if (j < q.length) return null;
  return { score: score - s.length * 0.2, idx };
}

export interface Segment {
  text: string;
  hit: boolean;
}

/** Split text into highlighted and plain runs. */
export function segments(text: string, idx: readonly number[] = []): Segment[] {
  const hits = new Set(idx);
  const out: Segment[] = [];
  let current = "";
  let hit = false;
  for (let i = 0; i < text.length; i += 1) {
    const isHit = hits.has(i);
    if (isHit !== hit && current) {
      out.push({ text: current, hit });
      current = "";
    }
    hit = isHit;
    current += text[i];
  }
  if (current) out.push({ text: current, hit });
  return out;
}
