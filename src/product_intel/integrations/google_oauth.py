"""OAuth 2.0 access token for the Google Sheets MCP server (spec 03 §4)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from product_intel.config import get_settings
from product_intel.errors import ErrorCode, ToolError

log = logging.getLogger("product_intel.integrations.google_oauth")

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

SETUP_HELP = """\
Google OAuth client secrets not found at {path}. One-time setup:
  1. In Google Cloud Console, create (or pick) a project.
  2. Enable the Google Sheets API, and the Google Sheets MCP API if it is listed.
  3. APIs & Services -> OAuth consent screen: configure it and add yourself as a test user.
  4. APIs & Services -> Credentials -> Create credentials -> OAuth client ID -> Desktop app.
  5. Download the JSON to {path} (or set GOOGLE_OAUTH_CLIENT_SECRETS_PATH)."""


def save_token(creds: Credentials, path: Path) -> None:
    """Write the token readable by the owner only (mode 600)."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(creds.to_json())
    os.chmod(path, 0o600)  # in case the file already existed with wider permissions


def load_token(path: Path) -> Credentials | None:
    if not path.is_file():
        return None
    try:
        return Credentials.from_authorized_user_file(str(path), SCOPES)
    except (ValueError, KeyError):
        log.warning("ignoring unreadable OAuth token file %s", path)
        return None


def get_credentials(*, interactive: bool = True) -> Credentials:
    """Cached credentials, refreshed if needed; the browser consent flow as a last resort."""
    settings = get_settings()
    token_path = settings.resolve(settings.google_oauth_token_path)
    secrets_path = settings.resolve(settings.google_oauth_client_secrets_path)

    creds = load_token(token_path)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            save_token(creds, token_path)
            return creds
        except RefreshError as exc:
            log.warning("OAuth token refresh failed (%s); asking for consent again", exc)

    if not secrets_path.is_file():
        raise ToolError(
            ErrorCode.CONFIG_MISSING,
            "Google OAuth client secrets are missing.",
            hint=SETUP_HELP.format(path=secrets_path),
        )
    if not interactive:
        raise ToolError(
            ErrorCode.CONFIG_MISSING,
            "No valid Google OAuth token.",
            hint="Run `just mcp-tools` once to sign in with Google.",
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
    creds = flow.run_local_server(port=0)
    save_token(creds, token_path)
    return creds


def get_access_token(*, interactive: bool = True) -> str:
    return get_credentials(interactive=interactive).token
