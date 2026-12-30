"""Check a tool's run(): the model sees every action and argument, and each argument arrives.

A case is one line for each action: "action -> method(argument, parameter=argument)".
"""

import inspect
import re

from praisonai_tools import tools


def _parse(line):
    action, method, arguments = re.fullmatch(r"(\w+) -> (\w+)\((.*)\)", line).groups()
    pairs = [part.split("=") for part in arguments.split(", ") if part]
    return action, method, {pair[0]: pair[-1] for pair in pairs}


def _record(monkeypatch, tool, method, calls):
    signature = inspect.signature(getattr(tool, method))

    def recorder(*args, **kwargs):
        arguments = dict(signature.bind(*args, **kwargs).arguments)
        for name, parameter in signature.parameters.items():
            if parameter.kind is parameter.VAR_KEYWORD:
                arguments.update(arguments.pop(name, {}))
        calls.append(arguments)
        return {}

    recorder.__signature__ = signature
    monkeypatch.setattr(tool, method, recorder)
    return signature.parameters


def check_tool(monkeypatch, class_name, lines):
    tool = getattr(tools, class_name)()
    monkeypatch.setattr(tool, "api_key", "key", raising=False)
    cases = [_parse(line) for line in lines]
    names = {name for _, _, arguments in cases for name in arguments.values()}

    properties = tool.get_schema()["function"]["parameters"]["properties"]
    assert set(properties["action"]["enum"]) == {action for action, _, _ in cases}
    assert set(properties) == names | {"action"}
    assert all(schema.get("description") for schema in properties.values())

    for action, method, arguments in cases:
        calls = []
        parameters = _record(monkeypatch, tool, method, calls)
        # Every argument at once: those of other actions must be left out.
        tool.run(action=action, **{name: f"<{name}>" for name in names})
        assert calls == [{key: f"<{name}>" for key, name in arguments.items()}], (class_name, action)

        # No argument: None must not replace a default of the method.
        calls.clear()
        try:
            tool.run(action=action)
        except TypeError as error:
            assert "missing a required argument" in str(error)
        for call in calls:
            for key, value in call.items():
                default = parameters[key].default if key in parameters else None
                assert value is not None or default in (None, inspect.Parameter.empty), (class_name, action, key)
