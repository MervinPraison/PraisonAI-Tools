"""Every tool with an ``action`` tells the model its actions and explains each argument."""

import inspect
import os

import pytest

from praisonai_tools import tools
from praisonai_tools.tools._discovery import build_manifest
from praisonai_tools.tools.base import BaseTool

# These still show ``action`` as free text. Take a tool out when its run() has a list of actions.
NOT_YET = {
    "CrowPayTool",
    "DockerTool",
    "FileTool",
    "JoyTrustTool",
    "LocalFileSystemTool",
    "NightmarketTool",
    "PythonTool",
    "ShellTool",
    "WeaviateTool",
    "WebToolsTool",
}


def _tools_with_an_action():
    for name in sorted(build_manifest(os.path.dirname(tools.__file__))[0]):
        try:
            tool = getattr(tools, name)
        except ImportError:  # needs a package that is not installed
            continue
        if (
            inspect.isclass(tool)
            and issubclass(tool, BaseTool)
            and name not in NOT_YET
            and "action" in inspect.signature(tool.run).parameters
        ):
            yield name


@pytest.mark.parametrize("name", list(_tools_with_an_action()))
def test_the_model_sees_the_actions_and_arguments(name):
    parameters = getattr(tools, name)().get_schema()["function"]["parameters"]["properties"]
    assert parameters["action"].get("enum"), f"declare action as Literal[...] in {name}.run"
    unexplained = [key for key, schema in parameters.items() if not schema.get("description")]
    assert not unexplained, f"add these to the Args section of {name}.run: {unexplained}"
