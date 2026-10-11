// Entity kinds, languages and statuses with the design's labels, colours and icons (its TY, LANG,
// FST and RUN_ST tables). Only presentation lives here.

import type { Entity, EntityKind } from "../model/repoModel";
import type { IconName } from "./Icon";

export const KIND: Record<EntityKind, { label: string; plural: string; color: string; icon: IconName }> = {
  module: { label: "Module", plural: "Modules", color: "var(--t60)", icon: "module" },
  class: { label: "Class", plural: "Classes", color: "var(--t61)", icon: "class" },
  function: { label: "Function", plural: "Functions", color: "var(--t62)", icon: "function" },
  method: { label: "Method", plural: "Methods", color: "var(--t175)", icon: "method" },
  external: { label: "External package", plural: "External", color: "var(--t63)", icon: "package" },
  unresolved: { label: "Unresolved import", plural: "Unresolved", color: "var(--t24)", icon: "alert" },
};

/** "Class", or the backend's own type when it is more specific (Interface, Enum, Type). */
export function kindLabel(entity: Entity): string {
  if (entity.kind === "class" && entity.nodeType !== "class") {
    return entity.nodeType.charAt(0).toUpperCase() + entity.nodeType.slice(1);
  }
  return KIND[entity.kind].label;
}

const LANGUAGE_COLORS: Record<string, string> = {
  Python: "var(--t60)", JavaScript: "var(--t61)", TypeScript: "var(--t60)", Markdown: "var(--t8)", TOML: "var(--t61)",
  YAML: "var(--t176)", JSON: "var(--t176)", Dockerfile: "var(--t177)", Shell: "var(--t177)", HTML: "var(--t189)",
  CSS: "var(--t23)", Go: "var(--t176)", Rust: "var(--t189)", Java: "var(--t61)", Kotlin: "var(--t23)", "C#": "var(--t23)",
  C: "var(--t63)", "C++": "var(--t63)", Ruby: "var(--t105)", PHP: "var(--t23)", Swift: "var(--t189)",
};

export function languageColor(language: string | null | undefined): string {
  return (language && LANGUAGE_COLORS[language]) || "var(--t7)";
}

/** File status in the inventory: the backend's is_source flag and structure_status. */
export const FILE_STATUS = {
  analyzed: { label: "Analyzed", color: "var(--t97)" },
  indexed: { label: "Indexed only", color: "var(--t63)" },
  partial: { label: "Partly parsed", color: "var(--t24)" },
  error: { label: "Parse error", color: "var(--t105)" },
  skipped: { label: "Skipped", color: "var(--t63)" },
} as const;

export type FileStatus = "analyzed" | "indexed" | "partial" | "error";

export function fileStatus(file: { isSource: boolean; structure: "ok" | "partial" | "failed" }): FileStatus {
  if (file.structure === "failed") return "error";
  if (file.structure === "partial") return "partial";
  return file.isSource ? "analyzed" : "indexed";
}

export const RUN_STATUS: Record<"completed" | "failed" | "running" | "cancelled", { label: string; color: string; icon: IconName }> = {
  completed: { label: "Completed", color: "var(--t97)", icon: "check-circle" },
  failed: { label: "Failed", color: "var(--t105)", icon: "error" },
  running: { label: "Running", color: "var(--t5)", icon: "refresh" },
  cancelled: { label: "Cancelled", color: "var(--t63)", icon: "stop" },
};

/** Where an entity lives: "payment_service.py:43", or what an external is. */
export function shortLocation(entity: Entity): string {
  if (entity.kind === "external") return "external";
  if (!entity.file) return "";
  const name = entity.file.split("/").pop() ?? entity.file;
  return entity.line ? `${name}:${entity.line}` : name;
}

export function fullLocation(entity: Entity): string {
  if (entity.kind === "external") return "outside the repository · not indexed";
  if (!entity.file) return "";
  if (!entity.line) return entity.file;
  return `${entity.file}:${entity.line}${entity.end && entity.end !== entity.line ? `–${entity.end}` : ""}`;
}

/** The name the inspectors show: Class.method for methods, the path for modules. */
export function displayName(entity: Entity): string {
  return entity.kind === "method" || entity.kind === "module" ? entity.qual : entity.label;
}
