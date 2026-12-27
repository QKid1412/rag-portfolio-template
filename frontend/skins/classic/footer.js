/**
 * Portfolio footer.
 *
 * Contacts are entirely configuration — no platform is hard-coded, so an
 * owner can list a Mastodon handle or a personal wiki as easily as GitHub.
 */

import { clear, el } from "/static/js/core/dom.js";
import { t } from "/static/js/core/i18n.js";
import { icon, ICON_NAMES } from "/static/js/core/icons.js";

/**
 * Contact icon slug -> icon name. A lookup, not an enum: an unknown slug
 * falls back to a generic link glyph, so an owner can add a platform the
 * icon set doesn't cover without anything breaking.
 */
const CONTACT_ICONS = {
  email: "mail",
  "e-mail": "mail",
  website: "globe",
  site: "globe",
  web: "globe",
  homepage: "globe",
  url: "link",
};

export function contactIcon(slug) {
  const key = (slug || "").trim().toLowerCase();
  // A mapped alias wins; otherwise an exact icon name (mail, github,
  // linkedin, globe, link…) passes straight through, so the set is
  // extensible without touching this map.
  if (CONTACT_ICONS[key]) return CONTACT_ICONS[key];
  if (ICON_NAMES.includes(key)) return key;
  return "link";
}

export function renderFooter(mount, footer, branding, owner) {
  if (!footer || !footer.show) {
    mount.hidden = true;
    return;
  }
  mount.hidden = false;

  // Copyright belongs to a person when one is named, otherwise to the site.
  const name = owner?.name || branding.site_name || "";
  const year = new Date().getFullYear();
  const contacts = footer.contacts || [];

  // One slim row that stays below the composer. The portfolio name and
  // tagline are not repeated here — the masthead already carries them, and a
  // persistent bar has to earn every pixel it takes from the conversation.
  const contactBlock = contacts.length
    ? el("nav", { className: "footer-contacts", attrs: { "aria-label": t("Contact") } },
        contacts.map((contact) =>
          el(
            "a",
            {
              className: "footer-link",
              href: contact.href,
              attrs:
                contact.kind === "url"
                  ? { rel: "noopener noreferrer", target: "_blank" }
                  : {},
            },
            [
              icon(contactIcon(contact.icon || contact.kind), { size: "sm" }),
              el("span", { text: contact.label }),
            ]
          )
        )
      )
    : el("span", { className: "footer-note", text: "" });

  clear(
    mount,
    el("div", { className: "footer-bar" }, [
      contactBlock,
      el("div", { className: "footer-meta" }, [
        // Shown only where there is room for it; see .footer-tagline.
        footer.tagline
          ? el("span", { className: "footer-tagline", text: footer.tagline })
          : null,
        el("span", { className: "footer-note", text: footer.note || `© ${year} ${name}`.trim() }),
      ]),
    ])
  );
}
