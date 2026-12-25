"""The sign-in file that OutlookTool saves (msal is faked)."""

import os
import sys
from unittest.mock import MagicMock

import pytest

from praisonai_tools.tools.outlook_tool import OutlookTool


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_the_saved_sign_in_has_mode_0600(monkeypatch, tmp_path):
    msal = MagicMock()
    msal.SerializableTokenCache.return_value = MagicMock(
        has_state_changed=True, serialize=lambda: "new")
    app = msal.PublicClientApplication.return_value
    app.get_accounts.return_value = []
    app.acquire_token_interactive.return_value = {"access_token": "t"}
    monkeypatch.setitem(sys.modules, "msal", msal)
    token = tmp_path / "outlook_token.json"
    token.write_text("an older, longer sign-in")
    token.chmod(0o644)

    assert OutlookTool(client_id="c", token_file=str(token)).token == "t"
    assert token.read_text() == "new"
    assert token.stat().st_mode & 0o777 == 0o600
