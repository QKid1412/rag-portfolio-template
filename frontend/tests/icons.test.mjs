import { describe, test } from "node:test";
import assert from "node:assert/strict";

import { ICON_NAMES } from "../js/core/icons.js";
import { contactIcon } from "../skins/classic/footer.js";

describe("contact icons", () => {
  test("each common contact gets its own glyph, not a borrowed one", () => {
    assert.equal(contactIcon("linkedin"), "linkedin");
    assert.equal(contactIcon("github"), "github");
    assert.equal(contactIcon("email"), "mail");
    assert.equal(contactIcon("mail"), "mail");
    assert.equal(contactIcon("website"), "globe");
    assert.equal(contactIcon("link"), "link");
  });

  test("the slug is matched however it is typed", () => {
    assert.equal(contactIcon(" LinkedIn "), "linkedin");
    assert.equal(contactIcon("GitHub"), "github");
  });

  test("a contact with no icon slug falls back on its kind", () => {
    assert.equal(contactIcon("email"), "mail"); // kind "email"
    assert.equal(contactIcon("url"), "link"); // kind "url"
  });

  test("an unknown platform gets the link glyph, as the console promises", () => {
    assert.equal(contactIcon("mastodon"), "link");
    assert.equal(contactIcon(""), "link");
    assert.equal(contactIcon(undefined), "link");
  });

  test("every icon a contact can resolve to exists", () => {
    for (const slug of ["linkedin", "github", "email", "website", "link", "url", "x", "other"]) {
      const name = contactIcon(slug);
      assert.ok(ICON_NAMES.includes(name), `${slug} -> ${name}`);
    }
  });
});
