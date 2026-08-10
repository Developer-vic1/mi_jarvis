extends SceneTree

var frames := 0
var main_node: Node

func _init() -> void:
	var main_scene := load("res://scenes/Main.tscn")
	main_node = main_scene.instantiate()
	root.add_child(main_node)

func _process(_delta: float) -> bool:
	frames += 1
	if frames == 3:
		var initial_nodes = Performance.get_monitor(Performance.OBJECT_NODE_COUNT)
		var initial_orphans = Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT)

		# 100 ciclos de apertura y cierre
		for i in range(100):
			main_node._open_settings_window()
			if main_node._settings_window:
				main_node._settings_window.hide()

		var final_nodes = Performance.get_monitor(Performance.OBJECT_NODE_COUNT)
		var final_orphans = Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT)

		var window_count := 0
		for child in main_node.get_children():
			if child is Window:
				window_count += 1

		print("STRESS_TEST_RESULT: window_count=%d, orphan_diff=%d, node_diff=%d" % [window_count, final_orphans - initial_orphans, final_nodes - initial_nodes])
		if window_count == 1 and (final_orphans - initial_orphans) <= 0:
			print("STRESS_TEST: SUCCESS")
			quit(0)
		else:
			print("STRESS_TEST: FAILED")
			quit(1)
		return true
	return false
