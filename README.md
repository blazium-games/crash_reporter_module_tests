# Crash Reporter Module Tests

<p align="center"><img src=".github/readme/card.png" width="100%" alt="Crash Reporter module tests for Blazium Engine"></p>

**Crash Reporter:** Writes a minidump and a JSON sidecar when the game crashes, so the Blazium Crash Reporter can send it with the player's consent.

Main classes: `CrashReporter`.

## Watch it run

<a href="https://github.com/blazium-games/blazium-assets/blob/main/Marketing/Videos/modules/module-crash-reporter-walkthrough.mp4"><img src=".github/readme/results.png" width="100%" alt="The Crash Reporter tests running on Blazium 0.9.83"></a>

Recorded on 2026-12-19 with the released Blazium 0.9.83 editor for Windows (Godot 4.8 line): **The smoke test finished without errors.** [Watch the walkthrough](https://github.com/blazium-games/blazium-assets/blob/main/Marketing/Videos/modules/module-crash-reporter-walkthrough.mp4) (23 s). It shows the test files, the code of one test and the real run, with nothing typed by hand.

Run the same tests yourself from this folder. The [Blazium CLI](https://blazium.app/download/cli) downloads the exact editor version and gives you its path, so you test on the same build as the recording:

```bash
blazium-cli install 0.9.83
"$(blazium-cli editors path 0.9.83)" --headless --path . -s run_tests.gd
```

In PowerShell:

```powershell
blazium-cli install 0.9.83
& (blazium-cli editors path 0.9.83) --headless --path . -s run_tests.gd
```

To try another build, install it by version number (`blazium-cli install <version>`) and pass that number to `editors path`. `blazium-cli editors` lists what you have installed.

A test suite and example project for the **CrashReporter** module built for the [Blazium Engine](https://github.com/blazium-games/blazium).

## Features

- Headless `run_tests.gd` checks that the singleton exists and, when Breakpad is compiled in, that `write_minidump()` writes a `.dmp` and sidecar `.json`.
- Interactive scene with Write minidump, Open sidecar, and Crash now.

Do **not** call `induce_crash()` from headless tests.

## Requirements

- A Blazium editor built with `editor_crash_reporter=yes`, or an export template built with `crash_reporter=yes`.
- Optional full loop: [example_crash_reporter_project](https://github.com/blazium-games/example_crash_reporter_project) and [example_crash_reporter_server](https://github.com/blazium-games/example_crash_reporter_server).

Set `application/crash_reporter/endpoint` and `application/crash_reporter/app_id` in Project Settings before using Open sidecar against a local ingest server.

## Running Tests

```bash
blazium --headless --path . -s run_tests.gd
```

## Check a release

`release_check` takes the public files of a Blazium release and lets a small game crash: on the main thread, on a worker thread, with a script error, after a no, and before the player chose. It also puts a stand-in for the crash window beside the game, and checks that the window opens once for a crash. A game that stands still for 7 seconds must write one report, but not in a minimized window and not at a breakpoint of the debugger. A game that is ended by force must tell it once at a later start, also when it has the Blazium Games addon (from the first engine that can do this). It compares each report with what a stand-in on the same computer receives over HTTPS. The game trusts only a certificate that is made for the run. Nothing is sent to Blazium Games.

For macOS there is no editor in a release. A Linux runner exports the games (`--mac-games FOLDER`), and a Mac with Apple silicon and one with Intel run them (`--prepared FOLDER`). There it also checks that the game goes on when a program that it started crashes, and that an abort signal from outside ends the game.

```bash
python release_check/check.py                  # the newest release
python release_check/check.py --tag v0.9.142   # one release
```

It needs Python 3.12 or newer and no other package, on Windows or Linux (64 bit). On Linux the minimized window needs a screen with a window manager, for example Xvfb and Openbox. Two small windows open for a few seconds. To check your own build, pass `--editor`, `--template` and `--debug-template`. `--addon` takes the folder `addons/blazium_games` of [games_plugin](https://github.com/blazium-games/games_plugin).

The workflow **Crash reports of a release** runs it on Windows and Linux once a day and checks each new release until everything is right. You can also start it by hand with a version, or with the number of a build run of the engine, to check its Windows build before it is released.

- `features.json` lists the crash features that no later release may lose. Add new ones after a release has them. Each run prints the full list.
- `known.json` lists faults of released versions, with the last version that has them. Every later version has to be right.

## The shared report format

`report_format/report-format-v1.json` has one example of each report that the engine, the Blazium Crash Reporter and the Unity package send. Each of them, and the service, tests against a copy of this file. The release check compares the real reports of a release with it.

To change the format, change this file first, then copy it to `static/schemas` in games_docs and to `tests` in games_unity and blazium_crash_reporter. The workflow fails when a copy is different. A new field goes into `optional` until every supported version sends it. The Unreal plugin sends no crash or error reports.

## License

MIT — see [LICENSE](LICENSE).
