import { readFileSync } from "node:fs";
import { defineConfig, loadEnv, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// Strict Content Security Policy for the built app: no inline or remote scripts, no plugins, no
// framing, and network access to this origin only (the /api proxy). The dev server is left without
// it because React Fast Refresh injects an inline script.
const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "font-src 'self' data:",
  "img-src 'self' data:",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join("; ");

function contentSecurityPolicy(): Plugin {
  return {
    name: "trace-csp",
    apply: "build",
    transformIndexHtml: () => [
      { tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: CSP }, injectTo: "head-prepend" },
    ],
  };
}

// The browser only ever calls same-origin /api/... paths. The dev and preview servers proxy them to
// the TRACE backend (VITE_TRACE_API_URL), so the backend needs no CORS rules and keeps its Host check.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const target = (env.VITE_TRACE_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
  const proxy = { "/api": { target, changeOrigin: true } };
  const version = (JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf-8")) as { version: string }).version;
  return {
    plugins: [react(), contentSecurityPolicy()],
    define: { __TRACE_API_TARGET__: JSON.stringify(target), __TRACE_VERSION__: JSON.stringify(version) },
    server: { host: "127.0.0.1", port: 5173, proxy },
    preview: { host: "127.0.0.1", port: 4173, proxy },
    build: { target: "es2022", sourcemap: false },
    test: { include: ["src/**/*.test.ts"], environment: "node" },
  };
});
