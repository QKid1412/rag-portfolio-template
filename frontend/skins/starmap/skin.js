/**
 * Star map: every question is a star.
 *
 * On the home page the sky fills the screen. An answered question's star
 * lights up and is joined to the one before, so a visit draws its own
 * constellation; pressing a lit star goes back to its answer. With the first
 * question the sky moves aside for the conversation. On a phone it becomes a
 * strip with the constellation, which opens into the whole sky.
 *
 *   chart.js  which questions are stars, and where they stand
 *   sky.js    drawing the stars and the lines
 *   night.js  far-off stars and shooting stars behind them
 */

import { createChatPage } from "/static/js/core/chat-page.js";
import { clear, el, prefersReducedMotion, t } from "/static/js/core/kit.js";
import { Chart } from "./chart.js";
import { Night } from "./night.js";
import { Sky, starShape } from "./sky.js";

/** Every word of this theme is in `t()`, in both languages. */
export const languages = ["en", "zh"];

const PHONE = window.matchMedia("(max-width: 760px)");

/** The colour schemes of skin.json in the visitor's language. */
const schemeName = (id) =>
  ({
    midnight: t("Midnight"),
    moonlight: t("Moonlight"),
    deepsea: t("Deep sea"),
    pine: t("Pine night"),
    violet: t("Violet night"),
    afterglow: t("Afterglow"),
  })[id];

export function mount(root, app) {
  let home = true;
  let sky = null;
  let shown = []; // the owner's questions as last given to the sky

  const page = createChatPage(app, {
    schemeName,
    drawSwatch,
    leaveHome,
    onAsk(question) {
      openSky(false);
      sky?.setPending(question);
    },
    onReply(question, reply) {
      if (!sky) return;
      // Only an answer lights a star: `want` comes when there was none.
      if (!reply || reply.want) sky.setPending(null);
      else sky.light(question);
      sky.chart.add(reply?.related ?? [], { soon: true });
      sky.render();
    },
  });
  const dom = buildFrame(page);
  const night = new Night(dom.sky);
  root.replaceChildren(dom.frame, page.sheet);

  if (!app.state) return page.showLoadError();

  /* ----------------------------------------------------------------- home -- */

  function renderHello() {
    clear(dom.hello, [
      el("h1", { className: "sm-welcome", text: app.copy("welcome_message") }),
      app.branding.intro ? el("p", { className: "sm-intro", text: app.branding.intro }) : null,
      page.dom.intro,
      shown.length
        ? el("p", { className: "sm-hint", text: t("Every star is a question. Press one to ask it; answered stars light up and join into your constellation.") })
        : null,
      page.emptyNote(),
    ]);
  }

  /** The words around the sky, which far-off stars stay clear of too. */
  const pageWords = () =>
    [page.dom.name, page.dom.role, page.dom.tiers, page.dom.contacts, dom.skyButton, sky.turnButton, ...dom.hello.children]
      .map((node) => node.getBoundingClientRect());

  function buildSky() {
    sky = new Sky({
      chart: new Chart(shown),
      onAsk: page.ask,
      onReturn: (question) => {
        openSky(false);
        page.talk.goTo(question);
      },
      onDraw: (words) => night.draw([...words, ...pageWords()]),
    });
    dom.sky.append(sky.field, sky.turnButton);
    dom.frame.prepend(night.node);
    fit();
    night.start();
  }

  /* -------------------------------------------------------------- layout -- */

  /** Draw the sky for the room it has now. */
  function fit() {
    if (!sky) return;
    const strip = !home && PHONE.matches && !dom.frame.classList.contains("is-open");
    dom.skyButton.hidden = home || !PHONE.matches;
    sky.setStrip(strip);
    sky.render();
  }

  /** On a phone: the whole sky in place of the conversation, or back again. */
  function openSky(open) {
    if (dom.frame.classList.contains("is-open") === open) return;
    const from = sky.rects();
    dom.frame.classList.toggle("is-open", open);
    dom.skyButton.setAttribute("aria-expanded", String(open));
    render();
    fit();
    sky.render({ glide: true, from });
  }

  function leaveHome({ still = false } = {}) {
    if (!home) return;
    const from = sky?.rects();
    home = false;
    dom.frame.classList.remove("is-home");
    dom.hello.hidden = true;
    page.talk.node.hidden = false;
    fit();
    if (still || prefersReducedMotion() || !sky) return;
    sky.render({ glide: true, from });
    dom.panel.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 500, easing: "ease-out" });
  }

  /** The words on and around the sky, in the visitor's language. */
  function render() {
    dom.skyButton.textContent = dom.frame.classList.contains("is-open") ? t("Back to the conversation") : t("Star map");
    dom.sky.setAttribute("aria-label", t("Star map"));
    renderHello();
  }

  /* --------------------------------------------------------------- start -- */

  page.render();
  shown = page.questions();
  render();
  buildSky();
  new ResizeObserver(fit).observe(sky.field);
  PHONE.addEventListener("change", fit);
  dom.skyButton.addEventListener("click", () => openSky(!dom.frame.classList.contains("is-open")));

  app.on("state", () => {
    const now = page.questions();
    sky.chart.add(now.filter((question) => !shown.includes(question)), { soon: true });
    shown = now;
    sky.render({ glide: true });
  });
  app.on("language", () => {
    const now = page.questions();
    // The same list in the other language, so places can be matched up. An
    // answered question keeps the words it was asked in.
    const words = new Map(
      shown.map((question, i) => [question, now.length === shown.length && !sky.chart.isLit(question) ? now[i] : question])
    );
    sky.chart.translate(words);
    sky.chart.add(now.filter((question, i) => !sky.chart.isLit(shown[i])));
    shown = now;
    render();
    sky.render();
  });

  const earlier = page.earlierBar();
  if (earlier) dom.panel.prepend(earlier);
  page.start();
}

/** Each colour choice shows its own sky; the scheme's colours come from skin.css. */
function drawSwatch(swatch, id) {
  swatch.dataset.smScheme = id;
  swatch.removeAttribute("style");
  swatch.append(starShape());
}

function buildFrame({ dom: { who, tiers, contacts, toolbar, askRow, privacy }, talk }) {
  const hello = el("div", { className: "sm-hello" });
  const skyButton = el("button", { type: "button", className: "sm-sky-button", hidden: true, attrs: { "aria-expanded": "false" } });
  const sky = el("section", { className: "sm-sky" }, [hello, skyButton]);
  talk.node.hidden = true;
  const panel = el("main", { className: "sm-panel" }, [talk.node, askRow, privacy]);
  const frame = el("div", { className: "cp sm is-home" }, [
    el("header", { className: "sm-top" }, [who, tiers, contacts, toolbar]),
    sky, panel,
  ]);
  return { frame, panel, sky, hello, skyButton };
}
