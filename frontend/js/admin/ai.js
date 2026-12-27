/**
 * AI configuration: which provider answers, which one embeds, and models.
 *
 * Keys are write-only from the browser's point of view — the server accepts
 * a new OpenAI key (without a database only) and returns only masked hints,
 * never a stored key. Anthropic, Gemini, and OpenAI-compatible keys, and the
 * OpenAI-compatible base URL, come from environment variables only; this
 * page names the variable to set.
 */

import { api } from "../core/api.js";
import { clear, el } from "../core/dom.js";
import { icon } from "../core/icons.js";
import { field, guarded, panelHead, select, toast, trackUnsaved } from "./shared.js";

const MODES = [
  { value: "auto", label: "Automatic — the first provider with a key" },
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic (Claude)" },
  { value: "gemini", label: "Google Gemini" },
  { value: "openai_compatible", label: "OpenAI-compatible API" },
  { value: "local", label: "Local processor only" },
];

const EMBEDDING_MODES = [
  { value: "auto", label: "Automatic — the answer provider's, else OpenAI, else Gemini, else local" },
  { value: "openai", label: "OpenAI" },
  { value: "gemini", label: "Google Gemini" },
  { value: "openai_compatible", label: "OpenAI-compatible API" },
  { value: "local", label: "Local model (no API)" },
];

// Request field that holds each provider's answer / embedding model.
const MODEL_FIELD = {
  openai: "model",
  anthropic: "anthropic_model",
  gemini: "gemini_model",
  openai_compatible: "compatible_model",
};
const EMBEDDING_FIELD = {
  openai: "embedding_model",
  gemini: "gemini_embedding_model",
  openai_compatible: "compatible_embedding_model",
};
const MODEL_HINT = {
  openai: "e.g. gpt-4o-mini",
  anthropic: "e.g. claude-sonnet-5-5",
  gemini: "e.g. gemini-3.5-flash-lite",
  openai_compatible: "The model name your server expects",
};

export async function renderAI(mount) {
  let config = await api.aiConfig();

  const providerSelect = select(MODES, config.provider);
  const embeddingSelect = select(EMBEDDING_MODES, config.embedding_provider || "auto");
  const keyInput = el("input", {
    type: "password",
    attrs: {
      placeholder: config.api_key_configured ? "Key configured — enter a new one to replace" : "sk-…",
      autocomplete: "off",
      "aria-label": "OpenAI API key",
      maxlength: "512",
    },
  });
  // The light build ships without local embeddings; offering the switch
  // there would let one click stop search for every visitor.
  const localAvailable = config.local_embeddings_available !== false;
  const localEmbeddings = el("input", {
    type: "checkbox",
    checked: config.use_local_embeddings,
    disabled: !localAvailable && !config.use_local_embeddings,
  });

  // One input per model setting, created once so typed values survive
  // switching the dropdowns back and forth.
  let modelInputs = {};
  let embeddingInputs = {};
  function buildInputs() {
    modelInputs = {};
    embeddingInputs = {};
    for (const provider of config.providers || []) {
      modelInputs[provider.id] = el("input", {
        type: "text",
        value: provider.model || "",
        attrs: { maxlength: "120", "aria-label": `${provider.label} answer model` },
      });
      if (provider.supports_embeddings) {
        embeddingInputs[provider.id] = el("input", {
          type: "text",
          value: provider.embedding_model || "",
          attrs: { maxlength: "120", "aria-label": `${provider.label} embedding model` },
        });
      }
    }
  }
  buildInputs();

  const body = el("div");
  const modelSlot = el("div");
  const embeddingSlot = el("div");

  const providerById = (id) => (config.providers || []).find((p) => p.id === id);
  const labelOf = (id) =>
    id === "local" ? "Local processor" : providerById(id)?.label || id;

  /** The provider whose model the Mode field is about. */
  function chosenProvider() {
    const value = providerSelect.value;
    return value === "auto" ? config.effective_provider : value;
  }

  function chosenEmbeddingProvider() {
    const value = embeddingSelect.value;
    return value === "auto" ? config.effective_embedding_provider : value;
  }

  function row(label, value) {
    return el("div", { className: "status-row" }, [
      el("span", { className: "status-label", text: label }),
      value,
    ]);
  }

  const value = (text) => el("span", { className: "status-value", text });
  const pill = (kind, text) => el("span", { className: `pill pill-${kind}`, text });

  function statusRows() {
    // What answers right now; differs from the chosen provider when its
    // client couldn't be created (the problem is shown below).
    const active = config.active_provider || config.effective_provider;
    const activeProvider = providerById(active);
    const fellBack = active !== config.effective_provider;
    const embedder = config.effective_embedding_provider;
    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Current status" }),
      el("div", { style: "margin-top:.75rem" }, [
        row(
          "Answering with",
          el("span", { style: "display:flex;gap:.5rem;align-items:center;flex-wrap:wrap" }, [
            pill(active === "local" ? "warn" : "ok", labelOf(active)),
            fellBack
              ? el("span", {
                  className: "small muted",
                  text: `${labelOf(config.effective_provider)} is chosen but couldn't start`,
                })
              : null,
          ])
        ),
        row("Answer model", value(activeProvider ? activeProvider.model || "not set" : "none (quotes documents)")),
        row(
          "Embeddings",
          config.embeddings_available === false
            ? pill("off", "none available")
            : pill("ok", embedder === "local" ? "Local model" : labelOf(embedder))
        ),
        row("Embedding signature", value(config.embedding_signature)),
        row("Index built with", value(config.index_signature || "nothing indexed yet")),
      ]),
      config.embedding_problem ? problemNotice(config.embedding_problem) : null,
      config.reindex_required ? reindexNotice() : null,
      config.last_error ? errorNotice() : null,
    ]);
  }

  function problemNotice(text) {
    return el("div", { className: "notice", style: "margin-top:1rem" }, [
      icon("alert"),
      el("div", {}, [el("p", { text })]),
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

  function reindexNotice() {
    return el("div", { className: "notice", style: "margin-top:1rem" }, [
      icon("alert"),
      el("div", {}, [
        el("p", {
          text: "The index was built with a different embedding provider or model. Vectors from two models aren't comparable, so retrieval will be unreliable until documents are re-indexed.",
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

  /** Each provider: configured or not, where its key comes from, its model. */
  function providerRows() {
    return el("div", { className: "card" }, [
      el("p", { className: "eyebrow", text: "Providers" }),
      el("p", {
        className: "small muted",
        text: config.api_key_from_environment
          ? "This server keeps its data in a database, so no key is ever stored: every key comes from an environment variable (Render → Environment). Change it there and restart."
          : "Anthropic, Gemini, and OpenAI-compatible keys come from environment variables only (.env locally, Render → Environment when deployed); restart after changing them. An OpenAI key can also be saved below.",
      }),
      el(
        "div",
        { style: "margin-top:.75rem" },
        (config.providers || []).map((provider) => {
          const details = [
            provider.configured ? pill("ok", "configured") : pill("off", "not set"),
            provider.key_hint ? value(provider.key_hint) : null,
            el("span", {
              className: "small muted",
              text: providerDetail(provider),
            }),
          ];
          return row(
            provider.label,
            el("span", { style: "display:flex;gap:.5rem;align-items:center;flex-wrap:wrap" }, details)
          );
        })
      ),
    ]);
  }

  function providerDetail(provider) {
    const parts = [];
    if (provider.id === "openai_compatible") {
      parts.push(provider.base_url ? provider.base_url : "set OPENAI_COMPATIBLE_BASE_URL");
      if (!provider.model) parts.push("set OPENAI_COMPATIBLE_MODEL");
    }
    if (!provider.configured && provider.id !== "openai_compatible") {
      parts.push(provider.key_settable_in_console ? `${provider.key_env}, or save a key below` : `set ${provider.key_env}`);
    }
    if (provider.model) parts.push(`model ${provider.model}`);
    if (!provider.supports_embeddings) parts.push("no embeddings API");
    else if (provider.embeddings_configured) parts.push(`embeds with ${provider.embedding_model}`);
    else if (provider.id === "openai_compatible" && provider.base_url) {
      parts.push("no embedding model (OPENAI_COMPATIBLE_EMBEDDING_MODEL)");
    }
    return parts.join(" · ");
  }

  function drawModelSlot() {
    const provider = chosenProvider();
    const input = modelInputs[provider];
    clear(
      modelSlot,
      input
        ? field(`${labelOf(provider)} answer model`, input, MODEL_HINT[provider])
        : el("p", {
            className: "small muted",
            text: "The local processor quotes your documents; it has no model to choose.",
          })
    );
  }

  function drawEmbeddingSlot() {
    const provider = chosenEmbeddingProvider();
    const input = embeddingInputs[provider];
    clear(
      embeddingSlot,
      input
        ? field(`${labelOf(provider)} embedding model`, input)
        : el("p", {
            className: "small muted",
            text: "Local embeddings use all-MiniLM-L6-v2 on this server.",
          })
    );
  }

  providerSelect.addEventListener("change", drawModelSlot);
  embeddingSelect.addEventListener("change", drawEmbeddingSlot);

  /** Only the model fields the owner changed, so environment defaults keep applying. */
  function changedModels() {
    const changes = {};
    for (const provider of config.providers || []) {
      const answer = modelInputs[provider.id]?.value.trim();
      if (answer && answer !== (provider.model || "")) changes[MODEL_FIELD[provider.id]] = answer;
      const embedding = embeddingInputs[provider.id]?.value.trim();
      if (embedding && embedding !== (provider.embedding_model || "")) {
        changes[EMBEDDING_FIELD[provider.id]] = embedding;
      }
    }
    return changes;
  }

  const saved = trackUnsaved(mount);
  const save = guarded(async () => {
    config = await api.saveAiConfig({
      provider: providerSelect.value,
      embedding_provider: embeddingSelect.value,
      api_key: keyInput.value.trim() || null,
      use_local_embeddings: localEmbeddings.checked,
      ...changedModels(),
    });
    keyInput.value = "";
    saved();
    buildInputs();
    toast("AI settings saved");
    draw();
  });

  const clearKey = guarded(async () => {
    if (!confirm("Remove the stored OpenAI key? The portfolio falls back to another configured provider or the local processor.")) return;
    config = await api.saveAiConfig({ clear_api_key: true });
    keyInput.value = "";
    buildInputs();
    toast("API key removed");
    draw();
  });

  async function refresh() {
    config = await api.aiConfig();
    buildInputs();
    draw();
  }

  const saveButton = () =>
    el("button", { type: "button", className: "btn btn-primary", on: { click: save } }, [
      icon("check"),
      "Save",
    ]);

  function draw() {
    providerSelect.value = config.provider;
    embeddingSelect.value = config.embedding_provider || "auto";
    drawModelSlot();
    drawEmbeddingSlot();
    clear(
      body,
      statusRows(),
      providerRows(),

      el("div", { className: "card" }, [
        el("p", { className: "eyebrow", text: "Answering" }),
        el("p", {
          className: "small muted",
          text: "With no provider configured the portfolio answers from the local processor: retrieval still runs and the best matching passage is quoted directly. Nothing leaves this machine.",
        }),
        el("p", {
          className: "small muted",
          text: "“Local processor only” stops AI-written answers and AI grading. Search keeps using an embedding API while one is configured, which costs a fraction of a cent per thousand questions.",
        }),
        el("div", { className: "grid-2", style: "margin-top:1rem" }, [
          field("Mode", providerSelect),
          modelSlot,
        ]),
        el("div", { style: "margin-top:1rem" }, [
          config.api_key_from_environment
            ? null
            : field(
                "OpenAI API key",
                keyInput,
                "Stored server-side only. It is never sent back to any browser."
              ),
        ]),
        el("div", { className: "section-actions", style: "margin-top:1rem" }, [
          saveButton(),
          config.api_key_configured && !config.api_key_from_environment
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
          text: "Embeddings turn documents and questions into vectors for search. Anthropic has no embeddings API, so with Claude answering, search uses OpenAI, Gemini, an OpenAI-compatible embedding model, or the local model. Changing the embedding provider or model invalidates the existing index: re-index afterwards.",
        }),
        el("div", { className: "grid-2", style: "margin-top:1rem" }, [
          field("Embedding provider", embeddingSelect),
          embeddingSlot,
        ]),
        el("label", { className: "field", style: "margin-top:1rem" }, [
          el("span", { text: "Force local embeddings" }),
          el("span", { style: "display:flex;gap:.5rem;align-items:center" }, [
            localEmbeddings,
            el("span", {
              className: "small muted",
              text: localAvailable
                ? "sentence-transformers on this server, no API calls (same as USE_LOCAL_EMBEDDINGS=true)"
                : "Not installed on this server (light build), so search needs an embedding API.",
            }),
          ]),
        ]),
        el("div", { className: "section-actions", style: "margin-top:1rem" }, [saveButton()]),
      ])
    );
  }

  clear(
    mount,
    panelHead(
      "AI configuration",
      "Which model answers questions and grades challenges, and which one powers search. Every mode is supported — the portfolio works with no key at all."
    ),
    body
  );
  draw();
}
