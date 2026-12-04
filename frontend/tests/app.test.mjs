import { afterEach, beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";

import { PortfolioApp } from "../js/core/app.js";

/** A portfolio state as the server sends it, with only what these tests read. */
function portfolioState(overrides = {}) {
  return {
    progress_token: "token-1",
    branding: { site_name: "Test Site" },
    owner: { name: "Sam" },
    levels: [
      { id: "surface", name: "Surface", access: "public", unlocked: true, challenges: [] },
      {
        id: "work",
        name: "The Work",
        access: "challenge",
        unlocked: false,
        challenges: [
          { id: "c1", solved: true },
          { id: "c2", solved: false },
        ],
      },
      { id: "backstage", name: "Backstage", access: "invitation", unlocked: false, challenges: [] },
    ],
    levels_enabled: true,
    show_sources: true,
    documents_available: true,
    provider: "local",
    questions_logged: true,
    skins: [],
    ...overrides,
  };
}

/**
 * Fake server. `routes` maps "METHOD /path" to a function of the parsed body
 * returning the JSON reply (or a Promise of it). Every request is recorded.
 */
function serve(routes) {
  const calls = [];
  globalThis.fetch = async (url, options = {}) => {
    const path = new URL(url, "http://localhost").pathname.replace("/api/v1", "");
    const key = `${options.method || "GET"} ${path}`;
    const body = options.body ? JSON.parse(options.body) : undefined;
    calls.push({ key, body, url });
    const handler = routes[key];
    if (!handler) return new Response(JSON.stringify({ detail: `no route ${key}` }), { status: 404 });
    const reply = await handler(body);
    if (reply instanceof Response) return reply;
    return new Response(JSON.stringify(reply), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  return calls;
}

function answer(overrides = {}) {
  return { answer: "An answer.", sources: [{ filename: "a.md", snippet: "…" }], actions: [], state: "answered", ...overrides };
}

beforeEach(() => {
  localStorage.clear();
  window.location.hash = "";
});
afterEach(() => {
  delete globalThis.fetch;
});

describe("PortfolioApp.load", () => {
  test("keeps the state and the signed progress token", async () => {
    serve({ "GET /portfolio/state": () => portfolioState() });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.siteName, "Test Site");
    assert.equal(localStorage.getItem("portfolio.progress"), "token-1");
    assert.equal(app.loadError, null);
  });

  test("a failed load drops the token and reports the error", async () => {
    localStorage.setItem("portfolio.progress", "stale");
    serve({
      "GET /portfolio/state": () => new Response(JSON.stringify({ detail: "Broken." }), { status: 500 }),
    });
    const app = new PortfolioApp();
    assert.equal(await app.load(), null);
    assert.equal(app.state, null);
    assert.equal(app.loadError.message, "Broken.");
    assert.equal(localStorage.getItem("portfolio.progress"), null);
  });

  test("an unreachable server reads as a connection problem", async () => {
    globalThis.fetch = async () => {
      throw new TypeError("network down");
    };
    const app = new PortfolioApp();
    await app.load();
    assert.match(app.loadError.message, /Can't reach the server/);
  });
});

describe("tiers", () => {
  test("are grouped by how they open", async () => {
    serve({ "GET /portfolio/state": () => portfolioState() });
    const app = new PortfolioApp();
    await app.load();
    assert.deepEqual(app.portfolioTiers.map((l) => l.id), ["surface"]);
    assert.deepEqual(app.exploreTiers.map((l) => l.id), ["work"]);
    assert.deepEqual(app.invitedTiers.map((l) => l.id), ["backstage"]);
    assert.equal(app.showProgression, true);
  });

  test("the next challenge is the first unsolved one of a closed optional tier", async () => {
    serve({ "GET /portfolio/state": () => portfolioState() });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.nextChallenge("work").id, "c2");
    assert.equal(app.nextChallenge("surface"), null);
    assert.equal(app.nextChallenge("missing"), null);
  });

  test("knowledge mode hides tiers unless something was opened by invitation", async () => {
    const levels = portfolioState().levels.slice(0, 2);
    serve({ "GET /portfolio/state": () => portfolioState({ levels_enabled: false, levels }) });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.showProgression, false);
  });
});

describe("PortfolioApp.ask", () => {
  test("sends this visit's conversation and stores the reply", async () => {
    const calls = serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => answer(),
    });
    const app = new PortfolioApp();
    await app.load();
    const reply = await app.ask("  What do you do?  ");
    assert.equal(reply.answer, "An answer.");
    const query = calls.find((c) => c.key === "POST /query");
    assert.equal(query.body.question, "What do you do?");
    assert.equal(query.body.progress_token, "token-1");
    assert.deepEqual(query.body.history, [{ role: "user", content: "What do you do?" }]);
    assert.deepEqual(app.history.map((m) => m.role), ["user", "assistant"]);
  });

  test("refuses an empty question without calling the server", async () => {
    const calls = serve({ "GET /portfolio/state": () => portfolioState() });
    const app = new PortfolioApp();
    await app.load();
    await assert.rejects(app.ask("   "), /Type a question first/);
    assert.equal(calls.filter((c) => c.key === "POST /query").length, 0);
  });

  test("a rate limit reads as a plain sentence", async () => {
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => new Response(JSON.stringify({ detail: "Too Many Requests" }), { status: 429 }),
    });
    const app = new PortfolioApp();
    await app.load();
    await assert.rejects(app.ask("Hi"), /a lot of questions at once/);
  });

  test("an answer that arrives after Start over is not stored", async () => {
    let release;
    const pending = new Promise((resolve) => (release = resolve));
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => pending,
    });
    const app = new PortfolioApp();
    await app.load();
    const asking = app.ask("Slow question");
    app.clearHistory();
    release(answer());
    await asking;
    assert.deepEqual(app.history, []);
    assert.equal(localStorage.getItem("portfolio.conversation"), null);
  });

  test("with citations off, no sources are kept or shown", async () => {
    localStorage.setItem(
      "portfolio.conversation",
      JSON.stringify({ version: 1, messages: [{ role: "assistant", content: "old", sources: [{ filename: "x.md" }] }] })
    );
    serve({
      "GET /portfolio/state": () => portfolioState({ show_sources: false }),
      "POST /query": () => answer(),
    });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.earlier[0].sources, undefined);
    const reply = await app.ask("Hi");
    assert.deepEqual(reply.sources, []);
    assert.equal(app.history.at(-1).sources, undefined);
  });

  test("a locked answer offers the next question of its tier", async () => {
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => answer({ state: "locked", challenge_level_id: "work", sources: [] }),
    });
    const app = new PortfolioApp();
    await app.load();
    const reply = await app.ask("Where have you worked?");
    assert.equal(reply.offer.level.id, "work");
    assert.equal(reply.offer.challenge.id, "c2");
  });

  test("never suggests a tier in the same reply that offers a question", async () => {
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => answer({ state: "locked", challenge_level_id: "work", sources: [] }),
    });
    const app = new PortfolioApp();
    await app.load();
    const replies = [];
    for (let i = 0; i < 4; i += 1) replies.push(await app.ask(`q${i}`));
    assert.ok(replies.every((reply) => reply.offer && reply.nudge === null));
  });

  test("suggests an optional tier once, after a few questions", async () => {
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => answer(),
    });
    const app = new PortfolioApp();
    await app.load();
    const nudges = [];
    for (let i = 0; i < 6; i += 1) nudges.push((await app.ask(`q${i}`)).nudge?.id ?? null);
    assert.deepEqual(nudges, [null, null, "work", null, null, null]);
  });
});

describe("earlier conversation", () => {
  test("is hidden until revealed, then joins the context", async () => {
    localStorage.setItem(
      "portfolio.conversation",
      JSON.stringify({
        version: 1,
        messages: [
          { role: "user", content: "old q" },
          { role: "assistant", content: "old a" },
        ],
      })
    );
    const calls = serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /query": () => answer(),
    });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.earlier.length, 2);
    await app.ask("first");
    assert.equal(calls.at(-1).body.history.length, 1);
    assert.equal(app.revealEarlier().length, 2);
    await app.ask("second");
    assert.deepEqual(
      calls.at(-1).body.history.map((m) => m.content),
      ["old q", "old a", "first", "An answer.", "second"]
    );
  });
});

describe("challenges and invitations", () => {
  test("a correct answer that opens a tier refreshes state and notes it", async () => {
    let unlocked = false;
    serve({
      "GET /portfolio/state": () => {
        const state = portfolioState({ progress_token: unlocked ? "token-2" : "token-1" });
        if (unlocked) state.levels[1].unlocked = true;
        return state;
      },
      "POST /challenges/attempt": () => {
        unlocked = true;
        return { correct: true, feedback: "Yes.", newly_unlocked_names: ["The Work"], progress_token: "token-2" };
      },
    });
    const app = new PortfolioApp();
    await app.load();
    const seen = [];
    app.on("state", (state) => seen.push(state.progress_token));
    const result = await app.attempt("work", "c2", "yes");
    assert.deepEqual(result.newly_unlocked_names, ["The Work"]);
    assert.equal(app.level("work").unlocked, true);
    assert.deepEqual(seen, ["token-2"]);
    assert.equal(localStorage.getItem("portfolio.progress"), "token-2");
    assert.deepEqual(app.history.at(-1), { role: "system", content: "The Work opened." });
  });

  test("a wrong answer changes nothing", async () => {
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /challenges/attempt": () => ({ correct: false, feedback: "Not quite.", progress_token: "token-1" }),
    });
    const app = new PortfolioApp();
    await app.load();
    const result = await app.attempt("work", "c2", "no");
    assert.equal(result.correct, false);
    assert.deepEqual(result.newly_unlocked_names, []);
    assert.deepEqual(app.history, []);
  });

  test("an invitation link in the address is used once and removed from it", async () => {
    window.location.hash = "#invite=abc%20123";
    const calls = serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /invitations/redeem": (body) => ({ label: "Friends", opened_names: ["Backstage"], progress_token: "token-3", code: body.code }),
    });
    let replaced = null;
    window.history.replaceState = (_state, _title, url) => (replaced = url);
    const app = new PortfolioApp();
    await app.load();
    assert.equal(calls.find((c) => c.key === "POST /invitations/redeem").body.code, "abc 123");
    assert.deepEqual(app.invitation, { ok: true, label: "Friends", opened_names: ["Backstage"] });
    assert.equal(replaced, "/");
    window.history.replaceState = () => {};
  });

  test("a bad invitation reads as a message, not a crash", async () => {
    window.location.hash = "#invite=nope";
    serve({
      "GET /portfolio/state": () => portfolioState(),
      "POST /invitations/redeem": () => new Response(JSON.stringify({ detail: "That code doesn't work." }), { status: 400 }),
    });
    const app = new PortfolioApp();
    await app.load();
    assert.deepEqual(app.invitation, { ok: false, message: "That code doesn't work." });
  });

  test("an empty code is refused before asking the server", async () => {
    const app = new PortfolioApp();
    await assert.rejects(app.redeem("  "), /Enter the invitation code/);
  });
});

describe("wording", () => {
  test("owner copy falls back to the defaults", async () => {
    serve({ "GET /portfolio/state": () => portfolioState({ branding: { site_name: "S", welcome_message: "Hello!" } }) });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.copy("welcome_message"), "Hello!");
    assert.ok(app.copy("chat_placeholder").length > 0);
  });

  test("the privacy note says who writes answers and whether questions are kept", async () => {
    serve({ "GET /portfolio/state": () => portfolioState({ provider: "openai", questions_logged: false }) });
    const app = new PortfolioApp();
    await app.load();
    assert.equal(app.privacyNote, "Answers are written by an AI model from these documents.");
  });
});
