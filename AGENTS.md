# AGENTS.md

A small local desktop app that reprices a TCGplayer Seller Portal pricing export by the owner's rules and saves a CSV
to import back. The spec is `docs/spec.md`.

## Stack and layout

- uv, Python 3.12 or newer; Tkinter/ttk window; stdlib `csv`; openpyxl for Excel input only; tkinterdnd2 for file
  drop; platformdirs for the settings folder; Playwright to drive the installed Chrome or Edge.
- `src/tcg_pricing_tool/pricing.py`: load, merge, rules, write. No GUI imports.
- `src/tcg_pricing_tool/preview.py`: the preview table's columns, search, sort and summary text. No GUI imports.
- `src/tcg_pricing_tool/gui.py`: the window, calling into `pricing.py`, `preview.py`, `options.py`, `settings.py` and
  `portal.py`.
- `src/tcg_pricing_tool/options.py`: option parsing, product line filter and change text for the window. No GUI imports.
- `src/tcg_pricing_tool/settings.py`: `settings.json` load, check and save. No GUI imports.
- `src/tcg_pricing_tool/portal.py`: the Seller Portal download and upload through a browser. No GUI imports. Never
  handles a password and never presses Move to Live.
- `browser-profile` in `platformdirs.user_data_dir("tcg_pricing_tool")`: the browser's own files, sign-in included.
- `settings.json` in `platformdirs.user_config_dir("tcg_pricing_tool")`: price basis, minimum price, shipping rates,
  saved item sizes by TCGplayer Id.
- `tests/`: pytest on made-up rows in the export's layout and hand-made edge cases, never a copy of a real export.
- Run it with `just run`; tests with `uv run pytest`; all checks with `py-check --full`.
- CI (`.github/workflows/ci.yml`, one Ubuntu job on pull requests) runs the full suite; `merge.yml` merges
  `merge:auto` PRs once it passes. No test opens a window: `tests/test_gui.py` only inspects the module, and
  `tests/test_portal.py` drives a hidden browser against a made-up portal on localhost (skipped without Chrome or
  Edge). No test or check contacts TCGplayer.

## Workflow

Use py-flow for one issue per branch and worktree. Run `pr-flow paths <n>` from the main checkout
to find the project's rules, settings, local plan and worktree. Read the rules before starting.
Use the issue-work skill for implementation and pr-creation for shipping. Use issue-plan to plan ahead.
Use independent reviewers when required by the workflow.

## Rules

- Run `py-check` while coding. CI runs the full suite and `ship` only what CI cannot. Add regression tests for fixes
  and tests for new behavior. Never bypass hooks.
- Use uv for Python commands. Write commit messages to a file and use `git commit -F <file>`.
- Never run bare `python`, `python3` or `pip`, heredocs and pipes included: a hook blocks the whole command. Use
  `uv run --no-project --python ">=3.14" python -` for scripts, or `uv run python` when the project's packages are
  needed.

## Gotchas

- The command is `tcg-pricer`, the package is `tcg_pricing_tool`.
- Tkinter ships with uv-managed Python; don't add system packages for it.
