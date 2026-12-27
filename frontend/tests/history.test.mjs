import { beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { Conversation, forgetLegacyVisitorId } from "../js/core/history.js";

const KEY = "portfolio.conversation";

function stored(messages) {
  localStorage.setItem(KEY, JSON.stringify({ version: 1, messages }));
}

beforeEach(() => localStorage.clear());

describe("Conversation", () => {
  test("starts empty and persists what is added", () => {
    const chat = new Conversation();
    assert.equal(chat.isEmpty, true);
    chat.add("user", "Hello?");
    chat.add("assistant", "Hi.", { sources: [{ filename: "a.md" }], state: "answered" });
    const saved = JSON.parse(localStorage.getItem(KEY));
    assert.equal(saved.version, 1);
    assert.deepEqual(saved.messages, [
      { role: "user", content: "Hello?" },
      { role: "assistant", content: "Hi.", sources: [{ filename: "a.md" }], state: "answered" },
    ]);
  });

  test("leaves out empty extras", () => {
    const message = new Conversation().add("assistant", "Hi.", { sources: [], actions: [] });
    assert.deepEqual(message, { role: "assistant", content: "Hi." });
  });

  test("a new visit keeps earlier messages apart from this visit's", () => {
    stored([
      { role: "user", content: "old question" },
      { role: "assistant", content: "old answer" },
    ]);
    const chat = new Conversation();
    assert.equal(chat.earlier.length, 2);
    assert.equal(chat.current.length, 0);
    chat.add("user", "new question");
    assert.deepEqual(chat.current.map((m) => m.content), ["new question"]);
    assert.equal(chat.earlier.length, 2);
  });

  test("earlier messages are not sent as context until shown", () => {
    stored([
      { role: "user", content: "old question" },
      { role: "assistant", content: "old answer" },
    ]);
    const chat = new Conversation();
    chat.add("user", "new question");
    assert.deepEqual(chat.context(), [{ role: "user", content: "new question" }]);
    chat.earlierShown = true;
    assert.deepEqual(
      chat.context().map((m) => m.content),
      ["old question", "old answer", "new question"]
    );
  });

  test("context skips system notes and keeps only the last turns", () => {
    const chat = new Conversation();
    for (let i = 0; i < 5; i += 1) {
      chat.add("user", `q${i}`);
      chat.add("assistant", `a${i}`);
      chat.add("system", "note");
    }
    const context = chat.context();
    assert.equal(context.length, 6);
    assert.ok(context.every((m) => m.role !== "system"));
    assert.deepEqual(Object.keys(context[0]).sort(), ["content", "role"]);
    assert.equal(context.at(-1).content, "a4");
  });

  test("trimming old messages moves the start of this visit with them", () => {
    stored(Array.from({ length: 58 }, (_, i) => ({ role: "user", content: `old ${i}` })));
    const chat = new Conversation();
    assert.equal(chat.visitStart, 58);
    for (let i = 0; i < 5; i += 1) chat.add("user", `new ${i}`);
    assert.equal(chat.messages.length, 60);
    assert.equal(chat.visitStart, 55);
    assert.deepEqual(chat.current.map((m) => m.content), ["new 0", "new 1", "new 2", "new 3", "new 4"]);
  });

  test("clear forgets everything, in memory and in storage", () => {
    stored([{ role: "user", content: "old" }]);
    const chat = new Conversation();
    chat.earlierShown = true;
    chat.clear();
    assert.equal(chat.isEmpty, true);
    assert.equal(chat.visitStart, 0);
    assert.equal(chat.earlierShown, false);
    assert.equal(localStorage.getItem(KEY), null);
  });

  test("unreadable or old-format storage starts a fresh conversation", () => {
    localStorage.setItem(KEY, "{not json");
    assert.equal(new Conversation().isEmpty, true);
    localStorage.setItem(KEY, JSON.stringify({ version: 0, messages: [{ role: "user", content: "x" }] }));
    assert.equal(new Conversation().isEmpty, true);
    localStorage.setItem(KEY, JSON.stringify({ version: 1, messages: "nope" }));
    assert.equal(new Conversation().isEmpty, true);
  });

  test("the old self-made visitor id is removed", () => {
    localStorage.setItem("portfolio.visitor", "abc");
    forgetLegacyVisitorId();
    assert.equal(localStorage.getItem("portfolio.visitor"), null);
  });
});
