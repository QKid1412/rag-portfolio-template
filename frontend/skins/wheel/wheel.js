/**
 * The wheel of questions and the card that shows what came up.
 *
 * Spin it with its middle button or by flicking it. On the home page a
 * question can also be pressed directly. Spinning asks nothing by itself:
 * `onAsk` is called only when the visitor chooses a question.
 */

import { announce, clear, el, prefersReducedMotion, t } from "/static/js/core/kit.js";

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const mod = (value, by) => ((value % by) + by) % by;

/** Where a line of Chinese may break: between words, not inside one. */
const words = globalThis.Intl?.Segmenter ? new Intl.Segmenter("zh", { granularity: "word" }) : null;
const breakable = (text) =>
  words && /[\u3400-\u9fff]/.test(text)
    ? [...words.segment(text)].map((part) => part.segment).join("\u200b").replace(/\u200b(?=[？，。！、：”）])/g, "")
    : text;

export class Wheel {
  /**
   * @param {object} options
   * @param {import("./pool.js").Pool} options.pool
   * @param {(question: string) => void} options.onAsk
   * @param {() => Array<Node|null>} options.welcome - what the card says before the first spin
   * @param {import("./fireworks.js").Fireworks} options.fireworks
   */
  constructor({ pool, onAsk, welcome, fireworks }) {
    Object.assign(this, { pool, onAsk, welcome, fireworks });
    this.docked = false;
    this.busy = false;
    this.current = null;
    this.angle = 0;

    this.disc = el("div", { className: "wh-disc" });
    this.pointer = el("div", { className: "wh-pointer", attrs: { "aria-hidden": "true" } });
    this.hub = el("button", { type: "button", className: "wh-hub", on: { click: () => this.spin() } });
    this.node = el("div", { className: "wh-wheel", attrs: { role: "group" } }, [this.disc, this.pointer, this.hub]);
    this.card = el("div", { className: "wh-pick" });
    this._listen();
    this.render();
  }

  get step() {
    return 360 / this.pool.slots.length;
  }

  /** Draw every word again: the questions or the language changed. */
  render() {
    const { slots } = this.pool;
    const half = this.step / 2;
    const slices = slots.map((_, i) => `var(--wh-w${i + 1}) ${i * this.step}deg ${(i + 1) * this.step}deg`);
    this.disc.style.setProperty("--wh-half", `${half}deg`);
    this.disc.style.background = `conic-gradient(from ${90 - half}deg, ${slices.join(", ")})`;
    this.labels = slots.map((question, i) => {
      const label = el("button", { type: "button", className: `wh-label wh-label-${i + 1}`, on: { click: () => this._press(i) } }, [el("span")]);
      label.style.transform = `rotate(${i * this.step}deg)`;
      this._write(label, question);
      return label;
    });
    clear(this.disc, this.labels);
    this.hub.textContent = t("Spin");
    this.hub.setAttribute("aria-label", t("Spin the wheel to pick a question"));
    this.node.setAttribute("aria-label", t("Wheel of questions"));
    this.setDocked(this.docked);
    this._upright();
    this._showCard(this.current, { still: true });
  }

  setDocked(docked) {
    this.docked = docked;
    this.node.classList.toggle("is-docked", docked);
    // Too small to read there, so its questions leave the tab order too.
    for (const label of this.labels) label.tabIndex = docked ? -1 : 0;
  }

  setSize(pixels) {
    this.node.style.setProperty("--wh-size", `${Math.round(pixels)}px`);
  }

  /** Back to the invitation to spin, once its question was asked. */
  reset() {
    this.current = null;
    this._showCard(null);
  }

  async spin(direction = 1) {
    if (this.busy) return;
    this.busy = true;
    this.card.classList.add("is-waiting");
    if (this.pool.grow()) this.render();
    const index = Math.floor(Math.random() * this.pool.slots.length);
    await this._turnTo(index, direction);
    this.card.classList.remove("is-waiting");
    const box = this.node.getBoundingClientRect();
    this.fireworks.burst(box.right, box.top + box.height / 2, this.docked ? { count: 14, power: 150 } : { count: 34 });
    this.current = this.pool.take(index);
    this._showCard(this.current);
    announce(t("The wheel landed on: {question}", { question: this.current }));
    await this._replace(index);
    this.busy = false;
  }

  /* ------------------------------------------------------------ parts -- */

  _press(index) {
    if (this.busy || this.docked) return;
    const question = this.pool.take(index);
    this._replace(index);
    this.onAsk(question);
  }

  _write(label, question) {
    label.firstChild.textContent = breakable(question);
    label.setAttribute("aria-label", question);
    label.classList.toggle("is-long", question.length > (/[\u3400-\u9fff]/.test(question) ? 18 : 42));
  }

  async _replace(index) {
    const label = this.labels[index];
    label.classList.add("is-off");
    await wait(prefersReducedMotion() ? 0 : 400);
    // The questions may have been redrawn in another language meanwhile.
    const now = this.labels[index];
    if (now) this._write(now, this.pool.slots[index]);
    this._upright();
    label.classList.remove("is-off");
  }

  _showCard(question, { still = false } = {}) {
    if (!question) {
      this.card.classList.add("is-idle");
      clear(
        this.card,
        this.docked ? [el("p", { className: "wh-pick-hint", text: t("Something else? Spin again.") })] : this.welcome()
      );
      return;
    }
    this.card.classList.remove("is-idle");
    clear(this.card, [
      el("p", { className: "wh-pick-question", text: breakable(question) }),
      el("div", { className: "wh-pick-actions" }, [
        el("button", { type: "button", className: "cp-btn cp-btn-main", text: t("Ask this"), on: { click: () => this.onAsk(question) } }),
        el("button", { type: "button", className: "cp-btn", text: t("Spin again"), on: { click: () => this.spin() } }),
      ]),
    ]);
    if (still || prefersReducedMotion()) return;
    this.card.animate(
      [{ opacity: 0, transform: this.docked ? "translateY(-12px)" : "translateX(-32px)" }, { opacity: 1, transform: "none" }],
      { duration: 340, easing: "cubic-bezier(.2,.8,.2,1)" }
    );
  }

  _setAngle(angle) {
    this.angle = angle;
    this.disc.style.transform = `rotate(${angle}deg)`;
  }

  /** At rest, questions on the left half are turned so none is upside down. */
  _upright(resting = true) {
    this.labels.forEach((label, i) => {
      const angle = mod(i * this.step + this.angle, 360);
      label.classList.toggle("is-turned", resting && angle > 90.5 && angle < 269.5);
    });
  }

  _turnTo(index, direction) {
    const from = this.angle;
    const aim = -index * this.step + (Math.random() - 0.5) * this.step * 0.62;
    const to = aim + 360 * Math.round((from - aim) / 360) + direction * 360 * (this.docked ? 4 : 6);
    if (prefersReducedMotion()) {
      this._setAngle(aim);
      this._upright();
      return Promise.resolve();
    }
    const duration = this.docked ? 2600 : 3600;
    const start = performance.now();
    let tick = Math.floor((from + this.step / 2) / this.step);
    let loose = false;
    return new Promise((done) => {
      const frame = (now) => {
        const progress = Math.min(1, Math.max(0, (now - start) / duration));
        this._setAngle(from + (to - from) * (1 - (1 - progress) ** 3.4));
        if (!loose && progress > 0.12) {
          loose = true; // too fast to read: turn the words round unseen
          this._upright(false);
        }
        const passed = Math.floor((this.angle + this.step / 2) / this.step);
        if (passed !== tick) {
          tick = passed;
          this.pointer.animate(
            [{ rotate: "0deg" }, { rotate: `${direction * 14}deg` }, { rotate: "0deg" }],
            { duration: 130 }
          );
        }
        if (progress < 1) requestAnimationFrame(frame);
        else done();
      };
      requestAnimationFrame(frame);
    });
  }

  /** Flick to spin; a press without movement is a press on a question. */
  _listen() {
    let drag = null;
    const angleOf = (event) => {
      const box = this.node.getBoundingClientRect();
      return (Math.atan2(event.clientY - box.top - box.height / 2, event.clientX - box.left - box.width / 2) * 180) / Math.PI;
    };
    this.disc.addEventListener("pointerdown", (event) => {
      if (this.busy || event.button > 0) return;
      this.disc.setPointerCapture(event.pointerId);
      drag = { last: angleOf(event), x: event.clientX, y: event.clientY, moved: false, direction: 1 };
    });
    this.disc.addEventListener("pointermove", (event) => {
      if (!drag || this.busy) return;
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 7) drag.moved = true;
      if (!drag.moved) return;
      const now = angleOf(event);
      const turn = mod(now - drag.last + 180, 360) - 180;
      drag.last = now;
      if (Math.abs(turn) > 0.2) drag.direction = Math.sign(turn);
      this._setAngle(this.angle + turn);
    });
    this.disc.addEventListener("pointerup", (event) => {
      if (!drag) return;
      const { moved, direction } = drag;
      drag = null;
      if (moved || this.docked) this.spin(direction);
      else this._press(mod(Math.round((angleOf(event) - this.angle) / this.step), this.pool.slots.length));
    });
    this.disc.addEventListener("pointercancel", () => {
      drag = null;
      this._upright();
    });
  }
}
