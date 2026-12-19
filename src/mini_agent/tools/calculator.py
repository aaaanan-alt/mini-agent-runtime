import ast
import math
import operator

from pydantic import Field

from mini_agent.errors import ToolError
from mini_agent.tools.base import Args


class Calculation(Args):
    expression: str = Field(min_length=1, max_length=128)


OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}


def evaluate(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        value = node.value
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = evaluate(node.operand)
        if isinstance(node.op, ast.USub):
            value = -value
    elif isinstance(node, ast.BinOp) and type(node.op) in OPS:
        a, b = evaluate(node.left), evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (type(b) is not int or abs(b) > 10):
            raise ToolError("指数必须为绝对值不超过 10 的整数")
        value = OPS[type(node.op)](a, b)
    else:
        raise ToolError("只允许数字、括号和受限算术运算")
    if abs(value) > 10**15 or not math.isfinite(value):
        raise ToolError("数值超出允许范围")
    return value


async def calculator(args):
    try:
        root = ast.parse(
            args.expression.replace("×", "*").replace("÷", "/"), mode="eval"
        )
        if sum(1 for _ in ast.walk(root)) > 64:
            raise ToolError("表达式过于复杂")
        return {"value": evaluate(root.body)}
    except (SyntaxError, ArithmeticError, RecursionError):
        raise ToolError("表达式无效、除数为零或数值溢出") from None
