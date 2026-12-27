/**
 * Access & Sharing: invitations, and what visitors have opened.
 *
 * An invitation is a code (or a link carrying it) that opens the tiers you
 * choose. The code is shown once, when it is made: the server keeps only a
 * hash, so it can't be shown again — replace it to get a new one. Revoking
 * closes the invitation for everyone who used it, immediately.
 *
 * Everything here is enforced on the server; this page only manages it.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { emptyState, field, guarded, panelHead, select, textInput, toast } from "./shared.js";

const EXPIRY = [
  { value: "", label: "Never" },
  { value: "7", label: "In 7 days" },
  { value: "30", label: "In 30 days" },
  { value: "90", label: "In 90 days" },
  { value: "365", label: "In a year" },
];

const STATUS_PILL = { active: "pill-ok", expired: "pill-off", revoked: "pill-locked" };

const formatDate = (seconds) => (seconds ? new Date(seconds * 1000).toLocaleDateString() : "");

export async function renderInvitations(mount) {
  let tiers = [];
  let invitations = [];
  const list = el("div", { className: "doc-list" });
  const reveal = el("div", { attrs: { "aria-live": "polite" } });
  const form = el("form", { className: "card invite-create" });

  clear(
    mount,
    panelHead(
      "Invitations",
      "Share an invitation tier — or open an optional one without its questions — with the people you choose. Each invitation is a code and a link; anyone holding it can use it, so send it privately."
    ),
    form,
    reveal,
    list
  );

  /** Show a new code once, with a link to copy. It can't be shown again. */
  function showCode(result, verb) {
    const link = new URL(result.link, window.location.origin).href;
    const copy = (value, what) =>
      guarded(async () => {
        await navigator.clipboard.writeText(value);
        toast(`${what} copied`);
      });
    clear(
      reveal,
      el("div", { className: "notice invite-reveal" }, [
        icon("key"),
        el("div", {}, [
          el("p", { text: `${verb} “${result.invitation.label}”. Copy it now: it won't be shown again.` }),
          el("p", { className: "invite-secret" }, [el("code", { text: result.code })]),
          el("p", { className: "invite-secret small" }, [el("code", { text: link })]),
          el("div", { className: "section-actions" }, [
            el("button", { type: "button", className: "btn btn-sm", on: { click: copy(link, "Link") } }, [
              "Copy link",
            ]),
            el("button", { type: "button", className: "btn btn-sm", on: { click: copy(result.code, "Code") } }, [
              "Copy code",
            ]),
            el(
              "button",
              { type: "button", className: "btn btn-ghost btn-sm", on: { click: () => clear(reveal) } },
              ["Done"]
            ),
          ]),
        ]),
      ])
    );
    reveal.scrollIntoView({ block: "nearest" });
  }

  function drawForm() {
    const label = textInput("", { maxlength: "80", placeholder: "e.g. Close friends", required: "" });
    const note = textInput("", { maxlength: "300", placeholder: "Only you see this" });
    const expiry = select(EXPIRY, "");
    const choosable = tiers.filter((tier) => tier.access !== "public");
    const boxes = choosable.map((tier) => {
      const box = el("input", {
        type: "checkbox",
        value: tier.id,
        checked: tier.access === "invitation" && choosable.filter((t) => t.access === "invitation").length === 1,
      });
      return { tier, box };
    });
    const submit = el("button", { type: "submit", className: "btn btn-primary" }, [
      icon("plus"),
      "Create invitation",
    ]);

    clear(
      form,
      el("p", { className: "eyebrow", text: "New invitation" }),
      choosable.length
        ? el("div", {}, [
            el("div", { className: "grid-2" }, [
              field("Name", label, "So you can tell invitations apart."),
              field("Expires", expiry),
            ]),
            el("fieldset", { className: "invite-tiers" }, [
              el("legend", { className: "small", text: "Opens" }),
              ...boxes.map(({ tier, box }) =>
                el("label", { className: "inline-check" }, [
                  box,
                  el("span", {
                    text: `${tier.name}${tier.access === "challenge" ? " (optional tier, skips its questions)" : ""}`,
                  }),
                ])
              ),
            ]),
            field("Note", note),
            submit,
          ])
        : el("p", {
            className: "small muted",
            text: "There's no invitation or optional tier yet. Add one in Access tiers first.",
          })
    );

    form.onsubmit = guarded(async (event) => {
      event.preventDefault();
      const chosen = boxes.filter(({ box }) => box.checked).map(({ tier }) => tier.id);
      if (!chosen.length) {
        toast("Choose at least one tier to open.", "error");
        return;
      }
      submit.disabled = true;
      try {
        const result = await api.createInvitation({
          label: label.value.trim() || "Invitation",
          tier_ids: chosen,
          expires_in_days: expiry.value ? Number(expiry.value) : null,
          note: note.value.trim(),
        });
        showCode(result, "Created");
        await refresh();
        drawForm();
      } finally {
        submit.disabled = false;
      }
    });
  }

  function drawList() {
    if (!invitations.length) {
      clear(list, emptyState("key", "No invitations yet", "Create one above to share a tier."));
      return;
    }
    const tierName = (id) => tiers.find((tier) => tier.id === id)?.name || `${id} (deleted)`;
    clear(
      list,
      ...invitations.map((item) => {
        const facts = [
          item.tier_ids.map(tierName).join(", ") || "no tiers",
          `used ${item.uses} ${item.uses === 1 ? "time" : "times"}`,
          item.last_used_at ? `last ${formatDate(item.last_used_at)}` : "",
          item.expires_at ? `${item.status === "expired" ? "expired" : "expires"} ${formatDate(item.expires_at)}` : "",
          item.document_count ? `${item.document_count} reserved document${item.document_count === 1 ? "" : "s"}` : "",
          `code …${item.code_hint}`,
        ].filter(Boolean);

        const rotate = guarded(async () => {
          if (!confirm(`Replace the code for “${item.label}”? The old link stops working; people who already used it keep access.`)) return;
          showCode(await api.rotateInvitation(item.id), "New code for");
          await refresh();
        });
        const revoke = guarded(async () => {
          if (!confirm(`Revoke “${item.label}”? Everyone who used it loses access straight away.`)) return;
          await api.revokeInvitation(item.id);
          toast("Invitation revoked");
          await refresh();
        });
        const remove = guarded(async () => {
          if (!confirm(`Delete “${item.label}”? This can't be undone.`)) return;
          await api.deleteInvitation(item.id);
          toast("Invitation deleted");
          await refresh();
        });

        return el("div", { className: "doc-row" }, [
          el("div", { className: "doc-main" }, [
            el("div", { className: "doc-name" }, [
              el("span", { text: item.label }),
              " ",
              el("span", { className: `pill ${STATUS_PILL[item.status] || "pill-off"}`, text: item.status }),
            ]),
            el("div", { className: "doc-meta", text: facts.join(" · ") }),
            item.note ? el("p", { className: "doc-summary", text: item.note }) : null,
          ]),
          el("div", { className: "doc-actions" }, [
            item.status === "active"
              ? el("button", { type: "button", className: "btn btn-sm", on: { click: rotate } }, [
                  icon("refresh", { size: "sm" }),
                  "Replace code",
                ])
              : null,
            item.status !== "revoked"
              ? el("button", { type: "button", className: "btn btn-sm", on: { click: revoke } }, ["Revoke"])
              : null,
            el(
              "button",
              {
                type: "button",
                className: "btn btn-danger btn-sm",
                attrs: { "aria-label": `Delete ${item.label}` },
                on: { click: remove },
              },
              [icon("trash", { size: "sm" })]
            ),
          ]),
        ]);
      })
    );
  }

  async function refresh() {
    const [levelsPayload, invitationsPayload] = await Promise.all([api.levels(), api.invitations()]);
    tiers = levelsPayload.levels;
    invitations = invitationsPayload.invitations;
    drawList();
  }

  await refresh();
  drawForm();
}

export async function renderVisitors(mount) {
  const [payload, levelsPayload, invitationsPayload] = await Promise.all([
    api.visitors(),
    api.levels(),
    api.invitations(),
  ]);
  const tierName = (id) => levelsPayload.levels.find((tier) => tier.id === id)?.name || id;
  const inviteName = (id) => invitationsPayload.invitations.find((item) => item.id === id)?.label || id;
  const rows = payload.visitors;

  clear(
    mount,
    panelHead(
      "Visitor progress",
      "People who answered a question or used an invitation, newest first. A visitor is a random id from their browser's progress token — no name, IP address, or anything they typed."
    ),
    rows.length
      ? el(
          "div",
          { className: "table-wrap" },
          [
            el("table", { className: "data-table" }, [
              el("thead", {}, [
                el("tr", {}, [
                  el("th", { text: "Visitor" }),
                  el("th", { text: "Opened" }),
                  el("th", { text: "Answers" }),
                  el("th", { text: "Invitations" }),
                  el("th", { text: "Last seen" }),
                ]),
              ]),
              el(
                "tbody",
                {},
                rows.map((row) =>
                  el("tr", {}, [
                    el("td", {}, [el("code", { text: row.visitor })]),
                    el("td", { text: row.open_tiers.map(tierName).join(", ") || "—" }),
                    el("td", { text: String(row.solved) }),
                    el("td", { text: row.invitations.map(inviteName).join(", ") || "—" }),
                    el("td", { text: new Date(row.last_seen * 1000).toLocaleString() }),
                  ])
                )
              ),
            ]),
          ]
        )
      : emptyState("compass", "Nobody yet", "Visitors appear here once they answer a question or use an invitation.")
  );
}
