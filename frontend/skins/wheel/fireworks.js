/** Sparks over the page. They run only while there are any to draw. */

import { el, prefersReducedMotion } from "/static/js/core/kit.js";

const random = (low, high) => low + Math.random() * (high - low);

export class Fireworks {
  constructor() {
    this.canvas = el("canvas", { className: "wh-fireworks", attrs: { "aria-hidden": "true" } });
    this.sparks = [];
    this.last = 0;
  }

  /** Only when the owner set Motion to Standard, and the device allows it. */
  get allowed() {
    return document.documentElement.dataset.motion === "standard" && !prefersReducedMotion();
  }

  burst(x, y, { count = 30, power = 320 } = {}) {
    if (!this.allowed) return;
    const style = getComputedStyle(this.canvas);
    const colors = [1, 2, 3, 4, 5].map((n) => style.getPropertyValue(`--wh-w${n}`).trim());
    for (let i = 0; i < count; i++) {
      const angle = (i / count) * Math.PI * 2 + random(-0.1, 0.1);
      const speed = power * random(0.4, 1);
      this.sparks.push({
        x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed,
        age: 0, life: random(0.6, 1.15), color: colors[i % colors.length], width: random(2, 4),
      });
    }
    if (this.last) return;
    this.last = performance.now();
    requestAnimationFrame((now) => this._draw(now));
  }

  _draw(now) {
    const { canvas } = this;
    const step = Math.min(0.032, Math.max(0.001, (now - this.last) / 1000));
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const [width, height] = [window.innerWidth, window.innerHeight];
    if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
    if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
    const pen = canvas.getContext("2d");
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
    pen.clearRect(0, 0, width, height);
    pen.lineCap = "round";
    const drag = Math.exp(-2.1 * step);
    for (const spark of this.sparks) {
      spark.age += step;
      spark.vx *= drag;
      spark.vy = (spark.vy + 420 * step) * drag;
      spark.x += spark.vx * step;
      spark.y += spark.vy * step;
      pen.globalAlpha = Math.max(0, 1 - spark.age / spark.life);
      pen.strokeStyle = spark.color;
      pen.lineWidth = spark.width;
      pen.beginPath();
      pen.moveTo(spark.x, spark.y);
      pen.lineTo(spark.x - spark.vx * 0.045, spark.y - spark.vy * 0.045);
      pen.stroke();
    }
    this.sparks = this.sparks.filter((spark) => spark.age < spark.life);
    if (this.sparks.length) {
      this.last = now;
      requestAnimationFrame((next) => this._draw(next));
    } else {
      this.last = 0;
      pen.clearRect(0, 0, width, height);
    }
  }
}
