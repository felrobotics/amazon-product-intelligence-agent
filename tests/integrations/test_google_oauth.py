"""OAuth token handling (spec 03 §4, GS-04). The browser flow is always mocked."""

import datetime as dt
import stat

import pytest
from google.oauth2.credentials import Credentials

from product_intel.config import Settings
from product_intel.errors import ErrorCode, ToolError
from product_intel.integrations import google_oauth as go


def make_creds(token="tok", hours=1):
    return Credentials(
        token=token,
        refresh_token="refresh",
        token_uri="https://oauth2.googleapis.com/token",
        client_id="cid",
        client_secret="secret",
        scopes=go.SCOPES,
        expiry=dt.datetime.now(dt.UTC).replace(tzinfo=None) + dt.timedelta(hours=hours),
    )


@pytest.fixture
def paths(tmp_path, monkeypatch):
    token = tmp_path / ".secrets" / "google_token.json"
    secrets = tmp_path / ".secrets" / "google_client_secret.json"
    settings = Settings(
        _env_file=None, google_oauth_token_path=token, google_oauth_client_secrets_path=secrets
    )
    monkeypatch.setattr(go, "get_settings", lambda: settings)
    return token, secrets


class FakeFlow:
    runs = 0

    def run_local_server(self, port):
        FakeFlow.runs += 1
        return make_creds("from-browser")


def test_save_token_is_owner_only(tmp_path):
    path = tmp_path / "dir" / "token.json"
    path.parent.mkdir()
    path.write_text("old")
    path.chmod(0o644)
    go.save_token(make_creds(), path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert go.load_token(path).token == "tok"


def test_valid_cached_token_is_used(paths, monkeypatch):
    token, _ = paths
    go.save_token(make_creds("cached"), token)
    monkeypatch.setattr(go.InstalledAppFlow, "from_client_secrets_file", pytest.fail)
    assert go.get_access_token() == "cached"


def test_expired_token_is_refreshed_and_saved(paths, monkeypatch):
    token, _ = paths
    go.save_token(make_creds("old", hours=-1), token)

    def refresh(self, request):
        self.token = "refreshed"
        self.expiry = dt.datetime.now(dt.UTC).replace(tzinfo=None) + dt.timedelta(hours=1)

    monkeypatch.setattr(Credentials, "refresh", refresh)
    assert go.get_access_token() == "refreshed"
    assert go.load_token(token).token == "refreshed"


def test_missing_client_secrets_gives_setup_steps(paths):
    with pytest.raises(ToolError) as exc:
        go.get_access_token()
    assert exc.value.code == ErrorCode.CONFIG_MISSING
    assert "Desktop app" in exc.value.hint


def test_browser_flow_runs_once_then_token_is_cached(paths, monkeypatch):
    token, secrets = paths
    secrets.parent.mkdir(parents=True)
    secrets.write_text("{}")
    FakeFlow.runs = 0
    monkeypatch.setattr(
        go.InstalledAppFlow, "from_client_secrets_file", classmethod(lambda cls, p, s: FakeFlow())
    )
    assert go.get_access_token() == "from-browser"
    assert go.get_access_token() == "from-browser"
    assert FakeFlow.runs == 1
    assert stat.S_IMODE(token.stat().st_mode) == 0o600


def test_non_interactive_never_opens_a_browser(paths):
    _, secrets = paths
    secrets.parent.mkdir(parents=True)
    secrets.write_text("{}")
    with pytest.raises(ToolError) as exc:
        go.get_access_token(interactive=False)
    assert "just mcp-tools" in exc.value.hint
