"""Read one previously approved Primitive run without exposing job controls."""

import http.client
import json
import math
import re
from typing import Sequence

from praisonai_tools.tools.base import BaseTool

__all__ = ["PrimitiveRunTool"]


class PrimitiveRunTool(BaseTool):
    """Bind to a saved receipt after the application authorizes its owner.

    Use a project key with only the read scope. Without result_fields the
    tool returns status alone. Only selected top-level numbers can be shared.
    """

    name = "primitive_run_status"
    description = (
        "Check the saved Primitive run once and return its status and any approved final numbers."
    )
    restart_safe = True

    def __init__(
        self,
        *,
        api_key: str,
        project_id: str,
        run_id: str,
        version_id: str,
        result_fields: Sequence[str] = (),
    ):
        super().__init__()
        for prefix, value in (("prj", project_id), ("run", run_id), ("ver", version_id)):
            if not isinstance(value, str) or not re.fullmatch(prefix + r"_[0-9a-f]{32}", value):
                raise ValueError("Invalid Primitive receipt")
        if not isinstance(api_key, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{16,256}", api_key):
            raise ValueError("Provide a Primitive read key")
        if (
            isinstance(result_fields, str)
            or not isinstance(result_fields, Sequence)
            or not all(isinstance(f, str) and f for f in result_fields)
        ):
            raise ValueError("Provide a sequence of field names")
        self._key = api_key
        self._project_id = project_id
        self._run_id = run_id
        self._version_id = version_id
        self._fields = tuple(result_fields)

    def _get(self, path: str) -> dict:
        connection = http.client.HTTPSConnection("primitivesystems.dev", timeout=10)
        try:
            connection.request("GET", "/v1/" + path, headers={"Authorization": "Bearer " + self._key})
            response = connection.getresponse()
            if response.status != 200:
                raise RuntimeError(f"Primitive read failed (HTTP {response.status})")
            limit = 2 * 1024 * 1024
            body = response.read(limit + 1)
            if len(body) > limit:
                raise ValueError
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise RuntimeError("Could not read Primitive response") from None
        finally:
            connection.close()

    def run(self) -> dict:
        """Read status once. Never submit, cancel or poll in a loop."""
        me = self._get("me")
        if me.get("projectId") != self._project_id or me.get("scopes") != ["read"]:
            raise ValueError("Expected a read-only key for the saved project")
        run = self._get("runs/" + self._run_id)
        if run.get("id") != self._run_id or run.get("versionId") != self._version_id:
            raise ValueError("Primitive run does not match the saved receipt")
        status = run.get("status")
        if status in (
            "queued",
            "starting",
            "running",
            "retry_wait",
            "cancel_requested",
            "cancelled",
            "failed",
            "timed_out",
        ):
            return {"status": status}
        finished = run.get("finishedAt")
        if status != "succeeded" or not isinstance(finished, str) or not finished.strip():
            raise ValueError("Unexpected Primitive run state")
        if not self._fields:
            return {"status": status}
        output = run.get("output")
        selected = {}
        for field in self._fields:
            value = output.get(field) if isinstance(output, dict) else None
            if type(value) is not int and not (isinstance(value, float) and math.isfinite(value)):
                raise ValueError("Missing or non-numeric Primitive result field")
            selected[field] = value
        return {"status": status, "output": selected}
