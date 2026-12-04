/**
 * Interview: turning plain answer text into printed paragraphs.
 *
 * Everything here builds elements with `el()` and text nodes. Answer text is
 * untrusted, so the little Markdown it may carry (**bold**, list bullets,
 * headings) is interpreted by hand and never handed to innerHTML.
 */

import { el } from "/static/js/core/kit.js";

/** Characters at which an answer is long enough to set in two columns. */
export const LONG_ANSWER = 700;

const BULLET = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/;

/**
 * Split an answer into blocks: paragraphs and lists. Documents are often
 * hard-wrapped, so a single line break inside a paragraph becomes a space;
 * lines that start with a bullet or "1." become list items.
 * @param {string} text
 * @returns {Array<{kind: "p" | "h", text: string} | {kind: "ul" | "ol", items: string[]}>}
 */
export function blocks(text) {
  const out = [];
  const chunks = String(text ?? "").replace(/\r\n?/g, "\n").split(/\n{2,}/);
  for (const chunk of chunks) {
    let words = [];
    let list = null;
    // A list written with blank lines between items ("1. a", "", "2. b")
    // arrives as one chunk per item: keep it one list, numbered on.
    const before = out.length;
    const flush = () => {
      if (words.length) out.push({ kind: "p", text: words.join(" ") });
      words = [];
    };
    for (const raw of chunk.split("\n")) {
      const line = raw.trim();
      if (!line) continue;
      const heading = /^#{1,6}\s+(.*)$/.exec(line);
      const bullet = BULLET.exec(line);
      if (heading) {
        flush();
        list = null;
        out.push({ kind: "h", text: heading[1] });
      } else if (bullet) {
        flush();
        const kind = bullet[1] ? "ol" : "ul";
        if (!list || list.kind !== kind) {
          const previous = out[before - 1];
          if (!list && out.length === before && previous?.kind === kind) {
            list = previous;
          } else {
            list = { kind, items: [], start: bullet[1] ? Number(bullet[1]) : 1 };
            out.push(list);
          }
        }
        list.items.push(bullet[2]);
      } else if (list && /^\s/.test(raw) && list.items.length) {
        // An indented continuation of the last item.
        list.items[list.items.length - 1] += ` ${line}`;
      } else {
        list = null;
        words.push(line);
      }
    }
    flush();
  }
  return out;
}

/** The paragraph text of some blocks, for measuring and pull quotes. */
export function prose(parts) {
  return parts.filter((block) => block.kind === "p").map((block) => block.text);
}

/**
 * One paragraph's inline content: text with **bold** runs as <strong>.
 * @param {string} chunk
 * @returns {Array<Node|string>}
 */
export function inline(chunk) {
  const parts = String(chunk).split(/\*\*(.+?)\*\*/g);
  return parts
    .map((part, index) => (index % 2 ? el("strong", { text: part }) : part.replace(/\*\*/g, "")))
    .filter((part) => part !== "");
}

/**
 * A sentence worth pulling out as a pull quote, or "". Only long answers get
 * one. It is printed after the first paragraph, so it comes from a later
 * one: a teaser of what's ahead, not an echo of what was just read.
 * @param {string[]} paras
 * @returns {string}
 */
export function pullQuote(paras) {
  const plain = paras.join(" ").replace(/\*\*/g, "");
  if (plain.length < LONG_ANSWER) return "";
  const later = paras.slice(1).join(" ").replace(/\*\*/g, "");
  const sentences = later.match(/[^.!?]+[.!?]+["”’)]?/g) || [];
  return (
    sentences
      .map((sentence) => sentence.trim())
      .find(
        (sentence) =>
          sentence.length >= 50 && sentence.length <= 170 && !/https?:\/\//.test(sentence)
      ) || ""
  );
}

/** "September 2026", for the cover's folio line. */
export function issueDate(date = new Date()) {
  return date.toLocaleDateString(undefined, { month: "long", year: "numeric" });
}
