"""Admin-only endpoints for one-click portfolio setup.

Two steps, deliberately separate:

    POST /setup/import   read the sources, return a draft (writes nothing)
    POST /setup/apply    commit a draft the owner has reviewed

Keeping them apart is what makes the feature safe: importing a resume can
never publish a portfolio by itself.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.llm.factory import get_provider, scrub
from app.services.document_parser import SUPPORTED_EXTENSIONS, extract_text, normalize_text
from app.services.upload_checks import check_document
from app.setup import extract
from app.setup.apply import apply_draft
from app.setup.generate import build_draft
from app.setup.models import ApplyRequest, ApplyResponse, PortfolioDraft

router = APIRouter(prefix="/setup", tags=["setup"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PASTED_CHARS = 200_000


def _read_resume(upload: UploadFile) -> list[extract.Section]:
    """Parse an uploaded resume into classified sections."""
    suffix = Path(upload.filename or "resume").suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Can't read '{suffix or 'that file'}'. "
                f"Supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
            ),
        )

    raw = upload.file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="That file is larger than 10 MB.")
    if not raw:
        raise HTTPException(status_code=400, detail="That file is empty.")

    # extract_text works on paths, so stage the bytes in a temp file.
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        check_document(tmp_path, suffix)
        text = normalize_text(extract_text(tmp_path))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Couldn't read that file: {exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    if not text.strip():
        raise HTTPException(
            status_code=400,
            detail="No readable text in that file. If it's a scanned PDF, it needs OCR first.",
        )
    return extract.split_sections(text, source="resume")


def build_setup_router(ingestion_service, portfolio_store, verify_admin_key) -> APIRouter:
    """Wire the setup routes to the services owned by the main router."""

    @router.post("/import", response_model=PortfolioDraft)
    async def import_sources(
        resume: UploadFile | None = File(default=None),
        linkedin: UploadFile | None = File(default=None),
        text: str | None = Form(default=None),
        github_username: str | None = Form(default=None, max_length=60),
        owner_name: str | None = Form(default=None, max_length=80),
        site_name: str | None = Form(default=None, max_length=80),
        use_llm: bool = Form(default=True),
        _: None = Depends(verify_admin_key),
    ) -> PortfolioDraft:
        """Read every supplied source and return a draft. Writes nothing."""
        sections: list[extract.Section] = []
        warnings: list[str] = []

        if text and len(text) > MAX_PASTED_CHARS:
            raise HTTPException(
                status_code=400,
                detail="That's more text than setup reads at once (200,000 characters). Paste less, or upload it as a document.",
            )

        if resume is not None and resume.filename:
            sections += _read_resume(resume)

        if text and text.strip():
            sections += extract.split_sections(text.strip(), source="text")

        if linkedin is not None and linkedin.filename:
            raw = await linkedin.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=400, detail="That export is larger than 10 MB.")
            try:
                sections += extract.extract_linkedin(raw)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        if github_username and github_username.strip():
            try:
                sections += extract.fetch_github(github_username)
            except extract.GitHubError as exc:
                # A GitHub failure shouldn't discard a resume that parsed fine.
                if not sections:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                warnings.append(str(exc))

        if not sections:
            raise HTTPException(
                status_code=400,
                detail="Nothing to import. Add a resume, paste some text, or give a GitHub username.",
            )

        draft = build_draft(
            sections,
            owner_name=owner_name or "",
            site_name=site_name or "",
            provider=get_provider(),
            use_llm=use_llm,
        )

        # A portfolio that already has an owner keeps its identity unless the
        # owner deliberately ticks the drafted one. Reading config here is
        # still read-only: import never writes.
        current = portfolio_store.load()
        if current.owner.name.strip():
            draft.identity.include = False
            warnings.append(
                f"Your profile is already set up as “{current.owner.name}”, so "
                "the drafted name and headline are unchecked. Tick them to "
                "replace what's there."
            )

        draft.warnings = warnings + draft.warnings
        return draft

    @router.post("/apply", response_model=ApplyResponse)
    def apply(
        payload: ApplyRequest,
        _: None = Depends(verify_admin_key),
    ) -> ApplyResponse:
        """Commit a reviewed draft."""
        try:
            return apply_draft(
                payload.draft,
                store=portfolio_store,
                ingestion=ingestion_service,
                mode=payload.mode,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=500, detail=f"Apply failed: {scrub(str(exc))}"
            ) from exc

    return router
