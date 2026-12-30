"""Calculator Tool for PraisonAI Agents.

Perform mathematical calculations.

Usage:
    from praisonai_tools import CalculatorTool
    
    calc = CalculatorTool()
    result = calc.add(5, 3)
    result = calc.evaluate("2 * (3 + 4)")
"""

import math
import logging
from decimal import Decimal
from typing import Any, Dict, Literal, Optional, Union

from praisonai_tools.tools import _expression
from praisonai_tools.tools.base import BaseTool

logger = logging.getLogger(__name__)

MAX_FACTORIAL = 100_000  # has 456,574 digits and takes a fraction of a second


class CalculatorTool(BaseTool):
    """Tool for mathematical calculations."""
    
    name = "calculator"
    description = "Perform mathematical calculations."
    approval_actions = {
        "evaluate": None, "add": None, "subtract": None, "multiply": None, "divide": None, "power": None,
        "sqrt": None, "factorial": None, "is_prime": None,
    }
    
    def __init__(self):
        super().__init__()
    
    def run(
        self,
        action: Literal[
            "evaluate", "add", "subtract", "multiply", "divide", "power", "sqrt", "factorial",
            "is_prime",
        ] = "evaluate",
        expression: Optional[str] = None,
        a: Optional[float] = None,
        b: Optional[float] = None,
        n: Optional[int] = None,
        **kwargs
    ) -> Union[str, Dict[str, Any]]:
        """Run one Calculator action.

        Args:
            action: What to do.
            expression: Expression, for example 2 * (3 + 4) (evaluate)
            a: First number (add, subtract, multiply, divide, power), or the number (sqrt)
            b: Second number (add, subtract, multiply, divide, power)
            n: Whole number (factorial, is_prime)
        """
        action = action.lower().replace("-", "_")
        
        if action == "evaluate":
            return self.evaluate(expression=expression)
        elif action == "add":
            return self.add(a=a, b=b)
        elif action == "subtract":
            return self.subtract(a=a, b=b)
        elif action == "multiply":
            return self.multiply(a=a, b=b)
        elif action == "divide":
            return self.divide(a=a, b=b)
        elif action == "power":
            return self.power(a=a, b=b)
        elif action == "sqrt":
            return self.sqrt(n=n if a is None else a)
        elif action == "factorial":
            answer = self.factorial(n=n)
            if _expression.is_long(answer.get("result", 0)):  # an agent gets the digits as text: str(int) refuses them
                answer["result"] = str(Decimal(answer["result"]))
            return answer
        elif action == "is_prime":
            return self.is_prime(n=n)
        else:
            return {"error": f"Unknown action: {action}"}
    
    def evaluate(self, expression: str) -> Dict[str, Any]:
        """Evaluate arithmetic: numbers, operators, comparisons and the functions of ``math``."""
        if not expression:
            return {"error": "expression is required"}
        
        try:
            return {"expression": expression, "result": _expression.evaluate(expression)}
        except Exception as e:
            logger.error(f"Calculator evaluate error: {e}")
            return {"error": str(e)}
    
    def add(self, a: float, b: float) -> Dict[str, Any]:
        """Add two numbers."""
        if a is None or b is None:
            return {"error": "a and b are required"}
        return {"operation": "add", "a": a, "b": b, "result": a + b}
    
    def subtract(self, a: float, b: float) -> Dict[str, Any]:
        """Subtract b from a."""
        if a is None or b is None:
            return {"error": "a and b are required"}
        return {"operation": "subtract", "a": a, "b": b, "result": a - b}
    
    def multiply(self, a: float, b: float) -> Dict[str, Any]:
        """Multiply two numbers."""
        if a is None or b is None:
            return {"error": "a and b are required"}
        return {"operation": "multiply", "a": a, "b": b, "result": a * b}
    
    def divide(self, a: float, b: float) -> Dict[str, Any]:
        """Divide a by b."""
        if a is None or b is None:
            return {"error": "a and b are required"}
        if b == 0:
            return {"error": "Division by zero"}
        return {"operation": "divide", "a": a, "b": b, "result": a / b}
    
    def power(self, a: float, b: float) -> Dict[str, Any]:
        """Raise a to power b."""
        if a is None or b is None:
            return {"error": "a and b are required"}
        return {"operation": "power", "a": a, "b": b, "result": math.pow(a, b)}
    
    def sqrt(self, n: float) -> Dict[str, Any]:
        """Square root."""
        if n is None:
            return {"error": "n is required"}
        if n < 0:
            return {"error": "Cannot compute square root of negative number"}
        return {"operation": "sqrt", "n": n, "result": math.sqrt(n)}
    
    def factorial(self, n: int) -> Dict[str, Any]:
        """Factorial of n, for n up to 100,000. ``run`` gives a result of more than about 4,200 digits as text."""
        if n is None:
            return {"error": "n is required"}
        if n < 0:
            return {"error": "Factorial undefined for negative numbers"}
        if n > MAX_FACTORIAL:
            return {"error": f"n is too large, the limit is {MAX_FACTORIAL}"}
        return {"operation": "factorial", "n": n, "result": math.factorial(int(n))}
    
    def is_prime(self, n: int) -> Dict[str, Any]:
        """Check if n is prime."""
        if n is None:
            return {"error": "n is required"}
        n = int(n)
        if n <= 1:
            return {"n": n, "is_prime": False}
        for i in range(2, int(math.sqrt(n)) + 1):
            if n % i == 0:
                return {"n": n, "is_prime": False}
        return {"n": n, "is_prime": True}


def calculate(expression: str) -> Dict[str, Any]:
    """Evaluate mathematical expression."""
    return CalculatorTool().evaluate(expression=expression)
