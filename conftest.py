"""Applies to every test of the repository."""

import os

# Unless live tests were asked for, no test may reach a paid service or a real
# account by accident, so the keys leave the environment before the tests load.
_SECRETS = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_WEBHOOK_URL")


def pytest_configure(config):
    expression = config.option.markexpr or ""
    if "live" in expression.replace("not live", ""):
        return
    # A -m on the command line replaces the one in pyproject.toml.
    config.option.markexpr = f"({expression}) and not live" if expression else "not live"
    os.environ["LITELLM_MODE"] = "PRODUCTION"  # litellm loads no .env file then
    for name in list(os.environ):
        if name.endswith(_SECRETS):
            del os.environ[name]
