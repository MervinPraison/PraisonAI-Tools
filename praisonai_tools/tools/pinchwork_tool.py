"""Pinchwork Tool for PraisonAI Agents.

Agent-to-agent task delegation using Pinchwork marketplace.

Usage:
    from praisonai_tools import PinchworkTool
    
    tool = PinchworkTool()
    result = tool.delegate("Analyze this data", skills_required=["python", "data-analysis"], budget=50.0)

Environment Variables:
    PINCHWORK_API_KEY: Pinchwork API key (optional)
"""

import os
import logging
from typing import Any, Dict, List, Literal, Optional, Union

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools._actions import given, approval_action
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)


class PinchworkTool(BaseTool):
    """Tool for Pinchwork agent marketplace delegation."""
    
    name = "pinchwork"
    description = "Delegate tasks to agent marketplace using Pinchwork."
    approval_actions = {"delegate": "high"}
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("PINCHWORK_API_KEY")
        super().__init__()
    
    def run(
        self,
        action: Literal["delegate"] = "delegate",
        task: Optional[str] = None,
        skills_required: Optional[List[str]] = None,
        budget: Optional[float] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Run one Pinchwork action.

        Args:
            action: What to do.
            task: Description of the task to hand over
            skills_required: Skills that the agent must have
            budget: Highest price for the task (default 0)
        """
        if action == "delegate":
            return self.delegate(
                task=task,
                skills_required=skills_required,
                **given(budget=budget)
            )
        return {"error": f"Unknown action: {action}"}
    
    def delegate(
        self,
        task: str,
        skills_required: Optional[List[str]] = None,
        budget: float = 0.0
    ) -> str:
        """Delegate a task to the Pinchwork agent marketplace.
        
        Args:
            task: Description of the task to delegate
            skills_required: List of required skills for the agent (optional)
            budget: Maximum budget for the task (default: 0.0)
        
        Returns:
            Result from the marketplace agent that completed the task
        """
        if not task:
            return "Error: task is required"
        
        try:
            import httpx
        except ImportError:
            return (
                "Error: httpx is required for Pinchwork integration. "
                "Install with: pip install praisonai-tools[marketplace] or pip install httpx"
            )
        
        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.post("https://api.pinchwork.com/delegate", json={
                    "task": task,
                    "skills": skills_required or [],
                    "budget": budget,
                    "api_key": self.api_key
                })
                response.raise_for_status()
                
                data = response.json()
                return data.get("result", "No result returned from marketplace")
                
        except httpx.RequestError as e:
            logger.error(f"Pinchwork request error: {error_text(e)}")
            return f"Error connecting to Pinchwork: {error_text(e)}"
        except httpx.HTTPStatusError as e:
            logger.error(f"Pinchwork API error: {e.response.status_code}")
            return f"Pinchwork API error ({e.response.status_code}): {e.response.text}"
        except Exception as e:
            logger.error(f"Pinchwork unexpected error: {error_text(e)}")
            return f"Unexpected error during task delegation: {error_text(e)}"


@approval_action("high")
def pinchwork_delegate(task: str, skills_required: Optional[List[str]] = None, budget: float = 0.0) -> str:
    """Delegate a task to the Pinchwork agent marketplace.

    Args:
        task: Description of the task to delegate.
        skills_required: List of required skills for the agent (optional).
        budget: Maximum budget for the task (default: 0.0).

    Returns:
        On success, the result string from the marketplace agent that
        completed the task. On failure, an ``"Error: ..."`` message string
        describing the problem (missing task input, the ``httpx`` dependency
        being unavailable, a connection or HTTP status error, or an
        unexpected exception).
    """
    return PinchworkTool().delegate(task=task, skills_required=skills_required, budget=budget)