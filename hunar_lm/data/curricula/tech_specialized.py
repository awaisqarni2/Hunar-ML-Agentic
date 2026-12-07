"""World's Top 100 Skills (26-42): Specialized Tech, Systems, AI Specializations & BI."""

from __future__ import annotations

from typing import Any

from ._builder import make_roadmap


def _p(title: str, objective: str, modules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "objective": objective, "modules": modules}


def _m(title: str, how_to_learn: str, topics: list[tuple[str, str, int]], hours: int = 8) -> dict[str, Any]:
    return {"title": title, "how_to_learn": how_to_learn, "topics": topics, "est_hours": hours}


def build_tech_specialized_roadmaps() -> list[dict[str, Any]]:
    return [
        # 26. C++ & DSA
        make_roadmap(
            skill_id="cpp_dsa",
            title="C++ & Data Structures and Algorithms",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["c++", "dsa", "competitive programming", "algorithms"],
            summary="Master modern C++ memory management, STL containers, algorithmic complexity, trees, graphs, and DP.",
            phases_spec=[
                _p("Phase 1: Modern C++ & Memory Model", "Understand pointers, references, RAII smart pointers, and C++ STL.", [
                    _m("Pointers, RAII & STL Containers", "Write leak-free modern C++ using unique_ptr, vector, and unordered_map.", [
                        ("References, pointers & move semantics", "Stack vs heap, lvalues/rvalues, std::unique_ptr/shared_ptr RAII", 50),
                        ("C++ STL essentials", "vector, deque, priority_queue, unordered_map/set, sort comparators", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: Complexity & Core Linear Patterns", "Solve array/string/linked-list interview problems in optimal O(n) / O(log n) time.", [
                    _m("Big-O, Two Pointers & Binary Search", "Recognize sliding-window and monotonic stack invariants cleanly.", [
                        ("Asymptotic time & space analysis", "Big-O worst vs amortized cost, recurrence trees", 35),
                        ("Two pointers, sliding window & binary search", "Subarray sums, rotated array binary search, binary search on answer", 50),
                    ], hours=9),
                ]),
                _p("Phase 3: Trees, Heaps & Graph Algorithms", "Traverse hierarchies and shortest-path graphs accurately.", [
                    _m("BFS/DFS, Tries & Shortest Paths", "Implement iterative/recursive traversals, Dijkstra, and topological sort.", [
                        ("Trees, BSTs & heaps", "Level-order BFS, LCA, balanced BST properties, top-k min/max heaps", 50),
                        ("Graphs, topological sort & Dijkstra", "Adjacency lists, cycle detection, DSU Union-Find, weighted shortest paths", 55),
                    ], hours=11),
                ]),
                _p("Phase 4: Dynamic Programming & Interview Mastery", "Break overlapping subproblems into clean memoized and tabulated transitions.", [
                    _m("Dynamic Programming & Backtracking", "Model 1D/2D DP states, knapsack variants, and backtracking pruning.", [
                        ("Recursion & backtracking", "Subsets, permutations, N-Queens, pruning constraints", 45),
                        ("1D/2D dynamic programming", "Top-down memoization -> bottom-up state compression (LCS, knapsack, LIS)", 55),
                    ], hours=10),
                ]),
            ],
        ),
        # 27. Go (Golang) Systems Developer
        make_roadmap(
            skill_id="golang_developer",
            title="Go (Golang) Backend & Systems Developer",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["go", "golang", "go developer"],
            summary="Build high-throughput concurrent backend services, CLI tools, and microservices in Go.",
            phases_spec=[
                _p("Phase 1: Idiomatic Go Fundamentals", "Learn slices, maps, interfaces, explicit errors, and value semantics.", [
                    _m("Syntax, Structs & Interfaces", "Adopt small composable interfaces (io.Reader/Writer style) over OOP inheritance.", [
                        ("Slices, maps & struct embedding", "Slice capacity vs length, map initialization, struct tags", 45),
                        ("Implicit interfaces & explicit errors", "Accept interfaces/return structs, wrapping errors with %w, errors.Is/As", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Goroutines, Channels & Concurrency", "Write race-free concurrent pipelines tested under `go test -race`.", [
                    _m("CSP Concurrency & Context Cancellation", "Coordinate worker pools cleanly without leaking goroutines.", [
                        ("Goroutines, channels & select", "Buffered vs unbuffered channels, closing discipline, WaitGroups, Mutex", 50),
                        ("context.Context & timeouts", "Propagating request deadlines/cancellation cleanly through DB and HTTP layers", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: HTTP Services, gRPC & Postgres", "Ship fast production APIs using Go's stdlib net/http, sqlc, and gRPC.", [
                    _m("HTTP Servers, gRPC & sqlc", "Generate type-safe Postgres queries and benchmark JSON middleware.", [
                        ("net/http routing & middleware", "Structured slog logging, panic recovery, graceful SIGTERM shutdown", 45),
                        ("Postgres drivers & gRPC/Protobuf", "pgx connection pooling, sqlc codegen, Protobuf service contracts", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Profiling & Production Reliability", "Hunt memory allocations and CPU hotspots with pprof.", [
                    _m("Benchmarks & pprof Profiling", "Optimize hot endpoints with sync.Pool and race-free CI tests.", [
                        ("Table-driven tests & benchmarks", "go test -race, fuzz testing, subtests, testcontainers", 40),
                        ("pprof CPU/heap profiling", "Reading flamegraphs, reducing heap escapes, static multi-stage binaries", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 28. Rust Systems Programmer
        make_roadmap(
            skill_id="rust_programmer",
            title="Rust Systems Programmer",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["rust", "rustlang"],
            summary="Master Rust ownership, borrowing, lifetimes, fearless concurrency, async Tokio, and zero-cost abstractions.",
            phases_spec=[
                _p("Phase 1: Ownership, Borrowing & Lifetimes", "Internalize Rust's compile-time memory safety model without garbage collection.", [
                    _m("Ownership Rules & Borrow Checker", "Read compiler diagnostics patiently and model ownership cleanly.", [
                        ("Move semantics, borrowing & slices", "Single mutable vs multiple immutable references, string slices (&str vs String)", 50),
                        ("Structs, enums & pattern matching", "Option, Result, exhaustive match, ?, deriving Clone/Debug", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: Traits, Generics & Lifetimes", "Write reusable zero-overhead abstractions cleanly.", [
                    _m("Traits, Iterators & Lifetimes", "Design trait bounds and custom error enums with thiserror/anyhow.", [
                        ("Generics, traits & iterators", "Static dispatch vs dyn Trait, iterator adapters, zero-allocation chains", 50),
                        ("Explicit lifetimes & smart pointers", "'a annotations, Box, Rc/Arc, RefCell interior mutability", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Async Rust, CLIs & Web APIs", "Build ultra-fast network services with Tokio, Axum, and Serde.", [
                    _m("Tokio, Axum & Serde", "Build high-concurrency REST APIs and ergonomic Cargo CLI utilities.", [
                        ("Tokio async runtime & Sync/Send", "Tasks, mpsc channels, avoiding blocking inside async executors", 50),
                        ("Axum/Serde & SQLx", "Typed JSON extractors, compile-time checked SQL queries, tracing logs", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Cargo Workspace, FFI & Benchmarks", "Ship tested, documented crates and profile with criterion.", [
                    _m("Testing, Criterion & Safe FFI", "Manage multi-crate workspaces cleanly with strict Clippy lints.", [
                        ("Cargo workspaces & docs", "Integration tests, doctests, cargo clippy, semantic versioning", 40),
                        ("Criterion & safe FFI basics", "Microbenchmarking hot paths, PyO3/C ABI boundary safety invariants", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 29. API Design & Microservices Architect
        make_roadmap(
            skill_id="api_microservices",
            title="API Design & Microservices Architect",
            category="Tech & Programming",
            domain_key="backend",
            aliases=["api developer", "microservices", "backend architecture"],
            summary="Architect backwards-compatible REST/GraphQL/gRPC contracts, distributed events, and resilient service boundaries.",
            phases_spec=[
                _p("Phase 1: Contract-First API Design", "Design clean OpenAPI specs, cursor pagination, idempotency, and versioning.", [
                    _m("REST, GraphQL & gRPC Trade-Offs", "Choose synchronous HTTP vs GraphQL vs Protobuf gRPC pragmatically.", [
                        ("Resource modeling & OpenAPI 3.1", "Consistent JSON error envelopes (RFC 9457), idempotency-key headers", 45),
                        ("Cursor pagination, filtering & versioning", "Keyset pagination vs broken offset scans, non-breaking schema evolution", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Service Boundaries & Event-Driven Systems", "Decouple slow workflows cleanly using outbox events without distributed monoliths.", [
                    _m("Bounded Contexts & Outbox Pattern", "Avoid shared-database coupling across independently deployable services.", [
                        ("Domain decomposition & API gateways", "When NOT to use microservices (modular monolith first), BFF gateways", 45),
                        ("Transactional Outbox & Kafka/RabbitMQ", "At-least-once delivery, idempotent consumers, Saga orchestration vs choreography", 55),
                    ], hours=10),
                ]),
                _p("Phase 3: Distributed Security & Caching", "Enforce mTLS, OAuth2 scopes, and multi-layer response caching.", [
                    _m("OAuth2/OIDC, Gateways & ETags", "Secure service-to-service hops and validate short-lived JWTs cleanly.", [
                        ("Gateway auth & rate limiting", "Token introspection, tenant isolation, token-bucket/sliding-window quotas", 45),
                        ("HTTP caching & CDNs", "Cache-Control, ETags, stale-while-revalidate, stampede locking", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Distributed Tracing & Chaos Testing", "Correlate multi-hop latencies via OpenTelemetry traceparent headers.", [
                    _m("OpenTelemetry & Contract Testing", "Catch breaking consumer expectations before merge.", [
                        ("OpenTelemetry tracing & correlation", "Trace/span context propagation, tail sampling, p99 hop breakdown", 45),
                        ("Contract tests & graceful degradation", "Consumer-driven contracts, bulkheads, fallback stale reads", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 30. MLOps & AI Deployment Engineer
        make_roadmap(
            skill_id="mlops_engineer",
            title="MLOps & AI Deployment Engineer",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["mlops", "ml platform engineer"],
            summary="Automate reproducible training pipelines, experiment tracking, quantized model serving, and drift alerts.",
            phases_spec=[
                _p("Phase 1: Reproducibility & Experiment Tracking", "Version datasets, code commits, hyperparameters, and artifacts together.", [
                    _m("MLflow, DVC & Determinism", "Log metrics and artifacts cleanly on every training run.", [
                        ("Dataset & seed versioning", "Immutable dataset snapshots (DVC/HF datasets), seed reproducibility", 40),
                        ("Experiment tracking & model registry", "MLflow/W&B run comparisons, staging-to-production promotion gates", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Automated Training & Eval Pipelines", "Trigger retraining and objective regression gates automatically via CI/CD.", [
                    _m("Continuous Training & Eval Gates", "Block promotions if offline accuracy, latency, or bias regresses.", [
                        ("Pipeline DAGs & GPU scheduling", "Kubeflow/Airflow/GitHub runners, spot GPU checkpoint resumption", 45),
                        ("Automated golden-set evaluation", "Pre-deploy schema, hallucination, and latency budget verification", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Low-Latency Model & LLM Serving", "Maximize tokens/sec and cut VRAM cost via quantization and batching.", [
                    _m("vLLM, llama.cpp & FastAPI Serving", "Benchmark quantized Q4_K_M / AWQ serving under concurrent traffic.", [
                        ("Quantization & KV caching", "GGUF Q4_K_M, AWQ, continuous batching, GPU concurrency locking", 50),
                        ("Rollouts & shadow traffic", "Canary weight splits, A/B latency comparison, instant rollback", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Drift Monitoring & Feedback Loops", "Catch silent performance decay and label lag quickly in production.", [
                    _m("Feature/Concept Drift & Guardrails", "Alert on PSI/KL-divergence distribution shifts and toxicity/hallucination spikes.", [
                        ("Input drift & output telemetry", "Missing feature alerts, embedding drift, latency p95/error budgets", 45),
                        ("Human-in-the-loop flywheel", "Curating failed queries back into regression and fine-tuning sets", 40),
                    ], hours=9),
                ]),
            ],
        ),
        # 31. NLP & Generative AI Developer
        make_roadmap(
            skill_id="nlp_genai_developer",
            title="NLP & Generative AI Developer",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["nlp engineer", "generative ai", "llm developer"],
            summary="Master text tokenization, Transformer internals, RAG grounding, QLoRA alignment, and structured GenAI UX.",
            phases_spec=[
                _p("Phase 1: Text Processing & Embeddings", "Compare sparse lexical BM25 representations against dense semantic embeddings.", [
                    _m("Tokenization, TF-IDF & Dense Vectors", "Inspect subword BPE tokens and benchmark cosine retrieval precision.", [
                        ("Subword BPE/SentencePiece tokenization", "Token limits, multilingual token bloat, vocabulary sizing", 40),
                        ("BM25 vs sentence embeddings", "Bi-encoders vs cross-encoders, hybrid retrieval fusion", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Transformer Mechanics & Hugging Face", "Use pretrained encoder/decoder backbones cleanly for classification, NER, and generation.", [
                    _m("Transformers & Decoding Strategies", "Control greedy, top-p, repetition penalty, and KV cache behavior precisely.", [
                        ("Encoder vs decoder architectures", "BERT extraction/classification vs Qwen/Llama causal generation", 45),
                        ("Sampling & decoding control", "Temperature, top-p, beam search, structured JSON grammar constraints", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Fine-Tuning & Alignment", "Adapt 3B-8B open-weights models cleanly to strict domain schemas via QLoRA.", [
                    _m("SFT Datasets, QLoRA & DPO", "Curate leak-free ChatML datasets with response-only loss masking.", [
                        ("Data curation & quality gates", "Deduplication, diverse system/user turns, zero-hallucination URLs", 50),
                        ("Unsloth 4-bit QLoRA & DPO basics", "LoRA target modules, learning rate scheduling, preventing catastrophic forgetting", 55),
                    ], hours=11),
                ]),
                _p("Phase 4: Safety, Evals & Multimodal UX", "Measure groundedness objectively and ship responsive streaming interfaces.", [
                    _m("LLM Evaluation & Guardrails", "Test Faithfulness, Recall@k, JSON schema compliance, and latency.", [
                        ("RAG & generation eval metrics", "Faithfulness, context recall, schema validity, human preference rubrics", 45),
                        ("Streaming UX & safety filters", "SSE token streaming, PII scrubbing, citation verification postprocessors", 40),
                    ], hours=9),
                ]),
            ],
        ),
        # 32. Computer Vision Engineer
        make_roadmap(
            skill_id="computer_vision_engineer",
            title="Computer Vision Engineer",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["computer vision", "opencv", "yolo developer"],
            summary="Build real-time object detection, segmentation, OCR, and edge-deployed vision pipelines.",
            phases_spec=[
                _p("Phase 1: Image Processing & Geometry", "Manipulate matrices, color spaces, filters, and camera homographies cleanly in OpenCV.", [
                    _m("OpenCV & Classical Vision", "Build document skew correction and edge detectors cleanly.", [
                        ("Color spaces, convolutions & edges", "RGB/HSV/Lab, Gaussian smoothing, Canny edges, morphological ops", 45),
                        ("Geometric transforms & features", "Affine/perspective warps, homography alignment, feature matching", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Classification & Transfer Learning", "Fine-tune ConvNeXt/ViT backbones with domain-safe data augmentations.", [
                    _m("Image Classification & Augmentation", "Diagnose class imbalance and lighting shift via confusion matrices.", [
                        ("CNN/ViT pretrained fine-tuning", "Backbone freezing, discriminative LR, Mixup/CutMix, Albumentations", 50),
                        ("Dataset hygiene & leak checks", "Grouping video frames by scene/camera before splitting train/val/test", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Detection, Segmentation & OCR", "Train YOLO/DETR detectors and SAM segmentation models accurately.", [
                    _m("Object Detection & Metrics", "Evaluate IoU, NMS thresholds, and mAP@50:95 across small/large boxes.", [
                        ("YOLO & Transformer detectors", "Bounding box formats, IoU, non-maximum suppression, anchor-free heads", 55),
                        ("Segmentation & OCR pipelines", "Instance vs semantic masks, PaddleOCR/layout parsing pipelines", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Edge Deployment & FPS Optimization", "Export models cleanly to ONNX/TensorRT for real-time edge cameras.", [
                    _m("ONNX Runtime, TensorRT & Streaming", "Hit real-time 30+ FPS budgets using FP16/INT8 calibration.", [
                        ("TensorRT & ONNX quantization", "FP16 half-precision, INT8 PTQ calibration, preprocessing bottlenecks", 45),
                        ("RTSP video streams & tracking", "ByteTrack multi-object tracking, frame queue dropping under load", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 33. Prompt Engineering & AI Automation
        make_roadmap(
            skill_id="prompt_engineering_automation",
            title="Prompt Engineering & AI Automation",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["prompt engineer", "ai automation", "ai workflows"],
            summary="Engineer deterministic prompts, eval harnesses, and automated multi-step AI workflows with human-in-the-loop safety.",
            phases_spec=[
                _p("Phase 1: Structured Prompt Architecture", "Replace vague one-liners with explicit roles, constraints, schemas, and rubrics.", [
                    _m("Clarity, Few-Shot & Schema Design", "Test prompt variations systematically across 20+ edge cases.", [
                        ("Context, constraints & delimiters", "Separating system instructions, untrusted user text, and reference data cleanly", 40),
                        ("Few-shot calibration & JSON mode", "Selecting boundary examples, enforcing enum types, eliminating fluff", 45),
                    ], hours=8),
                ]),
                _p("Phase 2: Reasoning, Tool Routing & Grounding", "Design reliable tool descriptions, verification steps, and explicit abstention rules.", [
                    _m("Tool Schemas & Abstention Prompts", "Prevent fabricated links/facts when retrieval context lacks answers.", [
                        ("Function-calling prompt contracts", "Sharp parameter descriptions, default-to-clarify on ambiguity", 45),
                        ("Grounded citations & abstention", "Refusing unsupported claims honestly when evidence is absent", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Workflow Automation & Integrations", "Automate email triage, CRM enrichment, docs summarization, and QA checks.", [
                    _m("API Automation & Webhooks", "Chain webhook triggers -> structured LLM extraction -> validated actions.", [
                        ("Deterministic chaining & retries", "Python/n8n/Zapier pipelines, schema validators between every step", 45),
                        ("Human approval checkpoints", "Routing high-risk outbound/write actions through review queues", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Prompt Evaluation & Cost Optimization", "Benchmark prompt edits quantitatively instead of relying on vibes.", [
                    _m("Golden Eval Sets & Cost Routing", "Route trivial turns to small/fast models and complex turns to stronger ones.", [
                        ("Regression test matrices", "Automated assertions on format, tone, accuracy, and latency", 40),
                        ("Token caching & tier routing", "Prompt prefix reuse, model cascading, budget alerts", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 34. QA & Test Automation Engineer
        make_roadmap(
            skill_id="qa_engineer",
            title="QA & Test Automation Engineer",
            category="Tech & Programming",
            domain_key="backend",
            aliases=["qa engineer", "sdet", "test automation", "playwright"],
            summary="Build reliable testing pyramids covering API contracts, Playwright E2E suites, performance load tests, and CI gates.",
            phases_spec=[
                _p("Phase 1: Testing Mindset & Risk-Based QA", "Write sharp reproducible bug reports, test matrices, and boundary test cases.", [
                    _m("Test Design & Boundary Analysis", "Apply equivalence partitioning and risk prioritization to feature specs.", [
                        ("Test pyramid & risk heuristics", "Unit vs integration vs E2E cost/flakiness trade-offs", 35),
                        ("Boundary & state-transition cases", "Edge inputs, race conditions, role-based permission matrices", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: API & Database Test Automation", "Automate REST validation, auth isolation checks, and SQL state assertions.", [
                    _m("Pytest API Suites & Contract Checks", "Test happy paths, 400/401/403/404 status codes, and cross-tenant boundaries.", [
                        ("REST API assertions with pytest", "Schema validation, idempotency checks, fixture seeding cleanly", 45),
                        ("DB & auth isolation verification", "Verifying cross-user 403/404 isolation and rollback consistency", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Browser E2E with Playwright", "Write zero-flake Playwright tests using accessible locators and auto-waiting.", [
                    _m("Playwright Page Objects & Debugging", "Eliminate brittle sleep() calls via web-first assertions and trace viewer.", [
                        ("Accessible role/label selectors", "getByRole, getByLabel, network interception, auth storage state reuse", 50),
                        ("Trace Viewer & flake elimination", "Isolated test accounts, deterministic seeds, visual diffing", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Performance & CI Quality Gates", "Catch p95 regressions with k6 load scripts inside every pull request.", [
                    _m("CI Pipelines & k6 Load Testing", "Gate deploys automatically on failing smoke suites and latency SLOs.", [
                        ("GitHub Actions matrix sharding", "Parallel browser shards, trace artifacts on failure", 40),
                        ("k6 performance & smoke scripts", "Simulating realistic ramp-up concurrency and checking error thresholds", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 35. Linux Administration & Shell Scripting
        make_roadmap(
            skill_id="linux_essentials",
            title="Linux Administration & Shell Scripting",
            category="Cloud & DevOps",
            domain_key="cloud_devops",
            aliases=["linux", "bash scripting", "sysadmin"],
            summary="Master the Linux CLI, POSIX permissions, systemd services, networking diagnostics, and safe Bash scripts.",
            phases_spec=[
                _p("Phase 1: Filesystem, Text Streams & Permissions", "Process logs rapidly with grep/awk/sed and manage UNIX permissions cleanly.", [
                    _m("Core CLI, Pipes & Permissions", "Navigate servers confidently without GUIs.", [
                        ("FHS hierarchy & file ops", "stdin/stdout/stderr redirection, pipes, find, tar, rsync", 40),
                        ("Users, groups & chmod/chown", "Octal permissions, sticky bits, sudoers least-privilege", 40),
                        ("Log text processing", "grep -E, awk column math, sed transforms, jq JSON parsing", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: Processes, Services & Storage", "Manage systemd units, cron timers, disks, and swap safely.", [
                    _m("systemd, Disks & Resource Limits", "Diagnose stuck daemons and full disks quickly.", [
                        ("systemd units & journalctl", "Writing custom service files, timer jobs, tailing service logs", 45),
                        ("Filesystems, df/du & memory", "Mounting volumes, finding space leaks, OOM killer logs", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Networking, SSH & Firewalls", "Configure key-based SSH hardening, UFW firewalls, and reverse proxies.", [
                    _m("SSH Keys, Ports & Firewalling", "Debug port binding and DNS lookups systematically.", [
                        ("SSH hardening & port forwarding", "Ed25519 keys, ssh_config, disabling password root login, tunneling", 45),
                        ("Socket inspection & UFW/nftables", "ss -tulpn, curl -v, dig, firewall rule ordering", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Defensive Bash Automation", "Write portable, fail-fast Bash automation using strict mode and shellcheck.", [
                    _m("Safe Bash Scripting", "Automate backups and health checks without quoting bugs.", [
                        ("Strict mode & safe quoting", "set -euo pipefail, quoting \"$var\", traps on EXIT cleanup", 45),
                        ("Arrays, functions & shellcheck", "Idempotent setup scripts validated with shellcheck", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 36. Git/GitHub & Engineering Workflows
        make_roadmap(
            skill_id="git_github",
            title="Git, GitHub & Engineering Collaboration",
            category="Tech & Programming",
            domain_key="cloud_devops",
            aliases=["git", "github", "version control"],
            summary="Master clean commits, branching strategies, rebase/cherry-pick conflict resolution, PR reviews, and Actions CI.",
            phases_spec=[
                _p("Phase 1: Git Internals & Daily Workflows", "Understand commits, trees, HEAD, staging, and clean atomic diffs.", [
                    _m("Commits, Staging & Diff Inspection", "Craft clear commit messages and inspect changes before committing.", [
                        ("Working tree, index & commits", "git status, add -p interactive hunks, meaningful commit messages", 35),
                        ("Logs, blame & bisect debugging", "git log --graph, git show, git bisect to find regressions fast", 40),
                    ], hours=7),
                ]),
                _p("Phase 2: Branching, Merging & Conflict Mastery", "Resolve merge/rebase conflicts calmly without losing teammate edits.", [
                    _m("Branches, Merge vs Rebase & Recovery", "Recover mistaken resets safely using git reflog.", [
                        ("Merge vs interactive rebase", "Fast-forward, squash merges, rebase -i cleanup before PRs", 45),
                        ("Conflict resolution & reflog", "3-way diff markers, git stash, reflog safety net, cherry-pick", 45),
                    ], hours=8),
                ]),
                _p("Phase 3: GitHub Pull Requests & Code Review", "Give constructive senior-grade code reviews and maintain clean PR scopes.", [
                    _m("PR Hygiene & Code Review Etiquette", "Keep PRs small, testable, and backed by automated checks.", [
                        ("Focused PRs & issue linking", "Clear PR descriptions, screenshots/tests, branch protection rules", 35),
                        ("Constructive review practices", "Distinguishing blockers from nits, catching edge cases early", 35),
                    ], hours=7),
                ]),
                _p("Phase 4: Releases, Security & CI Automation", "Protect repositories against leaked keys and automate checks on every push.", [
                    _m("Tags, Secret Hygiene & Actions", "Configure CI checks, CODEOWNERS, and .gitignore discipline.", [
                        ("Tags, releases & changelogs", "Annotated semantic version tags, hotfix cherry-picks", 35),
                        (".gitignore, secret defense & Actions", "Never committing .env/tokens, PR lint/pytest workflows", 40),
                    ], hours=7),
                ]),
            ],
        ),
        # 37. System Design & Software Architecture
        make_roadmap(
            skill_id="system_design",
            title="System Design & Software Architecture",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["system design", "software architect", "distributed systems"],
            summary="Design scalable architectures covering load balancing, partitioning, caching, queues, and consensus trade-offs.",
            phases_spec=[
                _p("Phase 1: Core Scaling Building Blocks", "Estimate QPS/storage back-of-the-envelope and eliminate single points of failure.", [
                    _m("Load Balancers, CDNs & Sizing", "Walk through capacity math from DAU to bandwidth and DB IOPS.", [
                        ("Back-of-the-envelope capacity", "DAU -> RPS/peak RPS, payload bandwidth, 5-year storage sizing", 45),
                        ("Reverse proxies, L4/L7 & CDNs", "Edge caching, consistent hashing rings, health-checked failover", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Data Tier Scaling & Caching", "Scale databases via read replicas, sharding, and write-through/aside caches.", [
                    _m("Sharding, Replication & Redis Patterns", "Handle hot keys, cache stampedes, and cross-shard queries cleanly.", [
                        ("Replication lag & read scaling", "Leader-follower lag anomalies, read-your-own-writes routing", 45),
                        ("Sharding keys & cache patterns", "Avoiding celebrity hot shards, cache-aside vs write-through, eviction TTLs", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Asynchronous Messaging & Consistency", "Apply CAP/PACELC trade-offs and design idempotent event streams cleanly.", [
                    _m("Queues, CAP Theorem & Idempotency", "Separate synchronous critical paths from asynchronous fan-out.", [
                        ("CAP, PACELC & consensus intuition", "Eventual vs strong consistency, Raft leader election basics", 45),
                        ("Kafka/queues, fan-out & backpressure", "Dead-letter queues, push vs pull feeds, rate limiting algorithms", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Classic Architecture Case Studies", "Defend clear, pragmatic designs end-to-end under interview constraints.", [
                    _m("Real-World System Blueprints", "Design URL shorteners, chat apps, search autocomplete, and notifications.", [
                        ("URL shortener, rate limiter & feed", "62-bit base62 encoding, distributed token bucket, hybrid push-pull feed", 50),
                        ("Real-time chat & video/upload", "WebSocket connection gateways, pre-signed S3 uploads, chunked streaming", 50),
                    ], hours=10),
                ]),
            ],
        ),
        # 38. Blockchain & Smart Contract Developer
        make_roadmap(
            skill_id="blockchain_developer",
            title="Blockchain & Smart Contract Developer",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["blockchain", "web3", "solidity developer"],
            summary="Develop, test, fuzz, and secure EVM smart contracts in Solidity with Foundry and frontend wallet integration.",
            phases_spec=[
                _p("Phase 1: Cryptography, Consensus & EVM Mechanics", "Understand public-key signatures, Merkle trees, gas, and EVM storage layout.", [
                    _m("Distributed Ledgers & EVM Internals", "Trace transactions, gas metering, and storage slots directly.", [
                        ("Hashes, ECDSA signatures & Merkle proofs", "Transaction verification, nonces, public/private key derivation", 45),
                        ("EVM execution & gas model", "Storage vs memory vs calldata, ABI encoding, L1 vs L2 rollups", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Solidity & Foundry Development", "Write clean ERC-20/ERC-721 contracts inheriting audited OpenZeppelin primitives.", [
                    _m("Solidity Core & Foundry Tooling", "Build and test modular contracts locally with Forge/Anvil.", [
                        ("State variables, modifiers & events", "Visibility rules, payable safety, custom errors saving gas", 45),
                        ("ERC standards & OpenZeppelin", "ERC-20/721/1155, Ownable/AccessControl roles, safe math", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Smart Contract Security & Auditing", "Prevent reentrancy, integer/oracle manipulation, and access-control exploits.", [
                    _m("Vulnerability Classes & Invariant Fuzzing", "Write Foundry fuzz tests exploiting and patching common DeFi bugs.", [
                        ("Reentrancy, CEI & flash-loan risks", "Checks-Effects-Interactions, ReentrancyGuard, TWAP vs spot oracle traps", 50),
                        ("Foundry invariant & fuzz testing", "Fork testing against mainnet state, Slither static analysis", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: dApp Integration & Indexing", "Connect viem/wagmi UIs cleanly and index contract events reliably.", [
                    _m("Wallet UX & Event Indexers", "Handle chain switches, transaction receipts, and optimistic UIs safely.", [
                        ("viem/wagmi frontend flows", "ABI typed calls, simulation before signing, pending/reorg states", 40),
                        ("Event indexing & IPFS storage", "Subgraphs/indexers vs RPC polling, content-addressed metadata", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 39. Game Developer (Unity/C#)
        make_roadmap(
            skill_id="game_developer",
            title="Game Developer (Unity & C#)",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["game developer", "unity c#", "indie game dev"],
            summary="Build responsive 2D/3D games with C#, Unity physics, animation state machines, juice, and optimization.",
            phases_spec=[
                _p("Phase 1: C# & Vector Math for Games", "Apply vectors, dot products, delta-time movement, and OOP/component design.", [
                    _m("C# Scripting & Game Math", "Build crisp player movement independent of monitor frame rate.", [
                        ("Delta-time, vectors & normalization", "Time.deltaTime, normalized diagonals, dot/cross product aiming", 45),
                        ("MonoBehaviour lifecycle & C# events", "Awake/Start/Update/FixedUpdate separation, decoupled C# actions", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Physics, Collisions & Game Feel", "Tune responsive controllers with raycasts, coyote time, camera shake, and audio.", [
                    _m("2D/3D Physics & Character Controllers", "Build a tight platformer or top-down prototype fun to move around.", [
                        ("Rigidbodies, colliders & raycasting", "FixedUpdate physics, layer collision matrices, trigger zones", 45),
                        ("Game feel & ScriptableObjects", "Input buffering, Cinemachine camera damping, data-driven ScriptableObjects", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: AI, UI & Animation Systems", "Implement finite state machines, NavMesh pathfinding, and responsive HUDs.", [
                    _m("Enemy AI, UI Toolkit & Animator", "Create modular enemy patrols/chases and pause/inventory menus.", [
                        ("Animator state machines & NavMesh", "Blend trees, transition conditions, NavMesh agents & obstacles", 45),
                        ("UI Canvas/Toolkit & save systems", "Health bars, object pooling projectiles, JSON checkpoint saves", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Profiling, Polish & Release", "Eliminate GC frame spikes in Unity Profiler and ship playable builds cleanly.", [
                    _m("Unity Profiler, Audio & Build Ship", "Optimize draw calls, fix allocation spikes, and publish on itch.io/Steam.", [
                        ("GC alloc & draw-call profiling", "Caching component lookups, texture atlases, batching", 40),
                        ("Playtesting, SFX polish & builds", "Juice feedback loops, crash-free cross-platform export", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 40. Embedded Systems & IoT Engineer
        make_roadmap(
            skill_id="embedded_iot",
            title="Embedded Systems & IoT Engineer",
            category="Tech & Programming",
            domain_key="systems",
            aliases=["embedded systems", "iot engineer", "firmware developer"],
            summary="Program microcontrollers cleanly in C/C++, interface I2C/SPI/UART peripherals, run FreeRTOS, and connect MQTT IoT fleets.",
            phases_spec=[
                _p("Phase 1: Bare-Metal C & Microcontroller Basics", "Manipulate hardware registers safely via bitwise ops and volatile semantics.", [
                    _m("Embedded C, GPIO & Interrupts", "Blink LEDs, debounce buttons cleanly with timers and ISRs.", [
                        ("Bitwise register control & volatile", "Bitmasks, memory-mapped I/O, fixed-width stdint types", 45),
                        ("Timers, PWM & interrupts (ISR)", "Keep ISRs short, flag queues, hardware PWM servo/dimming control", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Serial Buses & Sensor Interfacing", "Connect sensors and displays reliably over UART, I2C, and SPI.", [
                    _m("UART, I2C, SPI & Logic Analyzers", "Debug bus timing mismatches cleanly with a logic analyzer.", [
                        ("UART & I2C protocols", "Baud rates, ring buffers, pull-up resistors, 7-bit addressing/ACKs", 50),
                        ("SPI & ADC/DAC acquisition", "Clock polarity/phase, chip-select lines, DMA sampling", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Real-Time OS (FreeRTOS)", "Schedule deterministic concurrent firmware tasks without priority inversion.", [
                    _m("FreeRTOS Tasks, Queues & Semaphores", "Separate sensor polling, display UI, and network upload tasks cleanly.", [
                        ("Preemptive scheduling & stack sizing", "Task priorities, watchdog timers, detecting stack overflows", 45),
                        ("Queues, mutexes & low-power sleep", "Inter-task queues, priority inheritance mutexes, deep-sleep battery tuning", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: IoT Connectivity, Security & OTA", "Stream encrypted telemetry via MQTT/TLS and push safe OTA firmware updates.", [
                    _m("Wi-Fi/BLE, MQTT TLS & Dual-Bank OTA", "Avoid bricking remote field devices during firmware upgrades.", [
                        ("MQTT/CoAP & mTLS security", "QoS levels, broker keepalives, flash encryption, unique device certs", 45),
                        ("A/B partition OTA updates", "Rollback verification flags, CRC checks, brownout safety", 40),
                    ], hours=9),
                ]),
            ],
        ),
        # 41. Network Engineering
        make_roadmap(
            skill_id="network_engineer",
            title="Network Engineer",
            category="Cloud & DevOps",
            domain_key="cloud_devops",
            aliases=["network engineer", "ccna", "netops"],
            summary="Design subnetted IP networks, switching VLANs, OSPF/BGP routing, VPN tunnels, and packet-level diagnostics.",
            phases_spec=[
                _p("Phase 1: OSI Model, IPv4/IPv6 & Subnetting", "Calculate CIDR subnets, broadcast addresses, and ARP resolution mentally.", [
                    _m("IP Addressing, CIDR & Switching", "Configure VLANs and trunk ports across simulated campus switches.", [
                        ("CIDR subnetting & VLSM", "Subnet masks, supernetting, private RFC1918 ranges, IPv6 basics", 45),
                        ("Ethernet, MAC tables, VLANs & STP", "802.1Q trunking, broadcast domains, Spanning Tree loop prevention", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Routing Protocols & NAT", "Build resilient multi-router topologies with static routes and OSPF/BGP.", [
                    _m("Static Routing, OSPF & BGP", "Trace routing tables, longest-prefix match, and NAT traversal cleanly.", [
                        ("OSPF link-state routing", "Areas, LSAs, cost metrics, DR/BDR elections", 50),
                        ("BGP & enterprise NAT/PAT", "AS path selection, peering fundamentals, stateful NAT translation", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Network Services, VPNs & Firewalls", "Operate DHCP, DNS, ACLs, WireGuard/IPsec VPNs, and Zero-Trust zones.", [
                    _m("DNS, DHCP & VPN Security", "Connect branch offices securely using IPsec/WireGuard site-to-site tunnels.", [
                        ("DNS, DHCP & NTP infrastructure", "DHCP relays, authoritative vs recursive DNS, split-horizon zones", 40),
                        ("ACLs, Firewalls & IPsec/WireGuard", "Stateful packet inspection, encrypted tunnels, DMZ segmentation", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Packet Capture & NetOps Automation", "Capture latency/retransmission bugs with Wireshark and automate configs via Python.", [
                    _m("Wireshark Triage & Netmiko/Ansible", "Diagnose MTU blackholes, asymmetric routing, and packet loss rapidly.", [
                        ("Wireshark TCP troubleshooting", "TCP retransmissions, duplicate ACKs, window scaling, TLS failures", 45),
                        ("Configuration automation & SNMP", "Netmiko/NAPALM checks, syslog alerting, Git-backed device configs", 40),
                    ], hours=9),
                ]),
            ],
        ),
        # 42. Power BI & Tableau BI Specialist
        make_roadmap(
            skill_id="bi_specialist",
            title="Power BI & Tableau BI Specialist",
            category="AI & Machine Learning",
            domain_key="data",
            aliases=["power bi", "tableau", "business intelligence developer"],
            summary="Model executive star schemas, author clean DAX/LOD calculations, enforce row-level security, and optimize dashboards.",
            phases_spec=[
                _p("Phase 1: Data Shaping & Star Schema Modeling", "Transform raw exports with Power Query M into clean fact/dimension models.", [
                    _m("Power Query ETL & Star Schemas", "Eliminate bi-directional many-to-many modeling errors early.", [
                        ("Power Query M transformations", "Unpivoting, type hygiene, merge vs append, query folding to SQL", 45),
                        ("Star schema architecture", "One-to-many single-direction filters, dedicated Date dimension tables", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: DAX Measures & Tableau LODs", "Write accurate time-intelligence and cohort measures with explicit filter context.", [
                    _m("DAX Context & Tableau LOD Expressions", "Master CALCULATE filter overrides, YoY growth, and FIXED LODs.", [
                        ("DAX row vs filter context", "CALCULATE, ALL/REMOVEFILTERS, DATESYTD, SAMEPERIODLASTYEAR", 55),
                        ("Tableau table calcs & LODs", "FIXED/INCLUDE/EXCLUDE expressions, parameters, dynamic top-N sets", 45),
                    ], hours=11),
                ]),
                _p("Phase 3: Visual Hierarchy & UX Design", "Design executive screens that answer top business questions in under 5 seconds.", [
                    _m("Dashboard UX & Drillthrough", "Apply Z-pattern KPI placement, clean color restraint, and tooltip pages.", [
                        ("KPI cards, variance & small multiples", "Actual vs Budget vs Prior Year clarity without clutter", 40),
                        ("Interactive slicers & drillthrough", "Bookmarks, cross-filter controls, mobile report layouts", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Governance, RLS & Performance", "Secure multi-region metrics with Row-Level Security and speed up visuals.", [
                    _m("Row-Level Security & Refresh Ops", "Audit DAX Studio / Performance Analyzer bottlenecks before publishing.", [
                        ("Dynamic Row-Level Security (RLS)", "USERPRINCIPALNAME() security bridge tables, workspace role separation", 40),
                        ("Scheduled refresh & VertiPaq tuning", "Incremental refresh partitions, reducing high-cardinality text columns", 40),
                    ], hours=8),
                ]),
            ],
        ),
    ]
