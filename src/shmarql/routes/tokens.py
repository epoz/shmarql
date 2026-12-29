"""The Tokens page: make, list and delete personal access tokens.

A token authenticates MCP calls (and any requesting application) as its owner.
The secret is shown once, at creation; only its hash is stored. A token may have
an optional expiry, in days from now.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..web import current_user, get_state, render

router = APIRouter(include_in_schema=False)


def _parse_expiry(days: str) -> str | None:
    """An ISO-8601 expiry ``days`` days from now, or ``None`` when empty."""
    days = days.strip()
    if not days:
        return None
    try:
        days = int(days)
    except ValueError as exc:
        raise HTTPException(400, "The expiry must be a number of days.") from exc
    if days <= 0:
        raise HTTPException(400, "The expiry must be at least one day.")
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")


def _login_required(request: Request):
    """Send an unauthenticated visitor to the login page."""
    return RedirectResponse("/login", 303)


@router.get("/tokens")
def tokens_page(request: Request):
    user = current_user(request)
    if user is None:
        return _login_required(request)
    tokens = get_state(request).tokens.tokens(user.username)
    return render(request, "tokens.html", {"tokens": tokens})


@router.post("/tokens/generate")
def generate_token(
    request: Request,
    label: str = Form(""),
    expiry_days: str = Form(""),
):
    user = current_user(request)
    if user is None:
        return _login_required(request)
    label = " ".join(label.split())[:80] or None
    expires_at = _parse_expiry(expiry_days)
    token_id, secret = get_state(request).tokens.create_token(user.username, label, expires_at)
    return JSONResponse(
        {
            "id": token_id,
            "secret": secret,
            "label": label or "",
            "expires_at": expires_at or "",
        }
    )


@router.post("/tokens/{token_id}/delete")
def delete_token(request: Request, token_id: str):
    user = current_user(request)
    if user is None:
        return _login_required(request)
    if not get_state(request).tokens.delete_token(user.username, token_id):
        raise HTTPException(404, "No such token.")
    return RedirectResponse("/tokens", 303)
