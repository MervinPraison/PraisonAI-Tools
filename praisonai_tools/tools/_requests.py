"""``requests`` with a time limit, for the tools that publish to social networks and send mail.

``requests`` waits without end unless it is given a timeout. Use this module in its place:

    from praisonai_tools.tools import _requests as requests
"""

import functools
import inspect
import io
import logging

import requests

from praisonai_tools.tools._http import error_text

logger = logging.getLogger(__name__)

# Seconds. Some services fetch the picture that a post links to before they answer.
REQUEST_TIMEOUT = 60
# While requests sends a file, the limit for connecting counts too, so uploads need one large number
# and not a pair such as (10, 300).
UPLOAD_TIMEOUT = 300

NO_ANSWER = (
    "The service could not be reached or did not answer in time. "
    "A request to publish, change or delete something may still have been carried out: "
    "check the account before you try again."
)


def _limited(call, *args, upload=False, **kwargs):
    kwargs.setdefault("timeout", UPLOAD_TIMEOUT if upload else REQUEST_TIMEOUT)
    return call(*args, **kwargs)


def _in_parts(body):
    """A file object is sent in parts, and the limit counts for each. It would count for the whole of ``bytes``."""
    return io.BytesIO(body) if isinstance(body, bytes) and body else body


def get(url, **kwargs):
    return _limited(requests.get, url, **kwargs)


def post(url, **kwargs):
    if not kwargs.get("files"):
        return _limited(requests.post, url, **kwargs)
    form = requests.Request("POST", url, data=kwargs.pop("data", None), files=kwargs.pop("files")).prepare()
    headers = {**(kwargs.pop("headers", None) or {}), "Content-Type": form.headers["Content-Type"]}
    return _limited(requests.post, url, upload=True, data=_in_parts(form.body), headers=headers, **kwargs)


def put(url, **kwargs):
    kwargs["data"] = _in_parts(kwargs.get("data"))
    return _limited(requests.put, url, upload=True, **kwargs)


def delete(url, **kwargs):
    return _limited(requests.delete, url, **kwargs)


def request(method, url, **kwargs):
    return _limited(requests.request, method, url, **kwargs)


def no_answer_as_error(function):
    """Return ``{"error": NO_ANSWER}`` when the service cannot be reached or does not answer in time.

    The log names the cause. On a class it applies to each public method.
    """
    if inspect.isclass(function):
        for name, method in list(vars(function).items()):
            if inspect.isfunction(method) and not name.startswith("_"):
                setattr(function, name, no_answer_as_error(method))
        return function

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            logger.warning("%s got no answer: %s", function.__name__, error_text(exc))
            return {"error": NO_ANSWER}

    # As in ``_http``: an agent must find the tool, and its approval_actions, through the bound method
    wrapper.__signature__ = inspect.signature(function)
    del wrapper.__wrapped__
    return wrapper
