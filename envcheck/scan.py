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

# Values Vite itself provides on import.meta.env.
VITE_BUILTINS = {"MODE", "DEV", "PROD", "SSR", "BASE_URL"}

_JS_SOURCE = r"\b(process\.env|import\.meta\.env)"
_JS_DOT = re.compile(_JS_SOURCE + r"(?:\?\.|\.)([A-Za-z_][A-Za-z0-9_]*)")
_JS_BRACKET = re.compile(_JS_SOURCE + r"\[\s*(['\"])([A-Za-z_][A-Za-z0-9_]*)\2\s*\]")
_JS_DESTRUCTURE = re.compile(
    r"\b(?:const|let|var)\s*\{((?:[^{}]|\{[^{}]*\})*)\}\s*(?::\s*\w+\s*)?=\s*"
    r"(process\.env|import\.meta\.env)\b(?![.\[?])")
_JS_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_JS_KEY = re.compile(r"""\s*(['"]?)([A-Za-z_][A-Za-z0-9_]*)\1\s*(?::|=|$)""")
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


def _import_names(tree):
    """The names `os`, `os.environ` and `os.getenv` are imported under in this file."""
    modules, environs, getenvs = {"os"}, {"environ"}, {"getenv"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname for a in node.names if a.name == "os" and a.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "os" and node.level == 0:
            for alias in node.names:
                if alias.name == "environ":
                    environs.add(alias.asname or alias.name)
                elif alias.name == "getenv":
                    getenvs.add(alias.asname or alias.name)
    return modules, environs, getenvs


def scan_python(text):
    """Return [(name, line)] for os.environ[...], os.environ.get(...) and os.getenv(...),
    including when `os`, `environ` or `getenv` are imported under another name."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    modules, environs, getenvs = _import_names(tree)

    def is_module(node):
        return isinstance(node, ast.Name) and node.id in modules

    def is_environ(node):
        if isinstance(node, ast.Attribute):
            return node.attr == "environ" and is_module(node.value)
        return isinstance(node, ast.Name) and node.id in environs

    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and is_environ(node.value):
            key = node.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                hits.append((key.value, node.lineno))
        elif isinstance(node, ast.Call):
            func = node.func
            name = _str_arg(node)
            if name is None:
                continue
            is_get = isinstance(func, ast.Attribute) and func.attr in ("get", "pop", "setdefault") and is_environ(func.value)
            is_getenv = (
                isinstance(func, ast.Attribute) and func.attr == "getenv" and is_module(func.value)
            ) or (isinstance(func, ast.Name) and func.id in getenvs)
            if is_get or is_getenv:
                hits.append((name, node.lineno))
    return hits


def _top_level_parts(body):
    """Split the inside of `{ ... }` at commas that are not inside brackets or quotes.
    Returns [(offset, part)]."""
    parts, depth, quote, start, i = [], 0, "", 0, 0
    while i < len(body):
        char = body[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = ""
        elif char in "'\"`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append((start, body[start:i]))
            start = i + 1
        i += 1
    parts.append((start, body[start:]))
    return parts


def _blank(match):
    """Replace a comment with spaces so line numbers do not move."""
    return re.sub(r"[^\n]", " ", match.group(0))


def _destructured(text):
    """[(name, line, source)] for `const { A, B: b, C = "x" } = process.env`."""
    hits = []
    for match in _JS_DESTRUCTURE.finditer(text):
        body = _JS_COMMENT.sub(_blank, match.group(1))
        for offset, part in _top_level_parts(body):
            key = _JS_KEY.match(part)
            if key:
                position = match.start(1) + offset + key.start(2)
                hits.append((key.group(2), text.count("\n", 0, position) + 1, match.group(2)))
    return hits


def scan_js(text):
    """Return [(name, line)] for process.env and import.meta.env reads: dot, bracket and
    destructuring. Vite's built-in import.meta.env values are not reported."""
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        for match in _JS_DOT.finditer(line):
            hits.append((match.group(2), number, match.group(1)))
        for match in _JS_BRACKET.finditer(line):
            hits.append((match.group(3), number, match.group(1)))
    hits += _destructured(text)
    return [(name, line) for name, line, source in sorted(hits, key=lambda h: h[1])
            if not (source == "import.meta.env" and name in VITE_BUILTINS)]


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
