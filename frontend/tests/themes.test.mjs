import { describe, test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

import { contrast, parts } from "./colours.mjs";

const skins = new URL("../skins/", import.meta.url);
const read = (path) => readFileSync(new URL(path, skins), "utf8");

describe("every theme's colour schemes", () => {
  for (const { name: id } of readdirSync(skins, { withFileTypes: true }).filter((entry) => entry.isDirectory())) {
    const { colors } = JSON.parse(read(`${id}/skin.json`));
    // Classic's schemes live in the tokens it shares with the console.
    const css = read(id === "classic" ? "../css/tokens.css" : `${id}/skin.css`);

    test(`${id}: no page is black, white or grey, and its text is readable`, () => {
      for (const { id: scheme, background, text, swatch } of colors) {
        for (const hex of [background, swatch]) {
          const values = parts(hex);
          assert.ok(Math.max(...values) - Math.min(...values) >= 24, `${scheme}: ${hex} has no colour`);
        }
        assert.ok(contrast(text, background) >= 7, `${scheme}: text on page`);
        assert.ok(contrast(swatch, background) >= 3, `${scheme}: accent on page`);
      }
    });

    test(`${id}: skin.json describes the colours the page really uses`, () => {
      for (const { id: scheme, background, text } of colors) {
        assert.ok(css.includes(background), `${scheme}: ${background}`);
        assert.ok(css.includes(text), `${scheme}: ${text}`);
      }
    });
  }
});

describe("every theme's code", async () => {
  const helpers = Object.keys(await import("../js/core/kit.js"));
  for (const path of readdirSync(skins, { recursive: true }).filter((name) => name.endsWith(".js"))) {
    test(`${path.replaceAll("\\", "/")} imports the helpers it calls`, () => {
      const code = read(path.replaceAll("\\", "/")).replace(/\/\*[\s\S]*?\*\/|\/\/ .*/g, "");
      for (const name of helpers) {
        if (!new RegExp(`(?<![\\w.$])${name}\\(`).test(code)) continue;
        assert.match(code, new RegExp(`(import \\{[^}]*\\b${name}\\b[^}]*\\}|(function|const|let) ${name}\\b)`), name);
      }
    });
  }
});
