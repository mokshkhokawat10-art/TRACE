// Turn backend error codes into what a developer needs to know: a short title, the reason (the
// backend's own message when it has one), and what to do next. Stack traces never reach the UI: the
// backend does not send them, and unexpected client errors become a generic message.

import { ApiError, isApiError } from "../services/api";

export interface FriendlyError {
  title: string;
  reason: string;
  hint: string | null;
  code: string;
  retryable: boolean;
  details: Array<Record<string, unknown>> | null;
}

interface Explanation {
  title: string;
  hint?: string;
  retryable?: boolean;
  /** Use this reason instead of the backend message (when the message is too technical). */
  reason?: string;
}

const AI_SETUP = "Configure an AI provider on the backend: TRACE_AI_PROVIDER=anthropic with credentials, " +
  "or TRACE_AI_PROVIDER=mock for the offline demo provider. Then restart the backend.";

const EXPLANATIONS: Record<string, Explanation> = {
  backend_offline: {
    title: "TRACE backend is offline",
    hint: "Start it from the backend directory: uvicorn app.main:app --reload --reload-dir app",
    retryable: true,
  },
  request_timeout: { title: "The request timed out", hint: "The backend may still be working. Try again, or raise the AI timeout in Settings.", retryable: true },
  malformed_response: { title: "Unexpected response from the backend", hint: "Check that VITE_TRACE_API_URL points at a TRACE backend of this version.", retryable: true },
  aborted: { title: "Request cancelled" },
  http_error: { title: "The backend rejected the request", retryable: true },
  internal_error: { title: "TRACE hit an internal error", hint: "The backend logged the details. Try again.", retryable: true },
  validation_error: { title: "The request was invalid" },

  // repositories and graphs
  graph_not_found: {
    title: "Repository not loaded",
    reason: "The backend no longer holds this repository's analysis. It restarted, or dropped the graph from memory (TRACE_MAX_GRAPHS).",
    hint: "Analyze the repository again. Existing conversations continue once it is loaded.",
  },
  path_not_found: { title: "Path not found", hint: "Give the absolute path of a local directory." },
  invalid_path: { title: "Invalid path", hint: "Use an absolute path without '..', for example C:/Projects/app." },
  not_a_directory: { title: "Not a directory" },
  path_not_allowed: { title: "Path not allowed", hint: "The backend only analyzes directories inside TRACE_ALLOWED_ROOTS." },
  permission_denied: { title: "Permission denied" },
  node_not_found: { title: "Node not found" },

  // queries
  target_not_found: { title: "Target not found" },
  ambiguous_target: { title: "Ambiguous target", hint: "Pick one of the candidates below, or use a qualified name or path::Name." },
  missing_target: { title: "Target required" },
  invalid_target: { title: "Wrong kind of target" },
  invalid_filter: { title: "Invalid filter" },
  invalid_query: { title: "Invalid query" },

  // source viewer
  file_not_found: { title: "File not in the analysis" },
  source_withheld: { title: "Source withheld", hint: "TRACE never shows files that usually hold credentials." },
  source_unavailable: { title: "Source unavailable", hint: "The file changed after the analysis. Re-analyze the repository." },
  line_out_of_range: { title: "Line out of range", hint: "The file may have changed since the analysis." },

  // chat
  conversation_not_found: {
    title: "Conversation no longer exists",
    reason: "The backend does not have this conversation anymore. Conversations live in the backend's memory and end when it restarts.",
    hint: "Start a new conversation.",
  },
  conversation_busy: { title: "TRACE is still answering", hint: "Wait for the current answer, then send again.", retryable: true },
  conversation_repository_mismatch: { title: "Conversation belongs to another repository" },
  message_too_long: { title: "Message too long" },

  // AI provider
  ai_not_configured: { title: "AI is not configured", hint: AI_SETUP },
  ai_credentials_missing: { title: "AI credentials missing", hint: "Set TRACE_AI_API_KEY or ANTHROPIC_API_KEY on the backend and restart it." },
  ai_provider_unavailable: { title: "AI provider unavailable", hint: "The provider could not be reached. Try again shortly.", retryable: true },
  ai_timeout: { title: "AI provider timed out", hint: "Try again, or ask a narrower question.", retryable: true },
  ai_rate_limited: { title: "AI provider rate limit", hint: "Wait a moment, then try again.", retryable: true },
  ai_authentication_failed: { title: "AI authentication failed", hint: "Check the provider credentials configured on the backend." },
  ai_provider_error: { title: "AI provider error", retryable: true },
  ai_malformed_response: { title: "The model's answer was malformed", hint: "TRACE does not invent an answer. Try again.", retryable: true },
  ai_invalid_plan: { title: "No usable query plan", hint: "Rephrase the question with a concrete symbol or file name.", retryable: true },
  ai_context_too_large: { title: "Question needs too much context", hint: "Ask about a narrower part of the code." },
  ai_refused: { title: "The model declined to answer" },
};

export function describeError(error: unknown): FriendlyError {
  if (!isApiError(error)) {
    return { title: "Something went wrong", reason: "The workspace hit an unexpected error.", hint: "Try again.",
             code: "client_error", retryable: true, details: null };
  }
  const explanation = EXPLANATIONS[error.code] ?? (error.code.startsWith("ai_")
    ? { title: "AI request failed", retryable: true } : { title: "Request failed", retryable: error.kind !== "http" });
  return {
    title: explanation.title,
    reason: explanation.reason ?? validationReason(error) ?? error.message,
    hint: explanation.hint ?? null,
    code: error.code,
    retryable: explanation.retryable ?? false,
    details: error.details,
  };
}

/** Validation errors: the backend lists what was wrong; show the first messages, not the generic one. */
function validationReason(error: ApiError): string | null {
  if (error.code !== "validation_error" || !error.details?.length) return null;
  const messages = error.details
    .map((detail) => (typeof detail.message === "string" ? detail.message : null))
    .filter((message): message is string => !!message);
  return messages.length ? messages.slice(0, 3).join("; ") : null;
}

export function errorCode(error: unknown): string | null {
  return isApiError(error) ? error.code : null;
}
