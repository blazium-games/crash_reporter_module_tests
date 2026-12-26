extends Node
# Runs before main.gd, which an engine without the crash module cannot load.


func _ready() -> void:
	if not ClassDB.class_exists("CrashReporter"):
		var version := Engine.get_version_info()
		print("CHECK " + JSON.stringify({"module": false, "engine": version.get("string", ""), "hash": version.get("hash", "")}))
		get_tree().quit()
