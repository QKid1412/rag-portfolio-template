/**
 * The visitor's conversation, kept in their own browser.
 *
 * Visitors have no account and the server keeps no transcript, so if the
 * conversation is to survive a refresh it has to live here. Only what is
 * needed to redraw the thread is stored — role, text, citations, actions —
 * and never a token, a key, or anything the server didn't already send.
 *
 * Storage can fail (private mode, a full quota, a browser that blocks it). It
 * failing must never break the chat, so every access is guarded and the app
 * simply carries on without persistence.
 */

import { storageKey } from "./storage.js";

const KEY = storageKey("conversation");
const VISITOR_KEY = storageKey("visitor");

/** Bumped when the stored shape changes, so old data is dropped, not misread. */
const VERSION = 1;

/** Enough to feel continuous; small enough to stay well inside any quota. */
const MAX_MESSAGES = 60;

/** How much of the conversation is replayed to the server for context. */
const CONTEXT_TURNS = 6;

function read() {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed?.version === VERSION && Array.isArray(parsed.messages)
      ? parsed
      : null;
  } catch {
    return null;
  }
}

function write(messages) {
  try {
    localStorage.setItem(
      KEY,
      JSON.stringify({ version: VERSION, messages, updated: Date.now() })
    );
  } catch {
    /* Out of quota or storage disabled — the conversation just won't persist. */
  }
}

export class Conversation {
  constructor() {
    this.messages = read()?.messages ?? [];
  }

  get isEmpty() {
    return this.messages.length === 0;
  }

  /**
   * Append a message and persist.
   * @param {"user"|"assistant"|"system"} role
   * @param {string} content
   * @param {{sources?: Array, actions?: Array, state?: string,
   *          challengeLevelId?: string|null}} [extras]
   */
  add(role, content, extras = {}) {
    const message = { role, content };
    if (extras.sources?.length) message.sources = extras.sources;
    if (extras.actions?.length) message.actions = extras.actions;
    if (extras.state) message.state = extras.state;
    if (extras.challengeLevelId) message.challengeLevelId = extras.challengeLevelId;

    this.messages.push(message);
    // Trim from the front: the recent conversation is the part worth keeping.
    if (this.messages.length > MAX_MESSAGES) {
      this.messages = this.messages.slice(-MAX_MESSAGES);
    }
    write(this.messages);
    return message;
  }

  /**
   * The tail of the conversation, as the chat API wants it.
   *
   * System notices are excluded — they are the app talking about itself, not
   * a turn the assistant should try to resolve a reference against.
   */
  context(limit = CONTEXT_TURNS) {
    return this.messages
      .filter((message) => message.role === "user" || message.role === "assistant")
      .slice(-limit)
      .map((message) => ({ role: message.role, content: message.content }));
  }

  clear() {
    this.messages = [];
    try {
      localStorage.removeItem(KEY);
    } catch {
      /* nothing to do */
    }
  }
}

/**
 * A random id this browser made up for itself.
 *
 * It exists so the owner can see that six questions were one person exploring
 * rather than six people bouncing. The server only ever stores a salted hash
 * of it, and it identifies a browser, not a human — clearing site data makes
 * a new one.
 */
export function visitorId() {
  try {
    let id = localStorage.getItem(VISITOR_KEY);
    if (!id) {
      id = crypto.randomUUID();
      localStorage.setItem(VISITOR_KEY, id);
    }
    return id;
  } catch {
    return null; // Storage unavailable — the questions are logged without one.
  }
}
