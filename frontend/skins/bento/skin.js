/**
 * Bento: the portfolio as a grid of tiles.
 *
 * A profile tile, a figures tile, an "ask me" tile and a contact tile sit
 * beside the conversation, which is the largest tile. On a desktop the page
 * fits the window and the chat scrolls inside its tile; on a phone the tiles
 * stack, chat second.
 *
 * A showcase theme (see skins-guide.md, Checklist): it answers from what the
 * visitor can already open and draws no optional tiers, challenges or
 * invitation-code form. Access is decided on the server either way. An
 * invitation link still works; its outcome is shown in the chat.
 */

import { announce, clear, colorChoices, el, icon, isSafeHref, svg } from "/static/js/core/kit.js";
import { avatar, createChat } from "./chat.js";
import { wireEffects } from "./effects.js";

export function mount(root, app) {
  const chat = createChat(app);
  const tiles = buildTiles();
  const grid = el("div", { className: "bn-grid" }, [tiles.profile, chat.node, tiles.figures, tiles.prompt, tiles.contact]);
  const page = el("div", { className: "bn" }, [
    el("div", { className: "bn-ambient", attrs: { "aria-hidden": "true" } }, [
      el("span", { className: "bn-orb bn-orb-1" }),
      el("span", { className: "bn-orb bn-orb-2" }),
      el("span", { className: "bn-orb bn-orb-3" }),
    ]),
    grid,
  ]);
  // Entrance order, for the staggered fade in skin.css.
  [tiles.profile, chat.node, tiles.figures, tiles.prompt, tiles.contact].forEach((tile, index) =>
    tile.style.setProperty("--bn-i", String(index))
  );
  root.replaceChildren(page);
  wireEffects(grid);
  // Made once: the swatches keep themselves in step with the colours.
  const choices = app.state ? colorChoices(app.colors, { legend: "Colours" }) : null;

  if (!app.state) {
    renderProfile();
    tiles.figures.hidden = true;
    tiles.prompt.hidden = true;
    tiles.contact.hidden = true;
    page.dataset.contact = "off";
    chat.failed(app.loadError?.message);
    announce("The portfolio failed to load.");
    return;
  }

  /* ----------------------------------------------------------- tiles -- */

  function renderProfile() {
    const { owner, branding } = app;
    const name = owner.name || app.siteName;
    document.title = app.siteName;
    const picture = app.state?.avatar_url;
    const favicon = document.getElementById("favicon");
    if (picture && favicon && isSafeHref(picture)) favicon.href = picture;

    const headline = owner.headline || branding.tagline || "";
    const bio = owner.bio || "";
    clear(
      tiles.profile,
      glow(),
      el("div", { className: "bn-profile-top" }, [
        avatar(app, "bn-avatar bn-avatar-lg"),
        el("div", { className: "bn-profile-aside" }, [
          owner.name && owner.name !== app.siteName
            ? el("p", { className: "bn-eyebrow bn-site", text: app.siteName })
            : null,
          choices,
        ]),
      ]),
      mosaic(),
      el("div", { className: "bn-profile-body" }, [
        el("h1", { className: "bn-name", text: name }),
        headline ? el("p", { className: "bn-headline", text: headline }) : null,
        bio ? el("p", { className: "bn-bio", text: bio }) : null,
      ])
    );
  }

  function renderFigures() {
    const count = app.state.documents_available || 0;
    // The public portfolio only: this theme draws no optional tiers.
    const topics = app.portfolioTiers.filter((level) => level.unlocked && level.name);
    clear(
      tiles.figures,
      glow(),
      el("h2", { className: "bn-eyebrow", text: "In the portfolio" }),
      el("p", { className: "bn-figure" }, [
        el("span", { className: "bn-figure-num", text: String(count) }),
        el("span", { className: "bn-figure-label", text: count === 1 ? "document to ask about" : "documents to ask about" }),
      ]),
      topics.length > 1
        ? el(
            "ul",
            { className: "bn-topics", attrs: { "aria-label": "Ask about a part of the portfolio" } },
            topics.map((level) =>
              el("li", {}, [
                el("button", {
                  type: "button",
                  className: "bn-chip",
                  text: level.name,
                  attrs: { "aria-label": `Ask about ${level.name}` },
                  on: { click: () => chat.ask(`Tell me about ${level.name}.`) },
                }),
              ])
            )
          )
        : null
    );
  }

  function renderPrompt() {
    const { owner, branding } = app;
    // The tagline, when the profile already shows a separate headline.
    const line =
      owner.headline && branding.tagline && branding.tagline !== owner.headline
        ? branding.tagline
        : "Have a question? Ask it here.";
    clear(
      tiles.prompt,
      glow(),
      el("span", { className: "bn-prompt-sheen", attrs: { "aria-hidden": "true" } }),
      el("span", { className: "bn-prompt-line", text: line }),
      el("span", { className: "bn-prompt-go", attrs: { "aria-hidden": "true" } }, [icon("arrowUp")])
    );
  }

  function renderContact() {
    const footer = app.footer;
    const show = Boolean(footer.show);
    tiles.contact.hidden = !show;
    page.dataset.contact = show ? "on" : "off";
    if (!show) return;
    const contacts = (footer.contacts || []).filter((contact) => contact?.label && isSafeHref(contact.href));
    clear(
      tiles.contact,
      glow(),
      el("h2", { className: "bn-eyebrow", text: "Get in touch" }),
      footer.tagline ? el("p", { className: "bn-contact-line", text: footer.tagline }) : null,
      contacts.length
        ? el(
            "ul",
            { className: "bn-contacts" },
            contacts.map((contact) => {
              const newTab = contact.kind === "url" || /^https?:/i.test(contact.href);
              return el("li", {}, [
                el("a", {
                  className: "bn-chip bn-chip-link",
                  href: contact.href,
                  text: contact.label,
                  attrs: newTab
                    ? { target: "_blank", rel: "noopener noreferrer", "aria-label": `${contact.label} (opens in a new tab)` }
                    : {},
                }),
              ]);
            })
          )
        : null,
      el("p", { className: "bn-small" }, [
        footer.note ? el("span", { text: `${footer.note} · ` }) : null,
        el("span", { text: `© ${new Date().getFullYear()} ${app.owner.name || app.siteName}` }),
      ])
    );
  }

  function render() {
    renderProfile();
    renderFigures();
    renderPrompt();
    renderContact();
    chat.render();
  }

  /* ----------------------------------------------------------- start -- */

  tiles.prompt.addEventListener("click", () => {
    chat.node.scrollIntoView({ block: "nearest" });
    chat.input.focus({ preventScroll: true });
  });

  render();
  app.on("state", render);
  chat.start();
  chat.invitation(app.invitation);
  if (window.matchMedia("(pointer: fine)").matches) chat.input.focus({ preventScroll: true });
}

/** The layer the pointer light moves in (see effects.js). */
function glow() {
  return el("span", { className: "bn-glow", attrs: { "aria-hidden": "true" } });
}

/**
 * Decoration: quarter circles, discs and squares on a grid, coloured by the
 * scheme (`.bn-m0` to `.bn-m4`). The pattern is fixed, so it never flickers
 * when the page redraws.
 */
function mosaic() {
  const CELL = 40;
  // Each cell: shape (q1-q4 quarter circle by corner, d disc, s square) + colour.
  const ROWS = [
    "q1:1 q2:3 s:0 q4:2 d:1 q3:4 q1:2 s:3 q2:1 q3:0",
    "s:2 d:4 q3:1 q1:3 q2:0 s:2 q4:1 q3:4 d:2 q1:3",
    "q4:3 q1:2 q2:4 d:2 q3:3 q4:1 s:0 q2:3 q1:4 q4:1",
    "d:1 q3:0 q4:3 s:1 q1:4 q2:2 d:3 q1:1 q3:2 s:4",
    "q2:4 s:3 d:1 q2:2 q4:3 q1:0 q3:1 s:2 q4:3 d:2",
  ];
  const picture = svg("svg", { viewBox: `0 0 ${CELL * 10} ${CELL * ROWS.length}`, preserveAspectRatio: "xMidYMid slice" });
  picture.append(svg("rect", { width: "100%", height: "100%", class: "bn-m0" }));
  ROWS.forEach((row, r) =>
    row.split(" ").forEach((cell, c) => {
      const [shape, colour] = cell.split(":");
      const [x, y] = [c * CELL, r * CELL];
      const cls = { class: `bn-m${colour}` };
      if (shape === "s") picture.append(svg("rect", { x, y, width: CELL, height: CELL, ...cls }));
      else if (shape === "d") picture.append(svg("circle", { cx: x + CELL / 2, cy: y + CELL / 2, r: CELL / 2, ...cls }));
      else {
        const [cx, cy] = [[x, y], [x + CELL, y], [x + CELL, y + CELL], [x, y + CELL]][Number(shape[1]) - 1];
        const [ax, ay] = [cx === x ? x + CELL : x, cy];
        const [bx, by] = [cx, cy === y ? y + CELL : y];
        const sweep = (cx === x) === (cy === y) ? 1 : 0;
        picture.append(svg("path", { d: `M${cx} ${cy}L${ax} ${ay}A${CELL} ${CELL} 0 0 ${sweep} ${bx} ${by}Z`, ...cls }));
      }
    })
  );
  return el("div", { className: "bn-mosaic", attrs: { "aria-hidden": "true" } }, [picture]);
}

function buildTiles() {
  return {
    profile: el("header", { className: "bn-tile bn-profile", dataset: { tilt: "2" } }),
    figures: el("section", { className: "bn-tile bn-figures", dataset: { tilt: "4" } }),
    prompt: el("button", { type: "button", className: "bn-tile bn-prompt", dataset: { tilt: "5" } }),
    contact: el("footer", { className: "bn-tile bn-contact", dataset: { tilt: "2" } }),
  };
}
