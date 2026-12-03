"""Two keys, two roles (Radius 0.4.0).

- Owner key: RADIUS_API_TOKEN, the master token. It can call every tool.
- AI key: RADIUS_AI_TOKEN, a second server-side credential for the AI
  companion, or an OAuth-issued access token (see oauth.py). It can only
  call the tools in AI_TOOLS. An owner-only tool called with an AI key
  answers "forbidden" explicitly — never a silent downgrade, never a 500.

Permission matrix. Spec v0.3 (design-spec.md) is authoritative; where
it is silent, the owner-approved v0.3 supplements and the AI's manual
decide. Every line has a ground:

- radius_get / radius_recall / radius_reflect / radius_commit /
  radius_weak_hint: the AI's own loop (spec 3.1-3.4, 6; shadow period
  still applies to recall, spec 9.1).
- radius_soft_delete: spec 7.1, in so many words: "the instance owner
  or the AI may initiate hiding / deleting any Episode"; deleted_by
  is owner / ai (spec 2.2).
- radius_diary_read / radius_diary_recall: read-only diary access for
  the AI's conversation (owner-approved v0.3 supplement; the diary
  integration exists so the AI can recall the diary by feeling).
- radius_pending_add / radius_pending_list / radius_pending_done:
  the AI's own "save a line for next time" (owner-approved v0.3
  supplement; the AI's manual tells the AI to save a line and cross
  it out once said).
- Owner-only:
  - radius_calibrate_voice: spec 8 — calibration is the owner's
    judgement (calibrated_by "owner"); the AI only drafts the revised
    wording, it never writes the calibration itself.
  - radius_restore: spec 7.1 names owner-or-AI only for delete, never
    for restore, so restore stays with the owner.
  - radius_export: spec 7.2 — the owner's export ("the instance owner
    may export at any time"); it includes deleted Episodes by default,
    which the AI must never be able to pull out on its own.
  - radius_shadow_review: spec 9.2 — the AI must never see shadow
    candidates; veto / explicit pass / ending are the owner's.
  - radius_diary_write: the diary is the owner's own record; the AI
    never writes her diary.

Scopes (OAuth). The authorization page already knows five scope names;
radius:hide is new in 0.4.0 (the page renders an unknown scope as a
custom permission, so it still displays). Owner-only tools are in no
scope at all: they can never be granted through OAuth, only the owner
key can call them.

Token values are never logged and never written to any file by this
module. Tests use fixtures such as rad_test_token.
"""

from __future__ import annotations

import hmac
import os

ENV_OWNER_TOKEN = "RADIUS_API_TOKEN"
ENV_AI_TOKEN = "RADIUS_AI_TOKEN"
# Same env-file rule as embedding.py: process environment first, then
# RADIUS_ENV_FILE, default /etc/radius.env. On the deployed server the
# systemd unit feeds this file into the process environment.
ENV_FILE = os.environ.get("RADIUS_ENV_FILE", "/etc/radius.env")

ROLE_OWNER = "owner"
ROLE_AI = "ai"

# The AI's tools. Everything else is owner-only.
AI_TOOLS = frozenset({
    "radius_get",
    "radius_recall",
    "radius_reflect",
    "radius_commit",
    "radius_weak_hint",
    "radius_soft_delete",
    "radius_diary_read",
    "radius_diary_recall",
    "radius_pending_add",
    "radius_pending_list",
    "radius_pending_done",
})

OWNER_ONLY_TOOLS = frozenset({
    "radius_calibrate_voice",
    "radius_restore",
    "radius_export",
    "radius_shadow_review",
    "radius_diary_write",
})

# Scope name -> tools it grants. Only AI tools appear here; the
# intersection with AI_TOOLS is what an OAuth token can actually call.
SCOPES = {
    "radius:read": frozenset({
        "radius_get", "radius_reflect", "radius_weak_hint",
    }),
    "radius:recall": frozenset({"radius_recall"}),
    "radius:diary": frozenset({
        "radius_diary_read", "radius_diary_recall",
    }),
    "radius:write": frozenset({"radius_commit"}),
    "radius:queue": frozenset({
        "radius_pending_add", "radius_pending_list",
        "radius_pending_done",
    }),
    "radius:hide": frozenset({"radius_soft_delete"}),
}


class ForbiddenError(Exception):
    """The caller is authenticated but may not call this tool."""


def _load_env_file(path: str) -> dict:
    values: dict = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                values[key.strip()] = val.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def load_token(name: str) -> str:
    """Read a server-side credential: process environment first, then
    the env file. Returns "" when it is not set anywhere."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    return _load_env_file(ENV_FILE).get(name, "").strip()


# Server-side credentials, read once at import (same pattern as
# http_server.py). Tests set the environment before importing.
OWNER_TOKEN = load_token(ENV_OWNER_TOKEN)
AI_TOKEN = load_token(ENV_AI_TOKEN)


def resolve_role(token: str, owner_token: str = OWNER_TOKEN,
                 ai_token: str = AI_TOKEN) -> str | None:
    """Which role a Bearer token belongs to: "owner", "ai", or None
    (unknown / missing). When both tokens are set to the same value,
    the owner wins."""
    if not token:
        return None
    if owner_token and hmac.compare_digest(token, owner_token):
        return ROLE_OWNER
    if ai_token and hmac.compare_digest(token, ai_token):
        return ROLE_AI
    return None


def tools_for_scopes(scopes) -> frozenset:
    """The tools a list of scope names grants. Unknown scope names are
    refused, never silently ignored."""
    granted: set = set()
    for scope in scopes or []:
        tools = SCOPES.get(scope)
        if tools is None:
            raise ValueError(f"unknown scope: {scope}")
        granted |= set(tools)
    return frozenset(granted)


def allowed_tools(role: str, scopes=None) -> frozenset | None:
    """The tools a caller may use. None means "all" (the owner).
    An AI caller gets the AI matrix, intersected with its granted
    scopes when it came in through OAuth (scopes=None means the
    server-side AI key, which carries the whole AI matrix)."""
    if role == ROLE_OWNER:
        return None
    if role != ROLE_AI:
        return frozenset()
    if scopes is None:
        return AI_TOOLS
    return AI_TOOLS & tools_for_scopes(scopes)


def check_allowed(role: str, tool: str, scopes=None):
    """Raise ForbiddenError unless this role may call this tool."""
    allowed = allowed_tools(role, scopes)
    if allowed is not None and tool not in allowed:
        raise ForbiddenError(
            f"forbidden: {tool} is instance-owner-only")
