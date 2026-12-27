/** Behind everything: far-off stars, and now and then a shooting star. */

import { clear, el, prefersReducedMotion, svg } from "/static/js/core/kit.js";
import { scatter } from "./chart.js";

/** Quiet between two shooting stars, in milliseconds: at least, and up to this much more. */
const QUIET = [3500, 7500];
/** A sky lower than this, like the strip on a phone, has no room for one. */
const LOW = 160;

/** Open a mask everywhere except behind these words. */
export function leaveGaps(mask, words, { width, height }) {
  clear(mask, [
    svg("rect", { width, height, fill: "white" }),
    ...words.map((word) =>
      svg("rect", { x: word.x - 5, y: word.y - 1, width: word.width + 10, height: word.height + 4, rx: 6, fill: "black" })),
  ]);
}

/**
 * One shooting star, somewhere in a sky of this size. It starts in the upper
 * part, falls to the left or the right, and is gone before the sky ends.
 * @param {number} width
 * @param {number} height
 * @param {() => number} [random]
 */
export function shootingStar(width, height, random = Math.random) {
  const between = (low, high) => low + (high - low) * random();
  const way = random() < 0.5 ? -1 : 1;
  const slope = (between(18, 42) * Math.PI) / 180;
  const y = height * between(0.02, 0.45);
  const travel = Math.min(between(240, 520), width * 0.6, (height - y) / Math.sin(slope));
  const across = travel * Math.cos(slope);
  const x = between(0, width - across) + (way < 0 ? across : 0);
  return {
    x, y,
    dx: way * across,
    dy: travel * Math.sin(slope),
    angle: (Math.atan2(Math.sin(slope), way * Math.cos(slope)) * 180) / Math.PI,
    length: Math.min(between(80, 170), travel * 0.5),
    duration: between(1100, 1900),
    strength: between(0.75, 1),
  };
}

export class Night {
  /** @param {HTMLElement} sky - shooting stars stay within this part of the page */
  constructor(sky) {
    this.sky = sky;
    this.gaps = svg("mask", { id: "sm-far-gaps", maskUnits: "userSpaceOnUse", x: 0, y: 0, width: "100%", height: "100%" });
    this.far = svg("g", { mask: "url(#sm-far-gaps)" });
    this.dust = svg("svg", { class: "sm-dust" });
    this.dust.append(this.gaps, this.far);
    this.node = el("div", { className: "sm-night", attrs: { "aria-hidden": "true" } }, [this.dust]);
  }

  /**
   * Scatter the far-off stars over the whole page, away from words.
   * @param {{x: number, y: number, width: number, height: number}[]} words - places in the window
   */
  draw(words) {
    const { left, top, width, height } = this.node.getBoundingClientRect();
    if (!width || !height) return;
    leaveGaps(this.gaps, words.map((word) => ({ x: word.x - left, y: word.y - top, width: word.width, height: word.height })), { width, height });
    clear(this.far, Array.from({ length: Math.round((width * height) / 6500) }, (_, i) => {
      const size = scatter(i + 307) ** 4; // most are tiny, a few stand out
      return svg("circle", {
        cx: width * scatter(i + 101), cy: height * scatter(i + 211), r: 0.5 + size * 1.1, opacity: 0.3 + size * 0.6,
      });
    }));
  }

  /** From now on a shooting star passes at random moments. */
  start() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      if (!this.node.isConnected) return;
      this.shoot();
      this.start();
    }, QUIET[0] + QUIET[1] * Math.random());
  }

  shoot() {
    // Read each time: the visitor can change either while the page is open.
    if (document.hidden || prefersReducedMotion()) return;
    const sky = this.sky.getBoundingClientRect();
    if (sky.height < LOW) return;
    const page = this.node.getBoundingClientRect();
    const { x, y, dx, dy, angle, length, duration, strength } = shootingStar(sky.width, sky.height);
    const star = el("i", { className: "sm-shooting" });
    star.style.width = `${length}px`;
    star.style.left = `${sky.left - page.left + x - length}px`; // its bright end is at x, y
    star.style.top = `${sky.top - page.top + y}px`;
    this.node.append(star);
    const at = (part, trail) => `translate(${dx * part}px, ${dy * part}px) rotate(${angle}deg) scaleX(${trail})`;
    star.animate([
      { transform: at(0, 0.1), opacity: 0 },
      { transform: at(0.3, 1), opacity: strength, offset: 0.3 },
      { transform: at(0.7, 1), opacity: strength * 0.8, offset: 0.7 },
      { transform: at(1, 0.5), opacity: 0 },
    ], { duration, easing: "linear" }).finished.then(() => star.remove(), () => star.remove());
  }
}
