import { describe, test } from "node:test";
import assert from "node:assert/strict";

import { trackUnsaved } from "../js/admin/shared.js";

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
