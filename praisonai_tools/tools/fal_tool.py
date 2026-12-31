"""Fal Tool for PraisonAI Agents.

Run AI models on Fal.ai.

Usage:
    from praisonai_tools import FalTool
    
    fal = FalTool()
    output = fal.run_model("fal-ai/flux/schnell", {"prompt": "a cat"})

Environment Variables:
    FAL_KEY: Fal API key
"""

import os
import logging
from typing import Any, Dict, Literal, Optional, Union

from praisonai_tools.tools._http import error_text
from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


class FalTool(BaseTool):
    """Tool for Fal.ai models."""
    
    name = "fal"
    description = "Run AI models on Fal.ai."
    approval_actions = {"run_model": "high"}
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("FAL_KEY")
        super().__init__()
    
    def run(
        self,
        action: Literal["run_model"] = "run_model",
        model: Optional[str] = None,
        input_data: Optional[Dict] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Run one Fal action.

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
        if not self.api_key:
            return {"error": "FAL_KEY required"}
        
        try:
            import fal_client
        except ImportError:
            return {"error": "fal-client not installed. Install with: pip install fal-client"}
        
        try:
            result = fal_client.subscribe(model, arguments=input_data)
            return {"output": result}
        except Exception as e:
            logger.error(f"Fal run_model error: {error_text(e)}")
            return {"error": error_text(e)}


@approval_action("high")
def fal_run(model: str, input_data: Dict) -> Dict[str, Any]:
    """Run model on Fal."""
    return FalTool().run_model(model=model, input_data=input_data)
