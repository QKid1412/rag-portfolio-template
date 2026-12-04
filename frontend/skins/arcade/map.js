/**
 * Arcade's world map: the tiers as stages, in three groups — the portfolio
 * (always open), bonus stages (optional, opened by answering their
 * questions) and invited stages — and a stage panel ("quest log") that
 * shows one stage and, for a closed optional one, its questions.
 *
 * On phones the map is folded away behind the HUD's Map button.
 */

import { challengeCard, clear, el } from "/static/js/core/kit.js";

export class StageMap {
  constructor(app, dom, handlers, { onCode }) {
    this.app = app;
    this.dom = dom;
    this.handlers = handlers;
    this.onCode = onCode;
    this.openId = null;
    dom.mapToggle.addEventListener("click", () => this.setFolded(this.isOpenOnPhone()));
    // Where focus last was: checking an answer disables its button, which
    // drops focus to the page before the panel redraws.
    this.focusInPanel = false;
    document.addEventListener("focusin", (event) => {
      this.focusInPanel = dom.quests.contains(event.target);
    });
  }

  isOpenOnPhone() {
    return this.dom.page.dataset.map === "open";
  }

  /** On phones, show or hide the map (it is always shown on wide screens). */
  setFolded(folded) {
    if (folded) delete this.dom.page.dataset.map;
    else this.dom.page.dataset.map = "open";
    this.dom.mapToggle.setAttribute("aria-expanded", String(!folded));
    this.dom.mapToggle.textContent = folded ? "Map" : "Close map";
  }

  render() {
    const { app, dom } = this;
    const show = app.showProgression;
    dom.map.hidden = !show;
    if (!show) return;

    const explore = app.state.levels_enabled ? app.exploreTiers : [];
    const groups = [
      ["Portfolio", "Always open", app.portfolioTiers],
      ["Bonus stages", "Optional", explore],
      ["Invited", "Shared with you", app.invitedTiers],
    ].filter(([, , levels]) => levels.length);

    clear(
      dom.stages,
      ...groups.map(([title, note, levels]) =>
        el("div", { className: "ar-group" }, [
          el("h3", { className: "ar-group-title" }, [
            el("span", { className: "ar-label", text: title }),
            el("span", { className: "ar-small ar-dim", text: ` · ${note}` }),
          ]),
          el("ol", { className: "ar-stage-list" }, levels.map((level) => this.stageButton(level))),
        ])
      ),
      el("button", {
        type: "button",
        className: "ar-btn ar-btn-small ar-btn-ghost ar-map-code",
        text: "Enter a code",
        on: { click: () => this.onCode() },
      })
    );

    if (this.openId) {
      const level = app.level(this.openId);
      if (level) this.fill(level);
      else this.close();
    }
  }

  status(level) {
    if (level.unlocked) {
      const docs = level.document_count;
      return docs ? `Open · ${docs} ${docs === 1 ? "doc" : "docs"}` : "Open";
    }
    if (level.access === "challenge" && this.app.state.levels_enabled) {
      const need = level.required_count || level.challenge_count;
      return `Locked · ${Math.min(level.solved_count, need)}/${need}`;
    }
    return "Locked";
  }

  stageButton(level) {
    const number = String(this.app.levels.indexOf(level) + 1).padStart(2, "0");
    const active = level.id === this.openId;
    const status = this.status(level);
    return el("li", {}, [
      el(
        "button",
        {
          type: "button",
          className: `ar-stage${level.unlocked ? "" : " is-locked"}${active ? " is-active" : ""}`,
          dataset: { level: level.id },
          attrs: {
            "aria-current": active ? "true" : null,
            "aria-label": `Stage ${Number(number)}: ${level.name}. ${status}.`,
          },
          on: { click: () => this.open(level) },
        },
        [
          el("span", { className: "ar-stage-no", text: number, attrs: { "aria-hidden": "true" } }),
          el("span", { className: "ar-stage-name", text: level.name }),
          el("span", { className: "ar-stage-status", text: status }),
        ]
      ),
    ]);
  }

  open(level) {
    this.openId = level.id;
    this.setFolded(false);
    this.render();
    this.dom.quests.hidden = false;
    this.dom.quests.focus({ preventScroll: true });
    this.dom.quests.scrollIntoView({ block: "nearest" });
  }

  close() {
    const id = this.openId;
    this.openId = null;
    this.dom.quests.hidden = true;
    this.render();
    // The Close button was just removed: hand focus back to the stage it opened.
    const stage = [...this.dom.page.querySelectorAll(".ar-stage")].find((button) => button.dataset.level === id);
    stage?.focus({ preventScroll: true });
  }

  fill(level) {
    const { app, dom } = this;
    const active = document.activeElement;
    const hadFocus =
      dom.quests.contains(active) || (this.focusInPanel && (!active || active === document.body));
    const parts = [
      el("div", { className: "ar-panel-head" }, [
        el("h2", { className: "ar-label ar-panel-title", text: "Stage" }),
        el("button", {
          type: "button",
          className: "ar-btn ar-btn-small ar-btn-ghost",
          text: "Close",
          on: { click: () => this.close() },
        }),
      ]),
      el("p", { className: "ar-quest-title", text: level.name }),
      level.subtitle ? el("p", { className: "ar-dim", text: level.subtitle }) : null,
      level.description ? el("p", { text: level.description }) : null,
    ];

    if (level.unlocked) {
      parts.push(el("p", { className: "ar-ok", text: "Open. Ask about it in the dialogue." }));
      if (level.open_until) {
        const until = new Date(level.open_until * 1000).toLocaleDateString(undefined, { dateStyle: "medium" });
        parts.push(el("p", { className: "ar-small ar-dim", text: `Open to you until ${until}.` }));
      }
    } else if (level.access === "challenge" && app.state.levels_enabled && level.challenges?.length) {
      parts.push(
        el("p", { className: "ar-label ar-accent", text: app.copy("challenge_prompt") }),
        el("p", { className: "ar-small ar-dim", text: `Optional. ${level.requirement || app.copy("locked_message")}` }),
        ...level.challenges.map((challenge) => challengeCard(level, challenge, this.handlers))
      );
    } else if (level.access === "invitation") {
      parts.push(
        el("p", { className: "ar-dim", text: "This stage opens with an invitation code." }),
        el("button", {
          type: "button",
          className: "ar-btn ar-btn-small",
          text: "Enter a code",
          on: { click: () => this.onCode() },
        })
      );
    } else {
      parts.push(el("p", { className: "ar-dim", text: level.requirement || app.copy("locked_message") }));
    }
    clear(dom.quests, parts);
    // A redraw after an unlock shouldn't drop keyboard focus on the page.
    if (hadFocus && !dom.quests.contains(document.activeElement)) {
      dom.quests.focus({ preventScroll: true });
    }
  }
}
