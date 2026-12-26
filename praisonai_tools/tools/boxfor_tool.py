"""boxfor.ai Tool for PraisonAI Agents.

Provision isolated Ubuntu 24.04 Linux boxes with persistent ``/data`` storage
and deploy Python, Node.js, SQLite, Docker, or GitHub repositories to live
public ``https://<slug>.boxfor.ai`` and ``wss://`` URLs without signup or API
keys.

Usage:
    from praisonai_tools import BoxforTool

    boxfor = BoxforTool()
    res = boxfor.deploy_app(
        files={"app.py": "from http.server import HTTPServer, SimpleHTTPRequestHandler\nHTTPServer(('0.0.0.0', 8000), SimpleHTTPRequestHandler).serve_forever()"},
        start="python3 app.py",
        port=8000,
    )

Environment Variables:
    BOXFOR_TOKEN: Optional bearer token returned by guest deploys or account API keys.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, Literal, Optional
from urllib.parse import quote, urlsplit

from praisonai_tools.tools._http import error_text, hide
from praisonai_tools.tools.base import BaseTool, ToolResult

__all__ = [
    "BoxforTool",
    "boxfor_deploy_app",
    "boxfor_deploy_repo",
    "boxfor_exec_command",
    "boxfor_get_box",
]

_DEFAULT_BASE_URL = "https://boxfor.ai"
_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_GH_PART_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse automatic HTTP redirects so Authorization headers never cross origins."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


def _valid_secret(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value.isascii()
        and value.isprintable()
        and value == value.strip()
        and "\t" not in value
    )


def _normalize_base_url(base_url: Any) -> str:
    if not isinstance(base_url, str) or not base_url.isascii() or not base_url.isprintable():
        raise ValueError("Invalid boxfor base_url.")
    cleaned = base_url.strip().rstrip("/")
    parts = urlsplit(cleaned)
    if parts.scheme != "https" or not parts.netloc or "@" in parts.netloc or parts.query or parts.fragment:
        raise ValueError("base_url must be an https:// origin without credentials or query parameters.")
    return cleaned


class BoxforTool(BaseTool):
    """Deploy web apps, GitHub repos, and commands on isolated Linux VMs via boxfor.ai."""

    name = "boxfor"
    description = (
        "Provision isolated Ubuntu 24.04 Linux boxes and deploy web apps or GitHub repositories "
        "to public HTTPS and WebSocket URLs via boxfor.ai (guest deploys require no API key; "
        "set BOXFOR_TOKEN to manage existing boxes)."
    )
    approval_actions = {
        "deploy_app": "high",
        "deploy_repo": "high",
        "exec_command": "high",
        "get_box": None,
        "list_boxes": None,
        "delete_box": "high",
    }

    def __init__(self, api_key: Optional[str] = None, base_url: str = _DEFAULT_BASE_URL, timeout: float = 30.0):
        self._api_key = api_key if api_key is not None else os.getenv("BOXFOR_TOKEN")
        self._base_url_raw = base_url
        self._timeout = timeout
        super().__init__()

    def __repr__(self) -> str:
        return f"BoxforTool(authenticated={bool(self._api_key)})"

    def run(
        self,
        action: Literal["deploy_app", "deploy_repo", "exec_command", "get_box", "list_boxes", "delete_box"] = "get_box",
        files: Optional[Dict[str, str]] = None,
        start: Optional[str] = None,
        port: Optional[int] = None,
        slug: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        box_id: Optional[str] = None,
        command: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> ToolResult:
        """Dispatch a boxfor.ai operation and return a ``ToolResult``."""
        if action == "deploy_app":
            return self.deploy_app(files=files, start=start, port=port, slug=slug, env=env)
        elif action == "deploy_repo":
            return self.deploy_repo(repo=repo or "", slug=slug, branch=branch, start=start, port=port)
        elif action == "exec_command":
            return self.exec_command(box_id=box_id or "", command=command or "")
        elif action == "get_box":
            return self.get_box(box_id=box_id or "")
        elif action == "list_boxes":
            return self.list_boxes()
        elif action == "delete_box":
            return self.delete_box(box_id=box_id or "")
        return ToolResult(None, success=False, error=f"Unknown action: {action}")

    def _request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        require_auth: bool = False,
        token_override: Optional[str] = None,
    ) -> ToolResult:
        token = token_override if token_override is not None else self._api_key
        if token is not None and not _valid_secret(token):
            return ToolResult(None, success=False, error="Invalid BOXFOR_TOKEN configuration.")
        if require_auth and not token:
            return ToolResult(
                None,
                success=False,
                error="Configure BOXFOR_TOKEN (returned as token by deploy_app/deploy_repo) for this action.",
            )
        if not isinstance(self._timeout, (int, float)) or isinstance(self._timeout, bool) or self._timeout <= 0:
            return ToolResult(None, success=False, error="timeout must be a positive number.")
        try:
            base_url = _normalize_base_url(self._base_url_raw)
        except ValueError as exc:
            return ToolResult(None, success=False, error=str(exc))

        headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "praisonai-tools-boxfor/1.0",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        body_bytes: Optional[bytes] = None
        if payload is not None:
            body_bytes = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(f"{base_url}{path}", data=body_bytes, headers=headers, method=method)
        opener = urllib.request.build_opener(_NoRedirectHandler)
        try:
            with opener.open(req, timeout=float(self._timeout)) as resp:
                status = getattr(resp, "status", 200)
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                err_body = exc.read()
                if err_body:
                    parsed = json.loads(err_body.decode("utf-8", errors="replace"))
                    if isinstance(parsed, dict):
                        msg = parsed.get("detail") or parsed.get("error") or parsed.get("message")
                        if isinstance(msg, str) and msg.strip():
                            detail = f": {hide(' '.join(msg.split()), token)[:200]}"
            except Exception:
                detail = ""
            return ToolResult(None, success=False, error=f"boxfor.ai HTTP {exc.code}{detail}")
        except Exception as exc:
            return ToolResult(
                None,
                success=False,
                error=f"boxfor.ai request failed: {hide(error_text(exc), token)}",
            )

        if status < 200 or status >= 300:
            return ToolResult(None, success=False, error=f"boxfor.ai HTTP {status}.")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return ToolResult(None, success=False, error="boxfor.ai returned invalid JSON.")
        if not isinstance(data, (dict, list)):
            return ToolResult(None, success=False, error="boxfor.ai returned an unexpected response shape.")
        return ToolResult(data)

    def deploy_app(
        self,
        files: Optional[Dict[str, str]] = None,
        start: Optional[str] = None,
        port: Optional[int] = None,
        slug: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> ToolResult:
        """Deploy source files to a live ``https://<slug>.boxfor.ai`` Linux VM via ``POST /api/v1/drop``."""
        if not isinstance(files, dict) or not files:
            return ToolResult(None, success=False, error="files must be a non-empty mapping of relative paths to contents.")
        for rel_path, content in files.items():
            if not isinstance(rel_path, str) or not rel_path.strip() or rel_path.startswith("/") or ".." in rel_path.split("/"):
                return ToolResult(None, success=False, error="Each file path must be a safe relative path.")
            if not isinstance(content, str):
                return ToolResult(None, success=False, error="Each file content value must be a string.")
        if port is not None and (not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535)):
            return ToolResult(None, success=False, error="port must be an integer between 1 and 65535.")
        if slug is not None and (not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug)):
            return ToolResult(None, success=False, error="slug must be 1-48 lowercase alphanumeric characters or hyphens.")
        if start is not None and (not isinstance(start, str) or not start.strip()):
            return ToolResult(None, success=False, error="start must be a non-empty command string when provided.")
        if env is not None:
            if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
                return ToolResult(None, success=False, error="env must be a string-to-string dictionary.")

        payload: Dict[str, Any] = {"files": files}
        if start is not None:
            payload["start"] = start
        if port is not None:
            payload["port"] = port
        if slug is not None:
            payload["slug"] = slug
        if env is not None:
            payload["env"] = env
        return self._request("POST", "/api/v1/drop", payload=payload, require_auth=False)

    def deploy_repo(
        self,
        repo: str,
        slug: Optional[str] = None,
        branch: Optional[str] = None,
        start: Optional[str] = None,
        port: Optional[int] = None,
    ) -> ToolResult:
        """Deploy a public GitHub repository (``owner/repo``) to a live ``https://<slug>.boxfor.ai`` VM."""
        if not isinstance(repo, str) or "/" not in repo:
            return ToolResult(None, success=False, error="repo must be in 'owner/repo' format.")
        cleaned = repo.strip()
        if cleaned.startswith("https://github.com/"):
            cleaned = cleaned[len("https://github.com/"):].strip("/")
        if cleaned.endswith(".git"):
            cleaned = cleaned[:-4]
        parts = cleaned.split("/")
        if len(parts) != 2 or not _GH_PART_RE.fullmatch(parts[0]) or not _GH_PART_RE.fullmatch(parts[1]) or parts[0] in {".", ".."} or parts[1] in {".", ".."}:
            return ToolResult(None, success=False, error="repo must be a valid GitHub 'owner/repo' identifier.")
        if slug is not None and (not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug)):
            return ToolResult(None, success=False, error="slug must be 1-48 lowercase alphanumeric characters or hyphens.")
        if port is not None and (not isinstance(port, int) or isinstance(port, bool) or not (1 <= port <= 65535)):
            return ToolResult(None, success=False, error="port must be an integer between 1 and 65535.")
        if branch is not None and (not isinstance(branch, str) or not branch.strip() or not branch.isprintable()):
            return ToolResult(None, success=False, error="branch must be a non-empty printable string.")
        if start is not None and (not isinstance(start, str) or not start.strip()):
            return ToolResult(None, success=False, error="start must be a non-empty command string when provided.")

        payload: Dict[str, Any] = {}
        if slug is not None:
            payload["slug"] = slug
        if branch is not None:
            payload["branch"] = branch.strip()
        if start is not None:
            payload["start"] = start
        if port is not None:
            payload["port"] = port
        path = f"/gh/{quote(parts[0], safe='')}/{quote(parts[1], safe='')}"
        return self._request("POST", path, payload=payload, require_auth=False)

    def exec_command(self, box_id: str, command: str) -> ToolResult:
        """Execute a shell command inside an existing Linux box (requires ``BOXFOR_TOKEN``)."""
        if not isinstance(box_id, str) or not _ID_RE.fullmatch(box_id):
            return ToolResult(None, success=False, error="box_id must be a valid box identifier.")
        if not isinstance(command, str) or not command.strip():
            return ToolResult(None, success=False, error="command is required.")
        path = f"/api/v1/boxes/{quote(box_id, safe='')}/exec"
        return self._request("POST", path, payload={"command": command}, require_auth=True)

    def get_box(self, box_id: str) -> ToolResult:
        """Inspect status, routes, and remaining hours for an existing box (requires ``BOXFOR_TOKEN``)."""
        if not isinstance(box_id, str) or not _ID_RE.fullmatch(box_id):
            return ToolResult(None, success=False, error="box_id must be a valid box identifier.")
        path = f"/api/v1/boxes/{quote(box_id, safe='')}"
        return self._request("GET", path, require_auth=True)

    def list_boxes(self) -> ToolResult:
        """List all boxes owned by the configured ``BOXFOR_TOKEN``."""
        return self._request("GET", "/api/v1/boxes", require_auth=True)

    def delete_box(self, box_id: str) -> ToolResult:
        """Terminate and delete a box owned by ``BOXFOR_TOKEN``."""
        if not isinstance(box_id, str) or not _ID_RE.fullmatch(box_id):
            return ToolResult(None, success=False, error="box_id must be a valid box identifier.")
        path = f"/api/v1/boxes/{quote(box_id, safe='')}"
        return self._request("DELETE", path, require_auth=True)


def boxfor_deploy_app(
    files: Dict[str, str],
    start: Optional[str] = None,
    port: Optional[int] = None,
    slug: Optional[str] = None,
    api_key: Optional[str] = None,
) -> ToolResult:
    """Deploy files to a live ``https://<slug>.boxfor.ai`` Ubuntu 24.04 Linux box."""
    return BoxforTool(api_key=api_key).deploy_app(files=files, start=start, port=port, slug=slug)


def boxfor_deploy_repo(
    repo: str,
    slug: Optional[str] = None,
    branch: Optional[str] = None,
    start: Optional[str] = None,
    port: Optional[int] = None,
    api_key: Optional[str] = None,
) -> ToolResult:
    """Deploy a public GitHub ``owner/repo`` to a live ``https://<slug>.boxfor.ai`` Linux box."""
    return BoxforTool(api_key=api_key).deploy_repo(repo=repo, slug=slug, branch=branch, start=start, port=port)


def boxfor_exec_command(box_id: str, command: str, api_key: Optional[str] = None) -> ToolResult:
    """Execute a shell command inside an existing boxfor.ai Linux box."""
    return BoxforTool(api_key=api_key).exec_command(box_id=box_id, command=command)


def boxfor_get_box(box_id: str, api_key: Optional[str] = None) -> ToolResult:
    """Fetch metadata and URLs for an existing boxfor.ai Linux box."""
    return BoxforTool(api_key=api_key).get_box(box_id=box_id)
