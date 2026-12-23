"""Exercise the actual read path with synthetic responses and no network."""

import json
import runpy
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest

from praisonai_tools import PrimitiveRunTool, get_tool_names

RECEIPT = dict(
    api_key="offline-placeholder",
    run_id="run_" + "a" * 32,
    project_id="prj_" + "b" * 32,
    version_id="ver_" + "c" * 32,
)
ME = {"projectId": RECEIPT["project_id"], "scopes": ["read"]}
RUN = {
    "id": RECEIPT["run_id"],
    "versionId": RECEIPT["version_id"],
    "status": "succeeded",
    "finishedAt": "2026-01-02T00:00:00Z",
    "output": {"trials": 100000, "stockouts": 49415, "note": "private"},
}


def response(data):
    reply = Mock(status=200)
    reply.read.return_value = json.dumps(data).encode()
    return reply


@pytest.fixture
def transport():
    with patch("http.client.HTTPSConnection") as connection:
        yield connection


def test_discovery_and_read_once(transport):
    assert "PrimitiveRunTool" in get_tool_names()
    tool = PrimitiveRunTool(**RECEIPT, result_fields=["stockouts"])
    assert tool.restart_safe
    assert tool.get_schema()["function"]["parameters"]["properties"] == {}
    client = transport.return_value
    client.getresponse.side_effect = [response(ME), response(RUN)]
    result = tool.safe_run()
    assert result.success
    assert result.output == {"status": "succeeded", "output": {"stockouts": 49415}}
    assert transport.call_args_list == [call("primitivesystems.dev", timeout=10)] * 2
    headers = {"Authorization": "Bearer " + RECEIPT["api_key"]}
    assert client.request.call_args_list == [
        call("GET", "/v1/me", headers=headers),
        call("GET", "/v1/runs/" + RUN["id"], headers=headers),
    ]
    assert client.close.call_count == 2


@pytest.mark.parametrize("change", [{"projectId": "prj_" + "0" * 32}, {"scopes": ["read", "run"]}])
def test_rejects_wrong_project_or_scope_before_run_read(transport, change):
    client = transport.return_value
    client.getresponse.return_value = response(ME | change)
    with pytest.raises(ValueError, match="read-only"):
        PrimitiveRunTool(**RECEIPT).run()
    assert client.request.call_count == 1


@pytest.mark.parametrize(
    "status",
    [
        "queued",
        "starting",
        "running",
        "retry_wait",
        "cancel_requested",
        "failed",
        "cancelled",
        "timed_out",
    ],
)
def test_only_success_can_return_fields(transport, status):
    transport.return_value.getresponse.side_effect = [response(ME), response(RUN | {"status": status})]
    assert PrimitiveRunTool(**RECEIPT, result_fields=["trials"]).run() == {"status": status}


@pytest.mark.parametrize(
    "change",
    [
        {"id": "run_" + "0" * 32},
        {"versionId": "ver_" + "0" * 32},
        {"finishedAt": None},
        {"status": "unknown"},
        {"output": {}},
        {"output": {"trials": True}},
        {"output": {"trials": ["private"]}},
    ],
)
def test_rejects_mismatch_or_incomplete_result(transport, change):
    transport.return_value.getresponse.side_effect = [response(ME), response(RUN | change)]
    result = PrimitiveRunTool(**RECEIPT, result_fields=["trials"]).safe_run()
    assert not result.success and result.output is None and "private" not in result.error


def test_default_returns_only_status(transport):
    transport.return_value.getresponse.side_effect = [response(ME), response(RUN)]
    assert PrimitiveRunTool(**RECEIPT).run() == {"status": "succeeded"}


def test_read_failure_does_not_surface_response_body(transport):
    reply = response({"error": "private"})
    reply.status = 403
    transport.return_value.getresponse.return_value = reply
    result = PrimitiveRunTool(**RECEIPT).safe_run()
    assert not result.success and result.error == "Primitive read failed (HTTP 403)"
    reply.read.assert_not_called()


def test_malformed_read_does_not_expose_content(transport):
    reply = Mock(status=200)
    reply.read.return_value = b"private"
    transport.return_value.getresponse.return_value = reply
    result = PrimitiveRunTool(**RECEIPT).safe_run()
    assert not result.success and result.error == "Could not read Primitive response"


def test_offline_handoff(tmp_path, transport):
    example = Path(__file__).resolve().parents[3] / "examples" / "primitive_run_example.py"
    demo = runpy.run_path(str(example))["demo"]

    folder = tmp_path / "forecast"
    demo("approve-local", folder, "shop")
    with pytest.raises(FileExistsError):
        demo("approve-local", folder, "shop")
    assert demo("check", folder, "shop") == {"status": "queued"}
    demo("work", folder, "shop")
    with pytest.raises(FileExistsError):
        demo("work", folder, "shop")
    with pytest.raises(PermissionError):
        demo("check", folder, "another-shop")
    assert demo("check", folder, "shop") == {
        "status": "succeeded",
        "output": {"trials": 100000, "stockouts": 49415, "shortfall": 1319085},
    }
    transport.assert_not_called()


def test_interrupted_write_can_be_retried(tmp_path, transport):
    example = Path(__file__).resolve().parents[3] / "examples" / "primitive_run_example.py"
    demo = runpy.run_path(str(example))["demo"]
    folder = tmp_path / "forecast"
    demo("approve-local", folder, "shop")

    def interrupt(run, file):
        file.write("{")
        file.flush()
        assert demo("check", folder, "shop") == {"status": "queued"}
        raise OSError("Interrupted")

    with patch.object(json, "dump", side_effect=interrupt), pytest.raises(OSError, match="Interrupted"):
        demo("work", folder, "shop")
    assert not (folder / "result.json").exists()
    demo("work", folder, "shop")
    assert demo("check", folder, "shop")["status"] == "succeeded"
    transport.assert_not_called()
