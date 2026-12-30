"""HubSpot CRM contacts tool (get / search). Uses HUBSPOT_ACCESS_TOKEN."""

import os
import time
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Literal, Optional, Union
from urllib.parse import quote

from praisonai_tools.tools._http import error_text, hide
from praisonai_tools.tools.base import BaseTool

BASE_URL = "https://api.hubapi.com"
MAX_RETRY_DELAY_SECONDS = 60
MAX_SEARCH_LIMIT = 200  # HubSpot rejects larger search pages


def _retry_delay(retry_after: Optional[str], attempt: int) -> float:
    """Seconds to wait from a Retry-After header (seconds or HTTP-date); else backoff."""
    ra = (retry_after or "").strip()
    if ra.replace(".", "", 1).isdigit():
        return float(ra)
    try:
        return max(0.0, parsedate_to_datetime(ra).timestamp() - time.time())
    except (TypeError, ValueError, IndexError, OverflowError):
        return 2 ** attempt


class HubSpotTool(BaseTool):
    """Tool for looking up HubSpot CRM contacts."""

    name = "hubspot"
    description = "Look up HubSpot CRM contacts — get, search."
    approval_actions = {"get_contact": None, "search_contacts": None}

    def __init__(self, access_token: Optional[str] = None, max_retries: int = 3):
        self.access_token = access_token or os.getenv("HUBSPOT_ACCESS_TOKEN")
        self.max_retries = max_retries
        super().__init__()

    def _request(self, method: str, path: str, json_body: Optional[Dict] = None,
                 params: Optional[Dict] = None) -> Dict[str, Any]:
        """Authenticated request with 429 retry; the token is masked in errors."""
        try:
            import requests
        except ImportError:
            return {"error": "requests not installed. Install with: pip install praisonai-tools[hubspot]"}
        if not self.access_token:
            return {"error": "HUBSPOT_ACCESS_TOKEN required"}
        headers = {"Authorization": f"Bearer {self.access_token}"}
        for attempt in range(self.max_retries + 1):
            try:
                resp = requests.request(method, f"{BASE_URL}{path}", headers=headers,
                                        json=json_body, params=params, timeout=30)
            except Exception as e:
                return {"error": hide(error_text(e), self.access_token)}
            if resp.status_code == 429 and attempt < self.max_retries:
                time.sleep(min(_retry_delay(resp.headers.get("Retry-After"), attempt),
                               MAX_RETRY_DELAY_SECONDS))
                continue
            try:
                data = resp.json() if resp.content else {}
            except ValueError:
                data = None  # malformed JSON
            if resp.status_code >= 400:
                msg = data.get("message") if isinstance(data, dict) else None
                msg = msg if isinstance(msg, str) else None
                return {"error": hide(msg or f"HTTP {resp.status_code}", self.access_token),
                        "status_code": resp.status_code}
            return data if isinstance(data, dict) else {"error": "Invalid JSON response"}
        return {"error": "Rate limited (429) after retries", "status_code": 429}

    def run(
        self,
        action: Literal["search_contacts", "get_contact"] = "search_contacts",
        contact_id: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 20,
        properties: Optional[List[str]] = None,
    ) -> Union[Dict, List[Dict]]:
        """Run "search_contacts" (query, limit) or "get_contact" (contact_id, properties).

        Args:
            action: What to do.
            contact_id: Contact ID (get_contact)
            query: Search text (search_contacts)
            limit: Most contacts to return, 1 to 200 (search_contacts)
            properties: Contact properties to return (get_contact)
        """
        name = action.lower().replace("-", "_")
        if name == "get_contact":
            return self.get_contact(contact_id=contact_id, properties=properties)
        if name == "search_contacts":
            return self.search_contacts(query=query, limit=limit)
        return {"error": f"Unknown action: {action}"}

    def get_contact(self, contact_id: str, properties: Optional[List[str]] = None) -> Dict[str, Any]:
        """Get a contact by ID, optionally with selected properties."""
        if not contact_id:
            return {"error": "contact_id required"}
        if isinstance(properties, str):
            properties = properties.split(",")
        names = [p.strip() for p in properties or [] if p and p.strip()]
        params = {"properties": ",".join(names)} if names else None
        return self._request("GET", f"/crm/v3/objects/contacts/{quote(str(contact_id), safe='')}", params=params)

    def search_contacts(self, query: str, limit: int = 20) -> List[Dict[str, Any]]:
        """Search contacts by free-text query. ``limit`` is kept between 1 and 200."""
        if not query:
            return [{"error": "query required"}]
        limit = max(1, min(limit, MAX_SEARCH_LIMIT))
        result = self._request("POST", "/crm/v3/objects/contacts/search", {"query": query, "limit": limit})
        return [result] if "error" in result else result.get("results", [])


def hubspot_get_contact(contact_id: str, properties: Optional[List[str]] = None) -> Dict[str, Any]:
    """Get a HubSpot contact by ID.

    Args:
        contact_id: HubSpot contact ID
        properties: Contact properties to return, e.g. ["email", "phone"]
    """
    return HubSpotTool().get_contact(contact_id=contact_id, properties=properties)


def hubspot_search_contacts(query: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Search HubSpot contacts by free text.

    Args:
        query: Text to look for, such as a name, email or company
        limit: Maximum number of contacts to return (1 to 200)
    """
    return HubSpotTool().search_contacts(query=query, limit=limit)
