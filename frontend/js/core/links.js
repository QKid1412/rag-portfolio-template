/**
 * Whether a URL may go in an href: http(s) and mailto only.
 *
 * The server only sends owner-configured links, but a replayed conversation
 * comes from browser storage, which the page doesn't control. Check every
 * link from `app.history` or an answer's `actions` with this.
 */
export function isSafeHref(url) {
  try {
    const { protocol } = new URL(url, window.location.href);
    return protocol === "https:" || protocol === "http:" || protocol === "mailto:";
  } catch {
    return false;
  }
}
