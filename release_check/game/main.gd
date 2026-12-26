extends Node
# Started by check.py with one word after "--". Each word is one run of the game.
#   about         says what the engine can do
#   main, worker  crash on that thread after a yes
#   script        a script error after a yes, then a normal end
#   no, open      crash after a no, and without an answer
#   send          a normal start, which sends the waiting crash reports
#   approve       sends the waiting script error, as a game does after the player agreed
# It says everything to check.py in lines that start with "CHECK ".

const LOCAL := "https://localhost:8377/"

var _job := ""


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
	})
	# Never go on when a report could leave this computer.
	if not CrashReporter.get_endpoint().begins_with(LOCAL):
		_say({"stop": "the reports would not go to the stand-in"})
		get_tree().quit(3)
		return
	if _job == "about":
		get_tree().quit()
		return
	if _job in ["send", "approve"]:
		_send()
		return
	if _job in ["main", "worker", "script"]:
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
		"script":
			_break_script.call_deferred()
			await get_tree().create_timer(2.0).timeout
			_say({"done": true})
		_:
			CrashReporter.induce_crash()
	get_tree().quit()


func _choose(yes: bool) -> void:
	Analytics.set_telemetry_consent({"crashes": yes, "errors": yes, "performance": false, "usage": false})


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
