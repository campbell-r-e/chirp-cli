Prime yourself on this repository before doing any work.

Read these, in order:

1. `README.md` — the rebranded Warble readme. What this project is, what the `warble`
   command does, and how it relates to upstream CHIRP.
2. `CLAUDE.md` — the rules for working here. Branching, the PR gate, hardware safety,
   licensing, upstream sync, and where code is allowed to go. **These are binding.**
3. `docs/chirpcli-spec.md` — the design contract for warble's CLI: why it exists, the
   subcommand grammar, the JSON envelope, and the non-negotiable write-safety path
   (validate every channel via `import_logic.import_mem` → diff → `--confirm` → backup →
   write).
4. `chirp/cli/app.py` — the entry point and how a command module gets wired up
   (each module in `chirp/cli/commands/` exposes a `register(sub)`).
5. `chirp/cli/output.py` — the JSON envelope, human formatter, and exit codes. Every
   command speaks this contract; don't invent a second one.

Know these two names, because they are easy to confuse:

- **`warble`** (`chirp.cli.app:main`) — *this fork's* JSON-first subcommand CLI. This is
  the thing being built. It is the only installed command; the `chirpcli` alias was
  removed, and the argparse `prog` string reads `warble`.
- **`chirpc`** (`chirp/cli/main.py`, documented by `README.chirpc`) — *upstream's* old
  flag-based script, no longer installed as a command. Deliberately left untouched. Do not read `README.chirpc` unless the
  task is specifically about that legacy tool; it does not describe warble.

Then **list** (do not read in full):

- `chirp/cli/commands/` — the commands that exist.
- `chirp/services/` — the headless service layer (`query`, `bands`, `errors`). UI-agnostic
  operations shared by the CLI and the GUI; raises `ServiceError` subclasses that each
  frontend maps to its own contract. Risky logic belongs here, not in a command module.

Read an individual command or service module only when the task actually involves it —
reading all of them up front wastes context.

Two more, only when relevant:

- `docs/chirpcli-implementation.md` — file-by-file build guide, if you're adding to the CLI.
- `docs/rebrand-warble.md` — what the CHIRP → Warble rebrand deliberately deferred (snap,
  AppStream/desktop ids, upstream driver URLs) and why, if you're touching branding or
  packaging.

When you're done, report back:

- What this project is, and the relationship between the fork and upstream CHIRP.
- Which parts of the tree are warble's and which are upstream's.
- The difference between `warble` and `chirpc`.
- The command you must run before opening a PR.
- The one thing you must never do without asking first.

Do not make any changes as part of priming.
