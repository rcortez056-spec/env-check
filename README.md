# env-check

![tests](https://github.com/rcortez056-spec/env-check/actions/workflows/tests.yml/badge.svg)

Will a stranger be able to run your code after they clone it?

env-check reads your Python and JavaScript/TypeScript files, finds every environment variable they read (like `os.environ["API_KEY"]` or `process.env.PORT`), and compares that list with your `.env.example`. If the code needs a variable the example doesn't list, you get its name and the file and line where it is read.

Standard library only. Nothing is installed, and your code is never run, only read.

## Use it

```bash
python -m envcheck path/to/repo
```

Run it from this repo's folder, or put the `envcheck/` folder where Python can find it. With no path it checks the current folder. It looks for `.env.example`, then `.env.sample`, then `.env.template`.

Example, on a small made-up project where three variables were added to the code but never to `.env.example`:

```
.env.example: 4 variable(s) listed, 6 read in code
  [missing] API_TOKEN  ->  read at server.js:2 but not listed in .env.example
  [missing] AWS_REGION  ->  read at app/main.py:7 but not listed in .env.example
  [missing] STRIPE_KEY  ->  read at app/main.py:5 but not listed in .env.example
  [note] OLD_TOKEN  ->  listed at line 4 but never read in code
3 problem(s) found
```

The exit code is 0 when everything the code reads is listed, 1 when something is missing, and 2 when the folder or the `--example` file can't be found. That lets it run in a script or a CI job.

Options:

| Option | What it does |
|--------|--------------|
| `--example FILE` | Use a different example file |
| `--ignore-dir NAME` | Skip folders with this name (repeat as needed) |
| `--ignore-var NAME` | Never report this variable (repeat as needed) |
| `--strict` | Also fail when `.env.example` lists a variable the code never reads |
| `--json` | Print the result as JSON |

## What it finds

| In the code | Found as a read of `NAME` |
|-------------|---------------------------|
| `os.environ["NAME"]`, `os.environ.get("NAME")`, `os.getenv("NAME")` | Python, including `from os import environ, getenv` and renamed imports like `import os as o` |
| `process.env.NAME`, `process.env["NAME"]`, `const { NAME } = process.env` | `.js` `.jsx` `.mjs` `.cjs` `.ts` `.tsx` |
| `import.meta.env.NAME` and the same forms | Vite style. Its built-ins `MODE`, `DEV`, `PROD`, `SSR` and `BASE_URL` are not reported |

Folders like `node_modules`, `venv`, `.git`, `dist` and `build` are skipped. System variables like `PATH` and `HOME` are never reported.

## Honest limits

- It reads names only. It does not check values, and it does not read your real `.env`.
- Names built while the program runs, like `os.environ[name]`, can't be seen.
- Not followed: copies of the whole environment like `dict(os.environ)` or `const env = process.env`.
- JavaScript is matched as text, so a `process.env.NAME` inside a comment or a string counts as a read.
- Only Python and JavaScript/TypeScript files are scanned. Other languages, Dockerfiles and CI files are not.
- It is not a secret scanner. It does not look for keys committed to the repo or its history.
- Tested on Python 3.11, 3.12 and 3.13. Not tested on other versions.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```
