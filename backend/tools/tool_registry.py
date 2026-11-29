"""Tool registry: names, argument schemas, and timeouts in one place."""
TOOLS = {
    "kb_search": {"args": {"query": str}, "timeout": 5},
    "web_search": {"args": {"query": str}, "timeout": 15},
    "fetch_page": {"args": {"url": str}, "timeout": 15},
    "youtube_search_rank": {"args": {"topic": str}, "timeout": 30},
    "news_search": {"args": {"query": str}, "timeout": 15},
    "build_roadmap": {"args": {"goal": str}, "timeout": 120},
    "tracker_forecast": {"args": {}, "timeout": 5},
    "calculator": {"args": {"expression": str}, "timeout": 3},
    "show_videos": {"args": {"target_id": str}, "timeout": 5},
    "choose_video": {"args": {"target_id": str, "video_id": str}, "timeout": 5},
}


def validate_tool_call(name, args):
    if name not in TOOLS:
        return [f"unknown tool {name}"]
    errors = []
    for key, kind in TOOLS[name]["args"].items():
        if key not in args:
            errors.append(f"missing {key}")
        elif not isinstance(args[key], kind):
            errors.append(f"{key} must be {kind.__name__}")
    return errors
