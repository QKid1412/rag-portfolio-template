/**
 * The portfolio without an interface.
 *
 * Everything a visitor can do — ask, answer a challenge, ask for a hint,
 * pick a colour scheme — goes through one `PortfolioApp`. A theme ("skin") only
 * draws: it reads `app.state`, calls these methods, and renders what they
 * return. Progress tokens, the stored conversation, the nudge rule, and the
 * citations switch all live here, so every skin behaves the same way.
 *
 * This is the contract in skins-guide.md. Change it with care: every
 * installed skin depends on it.
 */

import { api, ApiError, clearProgressToken, loadProgressToken, saveProgressToken } from "./api.js";
import { Conversation, forgetLegacyVisitorId } from "./history.js";
import { chooseColor } from "./colors.js";

/** Wording used when the owner left a line blank in the console. */
const DEFAULT_COPY = {
  welcome_message: "Ask me anything.",
  chat_placeholder: "Ask a question…",
  challenge_prompt: "Curious for more?",
  unlock_message: "Its documents are now part of the conversation. Ask about them.",
  locked_message: "Answer its questions to open it.",
};

/** Questions asked before an optional area is suggested unprompted. */
const NUDGE_AFTER = 3;

/**
 * An invitation code in the address, `/#invite=CODE`, removed as soon as it
 * is read so it isn't left in the address bar, bookmarked, or shared on. A
 * fragment never reaches the server, so the code stays out of its logs.
 */
function takeInviteFromUrl() {
  const match = /(?:^#|&)invite=([^&]+)/.exec(window.location.hash || "");
  if (!match) return "";
  const rest = window.location.hash.replace(match[0], "").replace(/^#&?/, "");
  const clean = window.location.pathname + window.location.search + (rest ? `#${rest}` : "");
  try {
    window.history.replaceState(null, "", clean);
  } catch {
    /* the code is still used; it just stays visible */
  }
  try {
    return decodeURIComponent(match[1]);
  } catch {
    return match[1];
  }
}

export class PortfolioApp {
  constructor() {
    /** The last `/portfolio/state` response. Null until `load()` succeeds. */
    this.state = null;
    /** Why `load()` failed, if it did. */
    this.loadError = null;
    this.conversation = new Conversation();
    this._listeners = new Map();
    this._asked = 0;
    this._resets = 0;
    this._nudgedFor = null;
    /**
     * The outcome of an invitation link this page was opened with:
     * `{ok: true, label, opened_names}` or `{ok: false, message}`; null when
     * there was none. Show it once, after `load()`.
     */
    this.invitation = null;
    forgetLegacyVisitorId();
  }

  /* ---------------------------------------------------------- loading -- */

  async load() {
    if (!this._watchingInvites) {
      // An invitation link opened in a tab already showing the site changes
      // only the fragment; start over so it is read like a fresh visit.
      this._watchingInvites = true;
      window.addEventListener("hashchange", () => {
        if (/(?:^#|&)invite=/.test(window.location.hash)) window.location.reload();
      });
    }
    const invite = takeInviteFromUrl();
    try {
      this._setState(await api.portfolioState(loadProgressToken()));
      this.loadError = null;
    } catch (error) {
      // A token the server no longer accepts shouldn't strand the visitor.
      clearProgressToken();
      this.loadError = error;
    }
    if (invite && this.state) {
      try {
        this.invitation = { ok: true, ...(await this.redeem(invite)) };
      } catch (error) {
        this.invitation = { ok: false, message: error.message };
      }
    }
    return this.state;
  }

  /**
   * Subscribe to an event. Returns a function that unsubscribes.
   *   "state" — fired with the new state whenever it changes (an unlock, a
   *             solved question). Redraw progress from it.
   */
  on(event, handler) {
    if (!this._listeners.has(event)) this._listeners.set(event, new Set());
    this._listeners.get(event).add(handler);
    return () => this._listeners.get(event)?.delete(handler);
  }

  _emit(event, detail) {
    for (const handler of this._listeners.get(event) ?? []) handler(detail);
  }

  _setState(next) {
    this.state = next;
    saveProgressToken(next.progress_token);
    this._emit("state", next);
  }

  /* ---------------------------------------------------------- reading -- */

  get branding() {
    return this.state?.branding ?? {};
  }

  get owner() {
    return this.state?.owner ?? {};
  }

  /** Footer settings: `{show, tagline, note, contacts: [{label, href, kind, icon}]}`. */
  get footer() {
    return this.state?.footer ?? { show: false, contacts: [] };
  }

  get siteName() {
    return this.branding.site_name || "My Portfolio";
  }

  /**
   * Visible tiers ("levels"), in order. Each has `access`: "public" (the
   * portfolio, always open), "challenge" (optional, opened by answering its
   * own questions) or "invitation" (listed only for people invited).
   */
  get levels() {
    return this.state?.levels ?? [];
  }

  /** The always-open portfolio. */
  get portfolioTiers() {
    return this.levels.filter((level) => level.access === "public");
  }

  /** Optional areas a visitor may choose to explore by answering questions. */
  get exploreTiers() {
    return this.levels.filter((level) => level.access === "challenge" && !level.invited);
  }

  /** Tiers open to this visitor through an invitation. */
  get invitedTiers() {
    return this.levels.filter((level) => level.access === "invitation" || level.invited);
  }

  level(levelId) {
    return this.levels.find((level) => level.id === levelId) ?? null;
  }

  /**
   * Whether to show tiers at all. In knowledge mode the questions are off,
   * but invited tiers are still worth showing to the people they're for.
   */
  get showProgression() {
    if (this.state?.levels_enabled) return this.levels.length > 1 || this.invitedTiers.length > 0;
    return this.invitedTiers.length > 0;
  }

  /** Whether answers carry citations. Off means the server sends none. */
  get showSources() {
    return this.state?.show_sources !== false;
  }

  /** True when nothing can be asked yet: no documents are available. */
  get isEmpty() {
    return !this.state?.documents_available;
  }

  /** Owner-configured wording, or the built-in default when blank. */
  copy(key) {
    return this.branding[key] || DEFAULT_COPY[key] || "";
  }

  /**
   * What happens to a question, stated plainly. Show it near the input:
   * who writes the answer, and whether the owner keeps a log.
   */
  get privacyNote() {
    return [
      this.state?.provider === "local"
        ? "Answers quote the documents directly."
        : "Answers are written by an AI model from these documents.",
      this.state?.questions_logged
        ? "Questions are saved so the owner can see what people ask."
        : "",
    ]
      .filter(Boolean)
      .join(" ");
  }

  /** The first unanswered question of a closed optional tier, or null. */
  nextChallenge(levelId) {
    const level = this.level(levelId);
    if (!level || level.unlocked || level.access !== "challenge") return null;
    return (level.challenges ?? []).find((challenge) => !challenge.solved) ?? null;
  }

  /* ----------------------------------------------------- conversation -- */

  /**
   * The stored conversation, oldest first: `{role, content, sources?,
   * actions?, state?}` with role "user" | "assistant" | "system".
   */
  get history() {
    return this._visible(this.conversation.messages);
  }

  /**
   * An earlier visit's conversation. A page opens empty; offer a way to
   * show these (`revealEarlier()`), but don't replay them unasked.
   */
  get earlier() {
    return this._visible(this.conversation.earlier);
  }

  /**
   * Show the earlier conversation: returns it, and from now on follow-up
   * questions may refer back to it. Until then a new visit starts fresh.
   */
  revealEarlier() {
    this.conversation.earlierShown = true;
    return this.earlier;
  }

  _visible(messages) {
    if (this.showSources) return messages;
    // Citations were turned off since these were stored: don't show them.
    return messages.map(({ sources, ...rest }) => rest);
  }

  /** Forget the stored conversation. Unlocked levels are kept. */
  clearHistory() {
    this.conversation.clear();
    this._asked = 0;
    this._resets += 1;
  }

  /**
   * Ask a question. Resolves to
   *   { answer, sources, actions, state, offer, nudge }
   * - sources: [{filename, snippet, level_name}] — empty when citations are off
   * - actions: [{type, label, url, icon}] — links the owner configured
   * - state:   "answered" | "unknown" | "locked" | "empty" | "greeting" | ...
   * - offer:   {level, challenge, lockedName} — a question from the closed
   *            optional tier that holds the answer, to show right here; or null
   * - nudge:   a closed optional tier to suggest exploring; or null
   * Rejects with an Error whose message is fit to show the visitor.
   */
  async ask(question) {
    const text = String(question ?? "").trim();
    if (!text) throw new ApiError("Type a question first.", 400);

    this.conversation.add("user", text);
    const resets = this._resets;
    let result;
    try {
      // History travels with the question so "why did you use it?" resolves.
      // It grants nothing: the signed progress token alone decides access.
      result = await api.ask(text, {
        token: loadProgressToken(),
        history: this.conversation.context(),
      });
    } catch (error) {
      if (error.status === 429) {
        throw new ApiError(
          "That's a lot of questions at once — give it a moment and try again.",
          429
        );
      }
      throw error;
    }

    const sources = this.showSources ? result.sources ?? [] : [];
    const actions = result.actions ?? [];
    // Cleared while waiting: the question is gone, so don't store its answer.
    if (this._resets === resets) {
      this.conversation.add("assistant", result.answer, {
        sources,
        actions,
        state: result.state,
      });
      this._asked += 1;
    }

    const offer = this._offer(result);
    // One invitation at a time: an offered question is enough for this reply.
    const nudge = offer ? null : this._nudge();
    return { answer: result.answer, sources, actions, state: result.state, offer, nudge };
  }

  _offer(result) {
    if (result.state !== "locked" || !result.challenge_level_id) return null;
    const challenge = this.nextChallenge(result.challenge_level_id);
    if (!challenge) return null;
    const level = this.level(result.challenge_level_id);
    return { level, challenge, lockedName: level.name };
  }

  /** Suggest an optional area once, after a few questions. Never a nag. */
  _nudge() {
    if (!this.state?.levels_enabled || this._asked < NUDGE_AFTER || this._nudgedFor) return null;
    const level = this.exploreTiers.find((item) => !item.unlocked && item.challenges?.length);
    if (!level) return null;
    this._nudgedFor = level.id;
    return level;
  }

  /* ------------------------------------------------------- challenges -- */

  /**
   * Answer a challenge. `answer` is text; for yes_no send "yes"/"no", for
   * multiple_choice send the option's id. Resolves to
   *   { correct, feedback, newly_unlocked_names }
   * On a correct answer the state is refreshed and "state" fires.
   */
  async attempt(levelId, challengeId, answer) {
    const result = await api.attemptChallenge(levelId, challengeId, answer, loadProgressToken());
    saveProgressToken(result.progress_token);
    if (result.correct) {
      this._setState(await api.portfolioState(result.progress_token));
      const names = result.newly_unlocked_names ?? [];
      if (names.length) {
        // Kept in the transcript, so a returning visitor sees how they got here.
        this.conversation.add("system", `${names.join(" and ")} opened.`);
      }
    }
    return { ...result, newly_unlocked_names: result.newly_unlocked_names ?? [] };
  }

  /** Resolves to `{hint}`. Only offer it when `challenge.has_hint`. */
  hint(levelId, challengeId) {
    return api.challengeHint(levelId, challengeId, loadProgressToken());
  }

  /* ------------------------------------------------------ invitations -- */

  /**
   * Use an invitation code. Resolves to `{label, opened_names}`; on success
   * the state is refreshed and "state" fires. Rejects with a message fit to
   * show: unknown, revoked and expired codes all read the same.
   */
  async redeem(code) {
    const text = String(code ?? "").trim();
    if (!text) throw new ApiError("Enter the invitation code.", 400);
    let result;
    try {
      result = await api.redeemInvitation(text, loadProgressToken());
    } catch (error) {
      if (error.status === 429) {
        throw new ApiError("That's too many tries for now. Wait a minute and try again.", 429);
      }
      throw error;
    }
    saveProgressToken(result.progress_token);
    this._setState(await api.portfolioState(result.progress_token));
    return { label: result.label, opened_names: result.opened_names ?? [] };
  }

  /* ----------------------------------------------------------- colours -- */

  /**
   * The colour schemes of the theme showing now. Only the owner chooses
   * the theme; a visitor may pick a colour scheme when `canChange`.
   *   list      — [{id, name, swatch, background, text}], default first
   *   current   — the scheme showing now (`<html data-theme>`)
   *   default   — the owner's scheme
   *   canChange — whether this visitor may pick another
   *   choose(id) — switch now and remember it in this browser
   */
  get colors() {
    const data = document.documentElement.dataset;
    const skin = (this.state?.skins ?? []).find((item) => item.id === data.skin);
    const list = skin?.colors ?? [];
    return {
      list,
      current: data.theme || "",
      default: data.themeDefault || "",
      canChange: data.colorChoice === "true" && list.length > 1,
      choose: (id) => chooseColor(id),
    };
  }
}
