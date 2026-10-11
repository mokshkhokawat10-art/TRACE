import { describe, expect, it } from "vitest";
import type { GraphDocument, GraphEdge, GraphNode } from "../types/api";
import { fuzzy, segments } from "./fuzzy";
import { architectureLayout, dependencyLayout, importLayers, reach } from "./layout";
import { buildRepoModel, clusterOf, degreeOf, isTestPath, languageShares, packageOf, relationGroups, resolveName } from "./repoModel";

const REPO = "repo_1";

function node(id: string, node_type: GraphNode["node_type"], name: string, extra: Partial<GraphNode> = {}): GraphNode {
  return {
    id, node_type, name, qualified_name: extra.qualified_name ?? name, repository_id: REPO, file_path: extra.file_path ?? null,
    language: extra.language ?? null, start_line: extra.start_line ?? null, end_line: extra.end_line ?? null, start_column: null,
    end_column: null, metadata: extra.metadata ?? {},
  };
}

function file(id: string, path: string, extra: Record<string, unknown> = {}): GraphNode {
  return node(id, "file", path.split("/").pop()!, {
    file_path: path, qualified_name: path, language: "Python",
    metadata: { is_source: true, lines: 10, size_bytes: 100, symbol_count: 1, category: "source", extension: ".py", ...extra },
  });
}

let edgeCounter = 0;
function edge(source_id: string, target_id: string | null, relationship_type: GraphEdge["relationship_type"],
              resolution: GraphEdge["resolution"] = "internal", metadata: Record<string, unknown> = {}): GraphEdge {
  edgeCounter += 1;
  return { id: `e${edgeCounter}`, source_id, target_id, relationship_type, resolved: resolution === "internal", resolution, confidence: "confirmed", metadata };
}

function sampleDocument(): GraphDocument {
  return {
    format_version: "1.0",
    repository_id: REPO,
    nodes: [
      node(REPO, "repository", "shop", { metadata: { path: "/code/shop", languages: { Python: 4 } } }),
      file("f_main", "app/main.py"),
      file("f_svc", "app/services/payments.py"),
      file("f_db", "app/db/repo.py"),
      file("f_test", "tests/test_payments.py"),
      file("f_readme", "README.md", { is_source: false, category: "documentation", extension: ".md" }),
      file("f_bad", "app/broken.py", { structure_status: "failed" }),
      node("c_svc", "class", "PaymentService", { file_path: "app/services/payments.py", qualified_name: "PaymentService", start_line: 3, end_line: 30, language: "Python" }),
      node("m_cap", "method", "capture", { file_path: "app/services/payments.py", qualified_name: "PaymentService.capture", start_line: 5, end_line: 12,
                                          language: "Python", metadata: { parent_id: "c_svc", signature: "(self, amount)" } }),
      node("fn_save", "function", "save", { file_path: "app/db/repo.py", qualified_name: "save", start_line: 1, end_line: 4, language: "Python" }),
      node("fn_main", "function", "main", { file_path: "app/main.py", qualified_name: "main", start_line: 1, end_line: 5, language: "Python" }),
    ],
    edges: [
      edge("f_main", "f_svc", "imports", "internal", { lines: [1] }),
      edge("f_svc", "f_db", "imports"),
      edge("f_test", "f_svc", "imports"),
      edge("f_svc", null, "imports", "external", { target_name: "fastapi.routing" }),
      edge("f_main", null, "imports", "external", { target_name: "fastapi" }),
      edge("f_db", null, "imports", "unresolved", { target_name: "plugins", lines: [7] }),
      edge("f_svc", "c_svc", "defines"),
      edge("c_svc", "m_cap", "contains"),
      edge("m_cap", "fn_save", "calls", "internal", { lines: [8] }),
      edge("m_cap", "fn_save", "calls", "internal", { lines: [9] }),
      edge("fn_main", "m_cap", "calls"),
      edge("fn_main", null, "calls", "external", { target_name: "print" }),
      edge("fn_main", "m_cap", "references"),
      edge("fn_main", "m_cap", "uses"),
    ],
  };
}

describe("repository model", () => {
  const model = buildRepoModel(sampleDocument(), { path: "/code/shop", languages: { Python: 4 }, total_files: 6 });

  it("keeps backend files, modules and symbols", () => {
    expect(model.files.map((f) => f.path)).toEqual(["app/broken.py", "app/db/repo.py", "app/main.py", "app/services/payments.py", "README.md", "tests/test_payments.py"]);
    expect(model.counts.kinds.module).toBe(5);
    expect(model.counts.kinds.class).toBe(1);
    expect(model.counts.kinds.method).toBe(1);
    expect(model.counts.kinds.function).toBe(2);
    expect(model.fileByPath.get("README.md")?.isSource).toBe(false);
    expect(model.fileByPath.get("app/broken.py")?.structure).toBe("failed");
    expect(model.byId.get("m_cap")?.parent).toBe("c_svc");
    expect(model.byId.get("m_cap")?.signature).toBe("(self, amount)");
  });

  it("groups external imports by package and marks unresolved imports", () => {
    const fastapi = model.byId.get("ext:fastapi");
    expect(fastapi?.kind).toBe("external");
    expect(fastapi?.names.sort()).toEqual(["fastapi", "fastapi.routing"]);
    expect(model.counts.unresolvedImports).toBe(1);
    expect(model.entities.filter((e) => e.kind === "unresolved").map((e) => e.label)).toEqual(["plugins"]);
    expect(model.counts.externalCalls).toBe(1);
  });

  it("merges duplicate links and the references/uses pair", () => {
    const calls = model.links.filter((link) => link.type === "calls" && link.s === "m_cap");
    expect(calls).toHaveLength(1);
    expect(calls[0]!.lines.sort()).toEqual([8, 9]);
    const refs = model.links.filter((link) => link.type === "references");
    expect(refs).toHaveLength(1);
    expect(refs[0]!.raw.sort()).toEqual(["references", "uses"]);
  });

  it("counts degree without containment and groups relationships", () => {
    expect(degreeOf(model, "m_cap")).toEqual({ inN: 2, outN: 1 });
    const incoming = relationGroups(model, "m_cap", "in").map((group) => [group.label, group.items.length]);
    expect(incoming).toEqual([["Called by", 1], ["Referenced by", 1], ["Defined in", 1]]);
  });

  it("resolves names in the same file first, then unique names", () => {
    expect(resolveName(model, "save", null)).toBe("fn_save");
    expect(resolveName(model, "capture", "app/services/payments.py")).toBe("m_cap");
    expect(resolveName(model, "unknown", null)).toBeNull();
  });

  it("reports language shares from the backend counts", () => {
    const shares = languageShares(model.files, { languages: { Python: 4 } });
    expect(shares[0]).toMatchObject({ name: "Python", files: 4 });
    expect(shares.find((share) => share.name === "Other")?.files).toBe(2);
  });
});

describe("model helpers", () => {
  it("names packages", () => {
    expect(packageOf("fastapi.routing")).toBe("fastapi");
    expect(packageOf("@scope/pkg/sub")).toBe("@scope/pkg");
    expect(packageOf("react-dom/client")).toBe("react-dom");
  });

  it("recognises test paths", () => {
    expect(isTestPath("tests/test_x.py")).toBe(true);
    expect(isTestPath("src/a.test.ts")).toBe(true);
    expect(isTestPath("pkg/foo_test.go")).toBe(true);
    expect(isTestPath("app/testing_utils.py")).toBe(false);
  });

  it("splits a dominant directory into clusters", () => {
    const paths = ["app/a/1.py", "app/a/2.py", "app/a/3.py", "app/a/4.py", "app/b/1.py", "app/b/2.py", "app/b/3.py", "app/b/4.py", "lib/x.py"];
    const cluster = clusterOf(paths);
    expect(cluster("app/a/1.py")).toBe("app/a");
    expect(cluster("app/b/2.py")).toBe("app/b");
    expect(cluster("lib/x.py")).toBe("lib");
  });
});

describe("layouts", () => {
  const model = buildRepoModel(sampleDocument());

  it("places every drawable entity deterministically", () => {
    const first = architectureLayout(model);
    const second = architectureLayout(buildRepoModel(sampleDocument()));
    for (const entity of model.entities) {
      if (entity.kind === "unresolved") continue;
      expect(first.pos.has(entity.id)).toBe(true);
      expect(second.pos.get(entity.id)).toEqual(first.pos.get(entity.id));
    }
    expect(first.clusters.some((cluster) => cluster.id === "external")).toBe(true);
  });

  it("layers imports from the entry modules and keeps cycles in one layer", () => {
    const layers = importLayers(["a", "b", "c", "d"], [{ s: "a", t: "b" }, { s: "b", t: "c" }, { s: "c", t: "b" }, { s: "c", t: "d" }]);
    expect(layers.get("a")).toBe(0);
    expect(layers.get("b")).toBe(layers.get("c"));
    expect(layers.get("d")).toBe((layers.get("c") ?? 0) + 1);
  });

  it("builds the dependency rows with externals last", () => {
    const deps = dependencyLayout(model);
    const main = deps.byId.get("f_main")!;
    const svc = deps.byId.get("f_svc")!;
    const db = deps.byId.get("f_db")!;
    expect(main.layer).toBe(0);
    expect(svc.layer).toBeGreaterThan(main.layer);
    expect(db.layer).toBeGreaterThan(svc.layer);
    expect(deps.byId.get("ext:fastapi")!.layer).toBe(-1);
    expect(deps.rowLabels[deps.rowLabels.length - 1]!.label).toBe("External");
  });

  it("walks import reach in both directions", () => {
    const deps = dependencyLayout(model);
    const down = reach(deps.edges, "f_main", "down", 10);
    expect(down.get("f_svc")).toBe(1);
    expect(down.get("f_db")).toBe(2);
    const up = reach(deps.edges, "f_db", "up", 1);
    expect([...up.keys()]).toEqual(["f_svc"]);
  });
});

describe("fuzzy matching", () => {
  it("prefers substrings and matches letters in order", () => {
    const exact = fuzzy("capture", "PaymentService.capture")!;
    const loose = fuzzy("psc", "PaymentService.capture")!;
    expect(exact.score).toBeGreaterThan(loose.score);
    expect(fuzzy("zz", "PaymentService")).toBeNull();
    expect(segments("abc", [1])).toEqual([{ text: "a", hit: false }, { text: "b", hit: true }, { text: "c", hit: false }]);
  });
});
