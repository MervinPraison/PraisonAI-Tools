"""Shared by the tools whose ``run()`` hands its arguments on to one method per action."""

import inspect
from typing import Any, Callable, Dict, TypeVar

_APPROVAL_LEVELS = frozenset({"low", "medium", "high", "critical"})

_F = TypeVar("_F", bound=Callable[..., Any])


def given(**arguments: Any) -> Dict[str, Any]:
    """The arguments that were given. Without a value (None), the default of the method applies."""
    return {name: value for name, value in arguments.items() if value is not None}


def accepted(method: Callable, **arguments: Any) -> Dict[str, Any]:
    """The arguments that were given and that ``method`` takes."""
    parameters = inspect.signature(method).parameters
    return {name: value for name, value in given(**arguments).items() if name in parameters}


def approval_action(level: str) -> Callable[[_F], _F]:
    """Declare the approval level for a module-level tool function.

    Attaches ``approval_actions = {None: level}`` directly to the callable without
    wrapping it, so its signature and metadata remain unchanged.
    """
    if level not in _APPROVAL_LEVELS:
        raise ValueError(
            f"Unknown approval level {level!r}; expected one of {sorted(_APPROVAL_LEVELS)}"
        )

    def decorator(fn: _F) -> _F:
        fn.approval_actions = {None: level}  # type: ignore[attr-defined]
        return fn

    return decorator
