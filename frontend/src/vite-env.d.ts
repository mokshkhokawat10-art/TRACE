/// <reference types="vite/client" />

/** The backend URL the dev/preview server proxies /api to (from VITE_TRACE_API_URL). */
declare const __TRACE_API_TARGET__: string;
/** The frontend package version (package.json). */
declare const __TRACE_VERSION__: string;

interface ImportMetaEnv {
  readonly VITE_TRACE_API_URL?: string;
}
