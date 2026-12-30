"""Shared sign-in for the Google Workspace tools.

On a server, set GOOGLE_SERVICE_ACCOUNT_FILE to a service account key and no
browser is needed. GOOGLE_SERVICE_ACCOUNT_SUBJECT optionally names the user to
act for (needs domain-wide delegation; Gmail always needs it). Otherwise the
tools use the browser sign-in with credentials.json and save a token file.
Without any of these files they use the application default credentials, which
Google Cloud gives to the programs it runs.
A tool that has its own sign-in files set keeps using them.
"""

import json
import os
import re
from typing import Any, List, Optional

from praisonai_tools.tools._token_file import save_token_file

_AUTH = "https://www.googleapis.com/auth/"
# A saved token with the broader scope on the right also works.
_BROADER_SCOPE = {
    _AUTH + "gmail.modify": "https://mail.google.com/",
    _AUTH + "documents": _AUTH + "drive",
    _AUTH + "spreadsheets": _AUTH + "drive",
}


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
                creds = _default_credentials(scopes) if use_service_account else None
                if creds:
                    return build(api, version, credentials=creds)
                raise ValueError(
                    f"Credentials file not found: {credentials_file}. On a server, set "
                    "GOOGLE_SERVICE_ACCOUNT_FILE to a service account key instead."
                )
            flow = InstalledAppFlow.from_client_secrets_file(credentials_file, sorted(wanted))
            # Ask for consent each time, or Google may leave out the
            # refresh token for a client it has seen, and the saved file
            # could not be loaded again.
            creds = flow.run_local_server(port=0, prompt="consent")
        save_token_file(token_file, creds.to_json())

    return build(api, version, credentials=creds)


def _default_credentials(scopes: List[str]) -> Optional[Any]:
    """Return the application default credentials, or None where there are none."""
    if os.getenv("GOOGLE_SERVICE_ACCOUNT_SUBJECT"):
        # They cannot act for a user, and must not quietly act as themselves.
        return None
    import google.auth
    from google.auth.exceptions import DefaultCredentialsError

    try:
        return google.auth.default(scopes=scopes)[0]
    except DefaultCredentialsError:
        return None


def google_error(error: Exception, scope: str) -> str:
    """Return the text of a Google API error, and what to do about the common ones."""
    text = str(error)
    if "insufficient authentication scopes" in text or "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in text:
        text += f". The sign-in does not include the scope {scope}. Allow it, then sign in again"
    elif "do not have storage quota" in text:
        text += (
            ". A service account cannot own Drive files. Pass folder_id with a folder in a shared drive, "
            "or set GOOGLE_SERVICE_ACCOUNT_SUBJECT to the user it acts for"
        )
    return text


def drive_folder_id(folder: str) -> str:
    """Return the ID of a Drive folder from its ID or its link."""
    match = re.search(r"/folders/([\w-]+)", folder)
    return match.group(1) if match else folder
