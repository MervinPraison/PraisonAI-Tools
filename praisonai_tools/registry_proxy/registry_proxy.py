"""Tool-registry proxy connector implementation.

Three agent-callable functions over a registry's plain-HTTP surface:

- ``registry_search(query)``     free capability search over the catalogue
- ``registry_describe(tool_id)`` free read: params, price-per-call, example
- ``registry_call(tool_id, ...)``paid invoke through the proxy; the registry
  injects the upstream vendor credential server-side.

Design notes:
- ``httpx`` is lazy-imported so the connector adds zero import-time overhead and
  no hard dependency when unconfigured.
- The connector is disabled unless ``TOOL_PROXY_URL`` is set.
- Errors (auth / insufficient balance / upstream 4xx / timeout) are returned as
  ``{"error": ...}`` tool results, never raised as exceptions.
- ``registry_call`` supports optional per-call and per-session spend guards; the
  price is read from ``registry_describe`` and the call is denied + reported when
  a configured budget would be exceeded.
"""

import os
import math
import logging
from typing import Any, Dict, Optional
from urllib.parse import quote

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools.decorator import tool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)

_INSTALL_HINT = "httpx not installed. Install with: pip install 'praisonai-tools[registry-proxy]'"

# Cumulative spend is tracked per (proxy_url, token) so that ``max_session_spend``
# persists across the short-lived connector instances created by the decorated
# functions, without mixing budgets across distinct accounts/endpoints.
_SESSION_SPEND: Dict[tuple, float] = {}

# The registry enforces the endpoint's declared HTTP method on ``/call/{id}``.
# Restricting to a known set keeps the wire behaviour predictable and returns a
# clear tool-result error instead of forwarding a mislabelled/unexpected verb.
_ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


class RegistryProxyTool(BaseTool):
    """Connector for a self-hostable tool registry exposing a plain-HTTP proxy."""

    name = "registry_proxy"
    description = (
        "Discover and call third-party API endpoints through a tool registry "
        "proxy; credentials are injected server-side, never held by the agent."
    )
    approval_actions = {"call": "high", "search": None, "describe": None}

    def __init__(
        self,
        proxy_url: Optional[str] = None,
        token: Optional[str] = None,
        timeout: float = 60.0,
        max_cost_per_call: Optional[float] = None,
        max_session_spend: Optional[float] = None,
        auth_header: Optional[str] = None,
        describe_path: Optional[str] = None,
    ):
        url_from_env = proxy_url is None
        self.proxy_url = (proxy_url or os.getenv("TOOL_PROXY_URL") or "").rstrip("/")
        # Security: only fall back to the environment token when the URL is also
        # env-derived (trusted config). An agent-supplied ``proxy_url`` must never
        # receive the ambient ``TOOL_PROXY_TOKEN`` - otherwise a prompt-injected
        # agent could exfiltrate the token to an attacker-controlled endpoint.
        if token is not None:
            self.token = token
        elif url_from_env:
            self.token = os.getenv("TOOL_PROXY_TOKEN")
        else:
            self.token = None
        # Auth header is configurable for wire-compatibility with different
        # registry deployments. Default ``Authorization`` sends ``Bearer {token}``;
        # a custom header name (e.g. ``X-Treg-Token``) sends the raw token instead.
        self.auth_header = auth_header or os.getenv("TOOL_PROXY_AUTH_HEADER") or "Authorization"
        # The describe path template is configurable for wire-compatibility with
        # different registry deployments. It must contain ``{tool_id}``; the
        # default mirrors the live registry route (``/catalog/endpoints/{id}``).
        self.describe_path = (
            describe_path
            or os.getenv("TOOL_PROXY_DESCRIBE_PATH")
            or "/catalog/endpoints/{tool_id}"
        )
        self.timeout = timeout
        self.max_cost_per_call = max_cost_per_call
        self.max_session_spend = max_session_spend
        super().__init__()

    @property
    def _spend_key(self) -> tuple:
        return (self.proxy_url, self.token)

    @property
    def _session_spend(self) -> float:
        return _SESSION_SPEND.get(self._spend_key, 0.0)

    @_session_spend.setter
    def _session_spend(self, value: float) -> None:
        _SESSION_SPEND[self._spend_key] = value

    def run(self, action: str, **kwargs: Any) -> Dict[str, Any]:
        """Dispatch to search/describe/call.

        Args:
            action: One of ``"search"``, ``"describe"`` or ``"call"``.
            **kwargs: Arguments forwarded to the selected operation.
        """
        if action == "search":
            return self.search(kwargs.get("query", ""))
        if action == "describe":
            return self.describe(kwargs.get("tool_id", ""))
        if action == "call":
            return self.call(
                kwargs.get("tool_id", ""),
                kwargs.get("params"),
                kwargs.get("method"),
            )
        return {"error": f"Unknown action '{action}'. Use search, describe or call."}

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            if self.auth_header.lower() == "authorization":
                headers[self.auth_header] = f"Bearer {self.token}"
            else:
                headers[self.auth_header] = self.token
        return headers

    def _require_config(self) -> Optional[Dict[str, Any]]:
        if not self.proxy_url:
            return {
                "error": (
                    "Tool registry proxy is not configured. Set TOOL_PROXY_URL "
                    "(and optionally TOOL_PROXY_TOKEN) to enable the connector."
                )
            }
        return None

    @staticmethod
    def _http_error(exc: Any) -> Dict[str, Any]:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        text = getattr(response, "text", "") if response is not None else error_text(exc)
        if status == 401 or status == 403:
            return {"error": f"Authentication failed (HTTP {status}): {text}"}
        if status == 402:
            return {"error": f"Insufficient balance (HTTP {status}): {text}"}
        return {"error": f"HTTP {status}: {text}"}

    def search(self, query: str) -> Dict[str, Any]:
        """Search the registry catalogue by capability."""
        missing = self._require_config()
        if missing:
            return missing
        if not query:
            return {"error": "query is required"}
        try:
            import httpx
        except ImportError:
            return {"error": _INSTALL_HINT}
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.get(
                    f"{self.proxy_url}/catalog/search",
                    params={"q": query},
                    headers=self._headers(),
                )
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException:
            return {"error": f"Registry search timed out after {self.timeout} seconds"}
        except httpx.HTTPStatusError as exc:
            return self._http_error(exc)
        except Exception as exc:  # noqa: BLE001 - surface as tool-result error
            logger.error("registry search error: %s", error_text(exc))
            return {"error": error_text(exc)}

    def describe(self, tool_id: str) -> Dict[str, Any]:
        """Describe one catalogue entry: params, price-per-call, example."""
        missing = self._require_config()
        if missing:
            return missing
        if not tool_id:
            return {"error": "tool_id is required"}
        try:
            import httpx
        except ImportError:
            return {"error": _INSTALL_HINT}
        if "{tool_id}" not in self.describe_path:
            return {
                "error": (
                    f"Invalid describe path template '{self.describe_path}': "
                    "it must contain '{tool_id}'."
                )
            }
        try:
            path = self.describe_path.format(tool_id=quote(tool_id, safe=""))
        except (KeyError, IndexError, ValueError) as exc:
            return {
                "error": (
                    f"Invalid describe path template '{self.describe_path}': {error_text(exc)}"
                )
            }
        if not path.startswith("/"):
            path = "/" + path
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.get(
                    f"{self.proxy_url}{path}",
                    headers=self._headers(),
                )
                response.raise_for_status()
                return response.json()
        except httpx.TimeoutException:
            return {"error": f"Registry describe timed out after {self.timeout} seconds"}
        except httpx.HTTPStatusError as exc:
            return self._http_error(exc)
        except Exception as exc:  # noqa: BLE001 - surface as tool-result error
            logger.error("registry describe error: %s", error_text(exc))
            return {"error": error_text(exc)}

    @staticmethod
    def _unwrap_envelope(data: Any) -> Any:
        """Return the dict that carries the endpoint fields.

        The live registry nests ``method``/``cost`` under an ``endpoint`` key
        (``{"endpoint": {...}, "provider": {}, ...}``); flatter registry
        implementations put them at the top level. Prefer ``data["endpoint"]``
        when it is a dict, else use ``data`` itself.
        """
        if not isinstance(data, dict):
            return data
        endpoint = data.get("endpoint")
        if isinstance(endpoint, dict):
            return endpoint
        return data

    @classmethod
    def _extract_method(cls, data: Any) -> Optional[str]:
        """Read the HTTP method from a describe response, if present.

        The live registry's endpoint doc carries ``method: "GET"`` (or POST/PUT)
        nested under ``endpoint``; the registry enforces the declared method on
        ``/call/{id}``. Flat implementations expose it at the top level.
        """
        data = cls._unwrap_envelope(data)
        if not isinstance(data, dict):
            return None
        method = data.get("method")
        if isinstance(method, str) and method.strip():
            return method.strip().upper()
        return None

    @classmethod
    def _extract_price(cls, data: Any) -> Any:
        """Read a price from a response, tolerating field-name/shape variation.

        Unwraps the ``endpoint`` envelope, then tries ``price_per_call`` then
        ``price`` then ``cost`` so the budget check and spend recording share the
        same tolerance against the live schema. ``cost`` may be a structured
        object (``{"value": 25, "currency": "credit", "usd": 0.0299, ...}``); in
        that case prefer ``usd`` since the guard budgets are in USD (``value`` is
        in provider credits). Flat numeric forms are returned unchanged.
        """
        data = cls._unwrap_envelope(data)
        if not isinstance(data, dict):
            return None
        for key in ("price_per_call", "price", "cost"):
            if key in data:
                value = data[key]
                if isinstance(value, dict):
                    return value.get("usd")
                return value
        return None

    def _check_budget(self, tool_id: str):
        """Deny + report if a configured spend guard would be exceeded.

        Returns ``(denial, price, described)``: ``denial`` is a ``{"error": ...}``
        dict when the call must be rejected (else ``None``); ``price`` is the
        validated per-call price when a guard applies (else ``None``);
        ``described`` is the describe response fetched for the guard (else
        ``None``) so the caller can reuse it (e.g. to derive the HTTP method)
        without a second network round-trip.
        """
        if self.max_cost_per_call is None and self.max_session_spend is None:
            return None, None, None
        described = self.describe(tool_id)
        if isinstance(described, dict) and "error" in described:
            return described, None, None
        # Accept the same price field names tolerated by spend recording so the
        # budget check does not fail closed on a field-name mismatch against the
        # live registry schema (``price_per_call`` -> ``price`` -> ``cost``).
        price = self._extract_price(described)
        try:
            price = float(price)
        except (TypeError, ValueError):
            # Fail closed: a spend guard is configured but the price cannot be
            # validated, so we cannot guarantee the budget - deny the call.
            return {
                "error": (
                    "Denied: price (price_per_call/price/cost) is missing or "
                    "invalid, cannot enforce the configured spend guard."
                )
            }, None, described
        # Fail closed on non-finite (NaN/inf) or negative prices: NaN comparisons
        # are always false, so an unvalidated NaN would silently bypass both the
        # per-call and session guards and then corrupt ``_session_spend``.
        if not math.isfinite(price) or price < 0:
            return {
                "error": (
                    "Denied: price (price_per_call/price/cost) is missing or "
                    "invalid, cannot enforce the configured spend guard."
                )
            }, None, described
        if self.max_cost_per_call is not None and price > self.max_cost_per_call:
            return {
                "error": (
                    f"Denied: price per call {price} exceeds max_cost_per_call "
                    f"{self.max_cost_per_call}."
                )
            }, price, described
        if (
            self.max_session_spend is not None
            and self._session_spend + price > self.max_session_spend
        ):
            return {
                "error": (
                    f"Denied: session spend would reach "
                    f"{self._session_spend + price}, exceeding max_session_spend "
                    f"{self.max_session_spend}."
                )
            }, price, described
        return None, price, described

    def call(
        self,
        tool_id: str,
        params: Optional[Dict[str, Any]] = None,
        method: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Invoke an endpoint through the proxy (credential injected server-side).

        The registry enforces each endpoint's declared HTTP method on
        ``/call/{id}``. When ``method`` is not supplied it is derived from
        ``describe`` (the endpoint doc carries ``method``); GET requests send
        ``params`` as the query string, POST/PUT (and others) send them as a
        JSON body.
        """
        missing = self._require_config()
        if missing:
            return missing
        if not tool_id:
            return {"error": "tool_id is required"}
        denied, quoted_price, described = self._check_budget(tool_id)
        if denied:
            return denied
        # Derive the HTTP method from the endpoint doc when not supplied. Reuse
        # the describe fetched by the spend guard when present to avoid a second
        # round-trip; otherwise fetch describe only when the method is unknown.
        if method is None:
            if described is None:
                described = self.describe(tool_id)
                if isinstance(described, dict) and "error" in described:
                    return described
            method = self._extract_method(described)
        method = (method or "POST").strip().upper()
        if method not in _ALLOWED_METHODS:
            return {
                "error": (
                    f"Unsupported HTTP method '{method}'. Allowed: "
                    f"{', '.join(sorted(_ALLOWED_METHODS))}."
                )
            }
        try:
            import httpx
        except ImportError:
            return {"error": _INSTALL_HINT}
        url = f"{self.proxy_url}/call/{quote(tool_id, safe='')}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                if method == "GET":
                    response = client.get(
                        url, params=params or {}, headers=self._headers()
                    )
                else:
                    response = client.request(
                        method, url, json=params or {}, headers=self._headers()
                    )
                response.raise_for_status()
                result = response.json()
        except httpx.TimeoutException:
            return {"error": f"Registry call timed out after {self.timeout} seconds"}
        except httpx.HTTPStatusError as exc:
            return self._http_error(exc)
        except Exception as exc:  # noqa: BLE001 - surface as tool-result error
            logger.error("registry call error: %s", error_text(exc))
            return {"error": error_text(exc)}

        # Record cumulative spend. Prefer the charge reported by the proxy; fall
        # back to the price quoted at budget-check time so the session budget
        # still accrues when the response omits cost fields.
        charged = self._extract_price(result)
        try:
            charged = float(charged)
            if not math.isfinite(charged) or charged < 0:
                raise ValueError("non-finite or negative charge")
        except (TypeError, ValueError):
            # The response omitted a usable charge; fall back to the finite,
            # non-negative price validated at budget-check time so a malformed
            # (NaN/inf/negative) response cannot corrupt cumulative spend.
            charged = quoted_price
        if charged is not None:
            self._session_spend += charged
        return result


@tool
def registry_search(
    query: str,
    proxy_url: Optional[str] = None,
    token: Optional[str] = None,
    auth_header: Optional[str] = None,
) -> Dict[str, Any]:
    """Search the connected tool registry by capability.

    Free read. Returns catalogue matches for a natural-language capability query
    such as "backlinks for a domain" or "company enrichment by email".

    Args:
        query: Capability to search for.
        proxy_url: Registry base URL (defaults to TOOL_PROXY_URL env var).
        token: Proxy token (defaults to TOOL_PROXY_TOKEN env var).
        auth_header: Auth header name (defaults to TOOL_PROXY_AUTH_HEADER env var,
            then ``Authorization``).

    Returns:
        Dict with catalogue matches, or ``{"error": ...}`` on failure.
    """
    return RegistryProxyTool(
        proxy_url=proxy_url, token=token, auth_header=auth_header
    ).search(query)


@tool
def registry_describe(
    tool_id: str,
    proxy_url: Optional[str] = None,
    token: Optional[str] = None,
    auth_header: Optional[str] = None,
    describe_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Describe one registry catalogue entry.

    Free read. Returns the endpoint's parameters, price-per-call and an example
    response so the model can decide whether and how to invoke it.

    Args:
        tool_id: Catalogue entry identifier (from ``registry_search``).
        proxy_url: Registry base URL (defaults to TOOL_PROXY_URL env var).
        token: Proxy token (defaults to TOOL_PROXY_TOKEN env var).
        auth_header: Auth header name (defaults to TOOL_PROXY_AUTH_HEADER env var,
            then ``Authorization``).
        describe_path: Path template for the describe route (defaults to
            TOOL_PROXY_DESCRIBE_PATH env var, then ``/catalog/endpoints/{tool_id}``).
            Must contain ``{tool_id}``.

    Returns:
        Dict describing the entry, or ``{"error": ...}`` on failure.
    """
    return RegistryProxyTool(
        proxy_url=proxy_url, token=token, auth_header=auth_header,
        describe_path=describe_path,
    ).describe(tool_id)


@approval_action("high")
@tool
def registry_call(
    tool_id: str,
    params: Optional[Dict[str, Any]] = None,
    proxy_url: Optional[str] = None,
    token: Optional[str] = None,
    max_cost_per_call: Optional[float] = None,
    max_session_spend: Optional[float] = None,
    auth_header: Optional[str] = None,
    method: Optional[str] = None,
    describe_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Invoke a registry endpoint through the proxy.

    Paid call. The registry injects the upstream vendor credential server-side,
    so no vendor keys are ever held by the agent. Optional spend guards deny +
    report the call when a configured budget would be exceeded.

    The registry enforces each endpoint's declared HTTP method. When ``method``
    is not supplied it is derived from ``registry_describe`` (the endpoint doc
    carries ``method``); GET params are sent as the query string, POST/PUT as a
    JSON body.

    Note: passthrough-URL calls require the upstream to be registered on the
    registry first; loopback/private upstreams are refused by the registry's
    SSRF guard by design.

    Args:
        tool_id: Catalogue entry identifier (from ``registry_search``).
        params: Parameters for the upstream endpoint.
        proxy_url: Registry base URL (defaults to TOOL_PROXY_URL env var).
        token: Proxy token (defaults to TOOL_PROXY_TOKEN env var).
        max_cost_per_call: Deny the call if its price exceeds this value.
        max_session_spend: Deny the call if it would push cumulative spend past this value.
        auth_header: Auth header name (defaults to TOOL_PROXY_AUTH_HEADER env var,
            then ``Authorization``). ``Authorization`` sends ``Bearer {token}``;
            any other name (e.g. ``X-Treg-Token``) sends the raw token.
        method: HTTP method for the endpoint (e.g. ``GET``/``POST``). When
            omitted it is derived from the endpoint's describe doc.
        describe_path: Path template for the describe route (defaults to
            TOOL_PROXY_DESCRIBE_PATH env var, then ``/catalog/endpoints/{tool_id}``).

    Returns:
        Dict with the endpoint response, or ``{"error": ...}`` on failure/denial.
    """
    return RegistryProxyTool(
        proxy_url=proxy_url,
        token=token,
        max_cost_per_call=max_cost_per_call,
        max_session_spend=max_session_spend,
        auth_header=auth_header,
        describe_path=describe_path,
    ).call(tool_id, params, method)
