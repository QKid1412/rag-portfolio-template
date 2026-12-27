/**
 * Wheel: a profile card beside a wheel of questions.
 *
 * On the home page the wheel has the big panel. With the first question it
 * moves into the profile card (on a phone: beside the question box), where it
 * keeps working, and the conversation takes the panel.
 *
 *   wheel.js      the wheel and the question it picked
 *   pool.js       which questions are on it
 *   fireworks.js  sparks, when Motion is set to Standard
 */

import { createChatPage } from "/static/js/core/chat-page.js";
import { clear, el, prefersReducedMotion, t } from "/static/js/core/kit.js";
import { Fireworks } from "./fireworks.js";
import { Pool } from "./pool.js";
import { Wheel } from "./wheel.js";

/** Every word of this theme is in `t()`, in both languages. */
export const languages = ["en", "zh"];

const PHONE = window.matchMedia("(max-width: 760px)");

/** The colour schemes of skin.json in the visitor's language. */
const schemeName = (id) =>
  ({
    lagoon: t("Lagoon"),
    sky: t("Sky"),
    glacier: t("Glacier"),
    peach: t("Peach"),
    matcha: t("Matcha"),
    tide: t("Night tide"),
  })[id];

export function mount(root, app) {
  let home = true;
  let wheel = null;
  let shown = []; // the owner's questions as last given to the wheel

  const page = createChatPage(app, {
    schemeName,
    drawSwatch,
    leaveHome,
    onAsk(question) {
      wheel?.pool.markAsked(question);
      if (wheel?.current === question) wheel.reset();
    },
    onReply: (question, reply) => wheel?.pool.add(reply?.related),
  });
  const dom = buildFrame(page);
  const fireworks = new Fireworks();
  root.replaceChildren(dom.frame, page.sheet, fireworks.canvas);

  if (!app.state) return page.showLoadError();

  /* ----------------------------------------------------------------- home -- */

  function welcome() {
    return [
      el("h1", { className: "wh-welcome", text: app.copy("welcome_message") }),
      app.branding.intro ? el("p", { className: "wh-intro", text: app.branding.intro }) : null,
      wheel || shown.length > 1
        ? el("p", { className: "wh-pick-hint", text: t("Spin the wheel to pick a question, or press the one you like.") })
        : el("div", { className: "wh-pick-actions" }, shown.map((question) =>
            el("button", { type: "button", className: "cp-btn", text: question, on: { click: () => page.ask(question) } })
          )),
      page.emptyNote(),
    ];
  }

  function buildWheel() {
    shown = page.questions();
    if (shown.length < 2) {
      clear(dom.stage, el("div", { className: "wh-pick is-idle" }, welcome().filter(Boolean)));
      return;
    }
    wheel = new Wheel({ pool: new Pool(shown), onAsk: page.ask, welcome, fireworks });
    place();
  }

  /* -------------------------------------------------------------- layout -- */

  /** Put the wheel where it belongs now, at the size that fits there. */
  function place() {
    if (!wheel) return;
    if (home) {
      if (wheel.node.parentNode !== dom.stage) dom.stage.append(wheel.node, wheel.card);
    } else if (PHONE.matches) {
      if (wheel.node.parentNode !== page.dom.askRow) page.dom.askRow.prepend(wheel.node);
      dom.strip.append(wheel.card);
    } else if (wheel.node.parentNode !== dom.dock) dom.dock.append(wheel.node, wheel.card);
    wheel.setDocked(!home);
    fit();
  }

  function fit() {
    if (!wheel) return;
    if (!home) {
      // In the card, room is left below the wheel for a three-line question.
      wheel.setSize(PHONE.matches ? 50 : Math.max(88, Math.min(200, dom.dock.clientHeight - 160)));
      return;
    }
    const { clientWidth: width, clientHeight: height } = dom.stage;
    const narrow = width < 640;
    dom.stage.classList.toggle("is-narrow", narrow);
    wheel.setSize(
      narrow
        ? Math.max(190, Math.min(width - 48, height - wheel.card.offsetHeight - 34, 420))
        : Math.max(220, Math.min(height - 40, width * 0.55, 520))
    );
  }

  function leaveHome({ still = false } = {}) {
    if (!home) return;
    const before = wheel?.node.getBoundingClientRect();
    const height = dom.stage.offsetHeight;
    home = false;
    dom.frame.classList.remove("is-home");
    page.talk.node.hidden = false;
    place();
    wheel?.reset();
    if (still || prefersReducedMotion() || !before) {
      dom.stage.hidden = true;
      return;
    }

    const { node } = wheel;
    const after = node.getBoundingClientRect();
    const middle = (box) => [box.left + box.width / 2, box.top + box.height / 2];
    const [fromX, fromY] = middle(before);
    const [toX, toY] = middle(after);
    const [dx, dy, scale] = [fromX - toX, fromY - toY, before.width / after.width];
    fireworks.burst(fromX, fromY, { count: 54, power: 560 });
    node.classList.add("is-moving");
    node
      .animate(
        [
          { transform: `translate(${dx}px, ${dy}px) scale(${scale}) rotate(0deg)` },
          { transform: `translate(${dx * 0.45}px, ${dy * 0.45 - 50}px) scale(${1 + (scale - 1) * 0.5}) rotate(-220deg)`, offset: 0.5 },
          { transform: "translate(0, 0) scale(1) rotate(-360deg)" },
        ],
        { duration: 1050, easing: "cubic-bezier(.45, 0, .2, 1)" }
      )
      .finished.catch(() => {})
      .then(() => {
        node.classList.remove("is-moving");
        fireworks.burst(...middle(node.getBoundingClientRect()), { count: PHONE.matches ? 14 : 28, power: PHONE.matches ? 150 : 280 });
      });
    // The chat rises: the empty stage above it closes.
    dom.stage
      .animate([{ height: `${height}px` }, { height: "0px" }], { duration: 950, easing: "cubic-bezier(.45, 0, .2, 1)" })
      .finished.catch(() => {})
      .then(() => {
        dom.stage.hidden = true;
        page.talk.keepInView();
      });
  }

  /* --------------------------------------------------------------- start -- */

  page.render();
  buildWheel();
  const room = new ResizeObserver(fit);
  room.observe(dom.stage);
  room.observe(dom.dock);
  window.addEventListener("resize", place);

  app.on("state", () => {
    const now = page.questions();
    wheel?.pool.add(now.filter((question) => !shown.includes(question)));
    if (wheel) shown = now;
  });
  app.on("language", () => {
    const now = page.questions();
    if (!wheel) {
      if (home) buildWheel();
      return;
    }
    // The same list in the other language, so places can be matched up.
    const words = new Map(shown.map((question, i) => [question, now.length === shown.length ? now[i] : question]));
    wheel.pool.translate(words);
    wheel.pool.add(now);
    wheel.pool.grow();
    wheel.current = words.get(wheel.current) ?? null;
    shown = now;
    wheel.render();
  });

  const earlier = page.earlierBar();
  if (earlier) page.dom.toolbar.before(earlier);
  page.start();
}

/** Each colour choice shows its own wheel; the scheme's colours come from skin.css. */
function drawSwatch(swatch, id) {
  swatch.dataset.whScheme = id;
  const slices = [1, 2, 3, 4, 5, 6].map((n) => `var(--wh-w${n}) ${(n - 1) * 60}deg ${n * 60}deg`);
  swatch.style.background = `conic-gradient(from 60deg, ${slices.join(", ")})`;
}

function buildFrame({ dom: { who, intro, tiers, contacts, toolbar, askRow, privacy }, talk }) {
  const dock = el("div", { className: "wh-dock" });
  const stage = el("div", { className: "wh-stage" });
  const strip = el("div", { className: "wh-strip" });
  talk.node.hidden = true;
  const frame = el("div", { className: "cp wh is-home" }, [
    el("aside", { className: "wh-card" }, [who, tiers, dock, contacts]),
    el("main", { className: "wh-panel" }, [
      el("div", { className: "wh-top" }, [intro, toolbar]), stage, talk.node, strip, askRow, privacy,
    ]),
  ]);
  return { frame, dock, stage, strip };
}
