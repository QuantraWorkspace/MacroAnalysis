# py/macro_terminal

Backend Python packages: `core` (config, HTTP, logging, secrets, dates, series IDs), `sources` (data feeds),
`models` (scoring, backtests, accuracy), `briefs` (text generation), `scheduler` (feed runner).
Each module keeps a compatibility shim at its old `scripts/<name>.py` path; modules import each other by flat
name (`from config import ...`) through those shims. `scripts/test_import_cycles.py` fails on any import cycle.

## Known limits

- **Bare imports.** Modules use flat names (`import live_data`), not `macro_terminal.sources.live_data`. They only resolve
  with `scripts/` on `sys.path`, which is true when running a script or the tests from `scripts/`. Importing a
  `macro_terminal.*` module from elsewhere needs `scripts/` on the path first.
- **runpy double load.** Running `scripts/<name>.py` runs the module as `__main__` via `runpy`. If that code
  (directly or through another module) also imports `<name>` by its flat name, a second copy of the module is
  loaded, so module-level state is not shared between the two. This matches what running the original script
  directly did; keep CLI entry code inside `if __name__ == '__main__':`.
- **Logging fallback.** `log_util.install()` without `log_file` uses `config.LOG_FILE`, loading `config` with
  `importlib` at call time. That is a runtime dependency the static cycle test does not count, on purpose: the
  import graph stays `config -> log_util`.
