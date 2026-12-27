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
import { isSafeHref } from "./links.js";
import { currentLanguage, languageOf, pick, setLanguage, startingLanguage, t } from "./i18n.js";

/** Wording used when the owner left a line blank in the console. */
const DEFAULT_COPY = {
  welcome_message: "Ask me anything.",
  chat_placeholder: "Ask a question…",
  challenge_prompt: "Curious for more?",
  unlock_message: "Its documents are now part of the conversation. Ask about them.",
  locked_message: "Answer its questions to open it.",
};

/** Owner-written lines that may be in two languages ("Work | 工作"). */
const BRANDING_TEXT = [
  "site_name", "tagline", "intro", "welcome_message", "chat_placeholder",
  "challenge_prompt", "unlock_message", "locked_message",
];

const HOUR = 3600 * 1000;

/** How to open a tier, in the visitor's language. The server's wording is English. */
function requirementText(level) {
  if (level.access !== "challenge" || !level.required_count) return t(level.requirement ?? "");
  const { required_count: needed, challenge_count: total } = level;
  const text =
    needed < total
      ? t("Answer {needed} of {total} questions", { needed, total })
      : total === 1
        ? t("Answer the question")
        : total === 2
          ? t("Answer both questions")
          : t("Answer all {total} questions", { total });
  return level.access_days
    ? `${text}${currentLanguage() === "zh" ? "，" : " · "}${t("open for {days} days", { days: level.access_days })}`
    : text;
}

/** The server's state with every owner-written line in the visitor's language. */
function inVisitorLanguage(raw) {
  const branding = { ...raw.branding };
  for (const key of BRANDING_TEXT) branding[key] = pick(branding[key]);
  const levels = (raw.levels ?? []).map((level) => ({
    ...level,
    name: pick(level.name),
    subtitle: pick(level.subtitle),
    description: pick(level.description),
    requirement: currentLanguage() === "en" ? level.requirement : requirementText(level),
    suggested_questions: (level.suggested_questions ?? []).map(pick),
    challenges: (level.challenges ?? []).map((challenge) => ({
      ...challenge,
      prompt: pick(challenge.prompt),
      options: (challenge.options ?? []).map((option) => ({ ...option, text: pick(option.text) })),
    })),
  }));
  // Themes without groups show one list: the owner's own, else the tiers'.
  const general = (branding.suggested_questions ?? []).map(pick);
  branding.suggested_questions = general.length
    ? general
    : levels.flatMap((level) => level.suggested_questions).slice(0, 8);
  const footer = raw.footer && {
    ...raw.footer,
    tagline: pick(raw.footer.tagline),
    note: pick(raw.footer.note),
  };
  const owner = raw.owner && { ...raw.owner, headline: pick(raw.owner.headline) };
  return { ...raw, branding, levels, footer, owner };
}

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
    /** The same as the server sent it, before a language was chosen. */
    this._raw = null;
    /** The languages the theme has words for; set through `useLanguages`. */
    this.languages = ["en"];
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
   *   "language" — the interface language changed (`lang`), only for themes
   *             that export `languages`. Redraw every word.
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
    this._raw = next;
    this.state = inVisitorLanguage(next);
    saveProgressToken(next.progress_token);
    this._emit("state", this.state);
  }

  /* --------------------------------------------------------- language -- */

  /** "en" or "zh". */
  get lang() {
    return currentLanguage();
  }

  /** What the theme can show, before it is mounted. Called by boot.js. */
  useLanguages(languages) {
    this.languages = languages?.length ? languages : ["en"];
    const first = startingLanguage();
    this._speak(this.languages.includes(first) ? first : "en");
  }

  /** Switch to the language of a question. `ask()` does this by itself. */
  followLanguage(question) {
    const spoken = languageOf(question);
    if (spoken && this.languages.includes(spoken)) this._speak(spoken, { remember: true });
  }

  _speak(language, options) {
    if (!setLanguage(language, options)) return;
    if (this._raw) this.state = inVisitorLanguage(this._raw);
    this._emit("language", language);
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

  /**
   * Starter questions by tier, for the home page, in tier order:
   *   [{level, locked, questions}]
   * A closed tier has no questions, only its lock: opening it is offered
   * instead. Without tiers there is one group, with `level: null`.
   */
  get starters() {
    const general = (this._raw?.branding?.suggested_questions ?? []).map(pick);
    if (!this.showProgression) {
      const questions = this.branding.suggested_questions ?? [];
      return questions.length ? [{ level: null, locked: false, questions }] : [];
    }
    let unplaced = general;
    const groups = this.levels.map((level) => {
      let questions = level.unlocked ? level.suggested_questions ?? [] : [];
      // The general list belongs to the first open tier without its own.
      if (level.unlocked && !questions.length) {
        questions = unplaced;
        unplaced = [];
      }
      return { level, locked: !level.unlocked, questions };
    });
    const shown = groups.filter((group) => group.locked || group.questions.length);
    return shown.length === 1 && !shown[0].locked ? [{ ...shown[0], level: null }] : shown;
  }

  /**
   * How many wrong answers are left at a closed tier today, as a sentence;
   * "" when the owner set no limit.
   */
  triesText(level) {
    const left = level?.tries_left;
    if (level?.unlocked || left == null) return "";
    if (left === 1) return t("1 wrong answer left today");
    if (left > 1) return t("{left} wrong answers left today", { left });
    // Counted per UTC day, so say how long rather than "tomorrow".
    const hours = Math.ceil((24 * HOUR - (Date.now() % (24 * HOUR))) / HOUR);
    return hours > 1
      ? t("No tries left today. You can try again in about {hours} hours.", { hours })
      : t("No tries left today. You can try again within an hour.");
  }

  /**
   * The owner's 30-second introduction, `{title, items: [{label, text}],
   * contacts}`, or null while it is switched off. kit.js's introButton()
   * draws it.
   */
  get intro() {
    const intro = this._raw?.quick_intro;
    if (!intro) return null;
    return {
      title: pick(intro.title) || t("About me in 30 seconds"),
      items: intro.items.map((item) => ({ label: pick(item.label), text: pick(item.text) })),
      contacts: this.footer.show ? (this.footer.contacts ?? []).filter((contact) => isSafeHref(contact.href)) : [],
    };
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
    return this.branding[key] || t(DEFAULT_COPY[key] ?? "");
  }

  /**
   * What happens to a question, stated plainly. Show it near the input:
   * who writes the answer, and whether the owner keeps a log.
   */
  get privacyNote() {
    return [
      this.state?.provider === "local"
        ? t("Answers quote the documents directly.")
        : t("Answers are written by an AI model from these documents."),
      this.state?.questions_logged
        ? t("Questions are saved so the owner can see what people ask.")
        : "",
    ]
      .filter(Boolean)
      .join(this.lang === "zh" ? "" : " ");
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
   *   { answer, sources, actions, state, notice, related, want, offer, nudge }
   * - sources: [{filename, snippet, level_name}] — empty when citations are off
   * - actions: [{type, label, url, icon}] — links the owner configured
   * - state:   "answered" | "unknown" | "locked" | "empty" | "greeting" | ...
   * - notice:  a line to show under this answer: today's AI answers are used
   *            up, so it quotes the documents. Usually "". Not stored, since
   *            it is only true now.
   * - related: up to three questions to ask next, each with an answer; pass
   *            one to `ask()`. kit.js's relatedQuestions() draws them.
   * - want:    {label, thanks, send()} when there was no answer and the
   *            visitor can ask for one: draw it with kit.js's wantButton().
   *            Else null. Not stored either.
   * - offer:   {level, challenge, lockedName} — a question from the closed
   *            optional tier that holds the answer, to show right here; or null
   * - nudge:   a closed optional tier to suggest exploring; or null
   * Rejects with an Error whose message is fit to show the visitor.
   *
   * `onText(text)` is called with the answer so far while it is written; not
   * every answer is. The result replaces it. kit.js's draftAnswer() draws it.
   */
  async ask(question, { onText = null } = {}) {
    const text = String(question ?? "").trim();
    if (!text) throw new ApiError(t("Type a question first."), 400);
    this.followLanguage(text);

    this.conversation.add("user", text);
    const resets = this._resets;
    let result;
    try {
      // History travels with the question so "why did you use it?" resolves.
      // It grants nothing: the signed progress token alone decides access.
      result = await api.ask(text, {
        token: loadProgressToken(),
        history: this.conversation.context(),
        onText,
      });
    } catch (error) {
      if (error.status === 429) {
        throw new ApiError(
          t("That's a lot of questions at once — give it a moment and try again."),
          429
        );
      }
      throw error;
    }

    const sources = (this.showSources ? result.sources ?? [] : []).map((source) => ({
      ...source,
      level_name: pick(source.level_name),
    }));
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
    return {
      answer: result.answer,
      sources,
      actions,
      state: result.state,
      notice: result.notice || "",
      related: result.related ?? [],
      want: this._want(result),
      offer,
      nudge,
    };
  }

  _want(result) {
    if (!result.want) return null;
    const { question_id: id, label, thanks } = result.want;
    return { label, thanks, send: () => api.wantAnswer(id) };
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
    const level = this.exploreTiers.find((item) => !item.unlocked && item.tries_left !== 0 && item.challenges?.length);
    if (!level) return null;
    this._nudgedFor = level.id;
    return level;
  }

  /* ------------------------------------------------------- challenges -- */

  /**
   * Answer a challenge. `answer` is text; for yes_no send "yes"/"no", for
   * multiple_choice send the option's id. Resolves to
   *   { correct, feedback, newly_unlocked, newly_unlocked_names, tries_left }
   * `tries_left` is null without a daily limit. At 0 no answer counts until
   * the next day, and `feedback` says so.
   * On a correct answer the state is refreshed and "state" fires.
   */
  async attempt(levelId, challengeId, answer) {
    const result = await api.attemptChallenge(levelId, challengeId, answer, loadProgressToken(), this.lang);
    saveProgressToken(result.progress_token);
    const names = (result.newly_unlocked_names ?? []).map(pick);
    if (!result.correct) {
      const tried = this._raw?.levels?.find((level) => level.id === levelId);
      if (tried) tried.tries_left = result.tries_left ?? null;
      if (this._raw) this.state = inVisitorLanguage(this._raw);
    } else {
      this._setState(await api.portfolioState(result.progress_token));
      if (names.length) {
        // Kept in the transcript, so a returning visitor sees how they got here.
        this.conversation.add("system", t("{names} opened.", { names: names.join(t(" and ")) }));
      }
    }
    return { ...result, newly_unlocked: result.newly_unlocked ?? [], newly_unlocked_names: names };
  }

  /** Resolves to `{hint}`. Only offer it when `challenge.has_hint`. */
  async hint(levelId, challengeId) {
    const { hint } = await api.challengeHint(levelId, challengeId, loadProgressToken());
    return { hint: pick(hint) };
  }

  /* ------------------------------------------------------ invitations -- */

  /**
   * Use an invitation code. Resolves to `{label, opened_names}`; on success
   * the state is refreshed and "state" fires. Rejects with a message fit to
   * show: unknown, revoked and expired codes all read the same.
   */
  async redeem(code) {
    const text = String(code ?? "").trim();
    if (!text) throw new ApiError(t("Enter the invitation code."), 400);
    let result;
    try {
      result = await api.redeemInvitation(text, loadProgressToken());
    } catch (error) {
      if (error.status === 429) {
        throw new ApiError(t("That's too many tries for now. Wait a minute and try again."), 429);
      }
      throw error;
    }
    saveProgressToken(result.progress_token);
    this._setState(await api.portfolioState(result.progress_token));
    return { label: result.label, opened_names: (result.opened_names ?? []).map(pick) };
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
