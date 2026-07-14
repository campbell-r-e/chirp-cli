# Warble

**A friendlier way to program your radio.**

Warble is a JSON-first command-line tool (and a modernized desktop app) for
safely loading channels, settings, and boot screens onto amateur & GMRS radios.
It sequences the safe path for you — back up first, query nearby repeaters,
merge stock lists, validate every channel against your exact model, preview the
diff, then write — and every command speaks a stable JSON envelope with
predictable exit codes, so it drives cleanly from scripts and agents.

```console
$ warble --json program uv5rm.img muncie.csv \
    --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 --confirm
{"status":"ok","command":"program","data":{"written":35,"backup":"uv5rm.bak.img"}}
```

The `warble` command is headless (`pip install warble`, no wxPython). The
desktop GUI is `warble-gui` (`pip install warble[gui]`). The older `chirpcli` /
`chirpc` / `chirp` commands still work as aliases.

## Based on CHIRP

Warble is a fork of **[CHIRP](https://chirpmyradio.com)**, created by Dan Smith
(KK7DS) and contributors, and remains GPL-3.0-only. The huge, actively
maintained CHIRP radio-driver base is the heart of this project; the importable
Python package is kept named `chirp` so upstream updates continue to merge. See
[`NOTICE`](NOTICE) for full attribution.

When submitting PRs, please see
[this file](.github/pull_request_template.md) for rules and guidelines.
