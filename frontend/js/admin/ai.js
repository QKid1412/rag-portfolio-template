/**
 * AI configuration: provider, key, models.
 *
 * The key is write-only from the browser's point of view — the server accepts
 * a new value and returns only a masked hint, never the stored key.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { field, guarded, panelHead, select, toast } from "./shared.js";

const PROVIDERS = [
  { value: "auto", label: "Automatic — use the key if one is set" },
  { value: "openai", label: "OpenAI" },
  { value: "local", label: "Local processor only" },
];

export async function renderAI(mount) {
  let config = await api.aiConfig();

  const providerSelect = select(PROVIDERS, config.provider);
  const keyInput = el("input", {
    type: "password",
    attrs: {
      placeholder: config.api_key_configured ? "Key configured — enter a new one to replace" : "sk-…",
      autocomplete: "off",
      "aria-label": "API key",
      maxlength: "512",
    },
  });
  const modelInput = el("input", { type: "text", value: config.model, attrs: { maxlength: "120" } });
  const embeddingInput = el("input", {
    type: "text",
    value: config.embedding_model,
    attrs: { maxlength: "120" },
  });
  // The light build ships without local embeddings; offering the switch
  // there would let one click stop search for every visitor.
  const localAvailable = config.local_embeddings_available !== false;
  const localEmbeddings = el("input", {
    type: "checkbox",
    checked: config.use_local_embeddings,
    disabled: !localAvailable && !config.use_local_embeddings,
  });

  const body = el("div");

  function statusRows() {
    const active = config.effective_provider;
    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Current status" }),
      el("div", { style: "margin-top:.75rem" }, [
        row(
          "Answering with",
          el("span", {
            className: `pill ${active === "openai" ? "pill-ok" : "pill-warn"}`,
            text: active === "openai" ? "OpenAI" : "Local processor",
          })
        ),
        row(
          "API key",
          config.api_key_configured
            ? el("span", { className: "status-value", text: config.api_key_hint || "configured" })
            : el("span", { className: "pill pill-off", text: "not set" })
        ),
        row("Answer model", el("span", { className: "status-value", text: config.model })),
        row(
          "Embeddings",
          el("span", { className: "status-value", text: config.embedding_signature })
        ),
        row(
          "Index built with",
          el("span", {
            className: "status-value",
            text: config.index_signature || "nothing indexed yet",
          })
        ),
      ]),
      config.reindex_required ? reindexNotice() : null,
      config.last_error ? errorNotice() : null,
    ]);
  }

  /**
   * The last time the provider failed. Visitors in that moment got a quoted
   * excerpt or a polite "try again later" — this is where the owner finds out
   * why. Cleared whenever these settings are saved.
   */
  function errorNotice() {
    const when = config.last_error_at
      ? new Date(config.last_error_at * 1000).toLocaleString()
      : "";
    return el("div", { className: "notice", style: "margin-top:1rem" }, [
      icon("alert"),
      el("div", {}, [
        el("p", { text: `Last problem during ${config.last_error_where || "a request"}${when ? ` · ${when}` : ""}` }),
        el("p", { className: "small", text: config.last_error }),
      ]),
    ]);
  }

  function row(label, value) {
    return el("div", { className: "status-row" }, [
      el("span", { className: "status-label", text: label }),
      value,
    ]);
  }

  function reindexNotice() {
    return el("div", { className: "notice", style: "margin-top:1rem" }, [
      icon("alert"),
      el("div", {}, [
        el("p", {
          text: "The index was built with a different embedding model. Vectors from two models aren't comparable, so retrieval will be unreliable until documents are re-indexed.",
        }),
        el(
          "button",
          {
            type: "button",
            className: "btn btn-sm",
            style: "margin-top:.5rem",
            on: {
              click: guarded(async (event) => {
                const button = event.currentTarget;
                button.disabled = true;
                button.textContent = "Re-indexing…";
                await api.reindex();
                toast("Re-indexed every document");
                await refresh();
              }),
            },
          },
          [icon("refresh", { size: "sm" }), "Re-index now"]
        ),
      ]),
    ]);
  }

  const save = guarded(async () => {
    config = await api.saveAiConfig({
      provider: providerSelect.value,
      api_key: keyInput.value.trim() || null,
      model: modelInput.value.trim(),
      embedding_model: embeddingInput.value.trim(),
      use_local_embeddings: localEmbeddings.checked,
    });
    keyInput.value = "";
    toast("AI settings saved");
    draw();
  });

  const clearKey = guarded(async () => {
    if (!confirm("Remove the stored API key? The portfolio falls back to the local processor.")) return;
    config = await api.saveAiConfig({ clear_api_key: true });
    keyInput.value = "";
    toast("API key removed");
    draw();
  });

  async function refresh() {
    config = await api.aiConfig();
    draw();
  }

  function draw() {
    clear(
      body,
      statusRows(),

      el("div", { className: "card" }, [
        el("p", { className: "eyebrow", text: "Provider" }),
        el("p", {
          className: "small muted",
          text: "With no key configured the portfolio answers from the local processor: retrieval still runs and the best matching passage is quoted directly. Nothing leaves this machine.",
        }),
        el("p", {
          className: "small muted",
          text: "“Local processor only” stops AI-written answers and AI grading. Search keeps using the API’s embeddings while a key is set, which costs a fraction of a cent per thousand questions.",
        }),
        el("div", { className: "grid-2", style: "margin-top:1rem" }, [
          field("Mode", providerSelect),
          field("Answer model", modelInput, "e.g. gpt-4o-mini"),
        ]),
        el("div", { style: "margin-top:1rem" }, [
          field("API key", keyInput, "Stored server-side only. It is never sent back to any browser."),
        ]),
        el("div", { className: "section-actions", style: "margin-top:1rem" }, [
          el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, [
            icon("check"),
            "Save",
          ]),
          config.api_key_configured
            ? el("button", { type: "button", className: "btn btn-danger", on: { click: clearKey } }, [
                icon("trash", { size: "sm" }),
                "Remove key",
              ])
            : null,
        ]),
      ]),

      el("div", { className: "card" }, [
        el("p", { className: "eyebrow", text: "Embeddings" }),
        el("p", {
          className: "small muted",
          text: "Changing the embedding model invalidates the existing index. Re-index afterwards.",
        }),
        el("div", { className: "grid-2", style: "margin-top:1rem" }, [
          field("Embedding model", embeddingInput),
          el("label", { className: "field" }, [
            el("span", { text: "Use local embeddings" }),
            el("span", { style: "display:flex;gap:.5rem;align-items:center" }, [
              localEmbeddings,
              el("span", {
                className: "small muted",
                text: localAvailable
                  ? "sentence-transformers, no API calls"
                  : "Not installed on this server (light build), so search uses the API.",
              }),
            ]),
          ]),
        ]),
      ])
    );
  }

  clear(
    mount,
    panelHead(
      "AI configuration",
      "Which model answers questions and grades challenges. Both modes are fully supported — the portfolio works with no key at all."
    ),
    body
  );
  draw();
}
