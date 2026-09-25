# Warble

**A friendlier way to program your radio.**

Warble is a JSON-first command-line tool for safely loading channels,
settings, and boot screens onto amateur & GMRS radios.
It sequences the safe path for you — back up first, query nearby repeaters,
merge stock lists, validate every channel against your exact model, preview the
diff, then write — and every command speaks a stable JSON envelope with
predictable exit codes, so it drives cleanly from scripts and agents.

```console
$ warble --json program uv5rm.img muncie.csv \
    --radio Baofeng_5RM --port /dev/cu.usbserial-AL064LY2 --confirm
{"status":"ok","command":"program","data":{"written":35,"backup":"uv5rm.bak.img"}}
```

Warble is headless: `pip install warble` gives you a working CLI on any
platform, with no wxPython and no desktop app. The older `chirpcli` and
`chirpc` commands still work as aliases.

## Based on CHIRP

Warble is a fork of **[CHIRP](https://chirpmyradio.com)**, created by Dan Smith
(KK7DS) and contributors, and remains GPL-3.0-only. The huge, actively
maintained CHIRP radio-driver base is the heart of this project; the importable
Python package is kept named `chirp` so upstream updates continue to merge. See
[`NOTICE`](NOTICE) for full attribution.

When submitting PRs, please see
[this file](.github/pull_request_template.md) for rules and guidelines.
