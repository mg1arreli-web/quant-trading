#!/usr/bin/env python3
"""Fail CI when production Python contains broker order-submission paths."""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
import tokenize
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]

_EXCLUDED_DIRECTORIES = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "docs",
        "tests",
    }
)
_EXCLUDED_FILES = frozenset({Path(__file__).resolve()})
_ORDER_ENDPOINT = re.compile(r"/(?:v\d+(?:\.\d+)?/)?orders(?:/|[?#:]|\b)", re.IGNORECASE)
_ORDER_ACTIONS = ("submit", "cancel", "replace", "close", "liquidate", "place", "create", "send", "delete")


@dataclass(frozen=True, order=True)
class Violation:
    path: Path
    line: int
    column: int
    rule: str
    message: str


def _qualified_name(node: ast.expr) -> tuple[str, ...] | None:
    if isinstance(node, ast.Name):
        return (node.id,)
    if isinstance(node, ast.Attribute):
        parent = _qualified_name(node.value)
        if parent is not None:
            return (*parent, node.attr)
    return None


def _static_string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _static_string(node.left)
        right = _static_string(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                parts.append("{value}")
            else:
                return None
        return "".join(parts)
    return None


def _is_order_action(name: str) -> bool:
    normalized = name.casefold()
    if normalized.startswith("liquidate"):
        return True
    if normalized.startswith("close") and ("position" in normalized or "all" in normalized):
        return True
    return "order" in normalized and normalized.startswith(_ORDER_ACTIONS)


def _static_getattr_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call) or _qualified_name(node.func) not in {("getattr",), ("builtins", "getattr")}:
        return None
    if len(node.args) < 2:
        return None
    return _static_string(node.args[1])


def _dangerous_callable_name(node: ast.AST) -> str | None:
    qualified_name = _qualified_name(node) if isinstance(node, ast.expr) else None
    if qualified_name is not None and _is_order_action(qualified_name[-1]):
        return qualified_name[-1]
    getattr_name = _static_getattr_name(node)
    if getattr_name is not None and _is_order_action(getattr_name):
        return getattr_name
    return None


def _bound_dangerous_aliases(tree: ast.AST) -> set[str]:
    aliases: set[str] = set()
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            value: ast.AST | None = None
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                value = node.value
                targets = list(node.targets)
            elif isinstance(node, ast.AnnAssign):
                value = node.value
                targets = [node.target]
            if value is None:
                continue
            qualified = _qualified_name(value) if isinstance(value, ast.expr) else None
            dangerous = _dangerous_callable_name(value)
            aliases_dangerous = qualified is not None and len(qualified) == 1 and qualified[0] in aliases
            if dangerous is None and not aliases_dangerous:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id not in aliases:
                    aliases.add(target.id)
                    changed = True
    return aliases


def _requests_bindings(tree: ast.AST) -> tuple[set[str], set[str], set[str]]:
    module_names = {"requests"}
    post_names: set[str] = set()
    request_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "requests" or alias.name.startswith("requests."):
                    module_names.add(alias.asname or alias.name.split(".", maxsplit=1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module is not None and (
            node.module == "requests" or node.module.startswith("requests.")
        ):
            for alias in node.names:
                bound_name = alias.asname or alias.name
                if alias.name == "post":
                    post_names.add(bound_name)
                elif alias.name == "request":
                    request_names.add(bound_name)
                else:
                    module_names.add(bound_name)

    return module_names, post_names, request_names


class _SubmissionVisitor(ast.NodeVisitor):
    def __init__(self, path: Path, tree: ast.AST) -> None:
        self.path = path
        self.violations: list[Violation] = []
        self._reported: set[tuple[int, str]] = set()
        self._requests_modules, self._requests_post, self._requests_request = _requests_bindings(tree)
        self._dangerous_aliases = _bound_dangerous_aliases(tree)

    def _report(self, node: ast.AST, rule: str, message: str) -> None:
        line = getattr(node, "lineno", 1)
        key = (line, rule)
        if key in self._reported:
            return
        self._reported.add(key)
        self.violations.append(
            Violation(
                path=self.path,
                line=line,
                column=getattr(node, "col_offset", 0) + 1,
                rule=rule,
                message=message,
            )
        )

    def visit_Import(self, node: ast.Import) -> None:
        if any(alias.name == "alpaca.trading" or alias.name.startswith("alpaca.trading.") for alias in node.names):
            self._report(node, "alpaca-trading-client", "alpaca.trading imports are forbidden in production")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        imports_trading = module == "alpaca.trading" or module.startswith("alpaca.trading.")
        imports_trading = imports_trading or (
            module == "alpaca" and any(alias.name == "trading" for alias in node.names)
        )
        imports_client = module.startswith("alpaca") and any(alias.name == "TradingClient" for alias in node.names)
        if imports_trading or imports_client:
            self._report(node, "alpaca-trading-client", "Alpaca TradingClient imports are forbidden in production")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        qualified_name = _qualified_name(node.func)
        if qualified_name is not None:
            callable_name = qualified_name[-1]
            if callable_name == "TradingClient":
                self._report(node, "alpaca-trading-client", "TradingClient construction is forbidden in production")
            if _is_order_action(callable_name):
                self._report(
                    node,
                    "broker-order-call",
                    f"call to broker order method {callable_name!r} is forbidden in production",
                )
            if len(qualified_name) == 1 and callable_name in self._dangerous_aliases:
                self._report(node, "broker-order-call", "call through a broker order-method alias is forbidden")
            if self._is_requests_post(qualified_name, node):
                self._report(node, "requests-post", "requests POST calls are forbidden in production")
            if callable_name in {"__import__", "import_module"} and node.args:
                module_name = _static_string(node.args[0])
                if module_name == "alpaca.trading" or (module_name or "").startswith("alpaca.trading."):
                    self._report(node, "alpaca-trading-client", "dynamic alpaca.trading imports are forbidden")
        dangerous_getattr = _static_getattr_name(node.func)
        if dangerous_getattr is not None and _is_order_action(dangerous_getattr):
            self._report(node, "broker-order-call", f"dynamic call to {dangerous_getattr!r} is forbidden")
        if isinstance(node.func, ast.Attribute) and node.func.attr == "post":
            self._report(node, "requests-post", "HTTP POST calls are forbidden in production")
        if isinstance(node.func, ast.Attribute) and node.func.attr == "request":
            method = self._request_method(node)
            if method is None or method.casefold() == "post":
                self._report(node, "requests-post", "dynamic or POST HTTP requests are forbidden in production")
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and _ORDER_ENDPOINT.search(node.value):
            self._report(node, "order-endpoint", "order endpoint strings are forbidden in production")

    def visit_BinOp(self, node: ast.BinOp) -> None:
        value = _static_string(node)
        if value is not None and _ORDER_ENDPOINT.search(value):
            self._report(node, "order-endpoint", "order endpoint strings are forbidden in production")
        self.generic_visit(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        value = _static_string(node)
        if value is not None and _ORDER_ENDPOINT.search(value):
            self._report(node, "order-endpoint", "order endpoint strings are forbidden in production")
        self.generic_visit(node)

    def _is_requests_post(self, qualified_name: tuple[str, ...], node: ast.Call) -> bool:
        if len(qualified_name) == 1:
            if qualified_name[0] in self._requests_post:
                return True
            if qualified_name[0] not in self._requests_request:
                return False
        else:
            if qualified_name[0] not in self._requests_modules:
                return False
            if qualified_name[-1] == "post":
                return True
            if qualified_name[-1] != "request":
                return False

        method = self._request_method(node)
        return method is None or method.casefold() == "post"

    @staticmethod
    def _request_method(node: ast.Call) -> str | None:
        method_node = node.args[0] if node.args else None
        for keyword in node.keywords:
            if keyword.arg == "method":
                method_node = keyword.value
                break
        return _static_string(method_node) if method_node is not None else None


def scan_source(source: str, path: str | Path = "<source>") -> list[Violation]:
    source_path = Path(path)
    try:
        tree = ast.parse(source, filename=str(source_path))
    except SyntaxError as error:
        return [
            Violation(
                path=source_path,
                line=error.lineno or 1,
                column=error.offset or 1,
                rule="python-syntax-error",
                message=error.msg,
            )
        ]

    visitor = _SubmissionVisitor(source_path, tree)
    visitor.visit(tree)
    return sorted(visitor.violations)


def scan_file(path: str | Path) -> list[Violation]:
    source_path = Path(path)
    with tokenize.open(source_path) as source_file:
        return scan_source(source_file.read(), source_path)


def find_python_files(paths: Iterable[str | Path]) -> list[Path]:
    files: set[Path] = set()
    for raw_path in paths:
        path = Path(raw_path).expanduser().resolve()
        if path.is_file():
            if path.suffix == ".py" and path not in _EXCLUDED_FILES:
                files.add(path)
            continue
        if not path.is_dir():
            raise FileNotFoundError(path)

        for directory, directory_names, file_names in os.walk(path):
            directory_names[:] = sorted(
                name
                for name in directory_names
                if name not in _EXCLUDED_DIRECTORIES and not name.startswith(".")
            )
            for file_name in sorted(file_names):
                candidate = Path(directory, file_name).resolve()
                if file_name.endswith(".py") and candidate not in _EXCLUDED_FILES:
                    files.add(candidate)
    return sorted(files)


def scan_paths(paths: Iterable[str | Path]) -> list[Violation]:
    violations: list[Violation] = []
    for path in find_python_files(paths):
        violations.extend(scan_file(path))
    return sorted(violations)


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPOSITORY_ROOT))
    except ValueError:
        return str(path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="files or directories to scan")
    arguments = parser.parse_args(argv)
    paths = arguments.paths or [REPOSITORY_ROOT]

    try:
        files = find_python_files(paths)
    except FileNotFoundError as error:
        print(f"submission guard: path does not exist: {error}", file=sys.stderr)
        return 2

    violations: list[Violation] = []
    for path in files:
        violations.extend(scan_file(path))
    violations.sort()

    if violations:
        print(f"Broker-submission guard found {len(violations)} violation(s):", file=sys.stderr)
        for violation in violations:
            print(
                f"{_display_path(violation.path)}:{violation.line}:{violation.column}: "
                f"[{violation.rule}] {violation.message}",
                file=sys.stderr,
            )
        return 1

    print(f"Broker-submission guard passed ({len(files)} production Python files scanned).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
