"""Applies to every test of the repository."""

import os

# Unless live tests were asked for, no test may reach a paid service or a real
# account by accident, so the keys leave the environment before the tests load.
_SECRETS = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")


def pytest_configure(config):
    expression = config.option.markexpr or ""
    if "live" in expression.replace("not live", ""):
        return
    for name in list(os.environ):
        if name.endswith(_SECRETS):
            del os.environ[name]
