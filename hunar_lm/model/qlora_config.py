"""Configuration dataclass and standalone Hugging Face demo fixtures for Hunar Qwen3-1.7B QLoRA."""

from __future__ import annotations

from dataclasses import dataclass, field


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

    # Token budget & training schedule (measured Gate 5 train max ~2.7k est tokens -> 3072 default, 4096 cap)
    max_seq_length: int = 3072
    max_seq_length_cap: int = 4096
    per_device_train_batch_size: int = 2
    gradient_accumulation_steps: int = 8  # effective batch = 16
    per_device_eval_batch_size: int = 2
    eval_max_samples: int = 256
    num_train_epochs: int = 2
    learning_rate: float = 1.5e-4
    warmup_ratio: float = 0.05
    weight_decay: float = 0.02
    lr_scheduler_type: str = "cosine"
    max_grad_norm: float = 1.0
    neftune_noise_alpha: float | None = None  # Explicitly OFF per Gate 6 directive
    optim: str = "adamw_8bit"
    seed: int = 42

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
    eval_steps: int = 200
    save_steps: int = 200
    save_total_limit: int = 2
    resume_from_hf: bool = True
    enable_thinking: bool = False
    quantization_method: str = "q4_k_m"
    hf_secret_names: tuple[str, ...] = ("HF_FULL_ACCESS", "HF_WRITE_TOKEN", "HF_TOKEN")
    expected_t4_hours_note: str = (
        "Expect ~3-6 hours on Kaggle T4 for 2 epochs (~1,450 steps at 11,589 samples / batch 16); "
        "checkpoints save every 200 steps locally and push to Hugging Face for cross-session resume."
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


STANDALONE_SYSTEM_PROMPT = (
    "You are Hunar, an offline-capable AI Career Coach running on Qwen3-1.7B. "
    "Follow the user's skill level, known skills, learner bio, and daily minutes. "
    "Ground all technical structure and facts strictly in the retrieved context chunks ([ctx:<id>]) "
    "and tool results. Never output raw URLs, invented video titles, or chain-of-thought reasoning tags; "
    "use exact placeholders ([[video:<id>]], [[doc:<id>]]) from context. "
    "If context or connectivity is unavailable, abstain honestly. Use Day 1..N pacing, never calendar dates."
)

STANDALONE_DEMO_CASES: list[dict] = [
    {
        "name": "1_outline_brief",
        "kind": "outline_brief",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Learner Profile: Goal=Backend Web Developer | Level=Beginner | KnownSkills=HTML, CSS | "
                    "DailyMinutes=60 | TargetDays=84 | Bio=Final-year student targeting practical portfolio readiness.\n"
                    "Mode: ONLINE\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] Python & FastAPI Backend Foundations: HTTP REST APIs, Pydantic validation, async routes.\n"
                    "[ctx:c2] SQL & Relational Databases: PostgreSQL schema design, indexes, joins, transactions.\n"
                    "[ctx:c3] Auth, Testing & Deployment: JWT auth, pytest API tests, Docker containers.\n"
                    "Verified Placeholder Resources:\n"
                    "[[doc:d1]]: FastAPI Official Tutorial & SQL Reference\n"
                    "[[video:v1]] (slot=best_overall, duration=28m): Backend Architecture Crash Course\n"
                    "[[video:v2]] (slot=quick_overview, duration=10m): REST API Core Concepts\n"
                    "[[video:v3]] (slot=deep_dive, duration=54m): PostgreSQL + Auth Deep Dive\n\n"
                    "Task: Build a fast phase-and-module roadmap outline first (no detailed topic lists yet)."
                ),
            },
        ],
    },
    {
        "name": "2_module_details_fake_pack",
        "kind": "module_topics",
        "expected_est_hours": 8,
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Module Entry: id=py_fastapi_mod2 | title=FastAPI Routing & Validation | "
                    "goal=Backend Web Developer | est_hours=8 | Bio=Career switcher studying 60 min/day.\n"
                    "Mode: OFFLINE (stored data as of 2026-12-01)\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] Path parameters, query parameters, status codes, and APIRouter modular routing in FastAPI.\n"
                    "[ctx:c2] Pydantic BaseModel request bodies, field validators, response_model serialization, and 422 errors.\n"
                    "[ctx:c3] Dependency injection (Depends) for DB sessions, JWT auth guards, and pytest TestClient verification.\n"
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
        "name": "3_topic_lesson_and_3_mcqs",
        "kind": "topic_teach_and_mcq",
        "messages": [
            {"role": "system", "content": STANDALONE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Goal=Backend Web Developer | Module=FastAPI Routing & Validation | Topic=Pydantic Request Validation\n"
                    "Mode: ONLINE\n"
                    "Retrieved Context Pack:\n"
                    "[ctx:c1] Pydantic BaseModel validates incoming JSON payloads at runtime and raises HTTP 422 errors automatically when types or constraints fail.\n"
                    "[ctx:c2] Defining response_model strips internal fields like password_hash before serializing JSON responses.\n"
                    "Verified Placeholder Resources:\n"
                    "[[doc:d1]]: Pydantic Models & response_model Guide\n"
                    "[[video:v1]] (slot=best_overall, duration=20m): Pydantic v2 Validation Walkthrough\n"
                    "[[video:v2]] (slot=quick_overview, duration=8m): BaseModel in 8 Minutes\n"
                    "[[video:v3]] (slot=deep_dive, duration=42m): Custom Validators and Serialization\n\n"
                    "User: Teach me Pydantic Request Validation simply with What it is, Why it matters, Worked Example, "
                    "Common Mistake, Next Step, Recommended Resources ([[video:...]], [[doc:...]] only), Follow-up Suggestions, "
                    "and finish with a valid JSON block containing exactly 3 diagnostic MCQs grounded in [ctx:c1] and [ctx:c2]."
                ),
            },
        ],
    },
    {
        "name": "4_offline_abstain",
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
