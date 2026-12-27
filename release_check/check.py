"""Lets a small game crash with the public files of a Blazium release, and compares
what the engine wrote with what a stand-in on this computer receives.

    python check.py                    the newest release
    python check.py --tag v0.9.142     one release
    python check.py --editor E --template T --debug-template D    your own build

A release has no macOS editor. Linux exports the games for the Mac, which then runs them:
    python check.py --mac-games FOLDER     on Linux; with --editor, --template is a macos.zip
    python3 check.py --prepared FOLDER     on the Mac

Nothing goes to Blazium Games: the game stops when its address is not the stand-in."""

import argparse
import json
import os
import pathlib
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import minidump
import release_files
from stand_in import StandIn, certificate

HERE = pathlib.Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
SYSTEM = "Windows" if WINDOWS else "macOS" if MAC else "Linux"
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
APP, BUILD = "00000000-0000-4000-8000-000000000566", "release-check"
LINE = "Player wrote to"
SECRETS = ("someone@example.com", "abcdefgh12345678")
FORMAT = json.loads((HERE.parent / "report_format" / "report-format-v1.json").read_text(encoding="utf-8"))
results = []


def known(case):
    """Why this may fail in this release. A later release has to be right."""
    if not name.startswith("v"):
        return ""
    number = [int(n) for n in name[1:].split(".")]
    return next((k["why"] for k in json.loads((HERE / "known.json").read_text())
                 if k["case"] == case and k["system"] == SYSTEM and number <= [int(n) for n in k["until"].split(".")]), "")


def check(case, what, good, detail=""):
    result = "right" if good else "known" if known(case) else "wrong"
    results.append({"case": case, "what": what, "result": result, "detail": "" if good else known(case) or str(detail)[:300]})
    print(f"{result}  {case}: {what}" + ("" if good else f" ({results[-1]['detail']})"), flush=True)
    return bool(good)


def fetch(args, work):
    info = release_files.release(args.tag)
    print("Release", info["tag_name"])
    with release_files.open_zip(release_files.asset(info, "_windows.64bit.zip" if WINDOWS else "_linux.x86_64.zip"), work, args.whole) as z:
        editor = z.extract(max(z.infolist(), key=lambda f: f.file_size), work)
    with release_files.open_zip(release_files.asset(info, "_export_templates.tpz"), work, args.whole) as z:
        # One file holds both templates for macOS, each for both processors.
        wanted = "macos.zip" if args.mac_games else "windows_{}_x86_64.exe" if WINDOWS else "linux_{}.x86_64"
        template, debug = (z.extract(next(f for f in z.infolist() if f.filename.split("/")[-1] == wanted.format(kind)), work) for kind in ("release", "debug"))
        if args.android:
            z.extract(next(f for f in z.infolist() if f.filename.split("/")[-1] == "android_release.apk"), args.android)
    for path in (editor, template, debug):
        os.chmod(path, 0o755)
    for archive in work.glob("*.tpz"):
        archive.unlink()
    return info["tag_name"], editor, template, debug


MAC_OPTIONS = """export/distribution_type=0
application/bundle_identifier="app.blazium.releasecheck"
codesign/codesign=1
notarization/notarization=0
"""


def export(editor, template, work, kind, folder="", settings=(), addon=None):
    folder = folder or kind
    game = work / folder / "game"
    shutil.copytree(HERE / "game", game)
    shutil.copy(cert, game)
    if addon:
        shutil.copytree(addon, game / "addons" / "blazium_games")
    preset = (game / "export_presets.cfg.in").read_text()
    preset = preset.replace("@PLATFORM@", "macOS" if args.mac_games else "Windows Desktop" if WINDOWS else "Linux").replace("@TEMPLATE@", pathlib.Path(template).resolve().as_posix())
    if args.mac_games:
        # The signature without a certificate is enough for a Mac that did not download the game with a browser.
        preset = preset.replace('architecture="x86_64"', 'architecture="universal"') + MAC_OPTIONS
    (game / "export_presets.cfg").write_text(preset)
    project = (game / "project.godot").read_text()
    for old, new in settings:
        if old not in project:
            raise SystemExit(f"{old} is not in project.godot")
        project = project.replace(old, new)
    (game / "project.godot").write_text(project)
    out = work / folder / "out" / ("check.zip" if args.mac_games else "check.exe" if WINDOWS else "check.x86_64")
    out.parent.mkdir()
    # The editor keeps its own settings and its own crash reports in the work folder.
    done = subprocess.run([editor, "--headless", "--path", str(game), "--export-" + kind, "check", str(out)],
                          env=environment(work / "editor"), capture_output=True, text=True, errors="replace", timeout=600)
    if not out.exists():
        print(done.stdout[-4000:], done.stderr[-4000:])
        raise SystemExit("The editor of this release could not export the small game.")
    return out


def unpack(kind):
    """The program inside a game that Linux exported for this Mac."""
    folder = work / kind
    subprocess.run(["ditto", "-x", "-k", str(pathlib.Path(args.prepared) / f"{kind}.zip"), str(folder)], check=True)
    programs = [p for p in folder.glob("*.app/Contents/MacOS/*") if p.is_file()]
    if len(programs) != 1:
        raise SystemExit(f"{kind}: {len(programs)} programs in the app")
    return programs[0]


def environment(home):
    """Every run has its own data folder, and no setting of this computer."""
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAZIUM_")}
    env.update(APPDATA=str(home), LOCALAPPDATA=str(home), XDG_DATA_HOME=str(home), XDG_CONFIG_HOME=str(home), XDG_CACHE_HOME=str(home))
    if MAC:
        env["HOME"] = str(home)
    env["BLAZIUM_CRASH_REPORTER_ENABLED" if "editor" in home.name else "BLAZIUM_CHECK"] = "0"
    return env


class Run:
    """One start of the game."""

    def __init__(self, game, home, job, options=("--headless",)):
        command = [str(game), *options, "--", job]
        try:
            if job == "pause":
                self.code, self.text = paused(command, environment(home))
            else:
                done = subprocess.run(command, env=environment(home), capture_output=True, text=True, errors="replace", timeout=120)
                self.code, self.text = done.returncode, done.stdout + done.stderr
        except subprocess.TimeoutExpired as error:
            self.code, self.text = None, str(error)
        self.said = {}
        for line in self.text.splitlines():
            if line.startswith("CHECK "):
                self.said.update(json.loads(line[6:]))
        if self.said.get("stop"):
            raise SystemExit(f"{job}: {self.said['stop']} (endpoint {self.said.get('endpoint')})")
        self.files = {}
        folder = self.said.get("crash_dir")
        if folder and pathlib.Path(folder).is_dir():
            self.files = {p.name: p for p in sorted(pathlib.Path(folder).iterdir()) if p.is_file()}

    def of(self, ending):
        return [p for name, p in self.files.items() if name.endswith(ending)]


def paused(command, env):
    """Starts the game with the engine's own debugger, and lets it go on 9 seconds after its breakpoint."""
    game = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    stop = threading.Timer(120, game.kill)
    stop.start()
    try:
        lines = []
        for line in game.stdout:
            lines.append(line)
            if '"pausing"' in line:
                time.sleep(9)
                break
        rest = game.communicate("continue\n")[0] if game.poll() is None else game.stdout.read()
        return game.returncode, "".join(lines) + rest
    finally:
        stop.cancel()


def shape(example, got, optional, path=""):
    """Where a report differs from the shared example in its names or types."""
    if isinstance(example, dict) and isinstance(got, dict) and path != "metadata.context.tags":
        for key in {**example, **got}:
            here = f"{path}.{key}".lstrip(".")
            if key not in got:
                if here not in optional:
                    yield here + " is missing"
            elif key not in example:
                if here not in optional:
                    yield here + " is not in the example"
            else:
                yield from shape(example[key], got[key], optional, here)
    elif isinstance(example, list) and isinstance(got, list):
        for item in got:
            yield from shape(example[0], item, optional, path)
    else:
        kinds = [{bool: "bool", int: "number", float: "number"}.get(type(v), type(v).__name__) for v in (example, got)]
        if kinds[0] != kinds[1]:
            yield f"{path} is {kinds[1]}, not {kinds[0]}"


def compare(case, written, got, dump=None):
    """The report that arrived has everything the engine wrote, unchanged."""
    report = got["report"]
    optional = []
    if "get_freeze_reports" in about.get("methods", []):
        # The player said no to usage statistics here. Engines after 0.9.149 then take the session out before they send.
        context = lambda r: (r.get("metadata") or {}).get("context") or {}
        check(case, "the session is not sent without a yes to usage statistics", "session_id" not in context(report), context(report).get("session_id"))
        written = json.loads(json.dumps(written))
        context(written).pop("session_id", None)
        optional = ["metadata.context.session_id"]
    different = [k for k, v in written.items() if k != "dump_path" and report.get(k) != v]
    check(case, "the report arrives as the engine wrote it", not different, {k: (written[k], report.get(k)) for k in different})
    kind = "engine_script_error" if case == "script" else "engine_crash"
    example = next(r for r in FORMAT["reports"] if r["id"] == kind)
    wrong = list(shape(example["body"], report, example["optional"] + optional))
    check(case, "it has the shape of the shared example", not wrong, wrong)
    check(case, "it names the game and the build", got["headers"].get("X-App-Id") == APP and got["headers"].get("X-Build-Id") == BUILD, got["headers"])
    check(case, "it holds no folder of this computer", str(pathlib.Path.home().name).lower() not in json.dumps(report).lower().replace("\\\\", "\\") or len(pathlib.Path.home().name) < 4, "the user name is in the report")
    if dump is not None:
        received = stand_in.files.get(got["uid"] + "/dump", b"")
        check(case, "the dump arrives whole", received == dump, f"{len(received)} of {len(dump)} bytes")
        log = stand_in.files.get(got["uid"] + "/log", b"").decode("utf-8", "replace")
        check(case, "the log of the crashed run arrives", LINE in log, log[-200:] or "no log")
        check(case, "the log has no email address and no token", log and not any(s in log for s in SECRETS), log[-300:])


def crash(game, work, case):
    home = work / case
    run = Run(game, home, case)
    if not check(case, "the crash ends the game", run.code not in (0, None), f"exit code {run.code}: {run.text[-300:]}"):
        return
    if MAC:
        check(case, "it ends with a signal, so that macOS sees a crash", run.code < 0, f"exit code {run.code}")
    dumps, reports, logs = run.of(".dmp"), run.of(".json"), run.of(".log")
    if not check(case, "one dump, one report and one log are written", len(dumps) == len(reports) == len(logs) == 1, sorted(run.files)):
        return
    dump = dumps[0].read_bytes()
    facts = minidump.read(dump)
    first = facts["crashed"] == (facts["threads"] or [None])[0]
    check(case, "the dump names the thread that crashed", facts["crashed"] in facts["threads"] and first == (case == "main"), facts)
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    describe(case, run, report, "crash")
    before = len(stand_in.reports)
    sent = Run(game, home, "send")
    arrived = stand_in.reports[before:]
    if check(case, "the next start sends it once", len(arrived) == 1 and sent.said.get("sent"), f"{len(arrived)} arrived; {sent.text[-300:]}"):
        compare(case, report, arrived[0], dump)
        check(case, "it is deleted after it was sent", not sent.of(".dmp") and not sent.of(".json") and not sent.of(".log"), sorted(sent.files))


def describe(case, run, report, kind):
    details = report.get("metadata") or {}
    context = details.get("context") or {}
    seen.setdefault("report", {}).update({k: True for k in report if report[k] not in ("", None)})
    seen.setdefault("context", {}).update({k: True for k in context})
    check(case, "the report says what it is", details.get("kind") == kind, details.get("kind"))
    want = {"app_id": APP, "build_id": BUILD, "app_version": "1.2.3", "app_name": "Blazium release check", "arch": ARCH, "os": SYSTEM}
    check(case, "game, version, build and system are right", all(report.get(k) == v for k, v in want.items()), {k: report.get(k) for k in want})
    if kind != "script_error":
        check(case, "it names the engine and its commit", report.get("engine_version") and report.get("engine_hash") == run.said.get("hash"), (report.get("engine_version"), report.get("engine_hash"), run.said.get("hash")))
    steps = [b.get("message") for b in context.get("breadcrumbs") or []]
    check(case, "it has the scene, the tag and the step of the game", context.get("scene") == "CheckScene" and (context.get("tags") or {}).get("level") == "dock" and "Opened the map" in steps, context)


def script(game, work):
    # A release export leaves out most checks of a script, so this is a debug export.
    home = work / "script"
    run = Run(game, home, "script")
    check("script", "the game goes on after a script error", run.said.get("done"), run.text[-300:])
    reports = run.of(".json")
    if not check("script", "one report without a dump is written", len(reports) == 1 and not run.of(".dmp"), sorted(run.files)):
        return
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    describe("script", run, report, "script_error")
    before = len(stand_in.reports)
    Run(game, home, "send")
    check("script", "it is not sent before the player agrees", len(stand_in.reports) == before, "it was sent by itself")
    sent = Run(game, home, "approve")
    arrived = stand_in.reports[before:]
    if check("script", "it is sent once the game asks for it", len(arrived) == 1, sent.text[-300:]):
        compare("script", report, arrived[0])


def freeze(editor, template, debug, work):
    """A game that stands still writes one report. A minimized window and a pause in the debugger write none."""
    watch = [("crash_reporter/detect_hangs=false", "crash_reporter/detect_hangs=true")]
    game = export(editor, template, work, "release", "freeze", watch)
    home = work / "freeze-home"
    run = Run(game, home, "freeze")
    check("freeze", "the game goes on after 7 seconds", run.code == 0 and run.said.get("done"), f"exit code {run.code}: {run.text[-300:]}")
    dumps, reports, logs = run.of(".dmp"), run.of(".json"), run.of(".log")
    if check("freeze", "one dump, one report and one log are written", len(dumps) == len(reports) == len(logs) == 1, sorted(run.files)):
        dump, report = dumps[0].read_bytes(), json.loads(reports[0].read_text(encoding="utf-8"))
        describe("freeze", run, report, "hang")
        before = len(stand_in.reports)
        Run(game, home, "send")
        check("freeze", "it is not sent before the player agrees", len(stand_in.reports) == before, "it was sent by itself")
        sent = Run(game, home, "approve")
        arrived = stand_in.reports[before:]
        if check("freeze", "it is sent once the game asks for it", len(arrived) == 1, f"{len(arrived)} arrived; {sent.text[-300:]}"):
            compare("freeze", report, arrived[0], dump)

    # Each of these has a counterpart that must write a report. Without it, a game that never notices a freeze would be right.
    screen = ("--audio-driver", "Dummy")
    run = Run(game, work / "visible", "freeze", screen)
    check("minimized", "a freeze in a visible window writes one report", run.said.get("done") and run.said.get("mode") == 0 and len(run.of(".dmp")) == 1, (run.code, run.said.get("mode"), sorted(run.files), run.text[-300:]))
    run = Run(game, work / "minimized", "minimized", screen)
    if check("minimized", "the window is minimized all the time", run.said.get("minimized") and run.said.get("still_minimized") and run.said.get("done"), run.text[-300:]):
        check("minimized", "15 seconds in a minimized window write no report", not run.files, sorted(run.files))

    if debug:
        game = export(editor, debug, work, "debug", "pause", watch)
        run = Run(game, work / "no-debugger", "freeze")
        check("pause", "the debug template notices a freeze", run.said.get("done") and len(run.of(".dmp")) == 1, (run.code, sorted(run.files)))
        run = Run(game, work / "pause", "pause", ("--headless", "--debug"))
        if check("pause", "the game stops at a breakpoint and goes on", run.said.get("done") and run.said.get("paused_ms", 0) > 8000, (run.said.get("paused_ms"), run.text[-300:])):
            check("pause", "9 seconds in the debugger write no report", not run.files, sorted(run.files))


def ended(game, home, job, folders):
    """Starts the game and ends it by force, as the system does when memory runs out."""
    process = subprocess.Popen([str(game), "--headless", "--", job], env=environment(home), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            time.sleep(0.5)
            if all(left(home, f) for f in folders):
                break
        time.sleep(3)
        return process.poll() is None
    finally:
        process.kill()
        process.wait()


def left(home, folder):
    return [p for p in home.rglob("*.json") if p.parent.name == folder]


def older(home, seconds=100):
    """As if the game had ended earlier. Nobody has to wait for it."""
    for path in left(home, "runs") + left(home, "blazium_runs"):
        run = json.loads(path.read_text(encoding="utf-8"))
        run["seen"] -= seconds
        path.write_text(json.dumps(run), encoding="utf-8")


def told(since):
    """The runs without an end that arrived. Other script errors do not count here."""
    return [(e, e["batch"]) for e in stand_in.errors[since:] if any(x.get("type") == "UNCLEAN_EXIT" for x in e["batch"]["errors"])]


ENDED = [("crash_reporter/detect_hangs=false", "crash_reporter/detect_hangs=false\ncrash_reporter/report_unclean_exits=true")]


def exits(game, work):
    """A game that was ended by force tells it once at a later start."""
    case = "ended"
    home = work / "ended-home"
    check(case, "the game was still running when it was ended", ended(game, home, "stay", ["runs"]), "it had stopped by itself")
    files = left(home, "runs")
    if not check(case, "one small file about the run is left", len(files) == 1, files):
        return
    since, reports = len(stand_in.errors), len(stand_in.reports)
    Run(game, home, "look")
    check(case, "a start right after it tells nothing yet", not told(since) and left(home, "runs") == files, (told(since), left(home, "runs")))
    older(home)
    run = Run(game, home, "look")
    got = told(since)
    if check(case, "a later start tells it once", len(got) == 1, (len(got), run.text[-300:])):
        head, batch = got[0]
        entry = batch["errors"][0]
        check(case, "it names the game and the build", head["headers"].get("X-App-Id") == APP and head["headers"].get("X-Build-Id") == BUILD, head["headers"])
        check(case, "it holds only what the policy names", set(batch) <= {"id", "os", "arch", "build_channel", "engine_version", "debug_build", "origin", "errors"} and
              set(entry) == {"type", "function", "scene", "count", "first_in_run", "time"} and entry["scene"] == "res://main.tscn", batch)
    for _ in range(2):
        Run(game, home, "look")
    check(case, "the next starts do not tell it again, and leave no file", len(told(since)) == 1 and not left(home, "runs"), (len(told(since)), left(home, "runs")))
    check(case, "it is no crash report", len(stand_in.reports) == reports, len(stand_in.reports) - reports)

    since = len(stand_in.errors)
    run = Run(game, work / "ended-crash", "main")
    older(work / "ended-crash")
    Run(game, work / "ended-crash", "look")
    check(case, "a crash is told as a crash only", len(run.of(".dmp")) == 1 and len(stand_in.reports) == reports + 1 and not told(since), (sorted(run.files), len(stand_in.reports) - reports, told(since)))

    ended(game, work / "ended-no", "stay_no", [])
    check(case, "after a no there is no file", not left(work / "ended-no", "runs"), left(work / "ended-no", "runs"))
    ended(game, work / "ended-later-no", "stay", ["runs"])
    older(work / "ended-later-no")
    Run(game, work / "ended-later-no", "look_no")
    check(case, "a later no deletes the file and tells nothing", not told(since) and not left(work / "ended-later-no", "runs"), (told(since), left(work / "ended-later-no", "runs")))


def with_addon(editor, template, work, addon):
    """The addon of Blazium Games does not tell the same run a second time."""
    case = "addon"
    copy = work / "addon"
    shutil.copytree(addon, copy)
    main = copy / "blazium_games.gd"
    text = main.read_text(encoding="utf-8")
    address = [line for line in text.splitlines() if line.startswith("const API ")]
    looks = [line for line in text.splitlines() if line.strip().startswith("_errors.watch_exits = ")]
    if len(address) != 1 or len(looks) != 1:
        raise SystemExit("The addon has changed. This check does not know where it sends to.")
    # Blazium Engine has a class of its own with this name. The addon takes the line out when it is switched on in the editor.
    if "class_name BlaziumGames\n" not in text:
        raise SystemExit("The addon has changed. Look at fitted_source in its plugin.gd.")
    text = text.replace("class_name BlaziumGames\n", "#class_name BlaziumGames\n", 1).replace(address[0], 'const API := "https://localhost:8377/api/v1"')
    # The second round is the counterpart: when both look, two have to arrive.
    for folder, want, folders in (("addon-as-it-is", 1, ["runs"]), ("addon-looks-too", 2, ["runs", "blazium_runs"])):
        main.write_text(text if want == 1 else text.replace(looks[0], "\t_errors.watch_exits = true"), encoding="utf-8")
        game = export(editor, template, work, "release", folder, ENDED, copy)
        home = work / (folder + "-home")
        since = len(stand_in.errors)
        ended(game, home, "stay", folders)
        older(home)
        run = Run(game, home, "look")
        check(case, "the addon runs in the game", run.said.get("addon"), run.text[-300:])
        what = "engine and addon together tell it once" if want == 1 else "if the addon looked too, this check would see both"
        check(case, what, len(told(since)) == want, (len(told(since)), [b for _, b in told(since)], run.text[-300:]))


def refused(game, work, case, words):
    before = len(stand_in.reports)
    run = Run(game, work / case, case)
    check(case, "the crash ends the game", run.code not in (0, None), run.code)
    check(case, f"nothing is written {words}", not run.files, sorted(run.files))
    after = Run(game, work / case, "send")
    check(case, f"nothing is sent {words}", len(stand_in.reports) == before and not after.files, sorted(after.files))


def mac_only(game, work):
    # A program that the game starts sends its crash to the game first.
    run = Run(game, work / "child", "child")
    check("child", "the game goes on when a program that it started crashes", run.said.get("lives") and run.code == 0, f"exit code {run.code}: {run.text[-300:]}")
    check("child", "that crash is not reported as one of the game", not run.of(".dmp"), sorted(run.files))
    run = Run(game, work / "abort", "abort")
    check("abort", "a signal from outside ends the game", run.code == -signal.SIGABRT, f"exit code {run.code}")
    check("abort", "it gives one report", len(run.of(".dmp")) == len(run.of(".json")) == 1, sorted(run.files))


WINDOW = [(f"crash_reporter/{key}={old}", f"crash_reporter/{key}={new}") for key, old, new in (
    ("upload_mode", "1", "2"), ("spawn_on_crash", "false", "true"), ("spawn_on_next_launch", "false", "true"))]


def window(game, work):
    """The crash window opens once for a crash, and not again at the next starts."""
    opened = put_window(game.parent)
    home = work / "window-home"
    before = len(stand_in.reports)
    run = Run(game, home, "main")
    if not check("window", "the crash is saved", len(run.of(".dmp")) == 1, sorted(run.files)):
        return
    if WINDOWS:
        wait_for(opened)
        first = opened.read_text(encoding="utf-8-sig").splitlines() if opened.exists() else []
        check("window", "it opens right after the crash", len(first) == 1, first)
        check("window", "it can start the game again", first and f"--restart {game.as_posix()}".lower() in first[0].lower().replace("\\", "/"), first)
    for _ in range(5):
        Run(game, home, "about")
    wait_for(opened)
    time.sleep(1)
    times = opened.read_text(encoding="utf-8-sig").splitlines() if opened.exists() else []
    check("window", "it opens once for a crash and five more starts", len(times) == 1, f"it opened {len(times)} times")
    seen["window"] = {word: True for line in times for word in line.split() if word.startswith("--")}
    check("window", "nothing is sent without the player", len(stand_in.reports) == before, len(stand_in.reports) - before)


def put_window(folder):
    """A stand-in for the crash window. It marks each report as seen, as the real one does."""
    opened = folder / "opened.txt"
    if not WINDOWS:
        program = folder / "crash_reporter"
        program.write_text(f'''#!/bin/sh
echo "$*" >> "{opened}"
for dump in "$2"/*.dmp; do printf shown > "${{dump%.dmp}}.state"; done
''')
        program.chmod(0o755)
        return opened
    source = folder / "window.cs"
    source.write_text("""using System; using System.IO;
class Window { static void Main(string[] a) {
  foreach (string dump in Directory.GetFiles(a[Array.IndexOf(a, "--crash-dir") + 1], "*.dmp")) File.WriteAllText(Path.ChangeExtension(dump, "state"), "shown");
  File.AppendAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "opened.txt"), String.Join(" ", a) + "\\n");
} }""")
    compiler = pathlib.Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(compiler), "/nologo", "/target:winexe", f"/out:{folder / 'crash_reporter.exe'}", str(source)], check=True)
    return opened


def wait_for(path):
    for _ in range(40):
        if path.exists():
            return
        time.sleep(0.25)


def features(said):
    """What this engine can do. A feature in features.json may never get lost."""
    now = {"breakpad": said.get("breakpad"), "http_upload": said.get("http")}
    now.update({"method " + m: True for m in said.get("methods") or []})
    for part in ("report", "context", "window"):
        now.update({f"{part} {k}": True for k in seen.get(part, {})})
    have = sorted(k for k, v in now.items() if v)
    lost = [k for k in json.loads((HERE / "features.json").read_text()) if k not in have]
    check("features", "no known crash feature is missing", not lost, lost)
    return have


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--tag", default="")
parser.add_argument("--whole", action="store_true", help="download whole files and compare their checksums")
parser.add_argument("--editor")
parser.add_argument("--template")
parser.add_argument("--debug-template")
parser.add_argument("--addon", help="the folder addons/blazium_games, to check a game that has it")
parser.add_argument("--work", help="an empty folder; the default is a temporary one")
parser.add_argument("--android", help="also put the Android template of the release into this folder")
parser.add_argument("--mac-games", help="only export the games for macOS into this folder")
parser.add_argument("--prepared", help="on a Mac: the folder that --mac-games filled")
parser.add_argument("--results", help="write the results to this file")
args = parser.parse_args()
if bool(args.prepared) != MAC or (args.mac_games and SYSTEM != "Linux"):
    raise SystemExit("A Mac needs --prepared, with the folder that --mac-games filled on Linux.")
seen = {}
work = pathlib.Path(args.work or tempfile.mkdtemp(prefix="release-check-")).resolve()
work.mkdir(parents=True, exist_ok=True)
name = ""
if args.prepared:
    prepared = pathlib.Path(args.prepared)
    name = (prepared / "release.txt").read_text().strip()
    cert, key = prepared / "stand_in.crt", prepared / "stand_in.key"
    game, debug_game, window_game, ended_game = (unpack(kind) for kind in ("release", "debug", "window", "ended"))
else:
    name, editor, template, debug = ("own build", args.editor, args.template, args.debug_template or (args.mac_games and args.template)) if args.editor else fetch(args, work)
    cert, key = certificate(work)
    game = export(editor, template, work, "release")
    debug_game = export(editor, debug, work, "debug") if debug else None
    window_game = export(editor, template, work, "release", "window", WINDOW)
    ended_game = export(editor, template, work, "release", "ended", ENDED)
if args.mac_games:
    out = pathlib.Path(args.mac_games)
    out.mkdir(parents=True, exist_ok=True)
    for kind, path in (("release", game), ("debug", debug_game), ("window", window_game), ("ended", ended_game)):
        shutil.move(path, out / f"{kind}.zip")
    # The games trust only this certificate. It is new for every run and good for nothing else.
    shutil.copy(cert, out / "stand_in.crt")
    shutil.copy(key, out / "stand_in.key")
    (out / "release.txt").write_text(name)
    print(f"The games of {name} for macOS are in {out}")
    sys.exit()
stand_in = StandIn(cert, key)
try:
    first = Run(game, work / "about", "about")
    about = first.said
    if not about or first.code != 0:
        raise SystemExit(f"The exported game did not run (exit code {first.code}).\n{first.text[-3000:]}")
    have = []
    if check("module", "this engine can save crashes", about.get("module") is not False, "the engine has no crash module"):
        for case in ("main", "worker"):
            crash(game, work, case)
        if debug_game:
            script(debug_game, work)
        refused(game, work, "no", "after a no")
        refused(game, work, "open", "before the player chose")
        window(window_game, work)
        if MAC:
            mac_only(game, work) # The engine does not look for freezes on macOS.
        else:
            freeze(editor, template, debug, work)
        if about.get("exits"):
            exits(ended_game, work)
        else:
            print("This engine does not tell of runs without an end yet.")
        if about.get("exits") and args.addon:
            with_addon(editor, template, work, pathlib.Path(args.addon).resolve())
        have = features(about)
    check("all", "the game asked for nothing else", not stand_in.other, stand_in.other)
finally:
    stand_in.close()
wrong = [r for r in results if r["result"] == "wrong"]
right = sum(r["result"] == "right" for r in results)
received = {r["report"].get("metadata", {}).get("kind", "?"): r["report"] for r in stand_in.reports}
summary = {"release": name, "system": SYSTEM, "engine": about.get("engine"), "commit": about.get("hash"), "wrong": len(wrong), "checks": results, "features": have, "received": received}
if args.results:
    pathlib.Path(args.results).write_text(json.dumps(summary, indent=1))
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as page:
        page.write(f"## Crash reports of {name} on {summary['system']}\n\nEngine {about.get('engine')}, commit `{about.get('hash')}`. {right} of {len(results)} checks are right.\n\n| Run | Check | Result |\n|---|---|---|\n")
        for r in results:
            page.write(f"| {r['case']} | {r['what']} | {r['result']} {r['detail'].replace('|', '/').replace(chr(10), ' ')} |\n")
        page.write("\n<details><summary>Crash features of this engine</summary>\n\n" + "\n".join(f"- {f}" for f in have) + "\n\n</details>\n")
print(f"\n{name}, engine {about.get('engine')} {about.get('hash')}: {right} of {len(results)} checks are right")
sys.exit(1 if wrong else 0)
