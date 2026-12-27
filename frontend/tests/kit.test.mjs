import { beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { draftAnswer, isSafeHref } from "../js/core/kit.js";
import { chooseColor } from "../js/core/colors.js";

describe("isSafeHref", () => {
  test("allows web and mail links", () => {
    for (const url of ["https://example.com", "http://example.com/a?b=c", "mailto:me@example.com", "/relative/path", "#top"]) {
      assert.equal(isSafeHref(url), true, url);
    }
  });

  test("refuses script, data and other schemes", () => {
    for (const url of [
      "javascript:alert(1)",
      "JAVASCRIPT:alert(1)",
      " javascript:alert(1)",
      "java\nscript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "vbscript:msgbox(1)",
      "file:///etc/passwd",
      "ftp://example.com",
    ]) {
      assert.equal(isSafeHref(url), false, url);
    }
  });

  test("refuses what isn't a URL at all", () => {
    assert.equal(isSafeHref("http://"), false);
  });
});

describe("chooseColor", () => {
  const data = document.documentElement.dataset;

  beforeEach(() => {
    localStorage.clear();
    Object.assign(data, { skin: "classic", colors: "editorial midnight", theme: "editorial", themeDefault: "editorial", colorChoice: "true" });
  });

  test("switches and remembers a scheme the theme offers", () => {
    let fired = null;
    const listener = (event) => (fired = event.detail);
    document.addEventListener("colorchange", listener);
    assert.equal(chooseColor("midnight"), true);
    document.removeEventListener("colorchange", listener);
    assert.equal(data.theme, "midnight");
    assert.equal(localStorage.getItem("portfolio.color.classic"), "midnight");
    assert.equal(fired, "midnight");
  });

  test("going back to the owner's scheme forgets the choice", () => {
    chooseColor("midnight");
    chooseColor("editorial");
    assert.equal(localStorage.getItem("portfolio.color.classic"), null);
  });

  test("refuses a scheme the theme doesn't offer, or when choice is off", () => {
    assert.equal(chooseColor("neon"), false);
    data.colorChoice = "false";
    assert.equal(chooseColor("midnight"), false);
    assert.equal(data.theme, "editorial");
    assert.equal(localStorage.getItem("portfolio.color.classic"), null);
  });
});

describe("draftAnswer", () => {
  /** Just enough of an element for the words of an answer. */
  const element = () => ({
    parts: [],
    attrs: {},
    classList: new Set(),
    get textContent() { return this.parts.map((part) => part.textContent).join(""); },
    set textContent(value) { this.parts = value ? [{ textContent: value }] : []; },
    append(...parts) { this.parts.push(...parts); },
    setAttribute(name, value) { this.attrs[name] = value; },
    remove() { this.removed = true; },
  });

  function setup() {
    document.createElement = element;
    const seen = { stops: 0, node: null, text: null };
    const draft = draftAnswer(() => (seen.stops += 1), () => {
      seen.node = element();
      seen.text = element();
      return seen;
    });
    return { seen, draft };
  }

  test("takes the place of the pending line, and gives way to the answer", () => {
    const { seen, draft } = setup();
    draft.show("One.");
    draft.show("One. <b>Two</b>.");
    assert.equal(seen.stops, 1);
    assert.equal(seen.text.textContent, "One. <b>Two</b>.");
    assert.deepEqual(seen.text.parts.map((part) => part.textContent), ["One.", " <b>Two</b>."]);
    assert.equal(seen.node.attrs["aria-hidden"], "true");
    draft.show("Another answer.");
    assert.equal(seen.text.textContent, "Another answer.");
    const answer = element();
    draft.end(answer);
    draft.show("Too late.");
    assert.ok(seen.node.removed && answer.classList.has("kit-was-draft"));
    assert.equal(seen.text.textContent, "Another answer.");
  });

  test("an answer that never showed early comes in as usual", () => {
    const { seen, draft } = setup();
    const answer = element();
    draft.end(answer);
    assert.ok(seen.stops === 1 && seen.node === null && answer.classList.size === 0);
  });
});
