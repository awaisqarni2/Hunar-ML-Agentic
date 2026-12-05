"""Tool registry: names, argument schemas, and timeouts in one place."""

TOOLS = {
    # Legacy HunarML v1 tools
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
    # Hunar-Qwen agentic tools
    "get_user_profile": {"args": {}, "timeout": 5},
    "update_user_profile": {"args": {}, "optional_args": {"goal": str, "level": str, "skills": list, "daily_minutes": int, "weaknesses": list}, "timeout": 5},
    "search_hunar_kb": {"args": {"query": str}, "optional_args": {"track": str, "top_k": int}, "timeout": 5},
    "generate_roadmap_blueprint": {"args": {"goal": str}, "optional_args": {"known_skills": list, "level": str, "daily_minutes": int, "target_days": int}, "timeout": 60},
    "get_topic_workspace": {"args": {"roadmap_id": str, "topic_id": str}, "timeout": 15},
    "get_user_progress": {"args": {}, "optional_args": {"roadmap_id": str}, "timeout": 5},
    "recommend_next_activity": {"args": {}, "optional_args": {"roadmap_id": str}, "timeout": 5},
    "evaluate_quiz_and_adapt": {"args": {"topic_id": str, "score": int}, "optional_args": {"missed_concepts": list}, "timeout": 10},
    "web_search_verified": {"args": {"query": str}, "timeout": 15},
}


def validate_tool_call(name, args):
    if name not in TOOLS:
        return [f"unknown tool {name}"]
    if not isinstance(args, dict):
        return ["arguments must be a dict"]
    errors = []
    spec = TOOLS[name]
    for key, kind in spec["args"].items():
        if key not in args:
            errors.append(f"missing {key}")
        elif not isinstance(args[key], kind):
            errors.append(f"{key} must be {kind.__name__}")
    for key, kind in spec.get("optional_args", {}).items():
        if key in args and args[key] is not None and not isinstance(args[key], kind):
            errors.append(f"{key} must be {kind.__name__}")
    return errors
