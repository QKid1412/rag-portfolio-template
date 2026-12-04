/**
 * Bento's pointer effects: a soft light that follows the pointer across a
 * tile, and a slight tilt toward it.
 *
 * Only with a mouse, only when the owner set Motion to Standard, and never
 * when the visitor's device asks for reduced motion. Both are checked on
 * every move, so a change takes effect at once. The light moves by
 * `transform` and appears by `opacity`; the tilt is a `transform` too.
 */

import { prefersReducedMotion } from "/static/js/core/kit.js";

const fineHover = window.matchMedia("(hover: hover) and (pointer: fine)");

function enabled() {
  return document.documentElement.dataset.motion === "standard" && !prefersReducedMotion() && fineHover.matches;
}

/** @param {HTMLElement} grid - the element holding the `[data-tilt]` tiles */
export function wireEffects(grid) {
  let target = null;
  let point = null;
  let frame = 0;

  function reset(tile) {
    if (!tile) return;
    tile.classList.remove("is-lit");
    for (const name of ["--bn-rx", "--bn-ry", "--bn-mx", "--bn-my"]) tile.style.removeProperty(name);
  }

  function apply() {
    frame = 0;
    if (!target || !point) return;
    const box = target.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const x = point.x - box.left;
    const y = point.y - box.top;
    const strength = Number(target.dataset.tilt) || 3;
    target.style.setProperty("--bn-mx", `${x.toFixed(1)}px`);
    target.style.setProperty("--bn-my", `${y.toFixed(1)}px`);
    target.style.setProperty("--bn-rx", `${((0.5 - y / box.height) * strength).toFixed(2)}deg`);
    target.style.setProperty("--bn-ry", `${((x / box.width - 0.5) * strength).toFixed(2)}deg`);
    target.classList.add("is-lit");
  }

  grid.addEventListener("pointermove", (event) => {
    if (event.pointerType !== "mouse" || !enabled()) {
      if (target) reset(target);
      target = null;
      return;
    }
    const tile = event.target.closest?.("[data-tilt]") || null;
    if (tile !== target) {
      reset(target);
      target = tile;
    }
    if (!tile) return;
    point = { x: event.clientX, y: event.clientY };
    if (!frame) frame = requestAnimationFrame(apply);
  });

  grid.addEventListener("pointerleave", () => {
    reset(target);
    target = null;
  });
}
