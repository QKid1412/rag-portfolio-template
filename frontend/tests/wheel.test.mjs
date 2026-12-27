import { describe, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { assertContrast, parts, schemeColours } from "./colours.mjs";
import { Pool } from "../skins/wheel/pool.js";

const file = (name) => readFileSync(new URL(`../skins/wheel/${name}`, import.meta.url), "utf8");
const letters = (text) => [...text];

describe("the wheel's questions", () => {
  test("a question that comes up leaves, and a waiting one takes its place", () => {
    const pool = new Pool(letters("abcdefgh"));
    assert.deepEqual(pool.slots, letters("abcdef"));
    assert.equal(pool.take(1), "b");
    assert.deepEqual(pool.slots, letters("agcdef"));
  });

  test("a skipped question returns after the others had their turn", () => {
    const pool = new Pool(letters("abcd"), 3);
    pool.take(0);
    assert.deepEqual(pool.slots, ["d", "b", "c"]);
    pool.take(0);
    assert.deepEqual(pool.slots, ["a", "b", "c"]);
  });

  test("an asked question stays away while there is anything else", () => {
    const pool = new Pool(letters("abcd"), 3);
    pool.markAsked(pool.take(0));
    for (let i = 0; i < 9; i++) pool.take(i % 3);
    assert.ok(!pool.slots.includes("a"));
    assert.equal(new Set(pool.slots).size, 3);
  });

  test("with nothing waiting the wheel keeps its questions", () => {
    const pool = new Pool(letters("abc"));
    assert.equal(pool.take(2), "c");
    assert.deepEqual(pool.slots, letters("abc"));
  });

  test("new questions fill empty places, each once", () => {
    const pool = new Pool(letters("abc"));
    pool.add(["c", "d", "", "d", "e"]);
    assert.equal(pool.grow(), true);
    assert.deepEqual(pool.slots, letters("abcde"));
    assert.equal(pool.grow(), false);
  });

  test("another language keeps the places and what was asked", () => {
    const pool = new Pool(letters("abcd"), 3);
    pool.markAsked(pool.take(0));
    pool.translate(new Map(letters("abcd").map((letter) => [letter, letter.toUpperCase()])));
    assert.deepEqual(pool.slots, ["D", "B", "C"]);
    assert.deepEqual(pool.waiting, ["A"]);
    assert.ok(pool.asked.has("A"));
  });
});

describe("the wheel's colours", () => {
  const css = file("skin.css");
  const { colors } = JSON.parse(file("skin.json"));

  for (const [index, scheme] of colors.entries()) {
    test(`${scheme.name}: every text is at least 4.5:1`, () => {
      const value = schemeColours(css, scheme.id, !index);
      assert.equal(value.page, scheme.background);
      assert.equal(value.text, scheme.text);
      assertContrast(value, [
        ["text", "panel"], ["text", "soft"], ["text", "line"], ["quiet", "panel"], ["quiet", "soft"],
        ["accent", "panel"], ["accent", "soft"], ["on-accent", "accent"], ["bad", "panel"], ["bad", "soft"],
        ...[1, 2, 3, 4, 5, 6].map((n) => [`t${n}`, `w${n}`]),
      ], 4.5);
    });

    test(`${scheme.name}: no pink or purple`, () => {
      const value = schemeColours(css, scheme.id, !index);
      for (const name of ["page", "accent", "w1", "w2", "w3", "w4", "w5", "w6"]) {
        const [r, g, b] = parts(value[name]);
        // Green is the weakest part of every pink and purple.
        assert.ok(g >= Math.min(r, b), `${name} ${value[name]}`);
      }
    });
  }
});
