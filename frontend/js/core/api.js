/**
 * API client.
 *
 * The admin session lives in an httpOnly cookie set by the server, so no
 * credential is ever held in JavaScript or browser storage. The only thing
 * stored client-side is the signed guest progress token, which the server
 * verifies on every request and which grants nothing if tampered with.
 */

import { isPreview, storageKey, store } from "./storage.js";

const BASE = "/api/v1";
const PROGRESS_KEY = storageKey("progress");

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request(path, { method = "GET", body, headers = {} } = {}) {
  const options = { method, headers: { ...headers }, credentials: "same-origin" };

  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(`${BASE}${path}`, options);
  } catch {
    throw new ApiError("Can't reach the server. Check your connection.", 0);
  }

  if (response.status === 204) return null;

  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail ?? response.statusText;
    throw new ApiError(
      typeof detail === "string" ? detail : "Request failed.",
      response.status
    );
  }
  return payload;
}

/* ------------------------------------------------------- guest progress -- */

/** Read the signed progress token from local storage, if any. */
export function loadProgressToken() {
  try {
    return store.getItem(PROGRESS_KEY) || null;
  } catch {
    return null; // Private mode or storage disabled — start fresh each visit.
  }
}

export function saveProgressToken(token) {
  if (!token) return;
  try {
    store.setItem(PROGRESS_KEY, token);
  } catch {
    /* Progress simply won't persist; the session still works. */
  }
}

export function clearProgressToken() {
  try {
    store.removeItem(PROGRESS_KEY);
  } catch {
    /* nothing to do */
  }
}

/* ------------------------------------------------------------- public --- */

export const api = {
  health: () => request("/health"),

  portfolioState(token = loadProgressToken()) {
    const query = token ? `?progress_token=${encodeURIComponent(token)}` : "";
    return request(`/portfolio/state${query}`);
  },

  /**
   * Ask a question.
   * @param {string} question
   * @param {{token?: string, history?: Array}} [options]
   *   `history` is the recent conversation, sent so follow-ups like "why did
   *   you use it?" can be resolved. It never widens what may be retrieved —
   *   the signed progress token alone decides that, server-side.
   */
  ask(question, { token = loadProgressToken(), history = [] } = {}) {
    return request("/query", {
      method: "POST",
      body: {
        question,
        progress_token: token,
        history,
        // The console preview's questions stay out of the visitor log.
        preview: isPreview,
      },
    });
  },

  attemptChallenge(levelId, challengeId, answer, token = loadProgressToken()) {
    return request("/challenges/attempt", {
      method: "POST",
      body: {
        level_id: levelId,
        challenge_id: challengeId,
        answer,
        progress_token: token,
      },
    });
  },

  challengeHint(levelId, challengeId, token = loadProgressToken()) {
    return request("/challenges/hint", {
      method: "POST",
      body: { level_id: levelId, challenge_id: challengeId, progress_token: token },
    });
  },

  redeemInvitation(code, token = loadProgressToken()) {
    return request("/invitations/redeem", {
      method: "POST",
      body: { code, progress_token: token },
    });
  },

  /* ----------------------------------------------------------- admin --- */

  login: (apiKey) =>
    request("/admin/session", { method: "POST", body: { api_key: apiKey } }),
  logout: () => request("/admin/session", { method: "DELETE" }),

  overview: () => request("/admin/overview"),

  documents: () => request("/documents"),
  uploadDocument(file, levelId) {
    const form = new FormData();
    form.append("file", file);
    if (levelId) form.append("level_id", levelId);
    return request("/documents/upload", { method: "POST", body: form });
  },
  updateDocument: (id, changes) =>
    request(`/documents/${encodeURIComponent(id)}`, { method: "PATCH", body: changes }),
  reorderDocuments: (orderedIds) =>
    request("/documents/reorder", { method: "POST", body: { ordered_ids: orderedIds } }),
  deleteDocument: (id) =>
    request(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  retryDocument: (id) =>
    request(`/documents/${encodeURIComponent(id)}/retry`, { method: "POST" }),
  // Owner-only download; the session cookie authorizes it.
  documentFileUrl: (id) => `${BASE}/documents/${encodeURIComponent(id)}/file`,

  levels: () => request("/levels"),
  saveLevels: (levels) => request("/levels", { method: "PUT", body: { levels } }),

  branding: () => request("/branding"),
  skins: () => request("/skins"),
  appearance: () => request("/appearance"),
  saveAppearance: (appearance) => request("/appearance", { method: "PUT", body: appearance }),
  saveBranding: (branding) => request("/branding", { method: "PUT", body: branding }),
  saveOwner: (owner) => request("/owner", { method: "PUT", body: owner }),

  footer: () => request("/footer"),
  saveFooter: (footer) => request("/footer", { method: "PUT", body: footer }),

  settings: () => request("/settings"),
  saveSettings: (settings) => request("/settings", { method: "PUT", body: settings }),

  uploadAvatar(file) {
    const form = new FormData();
    form.append("file", file);
    return request("/profile/avatar", { method: "POST", body: form });
  },
  deleteAvatar: () => request("/profile/avatar", { method: "DELETE" }),

  aiConfig: () => request("/ai"),
  saveAiConfig: (changes) => request("/ai", { method: "PUT", body: changes }),

  reindex: () => request("/admin/reindex", { method: "POST" }),
  indexStatus: () => request("/admin/index"),
  rebuildIndex: () => request("/admin/index/rebuild", { method: "POST" }),

  invitations: () => request("/admin/invitations"),
  createInvitation: (invitation) =>
    request("/admin/invitations", { method: "POST", body: invitation }),
  updateInvitation: (id, changes) =>
    request(`/admin/invitations/${encodeURIComponent(id)}`, { method: "PATCH", body: changes }),
  rotateInvitation: (id) =>
    request(`/admin/invitations/${encodeURIComponent(id)}/rotate`, { method: "POST" }),
  revokeInvitation: (id) =>
    request(`/admin/invitations/${encodeURIComponent(id)}/revoke`, { method: "POST" }),
  deleteInvitation: (id) =>
    request(`/admin/invitations/${encodeURIComponent(id)}`, { method: "DELETE" }),
  visitors: () => request("/admin/visitors"),

  visitorQuestions({ search = "", status = "all", days = null } = {}) {
    const params = new URLSearchParams({ search, status });
    if (days) params.set("days", String(days));
    return request(`/admin/questions?${params}`);
  },
  clearVisitorQuestions: () => request("/admin/questions", { method: "DELETE" }),

  // One-click setup. `import` reads the sources and returns a draft without
  // writing anything; only `apply` commits it.
  setupImport: (formData) => request("/setup/import", { method: "POST", body: formData }),
  setupApply: (payload) => request("/setup/apply", { method: "POST", body: payload }),
};

export function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
