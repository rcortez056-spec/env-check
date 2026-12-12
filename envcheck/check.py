"""Compare the variables a repo reads with the variables its example file lists."""

import os

from .scan import SYSTEM_VARS, find_example, parse_example, scan_repo


class UsageError(Exception):
    """The repo or example file could not be found."""


def check_repo(root, example=None, ignore_dirs=(), ignore_vars=()):
    """Return a result dict with the undocumented and unused variables."""
    if not os.path.isdir(root):
        raise UsageError("not a folder: %s" % root)
    if example is None:
        example = find_example(root)
    elif not os.path.isfile(example):
        raise UsageError("example file not found: %s" % example)

    skip_vars = set(SYSTEM_VARS) | set(ignore_vars)
    used = scan_repo(root, ignore_dirs)
    documented = parse_example(example) if example else {}

    undocumented = []
    for name in sorted(used):
        if name in documented or name in skip_vars:
            continue
        file, line = used[name][0]
        undocumented.append({"name": name, "file": file, "line": line, "reads": len(used[name])})

    unused = []
    for name in sorted(documented):
        if name in used or name in skip_vars:
            continue
        unused.append({"name": name, "line": documented[name]})

    return {
        "example": _display(root, example),
        "documented": len(documented),
        "read_in_code": len([n for n in used if n not in SYSTEM_VARS]),
        "undocumented": undocumented,
        "unused": unused,
    }


def _display(root, example):
    """The example file as a short name: relative to the repo when it is inside it."""
    if example is None:
        return None
    root_abs, example_abs = os.path.abspath(root), os.path.abspath(example)
    if os.path.commonpath([root_abs, example_abs]) == root_abs:
        return os.path.relpath(example_abs, root_abs)
    return example
