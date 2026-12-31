"""Python Tool for PraisonAI Agents.

Execute Python code locally.

Usage:
    from praisonai_tools import PythonTool
    
    python = PythonTool()
    result = python.execute("print('Hello')")

An agent asks for approval before it runs this tool (praisonaiagents 1.8.4 or later). In a script
that runs without a person, the call is refused unless ``PRAISONAI_AUTO_APPROVE=true`` is set in the
environment, or the agent is made with ``Agent(approval=True)``. The variable approves every tool in
that process, ``approval=True`` every tool of that agent. A direct call from Python, such as
``PythonTool().execute("print(1)")``, does not ask.
"""

import logging
import sys
from io import StringIO
from typing import Any, Dict, Optional, Union

from praisonai_tools.tools.base import BaseTool
from praisonai_tools.tools._actions import approval_action

logger = logging.getLogger(__name__)


class PythonTool(BaseTool):
    """Tool for Python code execution."""
    
    name = "python"
    description = "Execute Python code locally."
    annotations = {"destructiveHint": True}  # an agent asks before it runs this tool
    approval_actions = {"execute": "high", "eval": "high", "eval_expr": "high"}
    
    def __init__(self, safe_mode: bool = True):
        """Initialize PythonTool.
        
        Args:
            safe_mode: ``execute`` refuses code that contains one of a few words, such as
                ``import os`` or ``subprocess``. This catches common mistakes. It is not a
                sandbox: the code runs in this process, with the rights of your user, and
                can reach files and the network. For code that you have not read, use a
                sandbox such as ``E2BTool`` or ``DaytonaTool``.
        """
        self.safe_mode = safe_mode
        super().__init__()
    
    def run(
        self,
        action: str = "execute",
        code: Optional[str] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        if action == "execute":
            return self.execute(code=code)
        elif action == "eval":
            return self.eval_expr(expr=code)
        return {"error": f"Unknown action: {action}"}
    
    def execute(self, code: str) -> Dict[str, Any]:
        """Execute Python code."""
        if not code:
            return {"error": "code is required"}
        
        if self.safe_mode:
            forbidden = ["import os", "import sys", "subprocess", "eval(", "exec(", "__import__"]
            for f in forbidden:
                if f in code:
                    return {"error": f"Forbidden pattern: {f}"}
        
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        sys.stdout = StringIO()
        sys.stderr = StringIO()
        
        try:
            exec_globals = {"__builtins__": __builtins__}
            exec(code, exec_globals)
            stdout = sys.stdout.getvalue()
            stderr = sys.stderr.getvalue()
            return {"stdout": stdout, "stderr": stderr, "success": True}
        except Exception as e:
            stderr = sys.stderr.getvalue()
            return {"error": str(e), "stderr": stderr}
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
    
    def eval_expr(self, expr: str) -> Dict[str, Any]:
        """Evaluate Python expression."""
        if not expr:
            return {"error": "expr is required"}
        
        try:
            result = eval(expr, {"__builtins__": {}})
            return {"result": result}
        except Exception as e:
            return {"error": str(e)}


@approval_action("high")
def python_execute(code: str) -> Dict[str, Any]:
    """Execute Python code."""
    return PythonTool().execute(code=code)


python_execute.annotations = PythonTool.annotations
