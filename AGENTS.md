# Notes for coding agents

- **New theme or a different look:** read [skins-guide.md](skins-guide.md).
  A theme is a folder under `frontend/skins/<id>/`; don't edit
  `frontend/js/core/app.js` or other skins to build one.
- **Documents the site answers from:** [content-guide.md](content-guide.md)
  and [content/README.md](content/README.md).
- **Architecture, tests, extending:** [development-guide.md](development-guide.md).
- **Deploying:** [deployment-guide.md](deployment-guide.md).

Rules that always apply:

- Never render model, document, owner, or stored text as HTML; build elements
  with `el()` / `textContent`.
- Access control lives on the server (`backend/app/rag/access.py`). The
  frontend decides nothing about what a visitor may read.
- Run `python -m pytest backend/tests -q` before finishing; it needs no key
  or network.
- Never commit `.env`, `backend/data/`, or real API keys.
