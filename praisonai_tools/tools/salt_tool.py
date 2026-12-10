"""Read interactive card state and taps through the Salt API."""

import json
import os
from typing import Any, Dict, Optional, Union
from urllib.parse import quote, urlsplit

from praisonai_tools.tools.base import BaseTool

DEFAULT_API_BASE = "https://saltapp.ai/api/v1"
MAX_CARD_BYTES = 1024 * 1024


class SaltTool(BaseTool):
    """Read a card owned by the authenticated Salt account."""

    name = "salt"
    description = "Read the state and button taps of a Salt card."

    def __init__(self, api_key: Optional[str] = None, api_base: Optional[str] = None):
        self.api_key = api_key or os.getenv("SALT_API_KEY")
        self.api_base = (api_base or os.getenv("SALT_API_BASE") or DEFAULT_API_BASE).rstrip("/")
        source = urlsplit(self.api_base)
        if source.scheme != "https" or not source.hostname or source.username is not None:
            raise ValueError("Salt API base must be an HTTPS URL without user information")
        if source.query or source.fragment:
            raise ValueError("Salt API base must not include a query or fragment")
        super().__init__()

    def run(self, card_id: Union[int, str], after: Optional[str] = None) -> Dict[str, Any]:
        """Read a Salt card, optionally limiting taps to those after a cursor."""
        return self.read_card(card_id=card_id, after=after)

    def read_card(self, card_id: Union[int, str], after: Optional[str] = None) -> Dict[str, Any]:
        """Return the card's current state and its button taps."""
        if not card_id or not str(card_id).strip():
            return {"error": "card_id is required"}
        if str(card_id) in (".", ".."):
            return {"error": "Invalid card_id"}
        if not self.api_key:
            return {"error": "SALT_API_KEY is required"}
        try:
            import requests
        except ImportError:
            return {"error": "Install the Salt extra: pip install 'praisonai-tools[salt]'"}

        try:
            with requests.get(
                f"{self.api_base}/cards/{quote(str(card_id), safe='')}",
                headers={"api-key": self.api_key},
                params={"after": after} if after else None,
                timeout=30,
                allow_redirects=False,
                stream=True,
            ) as response:
                if not 200 <= response.status_code < 300:
                    return {"error": f"Salt API returned HTTP {response.status_code}"}
                data = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    if len(data) + len(chunk) > MAX_CARD_BYTES:
                        return {"error": "Salt card response exceeds the size limit"}
                    data.extend(chunk)
            payload = json.loads(data)
        except requests.RequestException:
            return {"error": "Salt request failed"}
        except ValueError:
            return {"error": "Invalid Salt card response"}
        return payload if isinstance(payload, dict) else {"error": "Invalid Salt card response"}
