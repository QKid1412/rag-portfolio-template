import { describe, test } from "node:test";
import assert from "node:assert/strict";

import { trackUnsaved } from "../js/admin/shared.js";
import { halves, joined, readingSeconds } from "../js/admin/intro.js";

/** A console section's mount: something that hears input events and has a dataset. */
function fakeMount() {
  const mount = new EventTarget();
  mount.dataset = {};
  return mount;
}

function fire(mount, type, target) {
  const event = new Event(type);
  Object.defineProperty(event, "target", { value: target });
  mount.dispatchEvent(event);
}

describe("trackUnsaved", () => {
  test("typing or changing a field marks the section unsaved", () => {
    for (const type of ["input", "change"]) {
      const mount = fakeMount();
      trackUnsaved(mount);
      assert.equal(mount.dataset.unsaved, undefined);
      fire(mount, type, { type: "text" });
      assert.equal(mount.dataset.unsaved, "true");
    }
  });

  test("saving clears the mark", () => {
    const mount = fakeMount();
    const saved = trackUnsaved(mount);
    fire(mount, "input", { type: "text" });
    saved();
    assert.equal(mount.dataset.unsaved, undefined);
  });

  test("a file picker uploads straight away, so it isn't unsaved work", () => {
    const mount = fakeMount();
    trackUnsaved(mount);
    fire(mount, "change", { type: "file" });
    assert.equal(mount.dataset.unsaved, undefined);
  });
});

describe("the 30-second intro's two languages", () => {
  test("are taken apart and put together again", () => {
    for (const text of ["Now | 现在", "Now", "现在", ""]) assert.equal(joined(halves(text)), text);
    assert.deepEqual(halves("现在 ｜ Now"), { en: "Now", zh: "现在" });
    assert.equal(joined({ en: "C# | .NET ", zh: "后端" }), "C# / .NET | 后端");
  });

  test("have a reading time", () => {
    assert.equal(readingSeconds("one two three four"), 1);
    assert.equal(readingSeconds("我做后端开发的工作我做后端开"), 2);
    assert.equal(readingSeconds(""), 0);
  });
});
