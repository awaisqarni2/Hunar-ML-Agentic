"""Configuration dataclass and standalone Hugging Face demo fixtures for Hunar Qwen3-1.7B QLoRA."""

from __future__ import annotations

from dataclasses import dataclass, field

from hunar_lm.prompts import get_prompt


@dataclass(frozen=True)
class Qwen3QLoRAConfig:
    """Single source of truth for Gate 6 Qwen3-1.7B Kaggle training & GGUF export."""

    model_label: str = "1.7b"
    base_model_name: str = "unsloth/Qwen3-1.7B-unsloth-bnb-4bit"
    hf_repo_id: str = "awais22/hunar-qwen3-1.7b-career-coach-kaggle"
    github_repo_url: str = "https://github.com/awaisqarni2/Hunar-ML-Agentic.git"
    github_branch: str = "main"
    platform: str = "kaggle"

    work_dir: str = "/kaggle/working"
    repo_dir: str = "/kaggle/working/hunar_repo"
    gguf_tmp_dir: str = "/tmp/hunar_qwen3_1_7b_gguf"

    # Token budget & training schedule (V2 L1/L6 fixes: noisy Tavily context -> 3072-4096, 1 epoch default, eval/save every 100 steps)
    max_seq_length: int = 3072
    max_seq_length_cap: int = 4096
    per_device_train_batch_size: int = 2
    gradient_accumulation_steps: int = 8  # effective batch = 16
    per_device_eval_batch_size: int = 2
    eval_max_samples: int = 256
    eval_test_samples: int = 320  # L3: >= 300 stratified held-out test samples
    outline_max_new_tokens: int = 1500  # L3: prevent JSON truncation on long outlines
    num_train_epochs: int = 1  # L1: 1 epoch default (configurable 1-2) to avoid overfitting
    learning_rate: float = 1e-4  # L1: lower LR to stabilize eval_loss
    warmup_ratio: float = 0.05
    weight_decay: float = 0.02
    lr_scheduler_type: str = "cosine"
    max_grad_norm: float = 1.0
    neftune_noise_alpha: float | None = None  # L7: Explicitly OFF
    optim: str = "adamw_8bit"
    seed: int = 42

    # L1/L6 Overfitting guard & T4 attention safety
    load_best_model_at_end: bool = True
    metric_for_best_model: str = "eval_loss"
    greater_is_better: bool = False
    early_stopping_patience: int = 3
    early_stopping_threshold: float = 0.005
    padding_free: bool = False  # L6: explicit switch when flash-attn is absent on T4
    fail_on_seq_overflow: bool = True  # L6: fail fast if any sample exceeds effective max_seq_length
    lang_roman_urdu: bool = False  # L8: Roman Urdu stays OFF

    # LoRA adapters (Unsloth fast kernel requires lora_dropout=0.0)
    lora_r: int = 32
    lora_alpha: int = 32
    lora_dropout: float = 0.0
    target_modules: tuple[str, ...] = (
        "q_proj",
        "k_proj",
        "v_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "down_proj",
    )

    # Checkpointing, logging, and Hugging Face resume
    logging_steps: int = 25
    eval_steps: int = 100
    save_steps: int = 100
    save_total_limit: int = 3
    resume_from_hf: bool = True
    enable_thinking: bool = False
    quantization_method: str = "q4_k_m"
    gguf_min_size_mb: float = 700.0  # L4: Q4_K_M of 1.7B must be >= 700 MB
    hf_secret_names: tuple[str, ...] = ("HF_FULL_ACCESS", "HF_WRITE_TOKEN", "HF_TOKEN")
    expected_t4_hours_note: str = (
        "Expect ~2-4 hours on Kaggle T4 for 1 epoch (configurable 1-2 epochs); eval & save run every 100 steps "
        "with load_best_model_at_end=True and early stopping on eval_loss, pushing checkpoints to HF."
    )
    pinned_packages: tuple[str, ...] = field(
        default=(
            "unsloth>=2025.3.0",
            "trl>=0.15.2,<0.20.0",
            "transformers>=4.51.0,<4.55.0",
            "peft>=0.14.0",
            "bitsandbytes>=0.45.0",
            "accelerate>=1.3.0",
            "datasets>=3.2.0",
            "huggingface_hub>=0.28.0",
            "matplotlib>=3.8.0",
        )
    )


STANDALONE_SYSTEM_PROMPT = get_prompt("core", compact=True)

STANDALONE_DEMO_CASES: list[dict] = [
    {
        "name": "1_typo_vague_clarify",
        "kind": "clarify",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Normalised Goal Hint: build personalised roadmap for ai enginer -> AI Engineer (confidence=0.62, profile missing level/daily_minutes).\n"
                    "User: build personalised roadmap for ai enginer"
                ),
            },
        ],
    },
    {
        "name": "2_unseen_goal_outline",
        "kind": "outline_brief",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Learner Profile: Goal=DuckDB & Parquet Analytics Engineer | Level=Intermediate | KnownSkills=SQL, Python | "
                    "DailyMinutes=60 | TargetDays=56 | Bio=Data practitioner building local-first columnar lakehouses.\n"
                    "Mode: ONLINE\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] DuckDB executes columnar vectorized SQL directly over partitioned Parquet and Iceberg tables without loading into a separate server.\n"
                    "[ctx:c2] Predicate pushdown, projection pruning, and Arrow zero-copy pipelines cut analytical scan latency on laptop hardware.\n"
                    "[ctx:c3] Testing analytical SQL pipelines with dbt-duckdb and reproducible Parquet benchmarks ensures schema safety.\n"
                    "Verified Placeholder Resources:\n"
                    "[[doc:d1]]: DuckDB Parquet & Arrow Official Guide\n"
                    "[[video:v1]] (slot=best_overall, duration=26m): DuckDB Columnar Engine Crash Course\n"
                    "[[video:v2]] (slot=quick_overview, duration=11m): Querying Parquet Zero-Copy\n"
                    "[[video:v3]] (slot=deep_dive, duration=48m): Local Lakehouse with DuckDB + dbt\n\n"
                    "Task: Build a fast phase-and-module roadmap outline first (no detailed topic lists yet)."
                ),
            },
        ],
    },
    {
        "name": "3_module_details_tavily_pack",
        "kind": "module_topics",
        "expected_est_hours": 8,
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Module Entry: id=py_fastapi_mod2 | title=FastAPI Routing & Validation | "
                    "goal=Backend Web Developer | est_hours=8 | Bio=Career switcher studying 60 min/day.\n"
                    "Mode: ONLINE (Tavily search & extract chunks)\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] [FastAPI Docs - fastapi.tiangolo.com] Cookie Consent Banner... Path parameters, query parameters, status codes, and APIRouter modular routing organize REST endpoints.\n"
                    "[ctx:c2] [Pydantic v2 Guide - docs.pydantic.dev] Pydantic BaseModel validates request bodies at runtime, raises 422 errors, and filters secrets via response_model.\n"
                    "[ctx:c3] [RealPython FastAPI Testing] Use Depends() dependency injection for DB sessions and pytest TestClient to assert status codes and schemas.\n"
                    "Verified Placeholder Resources:\n"
                    "[[doc:d1]]: FastAPI Routing & Pydantic Documentation\n"
                    "[[video:v1]] (slot=best_overall, duration=24m): FastAPI Pydantic & Dependency Injection\n"
                    "[[video:v2]] (slot=quick_overview, duration=9m): FastAPI Path vs Query Parameters\n"
                    "[[video:v3]] (slot=deep_dive, duration=48m): Testing FastAPI Routes with Pytest\n\n"
                    "Task: Generate the ordered module_topics curriculum JSON (beginner -> advanced) strictly from the context pack."
                ),
            },
        ],
    },
    {
        "name": "4_level_lesson_and_3_mcqs",
        "kind": "topic_teach_and_mcq",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Goal=Backend Web Developer | Level=Beginner | Module=FastAPI Routing & Validation | Topic=Pydantic Request Validation\n"
                    "Mode: ONLINE\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] Pydantic BaseModel validates incoming JSON payloads at runtime and raises HTTP 422 errors automatically when types or constraints fail.\n"
                    "[ctx:c2] Defining response_model strips internal fields like password_hash before serializing JSON responses.\n"
                    "Verified Placeholder Resources:\n"
                    "[[doc:d1]]: Pydantic Models & response_model Guide\n"
                    "[[video:v1]] (slot=best_overall, duration=20m): Pydantic v2 Validation Walkthrough\n"
                    "[[video:v2]] (slot=quick_overview, duration=8m): BaseModel in 8 Minutes\n"
                    "[[video:v3]] (slot=deep_dive, duration=42m): Custom Validators and Serialization\n\n"
                    "User: Teach me Pydantic Request Validation simply for a Beginner with What it is, Why it matters, Worked Example, "
                    "Common Mistake, Next Step, Recommended Resources ([[video:...]], [[doc:...]] only), Follow-up Suggestions, "
                    "and finish with a valid JSON block containing exactly 3 diagnostic MCQs grounded in [ctx:c1] and [ctx:c2]."
                ),
            },
        ],
    },
    {
        "name": "5_general_qa_web_context",
        "kind": "general_qa",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Mode: ONLINE\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] [Python Packaging User Guide - packaging.python.org] uv resolves and installs Python dependencies in milliseconds with lockfiles and isolated virtual environments.\n"
                    "[ctx:c2] [PEP 621 / pyproject.toml] Standard Python projects declare dependencies cleanly in pyproject.toml rather than hand-edited setup.py scripts.\n"
                    "Verified Placeholder Resources:\n"
                    "[[doc:d1]]: Python Packaging Guide - pyproject.toml & Lockfiles\n\n"
                    "User: Briefly compare uv lockfiles vs manual requirements.txt using the sources above."
                ),
            },
        ],
    },
    {
        "name": "6_offline_abstain",
        "kind": "abstain",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Goal=Quantum Compiler Engineering | Module=Qubit Error Mitigation | Topic=2026 Lattice Surgery Benchmarks\n"
                    "Mode: OFFLINE (stored data as of 2026-12-01)\n"
                    "Retrieved Context Pack:\n"
                    "[No reliable context chunks retrieved for this query]\n\n"
                    "User: Give me today's latest 2026 live benchmark numbers and an official download link for Lattice Surgery QEC."
                ),
            },
        ],
    },
]
