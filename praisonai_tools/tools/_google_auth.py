"""Shared sign-in for the Google Workspace tools.

On a server, set GOOGLE_SERVICE_ACCOUNT_FILE to a service account key and no
browser is needed. GOOGLE_SERVICE_ACCOUNT_SUBJECT optionally names the user to
act for (needs domain-wide delegation; Gmail always needs it). Otherwise the
tools use the browser sign-in with credentials.json and save a token file.
A tool that has its own sign-in files set keeps using them.
"""

import json
import logging
import os
from typing import Any, List

logger = logging.getLogger(__name__)

_AUTH = "https://www.googleapis.com/auth/"
# A saved token with the broader scope on the right also works.
_BROADER_SCOPE = {
    _AUTH + "gmail.modify": "https://mail.google.com/",
    _AUTH + "documents": _AUTH + "drive",
    _AUTH + "spreadsheets": _AUTH + "drive",
}


def _save_token(path: str, token: str) -> None:
    """Write the sign-in file with mode 0600, also when it exists already."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        try:
            os.chmod(path, 0o600)
        except OSError as e:  # e.g. a mounted file that another user owns
            logger.warning(f"Could not set the mode of {path}: {e}")
        f.write(token)


def build_google_service(
    api: str,
    version: str,
    scopes: List[str],
    credentials_file: str,
    token_file: str,
    use_service_account: bool = True,
) -> Any:
    """Return a Google API client for *api*, signing in when needed."""
    try:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError:
        raise ImportError(
            "Google client libraries are not installed. "
            "Install with: pip install 'praisonai-tools[google-workspace]'"
        )

    key_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE") if use_service_account else None
    if key_file:
        creds = service_account.Credentials.from_service_account_file(key_file, scopes=scopes)
        subject = os.getenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT")
        if subject:
            creds = creds.with_subject(subject)
        return build(api, version, credentials=creds)

    creds = None
    wanted = set(scopes)
    if os.path.exists(token_file):
        with open(token_file) as f:
            granted = json.load(f).get("scopes") or scopes
        granted = set(granted.split() if isinstance(granted, str) else granted)
        if all(s in granted or _BROADER_SCOPE.get(s) in granted for s in scopes):
            creds = Credentials.from_authorized_user_file(token_file, sorted(granted))
        else:
            # Another Google tool saved this file. Ask again for both, so that
            # the two tools can share it.
            wanted |= granted

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(credentials_file):
                raise ValueError(
                    f"Credentials file not found: {credentials_file}. On a server, set "
                    "GOOGLE_SERVICE_ACCOUNT_FILE to a service account key instead."
                )
            flow = InstalledAppFlow.from_client_secrets_file(credentials_file, sorted(wanted))
            creds = flow.run_local_server(port=0)
        _save_token(token_file, creds.to_json())

    return build(api, version, credentials=creds)
