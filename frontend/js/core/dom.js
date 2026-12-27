/**
 * Minimal DOM helpers.
 *
 * Everything is built with createElement rather than innerHTML, so no
 * document or answer text can inject markup into the page.
 */

/**
 * Create an element.
 * @param {string} tag
 * @param {object} [props] - className, text, attrs, dataset, on, and any
 *   direct property (e.g. `type`, `disabled`).
 * @param {Array<Node|string|null|false|undefined>} [children]
 */
export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  const { className, text, attrs, dataset, on, ...rest } = props;

  if (className) node.className = className;
  if (text != null) node.textContent = String(text);

  for (const [key, value] of Object.entries(attrs || {})) {
    if (value == null || value === false) continue;
    node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const [key, value] of Object.entries(dataset || {})) {
    if (value != null) node.dataset[key] = String(value);
  }
  for (const [event, handler] of Object.entries(on || {})) {
    node.addEventListener(event, handler);
  }
  Object.assign(node, rest);

  for (const child of [].concat(children)) {
    if (child == null || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

/** Create an SVG element; its children are SVG elements too. */
export function svg(tag, attrs = {}, children = []) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

/** Replace an element's children. */
export function clear(node, ...children) {
  node.replaceChildren(...children.flat().filter(Boolean));
  return node;
}

export const qs = (selector, scope = document) => scope.querySelector(selector);
export const qsa = (selector, scope = document) => [...scope.querySelectorAll(selector)];

/**
 * True when motion should be kept to a minimum: the visitor asked their OS
 * to reduce it, or the owner set Motion to Off.
 */
export function prefersReducedMotion() {
  return (
    document.documentElement.dataset.motion === "off" ||
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** Scroll to the bottom of a scroll container, respecting motion preference. */
export function scrollToEnd(node) {
  node.scrollTo({
    top: node.scrollHeight,
    behavior: prefersReducedMotion() ? "auto" : "smooth",
  });
}

/** Announce a message to screen readers without moving focus. */
export function announce(text) {
  let region = document.getElementById("live-region");
  if (!region) {
    region = el("div", {
      id: "live-region",
      className: "sr-only",
      attrs: { "aria-live": "polite", "aria-atomic": "true" },
    });
    document.body.append(region);
  }
  region.textContent = text;
}
