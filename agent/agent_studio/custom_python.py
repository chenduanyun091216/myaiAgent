"""Evaluate data-only Python statements over JSON values."""

import ast
import math
import operator
import tokenize
from io import StringIO


MAX_PYTHON_CODE_CHARS = 12500
_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}
_COMPARE = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge,
}
_FUNCTIONS = {"abs": abs, "len": len, "round": round, "sum": sum, "min": min, "max": max}
_EXPRESSIONS = (
    ast.Name, ast.Constant, ast.Subscript, ast.List, ast.Dict, ast.IfExp,
    ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.Call,
)
_NODES = (
    ast.Assign, ast.If, ast.Return, ast.Load, ast.Store, ast.And, ast.Or,
    *_EXPRESSIONS, *_BINARY, *_UNARY, *_COMPARE,
)
_NUMBER = {int, float}
_NO_RETURN = object()


def _returns_on_all_paths(statements):
    return any(
        isinstance(node, ast.Return)
        or isinstance(node, ast.If) and _returns_on_all_paths(node.body) and _returns_on_all_paths(node.orelse)
        for node in statements
    )


def parse_python(source):
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        raise ValueError(f"Python 语法错误（第 {exc.lineno} 行）") from None
    statements = tree.body
    legacy = not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) for node in statements)
    if not legacy:
        function = statements[0]
        if len(statements) != 1 or not isinstance(function, ast.FunctionDef) or function.name != "run":
            raise ValueError("请只定义一个 def run(input_data): 函数")
        args = function.args
        if (
            function.decorator_list or function.returns or function.type_params
            or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults
            or [arg.arg for arg in args.args] != ["input_data"] or args.args[0].annotation
        ):
            raise ValueError("函数签名必须是 def run(input_data):")
        statements = function.body
        if ast.get_docstring(function, clean=False) is not None:
            statements = statements[1:]

    nodes = [node for statement in statements for node in ast.walk(statement)]
    if len(nodes) > 256:
        raise ValueError("Python 代码最多包含 256 个语法节点")
    for node in nodes:
        if (
            not isinstance(node, _NODES)
            or isinstance(node, ast.Return) and (legacy or node.value is None)
            or isinstance(node, ast.Assign) and (
                len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name)
                or node.targets[0].id in ({"input_data"} | _FUNCTIONS.keys())
            )
            or isinstance(node, ast.Constant) and type(node.value) not in {str, int, float, bool, type(None)}
            or isinstance(node, ast.Call) and (
                not isinstance(node.func, ast.Name) or node.func.id not in _FUNCTIONS
            )
            or isinstance(node, ast.Dict) and None in node.keys
        ):
            raise ValueError(f"Python 工具含有不支持的语法（第 {getattr(node, 'lineno', 1)} 行）")
    if legacy:
        if not any(isinstance(node, ast.Name) and node.id == "output" and isinstance(node.ctx, ast.Store) for node in nodes):
            raise ValueError("请定义 def run(input_data): 并使用 return 返回结果")
        statements = [*statements, ast.Return(value=ast.Name(id="output", ctx=ast.Load()))]
    elif not _returns_on_all_paths(statements):
        raise ValueError("请为函数的每条执行路径填写 return 表达式，例如 return None")
    return statements, legacy


def python_function_source(source):
    """Present old tools as functions without changing comments or multiline strings."""
    _, legacy = parse_python(source)
    if not legacy:
        return source
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    string_lines = {
        line
        for token in tokenize.generate_tokens(StringIO(source).readline)
        if token.type == tokenize.STRING
        for line in range(token.start[0] + 1, token.end[0] + 1)
    }
    body = "\n".join(
        f"    {line}" if line and number not in string_lines else line
        for number, line in enumerate(source.split("\n"), 1)
    )
    return f"def run(input_data):\n{body}\n    return output"


def _bounded(value):
    if type(value) in _NUMBER and (abs(value) > 10**100 or not math.isfinite(value)):
        raise ValueError("Python 数值超出允许范围")
    if isinstance(value, str) and len(value) > 16000:
        raise ValueError("Python 字符串超出长度上限")
    return value


def run_python(statements, arguments):
    values = {"input_data": arguments}

    def evaluate(node):
        if isinstance(node, ast.Constant):
            return _bounded(node.value)
        if isinstance(node, ast.Name):
            return values[node.id]
        if isinstance(node, ast.Subscript):
            base, key = evaluate(node.value), evaluate(node.slice)
            if type(base) not in {list, dict, str} or type(key) not in {str, int}:
                raise ValueError("Python 索引必须用于字符串、数组或对象")
            return base[key]
        if isinstance(node, ast.List):
            return [evaluate(item) for item in node.elts]
        if isinstance(node, ast.Dict):
            keys = [evaluate(key) for key in node.keys]
            if any(type(key) is not str for key in keys):
                raise ValueError("Python 对象的键必须是字符串")
            return dict(zip(keys, (evaluate(item) for item in node.values)))
        if isinstance(node, ast.IfExp):
            return evaluate(node.body if evaluate(node.test) else node.orelse)
        if isinstance(node, ast.BoolOp):
            value = evaluate(node.values[0])
            for item in node.values[1:]:
                if bool(value) != isinstance(node.op, ast.And):
                    break
                value = evaluate(item)
            return value
        if isinstance(node, ast.BinOp):
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Add) and type(left) is type(right) is str:
                return _bounded(left + right)
            if type(left) not in _NUMBER or type(right) not in _NUMBER:
                raise ValueError("Python 算术运算需要数值")
            return _bounded(_BINARY[type(node.op)](_bounded(left), _bounded(right)))
        if isinstance(node, ast.UnaryOp):
            value = evaluate(node.operand)
            if not isinstance(node.op, ast.Not) and type(value) not in _NUMBER:
                raise ValueError("Python 算术运算需要数值")
            return _bounded(_UNARY[type(node.op)](value))
        if isinstance(node, ast.Compare):
            left = evaluate(node.left)
            for op, item in zip(node.ops, node.comparators):
                right = evaluate(item)
                if isinstance(left, (list, dict)) or isinstance(right, (list, dict)):
                    raise ValueError("Python 比较仅支持标量")
                if not _COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        args = [evaluate(item) for item in node.args]
        if node.func.id in {"sum", "min", "max"}:
            numbers = args[0] if len(args) == 1 and isinstance(args[0], list) else args
            if any(type(value) not in _NUMBER for value in numbers):
                raise ValueError("Python 聚合函数只接受数值")
        return _bounded(_FUNCTIONS[node.func.id](*args))

    def execute(statements):
        for node in statements:
            if isinstance(node, ast.Assign):
                values[node.targets[0].id] = evaluate(node.value)
            elif isinstance(node, ast.Return):
                return evaluate(node.value)
            else:
                result = execute(node.body if evaluate(node.test) else node.orelse)
                if result is not _NO_RETURN:
                    return result
        return _NO_RETURN

    try:
        return execute(statements)
    except (ArithmeticError, TypeError, IndexError, KeyError, ValueError) as exc:
        raise ValueError("Python 执行失败，请检查入参和函数表达式") from exc
