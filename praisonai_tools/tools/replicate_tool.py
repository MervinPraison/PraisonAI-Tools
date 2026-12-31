"""Replicate Tool for PraisonAI Agents.

Run ML models on Replicate.

Usage:
    from praisonai_tools import ReplicateTool
    
    rep = ReplicateTool()
    output = rep.run_model("stability-ai/sdxl", {"prompt": "a cat"})

Environment Variables:
    REPLICATE_API_TOKEN: Replicate API token
"""

import os
import logging
from typing import Any, Dict, Literal, Optional, Union

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


class ReplicateTool(BaseTool):
    """Tool for Replicate ML models."""
    
    name = "replicate"
    description = "Run ML models on Replicate."
    approval_actions = {"run_model": "high"}
    
    def __init__(self, api_token: Optional[str] = None):
        self.api_token = api_token or os.getenv("REPLICATE_API_TOKEN")
        super().__init__()
    
    def run(
        self,
        action: Literal["run_model"] = "run_model",
        model: Optional[str] = None,
        input_data: Optional[Dict] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Run one Replicate action.

        Args:
            action: What to do.
            model: Model name
            input_data: Input of the model, for example {"prompt": "a cat"}
        """
        if action == "run_model":
            return self.run_model(model=model, input_data=kwargs if input_data is None else input_data)
        return {"error": f"Unknown action: {action}"}
    
    def run_model(self, model: str, input_data: Dict) -> Dict[str, Any]:
        """Run a model."""
        if not model:
            return {"error": "model is required"}
        if not self.api_token:
            return {"error": "REPLICATE_API_TOKEN required"}
        
        try:
            import replicate
        except ImportError:
            return {"error": "replicate not installed. Install with: pip install replicate"}
        
        try:
            output = replicate.run(model, input=input_data)
            if hasattr(output, "__iter__") and not isinstance(output, (str, dict)):
                output = list(output)
            return {"output": output}
        except Exception as e:
            logger.error(f"Replicate run_model error: {error_text(e)}")
            return {"error": error_text(e)}


@approval_action("high")
def replicate_run(model: str, input_data: Dict) -> Dict[str, Any]:
    """Run model on Replicate."""
    return ReplicateTool().run_model(model=model, input_data=input_data)
