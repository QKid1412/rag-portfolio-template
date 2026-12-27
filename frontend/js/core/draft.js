/**
 * An answer that shows while it is still being written: the pending line
 * gives way to the text so far, and that to the finished answer.
 */

import { el } from "./dom.js";

/**
 * @param {() => void} stopPending - removes "Searching…"
 * @param {() => {node: Element, text: Element}} place - puts an empty answer
 *   on the page; `text` is the element inside it that takes the words
 * @returns {{show: (text: string) => void, end: (answer?: Element) => void}}
 *   Give `show` to `app.ask` as `onText`. Call `end` whatever happens next:
 *   with the finished answer once it is on the page (it doesn't come in a
 *   second time), or with nothing after an error.
 */
export function draftAnswer(stopPending, place) {
  let draft = null;
  let shown = "";
  let ended = false;

  return {
    show(text) {
      if (ended || !text || text === shown) return;
      if (!draft) {
        stopPending();
        draft = place();
        // Read out once, when it is complete.
        draft.node.setAttribute("aria-hidden", "true");
      }
      if (!text.startsWith(shown)) {
        draft.text.textContent = "";
        shown = "";
      }
      draft.text.append(el("span", { className: "kit-draft-part", text: text.slice(shown.length) }));
      shown = text;
    },
    end(answer) {
      if (ended) return;
      ended = true;
      stopPending();
      if (!draft) return;
      draft.node.remove();
      answer?.classList.add("kit-was-draft");
    },
  };
}
