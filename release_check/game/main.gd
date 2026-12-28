extends Node
# Started by check.py with one word after "--". Each word is one run of the game.
#   about         says what the engine can do
#   main, worker  crash on that thread after a yes
#   script        a script error after a yes, then a normal end
#   no, open      crash after a no, and without an answer
#   child         after a yes, starts itself as "fall" and goes on when that crashes (macOS)
#   fall          crashes without a crash handler of its own
#   abort         after a yes, gets the abort signal from another program (macOS)
#   send          a normal start, which sends the waiting crash reports
#   approve       sends the waiting script error or freeze, as a game does after the player agreed
#   freeze        the main thread stands still for 7 seconds, then the game goes on
#   minimized     the same, but in a minimized window
#   stay          goes on after a yes until check.py ends it by force
#   stay_no       the same after a no
#   look          a normal start, which tells of an earlier run without an end
#   look_no       the same, but the player says no first
#   pause         stops at a breakpoint until check.py lets it go on
# It says everything to check.py in lines that start with "CHECK ".

const LOCAL := "https://localhost:8377/"
const FREEZE_MS := 7000 # A freeze is reported after 5 seconds.

var _job := ""
var _addon: Node


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	_job = args[0] if args.size() > 0 else ""
	var version := Engine.get_version_info()
	var methods: Array[String] = []
	for method in ClassDB.class_get_method_list("CrashReporter", true):
		methods.append(method.name)
	_say({
		"engine": version.get("string", ""), "hash": version.get("hash", ""),
		"breakpad": CrashReporter.is_breakpad_enabled(), "http": CrashReporter.is_http_upload_available(),
		"endpoint": CrashReporter.get_endpoint(), "app_id": CrashReporter.get_app_id(), "build_id": CrashReporter.get_build_id(),
		"crash_dir": CrashReporter.get_crash_directory(), "arch": Engine.get_architecture_name(), "methods": methods,
		"exits": ProjectSettings.has_setting("application/crash_reporter/report_unclean_exits"),
	})
	# Never go on when a report could leave this computer.
	if not CrashReporter.get_endpoint().begins_with(LOCAL):
		_say({"stop": "the reports would not go to the stand-in"})
		get_tree().quit(3)
		return
	if _job == "about":
		get_tree().quit()
		return
	if _job == "fall":
		OS.crash("The program that the game started crashes")
		return
	if _job in ["send", "approve"]:
		_send()
		return
	_add_addon()
	if _job in ["stay", "stay_no", "look", "look_no"]:
		if _job != "look":
			_choose(_job == "stay")
		_say({"staying": true})
		# The engine looks twice, 30 seconds apart, before it says that a run ended.
		await get_tree().create_timer(60.0 if _job.begins_with("stay") else 45.0).timeout
		get_tree().quit()
		return
	if _job in ["main", "worker", "script", "freeze", "minimized", "pause", "child", "abort"]:
		_choose(true)
	elif _job == "no":
		_choose(false)
	await get_tree().create_timer(0.8).timeout
	CrashReporter.set_tag("level", "dock")
	CrashReporter.add_breadcrumb("Opened the map")
	print("Player wrote to someone@example.com with bearer abcdefgh12345678")
	await get_tree().create_timer(0.8).timeout
	match _job:
		"worker":
			WorkerThreadPool.add_task(CrashReporter.induce_crash)
			await get_tree().create_timer(20.0).timeout
			_say({"stop": "the crash on a worker thread did not end the game"})
		"child":
			var pid := OS.create_process(OS.get_executable_path(), ["--headless", "--disable-crash-handler", "--", "fall"])
			for i in 60:
				await get_tree().create_timer(0.5).timeout
				if not OS.is_process_running(pid):
					break
			await get_tree().create_timer(1.0).timeout
			_say({"lives": pid > 0 and not OS.is_process_running(pid)})
		"abort":
			OS.execute("/bin/kill", ["-ABRT", str(OS.get_process_id())])
			await get_tree().create_timer(5.0).timeout
		"script":
			_break_script.call_deferred()
			await get_tree().create_timer(2.0).timeout
			_say({"done": true})
		"freeze":
			_say({"mode": DisplayServer.window_get_mode()})
			await _freeze()
		"minimized":
			DisplayServer.window_set_mode(DisplayServer.WINDOW_MODE_MINIMIZED)
			await get_tree().create_timer(8.0).timeout
			_say({"minimized": DisplayServer.window_get_mode() == DisplayServer.WINDOW_MODE_MINIMIZED})
			await _freeze()
			_say({"still_minimized": DisplayServer.window_get_mode() == DisplayServer.WINDOW_MODE_MINIMIZED})
		"pause":
			var before := Time.get_ticks_msec()
			_say({"pausing": true})
			breakpoint
			print() # The debugger leaves its prompt on the line.
			_say({"paused_ms": Time.get_ticks_msec() - before})
			await get_tree().create_timer(1.0).timeout
			_say({"done": true})
		_:
			CrashReporter.induce_crash()
	get_tree().quit()


func _choose(yes: bool) -> void:
	var answer := {"crashes": yes, "errors": yes, "performance": false, "usage": false}
	Analytics.set_telemetry_consent(answer)
	if _addon != null:
		_addon.call("set_consent", answer)


# check.py puts the addon of Blazium Games into some copies of this game.
func _add_addon() -> void:
	const PATH := "res://addons/blazium_games/blazium_games.gd"
	if not ResourceLoader.exists(PATH):
		return
	_addon = load(PATH).new()
	_addon.set("game_uid", CrashReporter.get_app_id())
	_addon.set("analytics_build_id", CrashReporter.get_build_id())
	_addon.set("auto_refresh_config", false)
	_addon.set("report_errors", true)
	add_child(_addon)
	_say({"addon": _addon.get("_errors") != null})


func _freeze() -> void:
	OS.delay_msec(FREEZE_MS)
	await get_tree().create_timer(1.0).timeout
	_say({"done": true})


func _break_script() -> void:
	var nothing: Variant = null
	nothing.no_such_method()


func _send() -> void:
	CrashReporter.upload_succeeded.connect(func(id: String, code: int) -> void: _say({"sent": id, "code": code}))
	CrashReporter.upload_failed.connect(func(id: String, error: String, code: int) -> void: _say({"failed": id, "error": error, "code": code}))
	_say({"waiting": CrashReporter.get_pending_reports().map(func(row: Dictionary) -> String: return row.get("id", ""))})
	if _job == "approve":
		_say({"started": CrashReporter.upload_pending()})
	# The engine starts on the third frame. Then wait until it has nothing left to do.
	await get_tree().create_timer(1.0).timeout
	for i in 60:
		if not CrashReporter.is_uploading():
			break
		await get_tree().create_timer(0.5).timeout
	await get_tree().create_timer(0.3).timeout
	get_tree().quit()


func _say(what: Dictionary) -> void:
	print("CHECK " + JSON.stringify(what))
