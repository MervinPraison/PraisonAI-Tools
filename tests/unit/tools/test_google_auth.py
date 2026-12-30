"""Sign-in shared by the Google Workspace tools (fake Google libraries, no network)."""

import json
import os
import sys
from types import ModuleType, SimpleNamespace

import pytest

from praisonai_tools import list_tools
from praisonai_tools.tools.gmail_tool import GmailTool
from praisonai_tools.tools.google_calendar_tool import GoogleCalendarTool
from praisonai_tools.tools.google_docs_tool import GoogleDocsTool
from praisonai_tools.tools.google_drive_tool import GoogleDriveTool
from praisonai_tools.tools.google_sheets_tool import GoogleSheetsTool

AUTH = "https://www.googleapis.com/auth/"
TOOLS = [GmailTool, GoogleCalendarTool, GoogleDocsTool, GoogleDriveTool, GoogleSheetsTool]


class FakeCreds:
    valid = True

    def __init__(self, kind, scopes, subject=None):
        self.kind, self.scopes, self.subject = kind, list(scopes), subject

    def with_subject(self, subject):
        return FakeCreds(self.kind, self.scopes, subject)

    def to_json(self):
        return json.dumps({"scopes": self.scopes})


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Install fake Google libraries; ``google.consents`` lists browser sign-ins."""
    state = SimpleNamespace(consents=[], prompts=[], cloud=False)

    class Flow:
        @classmethod
        def from_client_secrets_file(cls, path, scopes):
            state.consents.append(list(scopes))
            def run_local_server(port, **kwargs):
                state.prompts.append(kwargs.get("prompt"))
                return FakeCreds("browser", scopes)

            return SimpleNamespace(run_local_server=run_local_server)

    class SavedToken:
        from_authorized_user_file = staticmethod(lambda path, scopes: FakeCreds("saved", scopes))

    class ServiceAccount:
        from_service_account_file = staticmethod(lambda path, scopes: FakeCreds("service", scopes))

    class NoDefault(Exception):
        pass

    def default(scopes):
        if not state.cloud:
            raise NoDefault
        return FakeCreds("default", scopes), "project"

    fakes = {
        "google": {},
        "google.auth": {"default": default},
        "google.auth.exceptions": {"DefaultCredentialsError": NoDefault},
        "google.auth.transport": {},
        "google.auth.transport.requests": {"Request": object},
        "google.oauth2": {"service_account": SimpleNamespace(Credentials=ServiceAccount)},
        "google.oauth2.credentials": {"Credentials": SavedToken},
        "google_auth_oauthlib": {},
        "google_auth_oauthlib.flow": {"InstalledAppFlow": Flow},
        "googleapiclient": {},
        "googleapiclient.discovery": {"build": lambda api, version, credentials: credentials},
    }
    for name, attrs in fakes.items():
        module = ModuleType(name)
        vars(module).update(attrs)
        monkeypatch.setitem(sys.modules, name, module)
    sys.modules["google"].auth = sys.modules["google.auth"]
    for var in ("GOOGLE_SERVICE_ACCOUNT_FILE", "GOOGLE_SERVICE_ACCOUNT_SUBJECT",
                "GMAIL_CREDENTIALS_FILE", "GMAIL_TOKEN_FILE", "GOOGLE_CALENDAR_CREDENTIALS",
                "GOOGLE_CALENDAR_TOKEN", "GOOGLE_DOCS_CREDENTIALS", "GOOGLE_DOCS_TOKEN",
                "GOOGLE_DRIVE_CREDENTIALS_FILE", "GOOGLE_SHEETS_CREDENTIALS", "GOOGLE_SHEETS_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "credentials.json").write_text("{}")
    return state


@pytest.mark.parametrize("tool", TOOLS)
def test_service_account_needs_no_browser(google, monkeypatch, tool):
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_FILE", "key.json")
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT", "ann@example.com")
    creds = tool().service
    assert (creds.kind, creds.subject) == ("service", "ann@example.com")
    assert google.consents == []


def test_a_sign_in_file_passed_to_the_tool_wins(google, monkeypatch):
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_FILE", "key.json")
    assert GmailTool(credentials_file="credentials.json").service.kind == "browser"


def test_sign_in_files_set_for_one_tool_win(google, monkeypatch):
    # A personal Gmail account cannot be used through a service account.
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_FILE", "key.json")
    monkeypatch.setenv("GMAIL_TOKEN_FILE", "gmail_token.json")
    assert GmailTool().service.kind == "browser"
    assert GoogleSheetsTool().service.kind == "service"


def test_gmail_and_calendar_can_share_the_default_token_file(google):
    # Both save to token.json. Calendar used to load Gmail's token as its own,
    # so every calendar request failed with "insufficient scopes".
    GmailTool().service
    calendar = GoogleCalendarTool().service
    both = {AUTH + "gmail.modify", AUTH + "calendar"}
    assert calendar.kind == "browser" and set(calendar.scopes) == both
    assert GmailTool().service.kind == "saved"
    assert GoogleCalendarTool().service.kind == "saved"
    assert len(google.consents) == 2
    # Without a forced consent, Google may not send a new refresh token.
    assert google.prompts == ["consent", "consent"]


def test_a_saved_token_with_a_broader_scope_is_used(google, tmp_path):
    (tmp_path / "token.json").write_text(json.dumps({"scopes": "https://mail.google.com/"}))
    assert GmailTool().service.kind == "saved"


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
@pytest.mark.parametrize("exists", [False, True])
def test_the_saved_sign_in_has_mode_0600(google, tmp_path, exists):
    token = tmp_path / "token.json"
    if exists:
        token.write_text(json.dumps({"scopes": ["other"], "padding": "x" * 500}))
        token.chmod(0o644)
    GmailTool().service
    assert token.stat().st_mode & 0o777 == 0o600
    assert AUTH + "gmail.modify" in json.loads(token.read_text())["scopes"]


def test_missing_credentials_file_names_the_server_option(google, tmp_path):
    (tmp_path / "credentials.json").unlink()
    with pytest.raises(ValueError, match="GOOGLE_SERVICE_ACCOUNT_FILE"):
        GoogleSheetsTool().service


def test_missing_libraries_name_the_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "googleapiclient.discovery", None)
    with pytest.raises(ImportError, match=r"praisonai-tools\[google-workspace\]"):
        GoogleDriveTool().service


def test_catalogue_lists_the_extra():
    extras = {e.name: e.extras for e in list_tools()}
    assert all(extras[tool.__name__] == ("google-workspace",) for tool in TOOLS)


@pytest.mark.parametrize("tool", TOOLS)
def test_on_google_cloud_no_file_is_needed(google, tmp_path, tool):
    (tmp_path / "credentials.json").unlink()
    google.cloud = True
    assert tool().service.kind == "default"
    assert google.consents == []


def test_default_credentials_come_last(google, monkeypatch, tmp_path):
    google.cloud = True
    assert GmailTool().service.kind == "browser"
    (tmp_path / "credentials.json").unlink()
    (tmp_path / "token.json").unlink()
    with pytest.raises(ValueError, match="missing.json"):  # a file named for the tool is not replaced
        GmailTool(credentials_file="missing.json").service
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT", "ann@example.com")
    with pytest.raises(ValueError, match="GOOGLE_SERVICE_ACCOUNT_FILE"):  # they cannot act for a user
        GmailTool().service


def test_without_any_credentials_the_error_says_what_to_set(google, tmp_path):
    (tmp_path / "credentials.json").unlink()
    with pytest.raises(ValueError, match="GOOGLE_SERVICE_ACCOUNT_FILE"):
        GmailTool().service


def test_a_folder_for_new_documents_adds_drive_to_the_same_sign_in(google):
    docs = GoogleDocsTool()
    docs.service
    assert set(docs.drive.scopes) == {AUTH + "documents", AUTH + "drive"}
    assert GoogleDocsTool().service.kind == "saved"
