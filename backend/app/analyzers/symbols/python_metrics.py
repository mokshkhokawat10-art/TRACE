"""Lightweight metrics for Python functions, computed from the AST.

All traversals are iterative, so deeply nested expressions cannot exhaust the
recursion limit. Nested functions and classes are measured separately and are
excluded from their parent's numbers.
"""

from __future__ import annotations

import ast

from app.models.symbols import SymbolMetrics

_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_DECISIONS = (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.match_case)
_NESTING = tuple(
    node_type
    for node_type in (
        ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, getattr(ast, "TryStar", None),
        ast.With, ast.AsyncWith, ast.Match,
    )
    if node_type is not None
)


def function_metrics(node: ast.FunctionDef | ast.AsyncFunctionDef, *, has_receiver: bool) -> SymbolMetrics:
    """Metrics for one function. ``has_receiver`` drops an implicit ``self``/``cls`` from the parameter count."""
    args = node.args
    positional = len(args.posonlyargs) + len(args.args)
    parameters = positional + len(args.kwonlyargs) + (args.vararg is not None) + (args.kwarg is not None)
    if has_receiver and positional:
        parameters -= 1
    complexity, depth = _complexity_and_nesting(node.body)
    return SymbolMetrics(
        line_count=(node.end_lineno or node.lineno) - node.lineno + 1,
        parameter_count=parameters,
        nesting_depth=depth,
        cyclomatic_complexity=complexity,
    )


def _complexity_and_nesting(body: list[ast.stmt]) -> tuple[int, int]:
    complexity = 1
    deepest = 0
    # (node, nesting level of the block that contains it)
    stack: list[tuple[ast.AST, int]] = [(statement, 0) for statement in reversed(body)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, _NESTED_SCOPES):
            continue
        if isinstance(node, _DECISIONS):
            complexity += 1
        elif isinstance(node, ast.BoolOp):
            complexity += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            complexity += 1 + len(node.ifs)

        if not isinstance(node, _NESTING):
            stack.extend((child, depth) for child in ast.iter_child_nodes(node))
            continue
        inner = depth + 1
        deepest = max(deepest, inner)
        if isinstance(node, ast.If) and len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            # ``elif``: the chained If sits at the same level as this one.
            stack.append((node.orelse[0], depth))
            children = [child for child in ast.iter_child_nodes(node) if child is not node.orelse[0]]
        else:
            children = list(ast.iter_child_nodes(node))
        stack.extend((child, inner) for child in children)
    return complexity, deepest
