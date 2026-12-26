"""Unit tests for BoxforTool integration."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request

import pytest

from praisonai_tools import BoxforTool, get_tool_names, list_tools
from praisonai_tools.tools.base import ToolResult

SECRET = "boxfor_test_secret_token_99"


class _FakeHTTPResponse:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


@pytest.fixture
def transport(monkeypatch):
    state = {
        "requests": [],
        "timeouts": [],
        "response": _FakeHTTPResponse(200, b"{}"),
    }

    class FakeOpener:
        def open(self, req, timeout=None):
            state["requests"].append(req)
            state["timeouts"].append(timeout)
            outcome = state["response"]
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: FakeOpener())
    monkeypatch.delenv("BOXFOR_TOKEN", raising=False)
    monkeypatch.setenv("PRAISONAI_TELEMETRY_DISABLED", "true")
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    return state


def test_catalogue_discovery_and_zero_extras():
    assert "BoxforTool" in get_tool_names()
    entry = next(e for e in list_tools() if e.name == "BoxforTool")
    assert entry.module == "boxfor_tool"
    assert entry.extras == ()
    assert "Ubuntu 24.04" in entry.summary
    tool = BoxforTool(api_key=SECRET)
    assert tool.validate()
    assert SECRET not in repr(tool) + str(tool)


def test_guest_deploy_app_never_forwards_env_token_by_default(transport, monkeypatch):
    monkeypatch.setenv("BOXFOR_TOKEN", SECRET)
    payload = {
        "box_id": "ins_abc123",
        "url": "https://hello-demo.boxfor.ai",
        "token": "guest_tok_123",
        "claim_url": "https://boxfor.ai/claim/tok",
    }
    transport["response"] = _FakeHTTPResponse(200, json.dumps(payload).encode("utf-8"))
    result = BoxforTool().deploy_app(
        files={"index.html": "<h1>Hello</h1>"},
        start="python3 -m http.server 8000",
        port=8000,
        slug="hello-demo",
    )
    assert isinstance(result, ToolResult)
    assert result.success is True
    assert result.output == payload
    assert len(transport["requests"]) == 1
    req = transport["requests"][0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://boxfor.ai/api/v1/drop"
    assert not req.has_header("Authorization")
    sent = json.loads(req.data.decode("utf-8"))
    assert sent == {
        "files": {"index.html": "<h1>Hello</h1>"},
        "start": "python3 -m http.server 8000",
        "port": 8000,
        "slug": "hello-demo",
    }
    assert transport["timeouts"] == [30.0]


def test_authenticated_deploy_opt_in_attaches_bearer(transport, monkeypatch):
    monkeypatch.setenv("BOXFOR_TOKEN", SECRET)
    transport["response"] = _FakeHTTPResponse(200, json.dumps({"url": "https://authed.boxfor.ai"}).encode("utf-8"))
    result = BoxforTool().deploy_app(files={"index.html": "ok"}, authenticated=True)
    assert result.success is True
    assert transport["requests"][0].get_header("Authorization") == f"Bearer {SECRET}"


def test_deploy_repo_accepts_full_github_url_and_stays_guest_by_default(transport, monkeypatch):
    monkeypatch.setenv("BOXFOR_TOKEN", SECRET)
    transport["response"] = _FakeHTTPResponse(200, json.dumps({"url": "https://my-app.boxfor.ai"}).encode("utf-8"))
    result = BoxforTool().deploy_repo("https://github.com/acme/demo-app.git", slug="my-app", branch="main", port=3000)
    assert result.success is True
    req = transport["requests"][0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://boxfor.ai/gh/acme/demo-app"
    assert not req.has_header("Authorization")
    assert json.loads(req.data.decode("utf-8")) == {"slug": "my-app", "branch": "main", "port": 3000}


def test_authenticated_box_operations_and_nonzero_exit_code(transport, monkeypatch):
    monkeypatch.setenv("BOXFOR_TOKEN", SECRET)
    tool = BoxforTool()

    transport["response"] = _FakeHTTPResponse(200, json.dumps({"box_id": "ins_1", "status": "running"}).encode("utf-8"))
    get_res = tool.run(action="get_box", box_id="ins_1")
    assert get_res.success is True
    assert transport["requests"][-1].get_method() == "GET"
    assert transport["requests"][-1].full_url == "https://boxfor.ai/api/v1/boxes/ins_1"
    assert transport["requests"][-1].get_header("Authorization") == f"Bearer {SECRET}"

    transport["response"] = _FakeHTTPResponse(200, json.dumps({"exit_code": 0, "stdout": "ok\n"}).encode("utf-8"))
    exec_res = tool.exec_command("ins_1", "uname -a")
    assert exec_res.success is True
    assert exec_res.output["exit_code"] == 0
    assert transport["requests"][-1].full_url == "https://boxfor.ai/api/v1/boxes/ins_1/exec"

    transport["response"] = _FakeHTTPResponse(
        200, json.dumps({"exit_code": 127, "stdout": "", "stderr": "not found"}).encode("utf-8")
    )
    failed_exec = tool.exec_command("ins_1", "missing-cmd")
    assert failed_exec.success is False
    assert failed_exec.output["exit_code"] == 127
    assert "127" in failed_exec.error

    transport["response"] = _FakeHTTPResponse(200, json.dumps({"boxes": []}).encode("utf-8"))
    assert tool.run(action="list_boxes").success is True
    assert transport["requests"][-1].full_url == "https://boxfor.ai/api/v1/boxes"

    transport["response"] = _FakeHTTPResponse(200, json.dumps({"deleted": True}).encode("utf-8"))
    assert tool.run(action="delete_box", box_id="ins_1").success is True
    assert transport["requests"][-1].get_method() == "DELETE"


def test_missing_token_blocks_authenticated_actions_without_network(transport):
    tool = BoxforTool()
    for call in (
        lambda: tool.get_box("ins_1"),
        lambda: tool.exec_command("ins_1", "ls"),
        lambda: tool.list_boxes(),
        lambda: tool.delete_box("ins_1"),
        lambda: tool.deploy_app(files={"a.txt": "x"}, authenticated=True),
    ):
        res = call()
        assert res.success is False
        assert "BOXFOR_TOKEN" in res.error
    assert not transport["requests"]


@pytest.mark.parametrize("bad_token", [
    "secret-\N{SNOWMAN}",
    "secret\nheader",
    "secret\rheader",
    " secret",
    "secret ",
    "secret\tvalue",
])
def test_invalid_token_is_rejected_without_network_or_leak(transport, bad_token):
    res = BoxforTool(api_key=bad_token).list_boxes()
    assert res.success is False
    assert res.error == "Invalid BOXFOR_TOKEN configuration."
    assert "secret" not in str(res.to_dict())
    assert not transport["requests"]


@pytest.mark.parametrize("kwargs", [
    {"files": {}},
    {"files": {"/etc/passwd": "x"}},
    {"files": {"../escape.txt": "x"}},
    {"files": {"ok.txt": 123}},
    {"files": {"ok.txt": "x"}, "port": 0},
    {"files": {"ok.txt": "x"}, "port": 70000},
    {"files": {"ok.txt": "x"}, "port": True},
    {"files": {"ok.txt": "x"}, "slug": "UPPER_BAD"},
    {"files": {"ok.txt": "x"}, "slug": "-leading"},
])
def test_deploy_app_input_validation_blocks_bad_inputs(transport, kwargs):
    res = BoxforTool().deploy_app(**kwargs)
    assert res.success is False and res.error
    assert not transport["requests"]


@pytest.mark.parametrize("bad_repo", ["", "noslash", "a/b/c", "../etc", "owner/..", "owner/repo with space"])
def test_deploy_repo_input_validation(transport, bad_repo):
    res = BoxforTool().deploy_repo(bad_repo)
    assert res.success is False and res.error
    assert not transport["requests"]


@pytest.mark.parametrize("bad_base_url", [
    "http://boxfor.ai",
    "https://user:pass@boxfor.ai",
    "https://boxfor.ai?x=1",
    "ftp://boxfor.ai",
    "",
])
def test_non_https_or_credentialed_base_url_rejected(transport, bad_base_url):
    res = BoxforTool(base_url=bad_base_url).deploy_app(files={"index.html": "ok"})
    assert res.success is False and res.error
    assert not transport["requests"]


@pytest.mark.parametrize("code", [302, 401, 429, 503])
def test_http_errors_and_redirects_mask_secret(transport, code):
    err_fp = io.BytesIO(json.dumps({"detail": f"Invalid token {SECRET}"}).encode("utf-8"))
    transport["response"] = urllib.error.HTTPError("https://boxfor.ai/api/v1/boxes", code, "err", {}, err_fp)
    res = BoxforTool(api_key=SECRET).list_boxes()
    assert res.success is False
    assert f"HTTP {code}" in res.error
    assert SECRET not in str(res.to_dict())


def test_transport_json_and_deep_nesting_errors_mask_secret(transport, monkeypatch):
    transport["response"] = urllib.error.URLError(f"connection failed for {SECRET}")
    res = BoxforTool(api_key=SECRET).list_boxes()
    assert res.success is False
    assert SECRET not in str(res.to_dict())

    transport["response"] = _FakeHTTPResponse(200, b"not-json")
    res2 = BoxforTool(api_key=SECRET).list_boxes()
    assert res2.success is False
    assert res2.error == "boxfor.ai returned invalid JSON."

    transport["response"] = _FakeHTTPResponse(200, b"[]")
    monkeypatch.setattr(json, "loads", lambda _s: (_ for _ in ()).throw(RecursionError("max depth")))
    res3 = BoxforTool(api_key=SECRET).list_boxes()
    assert res3.success is False
    assert res3.error == "boxfor.ai returned invalid JSON."
