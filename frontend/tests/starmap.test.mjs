import { describe, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { Chart, positions, room, STAR } from "../skins/starmap/chart.js";
import { assertContrast, schemeColours } from "./colours.mjs";
import { shootingStar } from "../skins/starmap/night.js";

const file = (name) => readFileSync(new URL(`../skins/starmap/${name}`, import.meta.url), "utf8");
const letters = (text) => [...text];

describe("the star map's questions", () => {
  test("answered questions are kept in the order they were asked", () => {
    const chart = new Chart(letters("abcdef"), 4);
    chart.light("c");
    chart.light("a");
    chart.light("c");
    assert.deepEqual(chart.lit, ["c", "a"]);
    assert.deepEqual(chart.slots, letters("abcd"));
  });

  test("a typed question takes the place of a star nobody asked about", () => {
    const chart = new Chart(letters("abcd"), 3);
    chart.light("c");
    chart.light("typed");
    assert.deepEqual(chart.slots, ["a", "typed", "c"]);
    assert.deepEqual(chart.waiting, ["b", "d"]);
  });

  test("other stars come up, and the lit ones stay where they are", () => {
    const chart = new Chart(letters("abcdef"), 3);
    chart.light("b");
    chart.turn();
    assert.deepEqual(chart.slots, ["d", "b", "e"]);
    assert.deepEqual(chart.waiting, ["f", "a", "c"]);
    chart.turn();
    assert.deepEqual(chart.slots, ["f", "b", "a"]);
  });

  test("a smaller sky keeps the newest lit stars, and loses no question", () => {
    const chart = new Chart(letters("abcdef"), 6);
    for (const letter of "abc") chart.light(letter);
    chart.resize(2);
    assert.deepEqual(chart.slots, ["b", "c"]);
    assert.deepEqual([...chart.waiting].sort(), letters("def"));
    assert.deepEqual(chart.lit, letters("abc"));
    chart.resize(5);
    assert.deepEqual([...chart.slots].sort(), letters("bcdef"));
  });

  test("a full sky of lit stars gives up the oldest", () => {
    const chart = new Chart(letters("ab"), 2);
    for (const letter of "abx") chart.light(letter);
    assert.deepEqual(chart.slots, ["x", "b"]);
  });

  test("new questions come once, and another language keeps the places", () => {
    const chart = new Chart(letters("abc"), 2);
    chart.add(["c", "", "e", "e"], { soon: true });
    assert.deepEqual(chart.waiting, ["e", "c"]);
    chart.light("b");
    chart.translate(new Map([["a", "A"], ["b", "B"]]));
    assert.deepEqual(chart.slots, ["A", "B"]);
    assert.ok(chart.isLit("B"));
  });
});

describe("where the stars stand", () => {
  test("no two stars or their words overlap, and none leaves the sky", () => {
    for (const [width, height] of [[359, 330], [359, 560], [480, 640], [720, 420], [1180, 460], [1180, 210]]) {
      for (let count = 1; count <= room(width, height); count++) {
        const all = positions(count, width, height);
        assert.equal(all.length, count);
        all.forEach((one, i) => {
          const where = `${count} stars in ${width}x${height}, star ${i}`;
          assert.ok(one.x >= 0 && one.x + STAR.width <= width && one.y >= 0 && one.y + STAR.height <= height + 0.01, where);
          for (const two of all.slice(i + 1)) {
            const apart = Math.abs(one.x - two.x) >= STAR.width - 0.01 || Math.abs(one.y - two.y) >= STAR.height - 0.01;
            assert.ok(apart, where);
          }
        });
      }
    }
  });

  test("the same sky is drawn the same way every time", () => {
    assert.deepEqual(positions(9, 900, 420), positions(9, 900, 420));
  });
});

describe("the star map's colours", () => {
  const css = file("skin.css");
  const { colors } = JSON.parse(file("skin.json"));
  for (const [index, scheme] of colors.entries()) {
    test(`${scheme.name}: words are at least 4.5:1 and stars 3:1, at both ends of the sky`, () => {
      const value = schemeColours(css, scheme.id, !index);
      assert.equal(value.sky1, scheme.background);
      assert.equal(value.ink, scheme.text);
      assertContrast(value, [
        ["ink", "sky1"], ["ink", "sky2"], ["mute", "sky1"], ["mute", "sky2"],
        ["text", "panel"], ["text", "soft"], ["text", "line"], ["quiet", "panel"], ["quiet", "soft"],
        ["accent", "panel"], ["accent", "soft"], ["on-accent", "accent"], ["bad", "panel"], ["bad", "soft"],
      ], 4.5);
      assertContrast(value, [["star", "sky1"], ["star", "sky2"], ["lit", "sky1"], ["lit", "sky2"]], 3);
    });
  }
});

describe("shooting stars", () => {
  test("each one falls, and stays inside the sky", () => {
    for (const [width, height] of [[359, 330], [480, 640], [1240, 560], [2400, 200]]) {
      for (let i = 0; i < 300; i++) {
        const { x, y, dx, dy, length, duration, strength } = shootingStar(width, height);
        for (const across of [x, x + dx]) assert.ok(across >= -0.01 && across <= width + 0.01, `${across} of ${width}`);
        assert.ok(y >= 0 && dy > 0 && y + dy <= height + 0.01);
        assert.ok(length > 0 && duration < 2000 && strength <= 1);
      }
    }
  });

  test("they come from different places and fall both ways", () => {
    const all = Array.from({ length: 100 }, () => shootingStar(1240, 560));
    assert.ok(all.some(({ dx }) => dx > 0) && all.some(({ dx }) => dx < 0));
    assert.equal(new Set(all.map(({ x }) => x)).size, 100);
  });
});
