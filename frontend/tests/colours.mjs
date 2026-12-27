/** Colour sums for the theme tests. */

import assert from "node:assert/strict";

/** Red, green and blue of `#rrggbb`, 0 to 255. */
export const parts = (hex) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));

function light(hex) {
  const [r, g, b] = parts(hex).map((v) => v / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG contrast of two colours, 1 to 21. */
export function contrast(one, two) {
  const [low, high] = [light(one), light(two)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05);
}

/** The variables of one colour scheme in a skin.css, by name without prefix. The first scheme is on `:root`. */
export function schemeColours(css, id, isFirst) {
  const start = css.indexOf(isFirst ? ":root, " : `:root[data-theme="${id}"]`);
  assert.ok(start >= 0, `${id} has its own block`);
  const block = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries([...block.matchAll(/--\w\w-([\w-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
}

/** Every `[front, behind]` pair of these colours has at least this contrast. */
export function assertContrast(colours, pairs, least) {
  for (const [front, behind] of pairs) {
    const ratio = contrast(colours[front], colours[behind]);
    assert.ok(ratio >= least, `${front} on ${behind}: ${ratio.toFixed(2)}`);
  }
}
