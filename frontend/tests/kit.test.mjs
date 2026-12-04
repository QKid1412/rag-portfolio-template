import { beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { isSafeHref } from "../js/core/kit.js";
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
