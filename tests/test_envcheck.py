import contextlib
import io
import json
import os
import tempfile
import unittest

from envcheck.check import UsageError, check_repo
from envcheck.cli import main
from envcheck.scan import find_example, parse_example, scan_js, scan_python, scan_repo


def write(root, relpath, text):
    path = os.path.join(root, relpath)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


def names(hits):
    return sorted(name for name, _ in hits)


class PythonScanTests(unittest.TestCase):
    def test_subscript(self):
        self.assertEqual(names(scan_python('import os\nx = os.environ["A_KEY"]\n')), ["A_KEY"])

    def test_single_quotes(self):
        self.assertEqual(names(scan_python("import os\nx = os.environ['A_KEY']\n")), ["A_KEY"])

    def test_get_and_getenv(self):
        code = 'import os\na = os.environ.get("ONE")\nb = os.getenv("TWO", "x")\n'
        self.assertEqual(names(scan_python(code)), ["ONE", "TWO"])

    def test_from_os_import(self):
        code = 'from os import environ, getenv\na = environ["ONE"]\nb = getenv("TWO")\nc = environ.get("THREE")\n'
        self.assertEqual(names(scan_python(code)), ["ONE", "THREE", "TWO"])

    def test_line_numbers(self):
        hits = scan_python('import os\n\n\nx = os.getenv("LATE")\n')
        self.assertEqual(hits, [("LATE", 4)])

    def test_dynamic_name_is_ignored(self):
        self.assertEqual(scan_python("import os\nx = os.environ[name]\ny = os.getenv(name)\n"), [])

    def test_other_attributes_ignored(self):
        self.assertEqual(scan_python('import os\nx = os.path.join("A", "B")\ny = config.get("C")\n'), [])

    def test_syntax_error_returns_nothing(self):
        self.assertEqual(scan_python("def broken(:\n"), [])


class PythonAliasTests(unittest.TestCase):
    def test_module_alias(self):
        code = 'import os as o\na = o.environ["A"]\nb = o.getenv("B")\nc = o.environ.get("C")\n'
        self.assertEqual(names(scan_python(code)), ["A", "B", "C"])

    def test_environ_alias(self):
        code = 'from os import environ as env\na = env["A"]\nb = env.get("B")\n'
        self.assertEqual(names(scan_python(code)), ["A", "B"])

    def test_getenv_alias(self):
        code = 'from os import getenv as read\na = read("A")\n'
        self.assertEqual(names(scan_python(code)), ["A"])

    def test_alias_inside_a_function(self):
        code = 'def f():\n    import os as system\n    return system.getenv("A")\n'
        self.assertEqual(names(scan_python(code)), ["A"])

    def test_same_name_from_another_module_is_ignored(self):
        code = 'from config import environ as env\nimport json as o\nenv["A"]\no.getenv("B")\n'
        self.assertEqual(scan_python(code), [])


class JsDestructureTests(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(names(scan_js("const { PORT, HOST } = process.env;")), ["HOST", "PORT"])

    def test_rename_and_default(self):
        code = 'let { PORT: port = 3000, API_URL = "http://a,b" } = process.env'
        self.assertEqual(names(scan_js(code)), ["API_URL", "PORT"])

    def test_default_with_commas_in_a_call(self):
        self.assertEqual(names(scan_js("const { A = pick(x, y, z) } = process.env")), ["A"])

    def test_multiline_keeps_line_numbers(self):
        code = "const {\n  A, // first, not B\n  C,\n} = process.env;"
        self.assertEqual(scan_js(code), [("A", 2), ("C", 3)])

    def test_rest_is_skipped(self):
        self.assertEqual(names(scan_js("const { A, ...rest } = process.env")), ["A"])

    def test_other_objects_are_ignored(self):
        self.assertEqual(scan_js("const { A } = config;\nconst { B } = process.env.nested;"),
                         [("nested", 2)])

    def test_import_meta_env(self):
        code = 'a = import.meta.env.VITE_A; b = import.meta.env["VITE_B"];\nconst { VITE_C } = import.meta.env;'
        self.assertEqual(names(scan_js(code)), ["VITE_A", "VITE_B", "VITE_C"])

    def test_vite_builtins_are_not_reported(self):
        self.assertEqual(scan_js("if (import.meta.env.DEV) {}\nconst { MODE } = import.meta.env"), [])

    def test_optional_chaining(self):
        self.assertEqual(names(scan_js("import.meta.env?.VITE_A")), ["VITE_A"])


class JsScanTests(unittest.TestCase):
    def test_dot_and_bracket(self):
        code = 'const a = process.env.PORT;\nconst b = process.env["API_TOKEN"];\nconst c = process.env[\'OTHER\'];\n'
        self.assertEqual(names(scan_js(code)), ["API_TOKEN", "OTHER", "PORT"])

    def test_dynamic_bracket_ignored(self):
        self.assertEqual(scan_js("const a = process.env[name];\n"), [])

    def test_line_numbers(self):
        self.assertEqual(scan_js("\n\nconst a = process.env.LATE;\n"), [("LATE", 3)])


class ExampleParseTests(unittest.TestCase):
    def test_parses_keys_and_skips_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, ".env.example", "# comment\nA=1\n\nexport B=two\n  C = 3\n# D=4\nA=again\n")
            self.assertEqual(parse_example(path), {"A": 2, "B": 4, "C": 5})

    def test_find_example_prefers_env_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, ".env.sample", "A=1\n")
            self.assertTrue(find_example(tmp).endswith(".env.sample"))
            write(tmp, ".env.example", "A=1\n")
            self.assertTrue(find_example(tmp).endswith(".env.example"))

    def test_find_example_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(find_example(tmp))


class RepoScanTests(unittest.TestCase):
    def test_skips_vendored_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "app.py", 'import os\nos.getenv("REAL")\n')
            write(tmp, "node_modules/pkg/index.js", "process.env.VENDORED\n")
            write(tmp, "venv/lib/x.py", 'import os\nos.getenv("VENV_VAR")\n')
            self.assertEqual(sorted(scan_repo(tmp)), ["REAL"])

    def test_ignore_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "app.py", 'import os\nos.getenv("REAL")\n')
            write(tmp, "scripts/tool.py", 'import os\nos.getenv("SCRIPT_ONLY")\n')
            self.assertEqual(sorted(scan_repo(tmp, ignore_dirs=["scripts"])), ["REAL"])

    def test_counts_every_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("X")\n')
            write(tmp, "b.js", "process.env.X\n")
            self.assertEqual(len(scan_repo(tmp)["X"]), 2)


class CheckRepoTests(unittest.TestCase):
    def make_repo(self, tmp):
        write(tmp, "app.py", 'import os\nos.environ["KEPT"]\nos.getenv("MISSING_ONE")\nos.getenv("HOME")\n')
        write(tmp, "web/server.js", "process.env.MISSING_TWO\nprocess.env.KEPT\n")
        write(tmp, ".env.example", "KEPT=1\nSTALE=2\n")

    def test_finds_missing_and_unused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp)
            result = check_repo(tmp)
            self.assertEqual([i["name"] for i in result["undocumented"]], ["MISSING_ONE", "MISSING_TWO"])
            self.assertEqual([i["name"] for i in result["unused"]], ["STALE"])
            self.assertEqual(result["documented"], 2)

    def test_system_vars_not_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp)
            self.assertNotIn("HOME", [i["name"] for i in check_repo(tmp)["undocumented"]])

    def test_ignore_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp)
            result = check_repo(tmp, ignore_vars=["MISSING_ONE", "STALE"])
            self.assertEqual([i["name"] for i in result["undocumented"]], ["MISSING_TWO"])
            self.assertEqual(result["unused"], [])

    def test_missing_folder_and_example(self):
        with self.assertRaises(UsageError):
            check_repo("/definitely/not/here")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(UsageError):
                check_repo(tmp, example=os.path.join(tmp, "nope"))

    def test_first_read_location_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_repo(tmp)
            item = check_repo(tmp)["undocumented"][0]
            self.assertEqual((item["file"], item["line"]), ("app.py", 3))


class NoExampleFileTests(unittest.TestCase):
    def test_no_example_and_no_reads_is_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", "print('hello')\n")
            result = check_repo(tmp)
            self.assertIsNone(result["example"])
            self.assertEqual(result["undocumented"], [])

    def test_no_example_but_reads_reports_all_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("A")\nos.getenv("B")\n')
            result = check_repo(tmp)
            self.assertEqual([i["name"] for i in result["undocumented"]], ["A", "B"])


class CliTests(unittest.TestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_clean_repo_exit_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("A")\n')
            write(tmp, ".env.example", "A=1\n")
            code, out, _ = self.run_cli([tmp])
            self.assertEqual(code, 0)
            self.assertIn("OK", out)

    def test_missing_exit_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("A")\n')
            write(tmp, ".env.example", "B=1\n")
            code, out, _ = self.run_cli([tmp])
            self.assertEqual(code, 1)
            self.assertIn("[missing] A", out)
            self.assertIn("[note] B", out)

    def test_unused_only_fails_with_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("A")\n')
            write(tmp, ".env.example", "A=1\nB=2\n")
            self.assertEqual(self.run_cli([tmp])[0], 0)
            code, out, _ = self.run_cli([tmp, "--strict"])
            self.assertEqual(code, 1)
            self.assertIn("[unused] B", out)

    def test_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("A")\n')
            write(tmp, ".env.example", "B=1\n")
            code, out, _ = self.run_cli([tmp, "--json"])
            data = json.loads(out)
            self.assertEqual(code, 1)
            self.assertEqual(data["undocumented"][0]["name"], "A")
            self.assertEqual(data["problems"], 1)

    def test_no_example_file_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", "print('hi')\n")
            code, out, _ = self.run_cli([tmp])
            self.assertEqual(code, 0)
            self.assertIn("reads no environment variables", out)
            write(tmp, "b.py", 'import os\nos.getenv("NEEDED")\n')
            code, out, _ = self.run_cli([tmp])
            self.assertEqual(code, 1)
            self.assertIn("no .env.example", out)
            self.assertIn("[missing] NEEDED", out)

    def test_missing_example_flag_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = self.run_cli([tmp, "--example", os.path.join(tmp, "nope")])
            self.assertEqual(code, 2)
            self.assertIn("example file not found", err)

    def test_usage_error_exit_2(self):
        code, _, err = self.run_cli(["/definitely/not/here"])
        self.assertEqual(code, 2)
        self.assertIn("not a folder", err)

    def test_custom_example_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.py", 'import os\nos.getenv("A")\n')
            write(tmp, "config/vars.txt", "A=1\n")
            code, _, _ = self.run_cli([tmp, "--example", os.path.join(tmp, "config", "vars.txt")])
            self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
