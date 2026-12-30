"""Hacker News Tool for PraisonAI Agents.

Get stories and comments from Hacker News.

Usage:
    from praisonai_tools import HackerNewsTool
    
    hn = HackerNewsTool()
    stories = hn.get_top_stories()
"""

import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._http import error_text, http_error

logger = logging.getLogger(__name__)


class HackerNewsTool(BaseTool):
    """Tool for Hacker News."""
    
    name = "hackernews"
    description = "Get top stories, new stories, and comments from Hacker News."
    approval_actions = {
        "top_stories": None, "new_stories": None, "best_stories": None, "get_story": None,
        "get_comments": None, "get_top_stories": None, "get_new_stories": None, "get_best_stories": None,
    }
    
    def __init__(self):
        self.base_url = "https://hacker-news.firebaseio.com/v0"
        super().__init__()
    
    def run(
        self,
        action: Literal["top_stories", "new_stories", "best_stories", "get_story", "get_comments"] = "top_stories",
        story_id: Optional[int] = None,
        limit: int = 10,
        **kwargs
    ) -> Union[str, Dict[str, Any], List[Dict[str, Any]]]:
        """Run one HackerNews action.

        Args:
            action: What to do.
            story_id: Story ID (get_story, get_comments)
            limit: Most items to return (all actions but get_story)
        """
        action = action.lower().replace("-", "_")
        
        if action == "top_stories":
            return self.get_top_stories(limit=limit)
        elif action == "new_stories":
            return self.get_new_stories(limit=limit)
        elif action == "best_stories":
            return self.get_best_stories(limit=limit)
        elif action == "get_story":
            return self.get_story(story_id=story_id)
        elif action == "get_comments":
            return self.get_comments(story_id=story_id, limit=limit)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def _fetch(self, endpoint: str) -> Any:
        try:
            import requests
        except ImportError:
            return {"error": "requests not installed"}
        
        try:
            resp = requests.get(f"{self.base_url}/{endpoint}.json", timeout=10)
            return http_error(resp, "Hacker News") or resp.json()
        except Exception as e:
            return {"error": error_text(e)}
    
    def _get_stories(self, endpoint: str, limit: int, count_comments: bool = False) -> List[Dict[str, Any]]:
        """Read the first stories of a list. A story that cannot be read is left out."""
        ids = self._fetch(endpoint)
        if isinstance(ids, dict):
            return [ids if "error" in ids else {"error": "Hacker News sent an unexpected reply"}]
        
        stories = []
        failed = None
        for story_id in (ids or [])[:limit]:
            story = self._fetch(f"item/{story_id}")
            if not story or story.get("deleted"):
                continue
            if "error" in story:
                failed = failed or story
                continue
            row = {
                "id": story.get("id"),
                "title": story.get("title"),
                "url": story.get("url"),
                "score": story.get("score"),
                "by": story.get("by"),
            }
            if count_comments:
                row["descendants"] = story.get("descendants", 0)
            stories.append(row)
        if failed and not stories:
            return [failed]
        return stories
    
    def get_top_stories(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get top stories."""
        return self._get_stories("topstories", limit, count_comments=True)
    
    def get_new_stories(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get new stories."""
        return self._get_stories("newstories", limit)
    
    def get_best_stories(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get best stories."""
        return self._get_stories("beststories", limit)
    
    def get_story(self, story_id: int) -> Dict[str, Any]:
        """Get story details."""
        if not story_id:
            return {"error": "story_id is required"}
        
        story = self._fetch(f"item/{story_id}")
        if not story or story.get("deleted"):
            return {"error": f"Story {story_id} not found"}
        if "error" in story:
            return story
        
        return {
            "id": story.get("id"),
            "title": story.get("title"),
            "url": story.get("url"),
            "text": story.get("text"),
            "score": story.get("score"),
            "by": story.get("by"),
            "time": story.get("time"),
            "descendants": story.get("descendants", 0),
            "kids": story.get("kids", [])[:10],
        }
    
    def get_comments(self, story_id: int, limit: int = 10) -> List[Dict[str, Any]]:
        """Get story comments."""
        if not story_id:
            return [{"error": "story_id is required"}]
        
        story = self._fetch(f"item/{story_id}") or {"error": f"Story {story_id} not found"}
        if "error" in story:
            return [story]
        
        comment_ids = story.get("kids", [])[:limit]
        comments = []
        failed = None
        
        for cid in comment_ids:
            comment = self._fetch(f"item/{cid}")
            if comment and "error" in comment:
                failed = failed or comment
            elif comment and comment.get("type") == "comment" and not comment.get("deleted"):
                comments.append({
                    "id": comment.get("id"),
                    "by": comment.get("by"),
                    "text": comment.get("text", "")[:500],
                    "time": comment.get("time"),
                })
        if failed and not comments:
            return [failed]
        return comments


def get_hackernews_top(limit: int = 10) -> List[Dict[str, Any]]:
    """Get top Hacker News stories."""
    return HackerNewsTool().get_top_stories(limit=limit)
