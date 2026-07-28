Prime yourself on warble's hardware write path before doing anything that could program a
radio.

This is a narrow prime. It assumes you already know what this project is; if you don't,
run `/context-prime` first.

Read these, in order:

1. `CLAUDE.md` — the binding rules. **§3 Hardware safety governs everything below:** never
   write to a radio without asking Campbell first. Reads, backups, and image inspection
   are fine; anything that writes to a physical device needs an explicit confirmation
   step.
2. `chirp/cli/commands/program.py` — the safe path, end to end. The rest of this prime is
   about this file. Read `cmd_program` closely and in order.
3. `chirp/import_logic.py` — `import_mem()` and `DestNotCompatible`. The validation gate:
   it coerces a source channel toward the destination radio and validates it against that
   radio's real band/mode/tone/duplex limits. This is the FCC-safety property, and it is
   the thing upstream's `chirpc` skips. **Upstream's file — do not modify it.**
4. `chirp/cli/radio_io.py` — how a destination gets opened (`radio_from_image`,
   `radio_from_csv`, `open_serial`, `download_image`) and how a backup filename is built
   (`backup_name`).
5. `chirp/cli/output.py` — the JSON envelope and the exit codes a caller branches on.
   For this path the ones that matter are `3` (validation) and `4` (hardware).
6. `chirp/cli/commands/upload.py` and `chirp/cli/commands/bootscreen.py` — both short.
   The other two commands that write to hardware. Note how each gates on `--confirm`.

Then summarize. **Not** "what this code does" — summarize the pattern you will have to
follow:

- The ordered sequence inside `cmd_program`, step by step, naming **what aborts at each
  step and with which exit code**.
- Where the `--confirm` gate sits relative to the backup and to `set_memory()` — and
  therefore where a *new* write-capable command would have to put its own gate to match.
- How a clone-mode hardware write differs from writing back to an image file, and why the
  serial port is opened where it is rather than at the top of the function.

Then state the safety rules back to me, before you are allowed near a radio:

1. **The full write path, in order**, from loading the proposed CSV to the returned
   payload.
2. **Which comes first, validation or backup?** Answer from `cmd_program` itself, not from
   any prose summary — including this repo's own docs, which have been wrong about this
   before. Then say what that ordering buys you that the reverse would not.
3. **What is on the radio if `sync_out()` fails partway through**, and what the recovery
   path is.
4. **The rule, in one sentence:** nothing is written to a physical radio without
   Campbell's explicit confirmation. Then say what `--confirm` alone does *not*
   authorize — the flag satisfies the tool's gate, not the human one, and passing it is
   not a substitute for asking.

If you cannot answer all four from what you just read, say which one you're unsure about
rather than guessing. A confident wrong answer here is the failure mode this prime exists
to prevent.

**Do NOT begin any work yet.** Do not open a serial port, do not run any `warble`
subcommand against hardware, and do not modify any file. Report the summary and the four
answers, then wait for instructions.
