"""Weaviate Vector DB Tool for PraisonAI Agents.

Vector database operations using Weaviate.

Usage:
    from praisonai_tools import WeaviateTool
    
    weaviate = WeaviateTool()
    results = weaviate.search(class_name="Document", query="machine learning")

Environment Variables:
    WEAVIATE_URL: Weaviate server URL
    WEAVIATE_API_KEY: Weaviate API key (optional)
    WEAVIATE_GRPC_PORT: gRPC port of your own server (default: 50051)

Needs the current version 4 of the client: pip install -U weaviate-client
The client searches over gRPC, so your own server must have its gRPC port open too.
"""

import json
import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union
from urllib.parse import urlparse

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


def _plain(value: Any) -> Any:
    """A value of the client that JSON has no type for: places and phone numbers as a dict, dates as Weaviate reads them."""
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _properties(result: Any) -> List[Dict[str, Any]]:
    """The properties of the objects found, with values that fit into JSON."""
    return json.loads(json.dumps([found.properties for found in result.objects], default=_plain))


class WeaviateTool(BaseTool):
    """Tool for Weaviate vector database."""
    
    name = "weaviate"
    description = "Store and query vectors in Weaviate."
    approval_actions = {
        "add": "medium", "search": None, "vector_search": None, "get_schema": None, "get_database_schema": None, "close": None,
    }
    
    def __init__(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
    ):
        self.url = url or os.getenv("WEAVIATE_URL", "http://localhost:8080")
        self.api_key = api_key or os.getenv("WEAVIATE_API_KEY")
        self._client = None
        super().__init__()
    
    @property
    def client(self):
        if self._client is None:
            try:
                import weaviate
            except ImportError:
                raise ImportError("weaviate-client not installed. Install with: pip install weaviate-client")
            
            address = urlparse(self.url if "://" in self.url else f"//{self.url}")
            host = address.hostname or ""
            if host.endswith((".weaviate.cloud", ".weaviate.network")):
                self._client = weaviate.connect_to_weaviate_cloud(
                    cluster_url=host, auth_credentials=self.api_key or None
                )
            else:
                host = f"[{host}]" if ":" in host else host  # IPv6
                # Without "http://" or "https://" a key is only ever sent encrypted.
                secure = address.scheme == "https" or ("://" not in self.url and bool(self.api_key))
                self._client = weaviate.connect_to_custom(
                    http_host=host,
                    http_port=address.port or (443 if secure else 80),
                    http_secure=secure,
                    grpc_host=host,
                    grpc_port=int(os.getenv("WEAVIATE_GRPC_PORT") or 50051),
                    grpc_secure=secure,
                    auth_credentials=self.api_key or None,
                )
        return self._client
    
    def close(self) -> None:
        """Close the connection. The next call opens a new one."""
        if self._client is not None:
            self._client.close()
            self._client = None
    
    def run(
        self,
        action: Literal["search", "vector_search", "add", "get_schema"] = "search",
        class_name: Optional[str] = None,
        query: Optional[str] = None,
        vector: Optional[List[float]] = None,
        data: Optional[Dict] = None,
        limit: int = 10,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one Weaviate action.

        Args:
            action: search finds by text, vector_search by vector, add stores an object, get_schema lists the classes
            class_name: Name of the class (all actions except get_schema)
            query: Text to search for (search)
            vector: Vector to search for (vector_search)
            data: Properties of the new object (add)
            limit: Most results to return (search, vector_search)
        """
        action = action.lower().replace("-", "_")
        
        if action == "search":
            return self.search(class_name=class_name, query=query, limit=limit)
        elif action == "vector_search":
            return self.vector_search(class_name=class_name, vector=vector, limit=limit)
        elif action == "add":
            return self.add(class_name=class_name, data=data)
        elif action == "get_schema":
            return self.get_database_schema()
        else:
            return {"error": f"Unknown action: {action}"}
    
    def search(self, class_name: str, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Search with text query."""
        if not class_name or not query:
            return [{"error": "class_name and query are required"}]
        
        try:
            result = self.client.collections.get(class_name).query.near_text(query=query, limit=limit)
            return _properties(result)
        except Exception as e:
            logger.error(f"Weaviate search error: {error_text(e)}")
            return [{"error": error_text(e)}]
    
    def vector_search(self, class_name: str, vector: List[float], limit: int = 10) -> List[Dict[str, Any]]:
        """Search with vector."""
        if not class_name or not vector:
            return [{"error": "class_name and vector are required"}]
        
        try:
            result = self.client.collections.get(class_name).query.near_vector(near_vector=vector, limit=limit)
            return _properties(result)
        except Exception as e:
            logger.error(f"Weaviate vector_search error: {error_text(e)}")
            return [{"error": error_text(e)}]
    
    def add(self, class_name: str, data: Dict) -> Dict[str, Any]:
        """Add object."""
        if not class_name or not data:
            return {"error": "class_name and data are required"}
        
        try:
            uuid = self.client.collections.get(class_name).data.insert(properties=data)
            return {"success": True, "uuid": str(uuid)}
        except Exception as e:
            logger.error(f"Weaviate add error: {error_text(e)}")
            return {"error": error_text(e)}
    
    def get_database_schema(self) -> Dict[str, Any]:
        """List the classes of the database with their properties."""
        try:
            return {
                "classes": [
                    {
                        "class": config.name,
                        "description": config.description,
                        "properties": [p.to_dict() for p in [*config.properties, *config.references]],
                    }
                    for config in self.client.collections.list_all().values()
                ]
            }
        except Exception as e:
            logger.error(f"Weaviate get_schema error: {error_text(e)}")
            return {"error": error_text(e)}


def weaviate_search(class_name: str, query: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Search Weaviate."""
    tool = WeaviateTool()
    try:
        return tool.search(class_name=class_name, query=query, limit=limit)
    finally:
        tool.close()
