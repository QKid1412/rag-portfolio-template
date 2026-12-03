/**
 * The portfolio without an interface.
 *
 * Everything a visitor can do — ask, answer a challenge, ask for a hint,
 * pick a theme — goes through one `PortfolioApp`. A theme ("skin") only
 * draws: it reads `app.state`, calls these methods, and renders what they
 * return. Progress tokens, the stored conversation, the nudge rule, and the
 * citations switch all live here, so every skin behaves the same way.
 *
 * This is the contract in skins-guide.md. Change it with care: every
 * installed skin depends on it.
 */

import { api, ApiError, clearProgressToken, loadProgressToken, saveProgressToken } from "./api.js";
import { Conversation, visitorId } from "./history.js";
import { chooseSkin } from "./skins.js";

/** Wording used when the owner left a line blank in the console. */
const DEFAULT_COPY = {
  welcome_message: "Ask me anything.",
  chat_placeholder: "Ask a question…",
  challenge_prompt: "Ready to go deeper?",
  unlock_message: "New documents are now searchable. Ask something deeper.",
  locked_message: "Explore the previous level to continue.",
};

/** Questions asked before a level's challenge is offered unprompted. */
const NUDGE_AFTER = 3;

export class PortfolioApp {
  constructor() {
    /** The last `/portfolio/state` response. Null until `load()` succeeds. */
    this.state = null;
    /** Why `load()` failed, if it did. */
    this.loadError = null;
    this.conversation = new Conversation();
    this._listeners = new Map();
    this._asked = this.conversation.messages.filter((m) => m.role === "user").length;
    this._nudgedFor = null;
  }

  /* ---------------------------------------------------------- loading -- */

  async load() {
    try {
      this._setState(await api.portfolioState(loadProgressToken()));
      this.loadError = null;
    } catch (error) {
      // A token the server no longer accepts shouldn't strand the visitor.
      clearProgressToken();
      this.loadError = error;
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

  /** Visible levels, in order. Empty in knowledge mode. */
  get levels() {
    return this.state?.levels ?? [];
  }

  level(levelId) {
    return this.levels.find((level) => level.id === levelId) ?? null;
  }

  /** Whether to show levels and progress at all (false in knowledge mode). */
  get showProgression() {
    return Boolean(this.state?.levels_enabled && this.levels.length);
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

  /** The first unanswered challenge of an unlocked level, or null. */
  nextChallenge(levelId) {
    const level = this.level(levelId);
    if (!level?.unlocked) return null;
    return (level.challenges ?? []).find((challenge) => !challenge.solved) ?? null;
  }

  /* ----------------------------------------------------- conversation -- */

  /**
   * The stored conversation, oldest first: `{role, content, sources?,
   * actions?, state?}` with role "user" | "assistant" | "system". Replay it
   * on load so a returning visitor picks up where they left off.
   */
  get history() {
    const messages = this.conversation.messages;
    if (this.showSources) return messages;
    // Citations were turned off since these were stored: don't show them.
    return messages.map(({ sources, ...rest }) => rest);
  }

  /** Forget the stored conversation. Unlocked levels are kept. */
  clearHistory() {
    this.conversation.clear();
    this._asked = 0;
  }

  /**
   * Ask a question. Resolves to
   *   { answer, sources, actions, state, offer, nudge }
   * - sources: [{filename, snippet, level_name}] — empty when citations are off
   * - actions: [{type, label, url, icon}] — links the owner configured
   * - state:   "answered" | "unknown" | "locked" | "empty" | "greeting" | ...
   * - offer:   {level, challenge, lockedName} — the question that opens the
   *            locked answer, to show right here; or null
   * - nudge:   a level whose challenge to suggest; or null
   * Rejects with an Error whose message is fit to show the visitor.
   */
  async ask(question) {
    const text = String(question ?? "").trim();
    if (!text) throw new ApiError("Type a question first.", 400);

    this.conversation.add("user", text);
    let result;
    try {
      // History travels with the question so "why did you use it?" resolves.
      // It grants nothing: the signed progress token alone decides access.
      result = await api.ask(text, {
        token: loadProgressToken(),
        history: this.conversation.context(),
        visitorId: visitorId(),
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
    this.conversation.add("assistant", result.answer, {
      sources,
      actions,
      state: result.state,
    });
    this._asked += 1;

    const offer = this._offer(result);
    const nudge = this._nudge(offer?.level.id);
    return { answer: result.answer, sources, actions, state: result.state, offer, nudge };
  }

  _offer(result) {
    if (result.state !== "locked" || !result.challenge_level_id) return null;
    const challenge = this.nextChallenge(result.challenge_level_id);
    if (!challenge) return null;
    const lockedName =
      this.levels.find((level) => !level.unlocked && result.answer.includes(level.name))
        ?.name ?? "";
    return { level: this.level(result.challenge_level_id), challenge, lockedName };
  }

  _nudge(skipLevelId) {
    if (!this.showProgression || this._asked < NUDGE_AFTER) return null;
    const level = this.levels.find(
      (item) => item.unlocked && item.challenge_count > item.solved_count
    );
    if (!level || level.id === skipLevelId || level.id === this._nudgedFor) return null;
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
        this.conversation.add("system", `${names.join(" and ")} unlocked.`);
      }
    }
    return { ...result, newly_unlocked_names: result.newly_unlocked_names ?? [] };
  }

  /** Resolves to `{hint}`. Only offer it when `challenge.has_hint`. */
  hint(levelId, challengeId) {
    return api.challengeHint(levelId, challengeId, loadProgressToken());
  }

  /* ------------------------------------------------------------ looks -- */

  /**
   * The installed themes and the visitor's choice.
   *   list      — [{id, name, description, palettes}]
   *   current   — the skin showing now
   *   canSwitch — whether the owner lets visitors choose
   *   choose(id) — save the visitor's choice and reload into it
   */
  get skins() {
    const data = document.documentElement.dataset;
    return {
      list: this.state?.skins ?? [],
      current: data.skin,
      default: data.skinDefault,
      canSwitch: data.skinSwitch === "true",
      choose: (id) => chooseSkin(id),
    };
  }
}
