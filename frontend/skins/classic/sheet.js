/**
 * Modal sheet — a centered dialog on desktop, a bottom sheet on mobile.
 *
 * Built on <dialog> so focus trapping, Escape handling, and inertness of the
 * page behind come from the platform rather than from hand-rolled JS.
 */

import { clear, el } from "/static/js/core/dom.js";
import { icon } from "/static/js/core/icons.js";

export class Sheet {
  constructor() {
    this.titleEl = el("h2", { className: "sheet-title" });
    this.bodyEl = el("div", { className: "sheet-body" });

    this.closeButton = el(
      "button",
      {
        type: "button",
        className: "btn btn-ghost sheet-close",
        attrs: { "aria-label": "Close" },
        on: { click: () => this.close() },
      },
      [icon("x")]
    );

    this.dialog = el("dialog", { className: "sheet" }, [
      el("div", { className: "sheet-panel" }, [
        el("div", { className: "sheet-header" }, [
          this.titleEl,
          this.closeButton,
        ]),
        this.bodyEl,
      ]),
    ]);

    // Clicking the backdrop (the dialog element itself) closes the sheet.
    this.dialog.addEventListener("click", (event) => {
      if (event.target === this.dialog) this.close();
    });

    document.body.append(this.dialog);
  }

  open(title, ...content) {
    this.titleEl.textContent = title;
    clear(this.bodyEl, ...content);
    if (!this.dialog.open) this.dialog.showModal();
    return this;
  }

  setContent(...content) {
    clear(this.bodyEl, ...content);
  }

  close() {
    if (this.dialog.open) this.dialog.close();
  }

  setCloseLabel(text) {
    this.closeButton.setAttribute("aria-label", text);
  }

  get isOpen() {
    return this.dialog.open;
  }
}
