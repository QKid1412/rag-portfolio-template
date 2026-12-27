/** The sky: a star for each question, and lines between the answered ones. */

import { announce, clear, el, prefersReducedMotion, svg, t } from "/static/js/core/kit.js";
import { positions, room, STAR } from "./chart.js";
import { leaveGaps } from "./night.js";

const POINTS = "M12 0C12.9 7.2 16.8 11.1 24 12C16.8 12.9 12.9 16.8 12 24C11.1 16.8 7.2 12.9 0 12C7.2 11.1 11.1 7.2 12 0Z";
const GLIDE = { duration: 900, easing: "cubic-bezier(.3, 0, .15, 1)" };
/** In the strip a star is only a star: this wide, and this far apart. */
const SMALL = 44;

/** The four-pointed star of this theme. */
export const starShape = () =>
  svg("svg", { viewBox: "0 0 24 24", class: "sm-shape", "aria-hidden": "true" }, [svg("path", { d: POINTS })]);

export class Sky {
  /**
   * @param {object} options
   * @param {import("./chart.js").Chart} options.chart
   * @param {(question: string) => void} options.onAsk
   * @param {(question: string) => void} options.onReturn - a lit star was pressed
   * @param {(words: object[]) => void} [options.onDraw] - where the words now are in the window
   */
  constructor({ chart, onAsk, onReturn, onDraw = () => {} }) {
    this.chart = chart;
    this.onAsk = onAsk;
    this.onReturn = onReturn;
    this.onDraw = onDraw;
    this.pending = null;
    this.strip = false;
    this.stars = new Map(); // question -> button
    // Lines stop at the words, so nothing runs through them.
    this.gaps = svg("mask", { id: "sm-gaps", maskUnits: "userSpaceOnUse", x: 0, y: 0, width: "100%", height: "100%" });
    this.lines = svg("g", { mask: "url(#sm-gaps)" });
    this.back = svg("svg", { class: "sm-lines", "aria-hidden": "true" }, [this.gaps, this.lines]);
    this.list = el("ul", { className: "sm-stars" });
    this.field = el("div", { className: "sm-field" }, [this.back, this.list]);
    this.turnButton = el("button", { type: "button", className: "sm-turn", on: { click: () => this.turn() } });
  }

  /** As a strip, the sky shows only the constellation, without words. */
  setStrip(on) {
    this.strip = on;
    this.field.classList.toggle("is-strip", on);
  }

  /** Its star, if it has one, twinkles while the answer is on its way. */
  setPending(question) {
    this.pending = question;
    this.render();
  }

  light(question) {
    this.chart.light(question);
    this.pending = null;
    this.render({ glide: true, born: question });
  }

  turn() {
    this.chart.turn();
    this.render({ glide: true });
    announce(t("Other stars are showing."));
  }

  /** Where every star is on screen now, to glide from later. */
  rects() {
    return new Map([...this.stars].map(([question, node]) => [question, node.getBoundingClientRect()]));
  }

  /**
   * Draw the sky as it is now.
   * @param {{glide?: boolean, from?: Map<string, DOMRect>, born?: string}} [options] -
   *   `from`: where stars were before a change of layout; `born`: just lit.
   */
  render({ glide = false, from = null, born = null } = {}) {
    const { clientWidth: width, clientHeight: height } = this.field;
    if (!width || !height) return;
    const before = glide ? from ?? this.rects() : null;

    if (!this.strip) this.chart.resize(room(width, height));
    const shown = this.strip
      ? this.chart.lit.slice(-Math.max(1, Math.floor(width / (SMALL + 4))))
      : this.chart.slots;
    const places = this.strip
      ? shown.map((_, i) => ({ x: i * (SMALL + 4), y: i % 2 ? height - SMALL : 0 }))
      : positions(shown.length, width, height);

    for (const [question, node] of this.stars) {
      if (shown.includes(question)) continue;
      node.parentNode.remove();
      this.stars.delete(question);
    }
    shown.forEach((question, i) => {
      const isNew = !this.stars.has(question);
      const node = this.stars.get(question) ?? this._star(question);
      this._describe(node, question);
      node.style.left = `${places[i].x}px`;
      node.style.top = `${places[i].y}px`;
      // In the order seen, so the Tab key follows the sky.
      if (this.list.children[i] !== node.parentNode) this.list.insertBefore(node.parentNode, this.list.children[i] ?? null);
      node.classList.toggle("is-born", question === born);
      if (before && !prefersReducedMotion()) this._glide(node, isNew ? null : before.get(question), i);
    });

    this._leaveGaps(shown, places, { width, height });
    this._connect(shown, places, { born, moved: Boolean(from) });
    this.turnButton.textContent = t("Show other stars");
    this.turnButton.hidden = this.strip;
    // Its room is kept while it has nothing to show, or the sky would resize.
    const more = this.chart.waiting.length && shown.some((question) => !this.chart.isLit(question));
    this.turnButton.style.visibility = more ? "" : "hidden";
  }

  _star(question) {
    const node = el("button", { type: "button", className: "sm-star" }, [
      el("span", { className: "sm-point" }, [starShape()]),
      el("span", { className: "sm-word", text: question }),
    ]);
    node.addEventListener("click", () => (this.chart.isLit(node.question) ? this.onReturn : this.onAsk)(node.question));
    node.question = question;
    this.list.append(el("li", {}, [node]));
    this.stars.set(question, node);
    return node;
  }

  _describe(node, question) {
    const lit = this.chart.isLit(question);
    node.classList.toggle("is-lit", lit);
    node.classList.toggle("is-pending", question === this.pending);
    if (lit) node.setAttribute("aria-label", t("{question} Asked. Go to the answer.", { question }));
    else node.removeAttribute("aria-label");
    node.title = this.strip ? question : "";
  }

  _glide(node, old, i) {
    if (!old) {
      node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 420, delay: 25 * i, easing: "ease-out", fill: "backwards" });
      return;
    }
    const now = node.getBoundingClientRect();
    const [dx, dy] = [old.left + old.width / 2 - now.left - now.width / 2, old.top - now.top];
    if (Math.abs(dx) + Math.abs(dy) < 1) return;
    node.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], GLIDE);
  }

  /** Keep what is drawn behind the stars away from their words. */
  _leaveGaps(shown, places, { width, height }) {
    this.back.setAttribute("viewBox", `0 0 ${width} ${height}`);
    const words = this.strip ? [] : shown.map((question, i) => {
      const { offsetLeft: x, offsetTop: y, offsetWidth, offsetHeight } = this.stars.get(question).querySelector(".sm-word");
      return { x: places[i].x + x, y: places[i].y + y, width: offsetWidth, height: offsetHeight };
    });
    leaveGaps(this.gaps, words, { width, height });
    const { left, top } = this.field.getBoundingClientRect();
    this.onDraw(words.map((word) => ({ ...word, x: word.x + left, y: word.y + top })));
  }

  /** Lines from each answered question to the next one asked. */
  _connect(shown, places, { born, moved }) {
    const half = (this.strip ? SMALL : STAR.width) / 2;
    const middle = (question) => {
      const at = places[shown.indexOf(question)];
      return [at.x + half, at.y + SMALL / 2];
    };
    const lit = this.chart.lit.filter((question) => shown.includes(question));
    const still = prefersReducedMotion();
    clear(this.lines);
    lit.slice(1).forEach((question, i) => {
      const [[x1, y1], [x2, y2]] = [middle(lit[i]), middle(question)];
      const length = Math.hypot(x2 - x1, y2 - y1) || 1;
      const [ux, uy] = [((x2 - x1) / length) * 17, ((y2 - y1) / length) * 17];
      const line = svg("line", { x1: x1 + ux, y1: y1 + uy, x2: x2 - ux, y2: y2 - uy, pathLength: 1 });
      this.lines.append(line);
      if (still) return;
      if (question === born) {
        line.animate([{ strokeDasharray: "0 1" }, { strokeDasharray: "1 0" }], { duration: 700, easing: "ease-out" });
      } else if (moved) {
        line.animate([{ opacity: 0 }, { opacity: 0, offset: 0.7 }, { opacity: 1 }], { duration: 1200 });
      }
    });
  }
}
