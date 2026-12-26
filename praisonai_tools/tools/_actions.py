"""Shared by the tools whose ``run()`` hands its arguments on to one method per action."""

import inspect
from typing import Any, Callable, Dict


def given(**arguments: Any) -> Dict[str, Any]:
    """The arguments that were given. Without a value (None), the default of the method applies."""
    return {name: value for name, value in arguments.items() if value is not None}


def accepted(method: Callable, **arguments: Any) -> Dict[str, Any]:
    """The arguments that were given and that ``method`` takes."""
    parameters = inspect.signature(method).parameters
    return {name: value for name, value in given(**arguments).items() if name in parameters}
