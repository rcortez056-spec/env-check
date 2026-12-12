"""Find environment variable reads in source files and variables listed in an example file."""

import ast
import os
import re

PY_EXT = {".py"}
JS_EXT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}

SKIP_DIRS = {
    ".git", "node_modules", "venv", ".venv", "env", "__pycache__",
    "dist", "build", ".next", ".tox", ".mypy_cache", ".pytest_cache", "site-packages",
}

# Variables the operating system or shell provides. Never worth documenting.
SYSTEM_VARS = {"PATH", "HOME", "USER", "PWD", "SHELL", "LANG", "TERM", "TMPDIR", "TZ", "LOGNAME"}

EXAMPLE_NAMES = (".env.example", ".env.sample", ".env.template", "env.example")

_JS_DOT = re.compile(r"\bprocess\.env\.([A-Za-z_][A-Za-z0-9_]*)")
_JS_BRACKET = re.compile(r"\bprocess\.env\[\s*(['\"])([A-Za-z_][A-Za-z0-9_]*)\1\s*\]")
_EXAMPLE_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def find_example(root):
    """Return the path of the first example env file found in root, or None."""
    for name in EXAMPLE_NAMES:
        path = os.path.join(root, name)
        if os.path.isfile(path):
            return path
    return None


def parse_example(path):
    """Return {variable name: line number} for each KEY= line in an example env file."""
    found = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, start=1):
            if line.lstrip().startswith("#"):
                continue
            match = _EXAMPLE_LINE.match(line)
            if match and match.group(1) not in found:
                found[match.group(1)] = number
    return found


def _str_arg(call):
    """The first positional argument of a call, if it is a plain string."""
    if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
        return call.args[0].value
    return None


def _is_os_environ(node):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    ) or (isinstance(node, ast.Name) and node.id == "environ")


def scan_python(text):
    """Return [(name, line)] for os.environ[...], os.environ.get(...) and os.getenv(...)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and _is_os_environ(node.value):
            key = node.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                hits.append((key.value, node.lineno))
        elif isinstance(node, ast.Call):
            func = node.func
            name = _str_arg(node)
            if name is None:
                continue
            is_get = isinstance(func, ast.Attribute) and func.attr in ("get", "pop", "setdefault") and _is_os_environ(func.value)
            is_getenv = (
                isinstance(func, ast.Attribute) and func.attr == "getenv"
                and isinstance(func.value, ast.Name) and func.value.id == "os"
            ) or (isinstance(func, ast.Name) and func.id == "getenv")
            if is_get or is_getenv:
                hits.append((name, node.lineno))
    return hits


def scan_js(text):
    """Return [(name, line)] for process.env.NAME and process.env["NAME"]."""
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match in _JS_DOT.finditer(line):
            hits.append((match.group(1), number))
        for match in _JS_BRACKET.finditer(line):
            hits.append((match.group(2), number))
    return hits


def scan_repo(root, ignore_dirs=()):
    """Return {variable name: [(relative file, line), ...]} for every read found under root."""
    skip = SKIP_DIRS | set(ignore_dirs)
    used = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for filename in sorted(files):
            ext = os.path.splitext(filename)[1].lower()
            if ext not in PY_EXT and ext not in JS_EXT:
                continue
            path = os.path.join(folder, filename)
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
            except OSError:
                continue
            hits = scan_python(text) if ext in PY_EXT else scan_js(text)
            rel = os.path.relpath(path, root)
            for name, line in hits:
                used.setdefault(name, []).append((rel, line))
    return used
