/**
 * Footer section: tagline, note, and contact links.
 *
 * No platform is hard-coded — a contact is a label, a kind (email or URL),
 * and a value, so any service can be listed.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import {
  emptyState,
  field,
  guarded,
  panelHead,
  select,
  textInput,
  toast,
  trackUnsaved,
} from "./shared.js";

const SUGGESTIONS = ["Email", "LinkedIn", "GitHub", "Website", "X", "Mastodon"];

// Hints for the icon field. Not a closed list — any slug is accepted, and the
// footer falls back to a generic link glyph for one it does not recognise.
const ICON_SLUGS = ["email", "github", "linkedin", "website", "x", "link"];

/**
 * What a link is a good answer to. This is what lets the conversation offer
 * the right link at the right moment instead of listing all of them under
 * every answer — and it is configuration, so a personal wiki can be the
 * "code" answer if that's where the code actually is.
 */
const TOPICS = [
  { value: "career", label: "Career & experience", hint: "work history, roles, employers" },
  { value: "code", label: "Code", hint: "repositories, implementations" },
  { value: "projects", label: "Projects & writing", hint: "portfolio pieces, articles" },
  { value: "contact", label: "Getting in touch", hint: "reaching you directly" },
];

export async function renderFooterSection(mount) {
  const payload = await api.footer();
  const footer = payload.footer;

  const showToggle = el("input", { type: "checkbox", checked: footer.show });
  const taglineInput = textInput(footer.tagline || "", { maxlength: "160" });
  const noteInput = textInput(footer.note || "", { maxlength: "200" });

  const list = el("div", { className: "doc-list" });

  function nextId() {
    let n = footer.contacts.length + 1;
    const taken = new Set(footer.contacts.map((c) => c.id));
    while (taken.has(`contact-${n}`)) n += 1;
    return `contact-${n}`;
  }

  function addContact() {
    footer.contacts.push({
      id: nextId(),
      label: "",
      kind: "url",
      value: "",
      topics: [],
      enabled: true,
      order: footer.contacts.length + 1,
    });
    changed();
  }

  function move(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= footer.contacts.length) return;
    [footer.contacts[index], footer.contacts[target]] = [
      footer.contacts[target],
      footer.contacts[index],
    ];
    changed();
  }

  /** A list edit made with a button: unsaved, like typing in a field. */
  function changed() {
    mount.dataset.unsaved = "true";
    draw();
  }

  function draw() {
    if (!footer.contacts.length) {
      clear(
        list,
        emptyState(
          "quote",
          "No contacts yet",
          "Add an email address or a profile link so visitors can reach you."
        )
      );
      return;
    }
    clear(list, ...footer.contacts.map((contact, index) => contactRow(contact, index)));
  }

  function contactRow(contact, index) {
    const labelInput = textInput(contact.label, {
      maxlength: "40",
      placeholder: "Label, e.g. GitHub",
      list: "contact-labels",
    });
    labelInput.addEventListener("input", () => (contact.label = labelInput.value));

    const kindSelect = select(
      [
        { value: "url", label: "Link" },
        { value: "email", label: "Email" },
      ],
      contact.kind
    );

    const iconInput = textInput(contact.icon || "", {
      maxlength: "32",
      placeholder: "github",
      list: "contact-icons",
    });
    iconInput.addEventListener("input", () => (contact.icon = iconInput.value.trim()));

    const valueInput = textInput(contact.value, { maxlength: "300" });
    const syncPlaceholder = () => {
      valueInput.placeholder =
        kindSelect.value === "email" ? "you@example.com" : "https://example.com/you";
    };
    syncPlaceholder();

    kindSelect.addEventListener("change", () => {
      contact.kind = kindSelect.value;
      syncPlaceholder();
    });
    valueInput.addEventListener("input", () => (contact.value = valueInput.value));

    const enabled = el("input", { type: "checkbox", checked: contact.enabled });
    enabled.addEventListener("change", () => (contact.enabled = enabled.checked));

    contact.topics = contact.topics || [];
    const topicChecks = TOPICS.map((topic) => {
      const box = el("input", {
        type: "checkbox",
        checked: contact.topics.includes(topic.value),
      });
      box.addEventListener("change", () => {
        contact.topics = box.checked
          ? [...contact.topics, topic.value]
          : contact.topics.filter((value) => value !== topic.value);
      });
      return el("label", { className: "inline-check" }, [
        box,
        el("span", { className: "small", text: topic.label }),
        el("span", { className: "small muted", text: `· ${topic.hint}` }),
      ]);
    });

    return el("div", { className: "doc-row" }, [
      el("div", { className: "doc-main" }, [
        el("div", { className: "grid-2" }, [
          field("Label", labelInput),
          field("Type", kindSelect),
          field("Icon", iconInput, "Optional slug, e.g. github. Unknown ones fall back to a link glyph."),
        ]),
        field(kindSelect.value === "email" ? "Address" : "URL", valueInput),
        el("div", { className: "field" }, [
          el("span", { text: "Offer this in conversation when a visitor asks about" }),
          el("div", { className: "topic-checks" }, topicChecks),
          el("span", {
            className: "hint",
            text: "Leave all unticked and it's inferred from the icon. The conversation can only ever link to what's configured here.",
          }),
        ]),
        el("label", { className: "inline-check" }, [
          enabled,
          el("span", { className: "small", text: "Show in the footer" }),
        ]),
      ]),
      el("div", { className: "doc-actions" }, [
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            attrs: { "aria-label": `Move contact ${index + 1} up`, disabled: index === 0 },
            on: { click: () => move(index, -1) },
          },
          [icon("arrowUp", { size: "sm" })]
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-ghost btn-sm",
            attrs: {
              "aria-label": `Move contact ${index + 1} down`,
              disabled: index === footer.contacts.length - 1,
            },
            on: { click: () => move(index, 1) },
          },
          [icon("arrowDown", { size: "sm" })]
        ),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-danger btn-sm",
            attrs: { "aria-label": `Delete contact ${index + 1}` },
            on: {
              click: () => {
                footer.contacts.splice(index, 1);
                changed();
              },
            },
          },
          [icon("trash", { size: "sm" })]
        ),
      ]),
    ]);
  }

  const saved = trackUnsaved(mount);
  const save = guarded(async () => {
    const payloadToSave = {
      show: showToggle.checked,
      tagline: taglineInput.value.trim(),
      note: noteInput.value.trim(),
      contacts: footer.contacts.map((contact, index) => ({
        ...contact,
        label: contact.label.trim(),
        icon: (contact.icon || "").trim(),
        topics: contact.topics || [],
        value: contact.value.trim(),
        order: index + 1,
      })),
    };
    await api.saveFooter(payloadToSave);
    saved();
    toast("Footer saved");
  });

  clear(
    mount,
    panelHead(
      "Footer",
      "How visitors reach you. Contacts are free-form, so any platform works."
    ),

    el("div", { className: "card" }, [
      el("label", { className: "inline-check" }, [
        showToggle,
        el("span", { text: "Show the footer on the portfolio" }),
      ]),
      el("div", { style: "display:flex;flex-direction:column;gap:1rem;margin-top:1rem" }, [
        field("Tagline", taglineInput, "A short line under your name"),
        field("Copyright note", noteInput, "Leave blank for “© year · portfolio name”"),
      ]),
    ]),

    el("datalist", { id: "contact-labels" },
      SUGGESTIONS.map((label) => el("option", { value: label }))
    ),
    el("datalist", { id: "contact-icons" },
      ICON_SLUGS.map((slug) => el("option", { value: slug }))
    ),

    el("div", { className: "section-actions" }, [
      el("button", { type: "button", className: "btn", on: { click: addContact } }, [
        icon("plus"),
        "Add contact",
      ]),
      el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, [
        icon("check"),
        "Save footer",
      ]),
    ]),

    list
  );

  draw();
}
