"""An agent asks before it runs the shell, Python and Docker tools."""

import asyncio
import io
from unittest.mock import MagicMock

import pytest
from praisonaiagents import Agent
from praisonaiagents.approval import ApprovalDecision

from praisonai_tools import DockerTool, FileTool, LocalFileSystemTool, PythonTool, ShellTool
from praisonai_tools import python_execute, run_docker_container, shell_execute


class Person:
    """An approval backend that notes each question and gives one answer."""

    def __init__(self, approved):
        self.approved, self.asked = approved, []

    def request_approval_sync(self, request):
        self.asked.append(request.tool_name)
        return ApprovalDecision(approved=self.approved, reason="test")

    async def request_approval(self, request):
        return self.request_approval_sync(request)


def _call(tool, name, arguments, person, asynchronous):
    agent = Agent(name="a", instructions="x", tools=[tool], approval=person)
    if asynchronous:
        return str(asyncio.run(agent.execute_tool_async(name, arguments)))
    return str(agent.execute_tool(name, arguments))


def _docker():
    tool = DockerTool()
    tool._client = MagicMock()
    tool._client.containers.get.return_value.exec_run.return_value = (0, b"RAN")
    return tool


CALLS = [
    (ShellTool, "shell", {"command": "echo RAN"}),
    (PythonTool, "python", {"code": "print('RAN')"}),
    (_docker, "docker", {"action": "exec_command", "container_id": "c", "command": "x"}),
    (lambda: shell_execute, "shell_execute", {"command": "echo RAN"}),
    (lambda: python_execute, "python_execute", {"code": "print('RAN')"}),
]


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("make, name, arguments", CALLS, ids=[call[1] for call in CALLS])
def test_tool_runs_only_after_an_approval(make, name, arguments, asynchronous):
    no, yes = Person(False), Person(True)
    assert "denied" in _call(make(), name, arguments, no, asynchronous)
    assert "RAN" in _call(make(), name, arguments, yes, asynchronous)
    assert no.asked == yes.asked == [name]


def test_docker_function_asks():
    person = Person(False)
    assert "denied" in _call(run_docker_container, "run_docker_container", {"image": "x"}, person, False)
    assert person.asked == ["run_docker_container"]


@pytest.mark.parametrize("make, name", [(FileTool, "file"), (LocalFileSystemTool, "local_filesystem")])
def test_looking_at_files_does_not_ask(tmp_path, make, name):
    person = Person(False)
    assert "'exists': True" in _call(make(), name, {"action": "exists", "path": str(tmp_path)}, person, False)
    assert person.asked == []


@pytest.mark.parametrize("setting, runs", [("none", False), ("variable", True), ("agent", True)])
def test_a_script_without_a_person_sets_one_of_two_things(monkeypatch, setting, runs):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    monkeypatch.delenv("PRAISONAI_AUTO_APPROVE", raising=False)
    if setting == "variable":
        monkeypatch.setenv("PRAISONAI_AUTO_APPROVE", "true")
    agent = Agent(name="a", instructions="x", tools=[ShellTool()], **({"approval": True} if setting == "agent" else {}))
    assert ("RAN" in str(agent.execute_tool("shell", {"command": "echo RAN"}))) is runs


def test_a_direct_call_does_not_ask():
    assert ShellTool().run(command="echo RAN")["stdout"] == "RAN\n"
    assert python_execute("print('RAN')")["stdout"] == "RAN\n"
