// Conversations. The backend keeps them (in memory) and answers every message; this context keeps
// the ids this workspace created, per repository, and a cache of what the backend returned.
//
// Repository isolation: a conversation record stores the repository it was created for, every
// conversation the backend returns is checked against that record, and a message is only ever sent
// to the conversation it was typed in. Follow-up resolution, context and evidence are entirely the
// backend's (Phase 6); the workspace sends the user's text as typed.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, isApiError } from "../services/api";
import type { ChatMessage, ChatReply, Conversation } from "../types/api";
import type { ConversationRecord } from "../types/workspace";
import { describeError, type FriendlyError } from "../utils/errors";
import { titleFromQuestion } from "../utils/format";
import { markdownPreview } from "../utils/markdown";
import { readJson, writeJson } from "../utils/storage";

export interface PendingTurn {
  content: string;
  startedAt: number;
}

export interface SendFailure {
  error: FriendlyError;
  content: string;
  /** The backend kept the question (Phase 6 keeps failed questions, marked with error_code). */
  stored: boolean;
  /** The user stopped waiting. The backend may still finish and store the answer. */
  stopped: boolean;
}

export interface ConversationEntry {
  status: "loading" | "ready" | "missing" | "error";
  conversation: Conversation | null;
  messages: ChatMessage[];
  error: FriendlyError | null;
  pending: PendingTurn | null;
  failure: SendFailure | null;
}

export interface Draft {
  repositoryId: string;
  text: string;
  /** Send it at once (quick actions with a complete question) instead of only filling the composer. */
  send: boolean;
  nonce: number;
}

interface ChatValue {
  recordsFor: (repositoryId: string) => ConversationRecord[];
  record: (conversationId: string) => ConversationRecord | null;
  entry: (conversationId: string) => ConversationEntry | null;
  activeFor: (repositoryId: string) => string | null;
  setActive: (repositoryId: string, conversationId: string | null) => void;
  create: (repositoryId: string) => Promise<string>;
  load: (conversationId: string, options?: { force?: boolean }) => Promise<void>;
  send: (conversationId: string, content: string) => Promise<ChatReply | null>;
  /** Stop waiting for the answer in flight (the backend is not interrupted). */
  stop: (conversationId: string) => void;
  clear: (conversationId: string) => Promise<void>;
  remove: (conversationId: string) => Promise<void>;
  forget: (conversationId: string) => void;
  forgetRepository: (repositoryId: string) => void;
  forgetAll: () => void;
  dismissFailure: (conversationId: string) => void;
  draft: Draft | null;
  requestDraft: (repositoryId: string, text: string, send?: boolean) => void;
  consumeDraft: (nonce: number) => void;
}

type Records = Record<string, ConversationRecord[]>;

function isRecords(value: unknown): value is Records {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  return Object.values(value).every((list) => Array.isArray(list) && list.every((item) =>
    typeof item === "object" && item !== null && typeof (item as ConversationRecord).conversation_id === "string"
    && typeof (item as ConversationRecord).repository_id === "string"));
}

const isActiveMap = (value: unknown): value is Record<string, string> =>
  typeof value === "object" && value !== null && !Array.isArray(value)
  && Object.values(value).every((item) => typeof item === "string");

const EMPTY: ConversationEntry = { status: "loading", conversation: null, messages: [], error: null, pending: null, failure: null };

/** Title, preview and counts for the conversation list, from the backend's messages. */
function summarize(conversation: Conversation, messages: ChatMessage[]): Partial<ConversationRecord> {
  const firstQuestion = messages.find((message) => message.role === "USER");
  const lastAnswer = [...messages].reverse().find((message) => message.role === "ASSISTANT");
  return {
    title: firstQuestion ? titleFromQuestion(firstQuestion.content) : null,
    preview: lastAnswer ? markdownPreview(lastAnswer.content, 96) : null,
    updated_at: conversation.updated_at,
    message_count: conversation.metadata.message_count,
    turns: conversation.metadata.turns,
    expired: false,
  };
}

/** Add messages the backend returned to the ones already shown, by id, keeping order. */
function merge(existing: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
  const byId = new Map(incoming.map((message) => [message.message_id, message]));
  const merged = existing.map((message) => byId.get(message.message_id) ?? message);
  const known = new Set(existing.map((message) => message.message_id));
  for (const message of incoming) if (!known.has(message.message_id)) merged.push(message);
  return merged;
}

const ChatContext = createContext<ChatValue | null>(null);

export function ChatProvider({ children }: { children: ReactNode }) {
  const [records, setRecords] = useState<Records>(() => readJson("conversations", {}, isRecords));
  const [active, setActiveMap] = useState<Record<string, string>>(() => readJson("active_conversations", {}, isActiveMap));
  const [entries, setEntries] = useState<Record<string, ConversationEntry>>({});
  const [draft, setDraft] = useState<Draft | null>(null);
  const loading = useRef(new Map<string, Promise<void>>());
  const inFlight = useRef(new Map<string, AbortController>());
  const entriesRef = useRef(entries);
  entriesRef.current = entries;
  const recordsRef = useRef(records);
  recordsRef.current = records;

  useEffect(() => writeJson("conversations", records), [records]);
  useEffect(() => writeJson("active_conversations", active), [active]);

  const patch = useCallback((conversationId: string, update: (entry: ConversationEntry) => ConversationEntry) => {
    setEntries((current) => ({ ...current, [conversationId]: update(current[conversationId] ?? EMPTY) }));
  }, []);

  /** Set an entry now: also visible to calls made before the next render (create, then send at once). */
  const commit = useCallback((conversationId: string, entry: ConversationEntry) => {
    entriesRef.current = { ...entriesRef.current, [conversationId]: entry };
    setEntries((current) => ({ ...current, [conversationId]: entry }));
  }, []);

  const findRecord = useCallback((conversationId: string): ConversationRecord | null => {
    for (const list of Object.values(recordsRef.current)) {
      const found = list.find((item) => item.conversation_id === conversationId);
      if (found) return found;
    }
    return null;
  }, []);

  const updateRecord = useCallback((conversationId: string, changes: Partial<ConversationRecord>) => {
    setRecords((current) => {
      const next: Records = {};
      for (const [repositoryId, list] of Object.entries(current)) {
        next[repositoryId] = list.map((item) => (item.conversation_id === conversationId ? { ...item, ...changes } : item));
      }
      return next;
    });
  }, []);

  const dropRecord = useCallback((conversationId: string) => {
    setRecords((current) => Object.fromEntries(Object.entries(current).map(([repositoryId, list]) =>
      [repositoryId, list.filter((item) => item.conversation_id !== conversationId)])));
    setEntries((current) => {
      const next = { ...current };
      delete next[conversationId];
      return next;
    });
    setActiveMap((current) => Object.fromEntries(Object.entries(current).filter(([, id]) => id !== conversationId)));
  }, []);

  const markMissing = useCallback((conversationId: string, error: unknown) => {
    patch(conversationId, (entry) => ({ ...entry, status: "missing", error: describeError(error), pending: null }));
    updateRecord(conversationId, { expired: true });
  }, [patch, updateRecord]);

  const accept = useCallback((conversation: Conversation) => {
    const owner = findRecord(conversation.conversation_id);
    if (owner && owner.repository_id !== conversation.repository_id) {
      // Never show (or continue) a conversation under the wrong repository.
      throw new Error("conversation_repository_mismatch");
    }
    patch(conversation.conversation_id, (entry) => ({
      ...entry, status: "ready", conversation, messages: conversation.messages, error: null,
    }));
    if (owner) {
      updateRecord(conversation.conversation_id, summarize(conversation, conversation.messages));
    } else {
      // Opened by link (e.g. after clearing the workspace list): remember it under its own repository.
      const adopted: ConversationRecord = {
        conversation_id: conversation.conversation_id, repository_id: conversation.repository_id, title: null,
        preview: null, created_at: conversation.created_at, updated_at: conversation.updated_at, message_count: null,
        ...summarize(conversation, conversation.messages),
      };
      recordsRef.current = { ...recordsRef.current,
                             [adopted.repository_id]: [adopted, ...(recordsRef.current[adopted.repository_id] ?? [])] };
      setRecords(recordsRef.current);
    }
  }, [findRecord, patch, updateRecord]);

  const load = useCallback(async (conversationId: string, options: { force?: boolean } = {}) => {
    const current = entriesRef.current[conversationId];
    if (!options.force && current && (current.status === "ready" || current.status === "missing")) return;
    const running = loading.current.get(conversationId);
    if (running) return running;
    const run = (async () => {
      patch(conversationId, (entry) => ({ ...entry, status: entry.conversation ? entry.status : "loading", error: null }));
      try {
        accept(await api.conversation(conversationId));
      } catch (error) {
        if (isApiError(error) && error.code === "conversation_not_found") markMissing(conversationId, error);
        else patch(conversationId, (entry) => ({ ...entry, status: entry.conversation ? "ready" : "error", error: describeError(error) }));
      } finally {
        loading.current.delete(conversationId);
      }
    })();
    loading.current.set(conversationId, run);
    return run;
  }, [accept, markMissing, patch]);

  const create = useCallback(async (repositoryId: string) => {
    const conversation = await api.createConversation(repositoryId);
    if (conversation.repository_id !== repositoryId) throw new Error("conversation_repository_mismatch");
    const record: ConversationRecord = {
      conversation_id: conversation.conversation_id,
      repository_id: repositoryId,
      title: null,
      preview: null,
      created_at: conversation.created_at,
      updated_at: conversation.updated_at,
      message_count: conversation.metadata.message_count,
    };
    recordsRef.current = { ...recordsRef.current,
                           [repositoryId]: [record, ...(recordsRef.current[repositoryId] ?? [])] };
    setRecords(recordsRef.current);
    commit(conversation.conversation_id, { ...EMPTY, status: "ready", conversation, messages: conversation.messages });
    setActiveMap((current) => ({ ...current, [repositoryId]: conversation.conversation_id }));
    return conversation.conversation_id;
  }, [commit]);

  /** Re-read the latest messages after a turn: the stored (redacted) question, notices, the answer. */
  const reconcile = useCallback(async (conversationId: string, fallback: ChatMessage[]) => {
    try {
      const latest = await api.messages(conversationId, 6);
      patch(conversationId, (entry) => ({ ...entry, messages: merge(entry.messages, latest.messages) }));
      return latest.messages;
    } catch {
      patch(conversationId, (entry) => ({ ...entry, messages: merge(entry.messages, fallback) }));
      return fallback;
    }
  }, [patch]);

  const send = useCallback(async (conversationId: string, content: string) => {
    const entry = entriesRef.current[conversationId];
    const owner = findRecord(conversationId);
    if (!entry || entry.pending || !entry.conversation) return null;
    if (owner && owner.repository_id !== entry.conversation.repository_id) return null;

    // Marked busy at once, so a second send before the next render is refused instead of sent twice.
    commit(conversationId, { ...entry, pending: { content, startedAt: Date.now() }, failure: null });
    const abort = new AbortController();
    inFlight.current.set(conversationId, abort);
    try {
      const reply = await api.sendMessage(conversationId, content, abort.signal);
      if (reply.conversation_id !== conversationId || reply.repository_id !== entry.conversation.repository_id) {
        throw new Error("conversation_repository_mismatch");
      }
      const question: ChatMessage = {
        message_id: reply.user_message_id, role: "USER", kind: "question", content, timestamp: reply.timestamp,
        confidence: null, citations: [], evidence_count: null, queries_used: [], limitations: [], referenced_entities: [],
        claims: [], resolved_references: [], interpreted_question: null, clarification: null, usage: null,
        analysis_id: null, error_code: null,
      };
      const { conversation_id: _c, repository_id: _r, user_message_id: _u, ...answer } = reply;
      const messages = await reconcile(conversationId, [question, answer]);
      patch(conversationId, (current) => ({
        ...current, pending: null,
        conversation: current.conversation ? {
          ...current.conversation, updated_at: reply.timestamp,
          metadata: { ...current.conversation.metadata, turns: current.conversation.metadata.turns + 1,
                      analysis_id: reply.analysis_id ?? current.conversation.metadata.analysis_id,
                      pending_clarification: reply.kind === "clarification" },
        } : current.conversation,
      }));
      const record = findRecord(conversationId);
      updateRecord(conversationId, {
        title: record?.title ?? titleFromQuestion(messages.find((message) => message.role === "USER")?.content ?? content),
        preview: markdownPreview(reply.content, 96),
        updated_at: reply.timestamp,
        turns: (record?.turns ?? 0) + 1,
      });
      return reply;
    } catch (error) {
      if (isApiError(error) && error.code === "conversation_not_found") {
        markMissing(conversationId, error);
        return null;
      }
      const stopped = abort.signal.aborted;
      const stored = isApiError(error) && !!error.details?.some((detail) => typeof detail.user_message_id === "string");
      if (stored) await reconcile(conversationId, []);
      patch(conversationId, (current) => ({ ...current, pending: null,
                                             failure: { error: describeError(error), content, stored, stopped } }));
      const record = findRecord(conversationId);
      if (record && !record.title) updateRecord(conversationId, { title: titleFromQuestion(content) });
      return null;
    } finally {
      if (inFlight.current.get(conversationId) === abort) inFlight.current.delete(conversationId);
    }
  }, [commit, findRecord, markMissing, patch, reconcile, updateRecord]);

  const stop = useCallback((conversationId: string) => inFlight.current.get(conversationId)?.abort(), []);

  const clear = useCallback(async (conversationId: string) => {
    try {
      const conversation = await api.clearConversation(conversationId);
      accept(conversation);
      patch(conversationId, (entry) => ({ ...entry, failure: null }));
      updateRecord(conversationId, { title: null, preview: null });
    } catch (error) {
      if (isApiError(error) && error.code === "conversation_not_found") markMissing(conversationId, error);
      throw error;
    }
  }, [accept, markMissing, patch, updateRecord]);

  const remove = useCallback(async (conversationId: string) => {
    try {
      await api.deleteConversation(conversationId);
    } catch (error) {
      if (!(isApiError(error) && error.code === "conversation_not_found")) throw error;
    }
    dropRecord(conversationId);
  }, [dropRecord]);

  const forget = useCallback((conversationId: string) => dropRecord(conversationId), [dropRecord]);

  const forgetRepository = useCallback((repositoryId: string) => {
    setRecords((current) => {
      const next = { ...current };
      delete next[repositoryId];
      return next;
    });
    setActiveMap((current) => {
      const next = { ...current };
      delete next[repositoryId];
      return next;
    });
  }, []);

  const forgetAll = useCallback(() => {
    setRecords({});
    setActiveMap({});
    setEntries({});
  }, []);

  const dismissFailure = useCallback((conversationId: string) => {
    patch(conversationId, (entry) => ({ ...entry, failure: null }));
  }, [patch]);

  const recordsFor = useCallback((repositoryId: string) =>
    [...(records[repositoryId] ?? [])].sort((a, b) => b.updated_at.localeCompare(a.updated_at)), [records]);
  const record = useCallback((conversationId: string) => {
    for (const list of Object.values(records)) {
      const found = list.find((item) => item.conversation_id === conversationId);
      if (found) return found;
    }
    return null;
  }, [records]);
  const entry = useCallback((conversationId: string) => entries[conversationId] ?? null, [entries]);
  const activeFor = useCallback((repositoryId: string) => active[repositoryId] ?? null, [active]);
  const setActive = useCallback((repositoryId: string, conversationId: string | null) => {
    setActiveMap((current) => {
      if ((current[repositoryId] ?? null) === conversationId) return current;
      const next = { ...current };
      if (conversationId) next[repositoryId] = conversationId;
      else delete next[repositoryId];
      return next;
    });
  }, []);

  const requestDraft = useCallback((repositoryId: string, text: string, sendNow = false) => {
    setDraft({ repositoryId, text, send: sendNow, nonce: Date.now() + Math.random() });
  }, []);
  const consumeDraft = useCallback((nonce: number) => {
    setDraft((current) => (current?.nonce === nonce ? null : current));
  }, []);

  const value = useMemo<ChatValue>(() => ({
    recordsFor, record, entry, activeFor, setActive, create, load, send, stop, clear, remove, forget, forgetRepository,
    forgetAll, dismissFailure, draft, requestDraft, consumeDraft,
  }), [recordsFor, record, entry, activeFor, setActive, create, load, send, stop, clear, remove, forget, forgetRepository,
       forgetAll, dismissFailure, draft, requestDraft, consumeDraft]);
  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}

export function useChat(): ChatValue {
  const value = useContext(ChatContext);
  if (!value) throw new Error("useChat outside ChatProvider");
  return value;
}
