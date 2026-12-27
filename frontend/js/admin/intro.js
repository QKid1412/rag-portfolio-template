/**
 * "About me in 30 seconds": a short text for visitors in a hurry, written by
 * the owner in one or both languages, with the switch that shows it.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { field, guarded, moveButtons, panelHead, textArea, textInput, toast, trackUnsaved } from "./shared.js";

const MAX_ITEMS = 6;
const CJK = /[\u3400-\u9fff]/g;

/** "Work | 工作" as its two halves; text in one language fills that half. */
export function halves(text) {
  const parts = (text || "").trim().split(/\s*[|｜]\s*/);
  const chinese = (part) => part.search(CJK) >= 0;
  if (parts.length === 2 && chinese(parts[0]) !== chinese(parts[1])) {
    return chinese(parts[0]) ? { en: parts[1], zh: parts[0] } : { en: parts[0], zh: parts[1] };
  }
  return chinese(text || "") ? { en: "", zh: text } : { en: text || "", zh: "" };
}

/** The two halves as one line again. A "|" inside a half would split it there. */
export function joined({ en, zh }) {
  return [en, zh].map((half) => half.replace(/\s*[|｜]\s*/g, " / ").trim()).filter(Boolean).join(" | ");
}

/** About how long the text takes to read, in seconds. */
export function readingSeconds(text) {
  const chinese = (text.match(CJK) ?? []).length;
  const words = (text.replace(CJK, " ").match(/[\p{L}\p{N}][^\s]*/gu) ?? []).length;
  return Math.round(chinese / 7 + words / 4);
}

export async function renderIntro(mount) {
  const { settings } = await api.settings();
  const saved = settings.quick_intro ?? {};
  const show = el("input", { type: "checkbox", checked: Boolean(saved.show) });
  const title = halves(saved.title);
  const items = (saved.items ?? []).map((item) => ({ label: halves(item.label), text: halves(item.text) }));
  if (!items.length) items.push(blank());

  const list = el("div", { className: "doc-list" });
  const time = el("p", { className: "small muted", attrs: { role: "status" } });
  const add = el("button", { type: "button", className: "btn", on: { click: addItem } }, [icon("plus"), "Add a line"]);

  function blank() {
    return { label: { en: "", zh: "" }, text: { en: "", zh: "" } };
  }

  function changed() {
    // Moving and deleting change no field, so say so ourselves.
    mount.dispatchEvent(new Event("input"));
    draw();
  }

  function addItem() {
    items.push(blank());
    changed();
    list.lastElementChild.querySelector("input").focus();
  }

  function input(half, key, attrs) {
    const node = attrs.rows ? textArea(half[key], attrs.rows, { maxlength: "240" }) : textInput(half[key], attrs);
    node.addEventListener("input", () => {
      half[key] = node.value;
      showTime();
    });
    return node;
  }

  function showTime() {
    const seconds = (key) => readingSeconds(items.map((item) => `${item.label[key]} ${item.text[key]}`).join(" "));
    time.textContent = `Takes about ${seconds("en")} seconds to read in English, ${seconds("zh")} in Chinese.`;
  }

  function row(item, index) {
    return el("div", { className: "doc-row" }, [
      el("div", { className: "doc-main" }, [
        el("div", { className: "grid-2" }, [
          field("Label, English", input(item.label, "en", { maxlength: "40", placeholder: "Now" })),
          field("Label, Chinese", input(item.label, "zh", { maxlength: "40", placeholder: "现在" })),
        ]),
        el("div", { className: "grid-2" }, [
          field("Text, English", input(item.text, "en", { rows: 3 })),
          field("Text, Chinese", input(item.text, "zh", { rows: 3 })),
        ]),
      ]),
      el("div", { className: "doc-actions" }, [
        ...moveButtons(`line ${index + 1}`, index, items.length, (step) => {
          const target = index + step;
          if (target < 0 || target >= items.length) return;
          [items[index], items[target]] = [items[target], items[index]];
          changed();
        }),
        el("button", {
          type: "button",
          className: "btn btn-danger btn-sm",
          attrs: { "aria-label": `Delete line ${index + 1}` },
          on: { click: () => { items.splice(index, 1); changed(); } },
        }, [icon("trash", { size: "sm" })]),
      ]),
    ]);
  }

  function draw() {
    clear(list, ...items.map(row));
    add.disabled = items.length >= MAX_ITEMS;
    showTime();
  }

  const markSaved = trackUnsaved(mount);
  const save = guarded(async () => {
    const lines = items
      .map((item) => ({ label: joined(item.label), text: joined(item.text) }))
      .filter((item) => item.text);
    const result = await api.saveSettings({
      quick_intro: { show: show.checked, title: joined(title), items: lines },
    });
    markSaved();
    toast(
      !result.settings.quick_intro.show ? "Saved, and hidden from visitors"
        : lines.length ? "Saved, and shown to visitors"
          : "Saved. It shows once a line has text."
    );
  });

  clear(
    mount,
    panelHead(
      "30-second intro",
      "A button on the front page that opens a short text about you, for a recruiter in a hurry. It is shown word for word: no AI is used."
    ),
    el("div", { className: "card" }, [
      el("label", { className: "inline-check" }, [show, el("span", { text: "Show it on the front page" })]),
      el("div", { className: "grid-2", style: "margin-top:1rem" }, [
        field("Button, English", input(title, "en", { maxlength: "60", placeholder: "About me in 30 seconds" })),
        field("Button, Chinese", input(title, "zh", { maxlength: "60", placeholder: "30 秒了解我" })),
      ]),
      el("p", {
        className: "small muted",
        text: "Visitors see the half in their language. Contact links come from the Footer page. This text is public, also when your documents are locked.",
      }),
    ]),
    list,
    el("div", { className: "section-actions" }, [
      add,
      el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, [icon("check"), "Save"]),
    ]),
    time
  );
  draw();
}
