"""Medium Tool for PraisonAI Agents.

Publish posts to Medium using the official REST API.

Usage:
    from praisonai_tools import MediumTool

    m = MediumTool()
    m.publish_post(title="My Post", content="# Hello World", content_format="markdown")

Environment Variables:
    MEDIUM_TOKEN: Medium integration token (Settings > Security > Integration tokens)
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional

from praisonai_tools.tools._http import short_request_errors
from praisonai_tools.tools import _requests as requests
from praisonai_tools.tools._actions import accepted, approval_action
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

API_BASE = "https://api.medium.com/v1"


@short_request_errors("token")
@requests.no_answer_as_error
class MediumTool(BaseTool):
    """Tool for Medium API operations."""

    name = "medium"
    description = "Publish posts to Medium."
    approval_actions = {
        "publish_post": "high", "publish_to_publication": "high",
        "get_user": None, "list_publications": None,
    }

    def __init__(self, token: Optional[str] = None):
        self.token = token or os.getenv("MEDIUM_TOKEN")
        self._user_id = None
        super().__init__()

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def run(
        self,
        action: Literal["get_user", "publish_post", "publish_to_publication", "list_publications"] = "publish_post",
        title: Optional[str] = None,
        content: Optional[str] = None,
        content_format: Optional[str] = None,
        tags: Optional[List[str]] = None,
        publish_status: Optional[str] = None,
        canonical_url: Optional[str] = None,
        notify_followers: Optional[bool] = None,
        publication_id: Optional[str] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """Run one Medium action.

        Args:
            action: What to do.
            title: Post title
            content: Post text
            content_format: markdown (default) or html
            tags: At most 5 tags
            publish_status: draft (default), public or unlisted
            canonical_url: URL of the original article
            notify_followers: True to tell the followers
            publication_id: Publication ID, see list_publications (publish_to_publication)
        """
        action = action.lower().replace("-", "_")
        handler = getattr(self, action, None)
        if handler and callable(handler) and not action.startswith("_"):
            return handler(**accepted(
                handler,
                title=title, content=content, content_format=content_format, tags=tags,
                publish_status=publish_status, canonical_url=canonical_url,
                notify_followers=notify_followers, publication_id=publication_id
            ), **kwargs)
        return {"error": f"Unknown action: {action}"}

    def get_user(self) -> Dict[str, Any]:
        """Get the authenticated Medium user info."""
        if not self.token:
            return {"error": "MEDIUM_TOKEN required"}

        resp = requests.get(f"{API_BASE}/me", headers=self._headers())
        if resp.status_code == 200:
            data = resp.json().get("data", {})
            self._user_id = data.get("id")
            return {"success": True, "user": data}
        return {"error": f"HTTP {resp.status_code}", "detail": resp.json()}

    def _user_id_error(self) -> Optional[Dict[str, Any]]:
        """Look up the user ID once. Return the error of the lookup, or None when the ID is known."""
        if self._user_id:
            return None
        result = self.get_user()
        if not result.get("success"):
            return result
        return None if self._user_id else {"error": "Could not retrieve user ID — check MEDIUM_TOKEN"}

    def publish_post(
        self,
        title: str,
        content: str,
        content_format: str = "markdown",
        tags: Optional[List[str]] = None,
        publish_status: str = "draft",
        canonical_url: str = "",
        notify_followers: bool = False,
    ) -> Dict[str, Any]:
        """Publish a post to Medium.

        Args:
            title: Post title.
            content: Post body (markdown or HTML).
            content_format: 'markdown' or 'html'.
            tags: List of tags (max 5).
            publish_status: 'draft', 'public', or 'unlisted'.
            canonical_url: Original article URL for SEO.
            notify_followers: Notify followers of publication.
        """
        if not title:
            return {"error": "title is required"}
        if not content:
            return {"error": "content is required"}
        if not self.token:
            return {"error": "MEDIUM_TOKEN required"}

        # LLM fallback: empty strings → defaults
        content_format = content_format or "markdown"
        publish_status = publish_status or "draft"

        error = self._user_id_error()
        if error:
            return error

        data = {
            "title": title,
            "contentFormat": content_format,
            "content": content,
            "publishStatus": publish_status,
            "notifyFollowers": notify_followers,
        }
        if tags:
            data["tags"] = tags[:5]
        if canonical_url:
            data["canonicalUrl"] = canonical_url

        resp = requests.post(
            f"{API_BASE}/users/{self._user_id}/posts",
            headers=self._headers(),
            json=data,
        )
        if resp.status_code in (200, 201):
            post_data = resp.json().get("data", {})
            return {
                "success": True,
                "post_id": post_data.get("id"),
                "url": post_data.get("url"),
                "publish_status": post_data.get("publishStatus"),
                "title": post_data.get("title"),
            }
        return {"error": f"HTTP {resp.status_code}", "detail": resp.json()}

    def publish_to_publication(
        self,
        publication_id: str,
        title: str,
        content: str,
        content_format: str = "markdown",
        tags: Optional[List[str]] = None,
        publish_status: str = "draft",
        canonical_url: str = "",
        notify_followers: bool = False,
    ) -> Dict[str, Any]:
        """Publish a post to a Medium publication.

        Args:
            publication_id: Publication ID.
            title: Post title.
            content: Post body.
            content_format: 'markdown' or 'html'.
            tags: List of tags (max 5).
            publish_status: 'draft', 'public', or 'unlisted'.
            canonical_url: Original article URL.
            notify_followers: Notify followers.
        """
        if not publication_id:
            return {"error": "publication_id is required"}
        if not title or not content:
            return {"error": "title and content are required"}
        if not self.token:
            return {"error": "MEDIUM_TOKEN required"}

        content_format = content_format or "markdown"
        publish_status = publish_status or "draft"

        data = {
            "title": title,
            "contentFormat": content_format,
            "content": content,
            "publishStatus": publish_status,
            "notifyFollowers": notify_followers,
        }
        if tags:
            data["tags"] = tags[:5]
        if canonical_url:
            data["canonicalUrl"] = canonical_url

        resp = requests.post(
            f"{API_BASE}/publications/{publication_id}/posts",
            headers=self._headers(),
            json=data,
        )
        if resp.status_code in (200, 201):
            post_data = resp.json().get("data", {})
            return {"success": True, "post_id": post_data.get("id"), "url": post_data.get("url")}
        return {"error": f"HTTP {resp.status_code}", "detail": resp.json()}

    def list_publications(self) -> Dict[str, Any]:
        """List publications the user contributes to."""
        if not self.token:
            return {"error": "MEDIUM_TOKEN required"}

        error = self._user_id_error()
        if error:
            return error

        resp = requests.get(
            f"{API_BASE}/users/{self._user_id}/publications",
            headers=self._headers(),
        )
        if resp.status_code == 200:
            return {"success": True, "publications": resp.json().get("data", [])}
        return {"error": f"HTTP {resp.status_code}", "detail": resp.json()}


# Standalone functions
@approval_action("high")
def medium_publish_post(
    title: str,
    content: str,
    content_format: str = "markdown",
    tags: Optional[List[str]] = None,
    publish_status: str = "draft",
    canonical_url: str = "",
    token: Optional[str] = None,
) -> Dict[str, Any]:
    """Publish a post to Medium.

    Args:
        title: Post title.
        content: Post body (markdown or HTML).
        content_format: 'markdown' or 'html'.
        tags: List of tags (max 5).
        publish_status: 'draft', 'public', or 'unlisted'.
        canonical_url: Original article URL for SEO.
        token: Medium integration token (or set MEDIUM_TOKEN env var).
    """
    return MediumTool(token=token).publish_post(
        title=title, content=content, content_format=content_format,
        tags=tags, publish_status=publish_status, canonical_url=canonical_url,
    )


def medium_get_user(
    token: Optional[str] = None,
) -> Dict[str, Any]:
    """Get Medium user info.

    Args:
        token: Medium integration token (or set MEDIUM_TOKEN env var).
    """
    return MediumTool(token=token).get_user()


def medium_list_publications(
    token: Optional[str] = None,
) -> Dict[str, Any]:
    """List Medium publications the user contributes to.

    Args:
        token: Medium integration token (or set MEDIUM_TOKEN env var).
    """
    return MediumTool(token=token).list_publications()


@approval_action("high")
def medium_publish_to_publication(
    publication_id: str,
    title: str,
    content: str,
    content_format: str = "markdown",
    tags: Optional[List[str]] = None,
    publish_status: str = "draft",
    token: Optional[str] = None,
) -> Dict[str, Any]:
    """Publish a post to a Medium publication.

    Args:
        publication_id: Publication ID.
        title: Post title.
        content: Post body (markdown or HTML).
        content_format: 'markdown' or 'html'.
        tags: List of tags (max 5).
        publish_status: 'draft', 'public', or 'unlisted'.
        token: Medium integration token (or set MEDIUM_TOKEN env var).
    """
    return MediumTool(token=token).publish_to_publication(
        publication_id=publication_id, title=title, content=content,
        content_format=content_format, tags=tags, publish_status=publish_status,
    )
