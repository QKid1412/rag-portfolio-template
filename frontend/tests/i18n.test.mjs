import { beforeEach, describe, test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

import { PortfolioApp } from "../js/core/app.js";
import { languageOf, pick, setLanguage, startingLanguage, t, ZH } from "../js/core/i18n.js";

const root = new URL("../", import.meta.url);
const scripts = ["js/core/", "skins/classic/", "skins/wheel/", "skins/starmap/"].flatMap((folder) =>
  readdirSync(new URL(folder, root))
    .filter((name) => name.endsWith(".js") && name !== "i18n.js")
    .map((name) => [folder + name, readFileSync(new URL(folder + name, root), "utf8")])
);

beforeEach(() => {
  localStorage.clear();
  setLanguage("en");
});

describe("translations", () => {
  test("every t() sentence has a Chinese one with the same values", () => {
    let seen = 0;
    for (const [file, code] of scripts) {
      for (const [, text] of code.matchAll(/\bt\(\s*"((?:[^"\\]|\\.)*)"/g)) {
        seen++;
        assert.ok(Object.hasOwn(ZH, text), `${file}: no Chinese for "${text}"`);
      }
    }
    assert.ok(seen > 50);
    const marks = (text) => new Set(text.match(/\{\w+\}/g) ?? []);
    for (const [english, chinese] of Object.entries(ZH)) {
      assert.deepEqual(marks(chinese), marks(english), english);
    }
  });

  test("no translation is left without a use", () => {
    // How a tier opens is worded by the server.
    const server = readFileSync(new URL("../backend/app/portfolio/unlocking.py", root), "utf8");
    const code = [server, ...scripts.map(([, text]) => text)].join("\n");
    for (const text of Object.keys(ZH)) assert.ok(code.includes(`"${text}"`), `unused: ${text}`);
  });

  test("values are filled in, and only the ones given", () => {
    assert.equal(t("{names} opened.", { names: "{x} & <b>" }), "{x} & <b> opened.");
    setLanguage("zh");
    assert.equal(t("{names} opened.", { names: "生活" }), "“生活”已解锁。");
    assert.equal(t("Never translated"), "Never translated");
  });
});

describe("languages", () => {
  test("two-language lines give each visitor their half", () => {
    assert.equal(pick("Life | 生活"), "Life");
    setLanguage("zh");
    assert.equal(pick("Life | 生活"), "生活");
    assert.equal(pick("生活｜Life"), "生活");
    for (const text of ["Ada | Engineer", "a | 二 | c", "| 工作", "Work", "", null, undefined]) {
      assert.equal(pick(text), text);
    }
  });

  test("a question tells its language, unless it can't", () => {
    assert.equal(languageOf("你会 Java 吗"), "zh");
    assert.equal(languageOf("What do you do?"), "en");
    for (const text of ["C#?", "Java?", "ok", "趣味は何ですか", ""]) assert.equal(languageOf(text), null, text);
  });

  test("starts from the last choice, then the browser", () => {
    Object.defineProperty(globalThis.navigator, "language", { value: "zh-TW", configurable: true });
    assert.equal(startingLanguage(), "zh");
    setLanguage("en", { remember: true });
    assert.equal(startingLanguage(), "en");
    delete globalThis.navigator.language;
  });
});

describe("the app in two languages", () => {
  const state = () => ({
    progress_token: "x",
    levels_enabled: true,
    branding: { site_name: "Ada", suggested_questions: ["What do you do? | 你做什么工作？"] },
    owner: { headline: "Engineer | 工程师" },
    levels: [
      { id: "work", name: "Work | 工作", access: "public", unlocked: true, suggested_questions: [] },
      {
        id: "life", name: "Life | 生活", access: "challenge", unlocked: false, requirement: "Answer the question",
        required_count: 1, challenge_count: 1, tries_left: 2, suggested_questions: [],
        challenges: [{ id: "q", prompt: "When is my birthday? | 我的生日是哪天？" }],
      },
    ],
  });

  async function started(raw = state(), languages = ["en", "zh"]) {
    globalThis.fetch = async (url, options) => {
      const path = new URL(url, "http://localhost").pathname;
      const body = path.endsWith("/state")
        ? raw
        : path.endsWith("/attempt")
          ? { correct: false, feedback: "no", tries_left: JSON.parse(options.body).answer === "last" ? 0 : 1, progress_token: "x" }
          : { answer: "ok", sources: [], state: "answered", related: ["接下来？"] };
      return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
    };
    const app = new PortfolioApp();
    app.useLanguages(languages);
    await app.load();
    return app;
  }

  test("asking in Chinese switches every owner line, and says so once", async () => {
    const app = await started();
    const heard = [];
    app.on("language", (lang) => heard.push(lang));
    assert.equal(app.level("life").name, "Life");
    const reply = await app.ask("你好吗");
    assert.deepEqual(reply.related, ["接下来？"]);
    assert.equal(app.level("life").name, "生活");
    assert.equal(app.level("life").requirement, "答对问题");
    assert.equal(app.level("life").challenges[0].prompt, "我的生日是哪天？");
    assert.equal(app.starters[0].questions[0], "你做什么工作？");
    await app.ask("再问一个");
    assert.deepEqual(heard, ["zh"]);
  });

  test("a theme without Chinese stays in English", async () => {
    const app = await started(state(), null);
    await app.ask("你好吗");
    assert.equal(app.lang, "en");
    assert.equal(app.level("life").name, "Life");
  });

  test("starters: the general list goes to the first open tier, a lock has none", async () => {
    const app = await started();
    assert.deepEqual(
      app.starters.map(({ level, locked, questions }) => [level.id, locked, questions.length]),
      [["work", false, 1], ["life", true, 0]]
    );
    const single = state();
    single.levels.pop();
    assert.equal((await started(single)).starters[0].level, null);
  });

  test("a wrong answer counts down without another request", async () => {
    const app = await started();
    assert.match(app.triesText(app.level("life")), /^2 wrong/);
    await app.attempt("life", "q", "red");
    assert.match(app.triesText(app.level("life")), /^1 wrong/);
    await app.attempt("life", "q", "last");
    assert.match(app.triesText(app.level("life")), /^No tries left today/);
  });
});
