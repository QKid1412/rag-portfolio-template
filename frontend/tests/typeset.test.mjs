import { describe, test } from "node:test";
import assert from "node:assert/strict";

import { blocks, issueDate } from "../skins/interview/typeset.js";

describe("Interview: blocks()", () => {
  test("joins hard-wrapped lines into one paragraph", () => {
    assert.deepEqual(blocks("One line\nwrapped here.\n\nSecond."), [
      { kind: "p", text: "One line wrapped here." },
      { kind: "p", text: "Second." },
    ]);
  });

  test("reads headings and both kinds of list", () => {
    assert.deepEqual(blocks("# Title\n- a\n- b\n1. x\n2. y"), [
      { kind: "h", text: "Title" },
      { kind: "ul", items: ["a", "b"], start: 1 },
      { kind: "ol", items: ["x", "y"], start: 1 },
    ]);
  });

  test("a numbered list with blank lines between items stays one list", () => {
    assert.deepEqual(blocks("Intro.\n\n1. one\n\n2. two\n\n3. three\n\nAfter."), [
      { kind: "p", text: "Intro." },
      { kind: "ol", items: ["one", "two", "three"], start: 1 },
      { kind: "p", text: "After." },
    ]);
  });

  test("a list that starts later keeps its first number", () => {
    assert.equal(blocks("4. four\n5. five")[0].start, 4);
  });

  test("an indented line continues the item above it", () => {
    assert.deepEqual(blocks("- first item\n  continues here\n- second"), [
      { kind: "ul", items: ["first item continues here", "second"], start: 1 },
    ]);
  });

  test("copes with empty and odd input", () => {
    assert.deepEqual(blocks(""), []);
    assert.deepEqual(blocks(null), []);
    assert.deepEqual(blocks("\n\n\n"), []);
    assert.deepEqual(blocks("Windows\r\nline\r\n\r\nends"), [
      { kind: "p", text: "Windows line" },
      { kind: "p", text: "ends" },
    ]);
  });
});

describe("Interview: issueDate()", () => {
  test("names a month and a year", () => {
    const text = issueDate(new Date(2026, 8, 15));
    assert.match(text, /2026/);
    assert.ok(text.length > 4);
  });
});
