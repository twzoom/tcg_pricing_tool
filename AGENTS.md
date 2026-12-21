# AGENTS.md

A small local desktop app that reprices a TCGplayer Seller Portal pricing export by the owner's rules and saves a CSV
to import back. The spec is `docs/spec.md`.

## Stack and layout

- uv, Python 3.12 or newer; Tkinter/ttk window; stdlib `csv`; openpyxl for Excel input only; tkinterdnd2 for file
  drop; platformdirs for the settings folder.
- `src/tcg_pricing_tool/pricing.py`: load, merge, rules, write. No GUI imports.
- `src/tcg_pricing_tool/gui.py`: the window, calling into `pricing.py`.
- `settings.json` in `platformdirs.user_config_dir("tcg_pricing_tool")`: price basis, minimum price, shipping rates,
  saved item sizes by TCGplayer Id.
- `tests/`: pytest on made-up rows in the export's layout and hand-made edge cases, never a copy of a real export.
- Run it with `uv run tcg-pricer`; tests with `uv run pytest`; all checks with `py-check --full`.
- No CI for now (`no_ci = true`): checks run locally.

## Workflow

Use py-flow for one issue per branch and worktree. Run `pr-flow paths <n>` from the main checkout
to find the project's rules, settings, local plan and worktree. Read the rules before starting.
Use the issue-work skill for implementation and pr-creation for shipping. Use issue-plan to plan ahead.
Use independent reviewers when required by the workflow.

## Rules

- Run `py-check` while coding. With no CI, `ship` runs the full suite locally. Add regression tests for fixes
  and tests for new behavior. Never bypass hooks.
- Use uv for Python commands. Write commit messages to a file and use `git commit -F <file>`.

## Gotchas

- The command is `tcg-pricer`, the package is `tcg_pricing_tool`.
- The window and dependencies (openpyxl, tkinterdnd2, platformdirs) arrive with the issues that need them.
- Tkinter ships with uv-managed Python; don't add system packages for it.
