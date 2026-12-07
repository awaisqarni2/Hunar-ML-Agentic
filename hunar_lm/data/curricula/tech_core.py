"""World's Top 100 Skills (1-25): Core Tech, Software, AI, Data, Cloud, Security & Mobile."""

from __future__ import annotations

from typing import Any

from ._builder import make_roadmap


def _p(title: str, objective: str, modules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "objective": objective, "modules": modules}


def _m(title: str, how_to_learn: str, topics: list[tuple[str, str, int]], hours: int = 8) -> dict[str, Any]:
    return {"title": title, "how_to_learn": how_to_learn, "topics": topics, "est_hours": hours}


def build_tech_core_roadmaps() -> list[dict[str, Any]]:
    return [
        # 1. Python Developer (exact multi-phase depth requested)
        make_roadmap(
            skill_id="python_developer",
            title="Python Developer",
            category="Tech & Programming",
            domain_key="python",
            aliases=["python", "python programming", "core python"],
            summary="Master Python from core syntax, mutability, data structures, functions, and OOP to domain frameworks.",
            phases_spec=[
                _p("Phase 1: Core Basics & Control Flow", "Master Python syntax, types, mutability, and loop control flow.", [
                    _m("Variables, Syntax & Operators", "Write 15+ interactive scripts testing snake_case naming, type casting, f-strings, and operators before reading advanced guides.", [
                        ("Variables, syntax, and operators", "snake_case naming, type casting (int/float/str), f-strings, arithmetic, comparison, logical, and membership operators", 40),
                        ("Data types & mutability", "int, float, str, bool, None; mutable collections (list, dict, set) vs immutable types (str, tuple, numbers)", 45),
                        ("Conditionals and loops", "if/elif/else, structural match, for/while loops, range(), break, continue, enumerate(), and zip()", 50),
                    ], hours=10),
                ]),
                _p("Phase 2: Data Structures", "Choose optimal built-in containers and build concise transformations cleanly.", [
                    _m("Built-In Containers & Comprehensions", "Practice solving 20 small lookup, deduplication, and transformation problems comparing list vs set vs dict performance.", [
                        ("Lists and tuples", "Ordered sequences, slicing, indexing, mutable lists for dynamic data vs immutable tuples for fixed records", 45),
                        ("Dictionaries and sets", "Hash-based key-value O(1) lookups with dict and unordered unique membership checks with set", 45),
                        ("Comprehensions", "Concise list, set, and dict comprehensions with inline filter predicates without sacrificing readability", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Functions & Program Structure", "Structure modular codebases with clean functions, iterators, and virtual environments.", [
                    _m("Functions, Scope & Functional Tools", "Refactor procedural scripts into pure functions using *args/**kwargs, closures, and generators.", [
                        ("Functions and scope", "def blocks, positional/keyword/default arguments, return values, LEGB local vs global scope rules", 45),
                        ("Handy functional tools", "Lambda expressions, iterators, yield generators, decorators, map(), filter(), and functools helpers", 50),
                        ("Modules, packages, and environments", "Built-in modules (os, math, json, pathlib), custom package imports, pip dependencies, and python -m venv isolation", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Error Handling, Files & OOP", "Build fault-tolerant programs and model real entities cleanly with OOP.", [
                    _m("Exceptions, File I/O & Object-Oriented Programming", "Build a CLI expense tracker storing JSON state with try/except guards and clean class hierarchies.", [
                        ("Exceptions & defensive error handling", "try, except, else, finally blocks, custom exception classes, and traceback reading", 40),
                        ("File & environment handling", "with open() context managers, CSV/JSON serialization, pathlib paths, and .env config via os.environ", 40),
                        ("Object-Oriented Programming (OOP)", "Classes, objects, __init__, attributes, instance/class methods, inheritance, composition, and dataclasses", 55),
                    ], hours=12),
                ]),
                _p("Phase 5: Practical Next Steps Beyond Core Python", "Adopt engineering workflows and branch into Data/ML or Backend specialization.", [
                    _m("Workflow Tools & Domain Libraries", "Ship one end-to-end tested project on GitHub using pytest and your chosen domain stack.", [
                        ("Workflow tools, Git & clean code", "CLI navigation, Git/GitHub branching, PEP 8 formatting, type hints, and pytest unit tests", 45),
                        ("Domain libraries & tracks", "NumPy and Pandas for Data/ML pipelines, or Django and FastAPI for production web APIs", 60),
                    ], hours=12),
                ]),
            ],
        ),
        # 2. JavaScript & TypeScript Developer
        make_roadmap(
            skill_id="javascript_typescript",
            title="JavaScript & TypeScript Developer",
            category="Tech & Programming",
            domain_key="javascript",
            aliases=["javascript", "typescript", "js", "ts"],
            summary="Learn modern ES2024 JavaScript, async internals, DOM manipulation, and strict TypeScript.",
            phases_spec=[
                _p("Phase 1: Modern JavaScript Foundations", "Understand execution contexts, closures, and ES6+ syntax.", [
                    _m("JS Syntax, Closures & Execution", "Run code in Node.js and browser DevTools, tracing lexical scope and hoisting.", [
                        ("Variables, types & destructuring", "let/const, primitive vs reference types, template literals, spread/rest operators, destructuring", 40),
                        ("Functions, scope & closures", "Arrow functions, lexical scope, closures, this binding, modules (ESM import/export)", 45),
                    ], hours=8),
                ]),
                _p("Phase 2: Asynchronous JS & Browser DOM", "Build interactive interfaces powered by Promises and Web APIs.", [
                    _m("Event Loop, Async/Await & DOM", "Build a debounced search app fetching live JSON APIs with AbortController cleanup.", [
                        ("Event loop & microtasks", "Call stack, Web APIs, callback queue, microtask queue, and Promise resolution order", 45),
                        ("Promises, async/await & Fetch", "try/catch async error handling, Promise.all, fetch API, JSON parsing, CORS basics", 45),
                        ("DOM & browser events", "querySelector, event delegation, bubbling, localStorage, and form validation", 40),
                    ], hours=10),
                ]),
                _p("Phase 3: TypeScript & Type Safety", "Eliminate runtime type bugs using static types and generics.", [
                    _m("TypeScript Type System", "Migrate a vanilla JS project to strict tsconfig settings without using any.", [
                        ("Interfaces, unions & narrowing", "interface vs type, literal unions, discriminated unions, typeof/in type guards", 45),
                        ("Generics & utility types", "Generic functions/constraints, Partial, Pick, Omit, Record, and strict null checks", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Tooling & Testing", "Ship bundled, linted, and unit-tested TS code.", [
                    _m("Vite, ESLint & Vitest", "Configure automated linting and unit tests in CI.", [
                        ("Package management & Vite", "npm/pnpm scripts, tree-shaking, Vite bundling, environment variables", 35),
                        ("Unit & integration testing", "Vitest/Jest assertions, mocking fetch responses, async component tests", 45),
                    ], hours=8),
                ]),
            ],
        ),
        # 3. Frontend Developer
        make_roadmap(
            skill_id="frontend_developer",
            title="Frontend Web Developer",
            category="Tech & Programming",
            domain_key="frontend",
            aliases=["frontend", "frontend engineer", "react developer"],
            summary="Build accessible, responsive, high-performance web applications with React and modern CSS.",
            phases_spec=[
                _p("Phase 1: Semantic HTML & Modern CSS", "Craft responsive accessible layouts across mobile and desktop.", [
                    _m("HTML5 Semantics & Accessibility", "Build a keyboard-navigable multi-section landing page passing Lighthouse accessibility checks.", [
                        ("Semantic HTML landmarks", "header, nav, main, article, section, form labels, and ARIA roles", 35),
                        ("Flexbox & CSS Grid layouts", "Flex axis alignment, Grid template areas, responsive breakpoints, fluid clamp() typography", 50),
                    ], hours=8),
                ]),
                _p("Phase 2: Interactive JS & Tailwind CSS", "Style rapidly and manage browser state cleanly.", [
                    _m("Utility CSS & DOM Interactivity", "Build responsive themeable components with design tokens and Tailwind CSS.", [
                        ("Tailwind CSS architecture", "Utility composition, responsive prefixes, dark mode, reusable component patterns", 40),
                        ("Client-side state & APIs", "Fetch pipelines, loading/error states, optimistic UI updates", 45),
                    ], hours=8),
                ]),
                _p("Phase 3: React & Modern State Management", "Architect reusable component trees and side-effect lifecycles.", [
                    _m("React Core & Hooks", "Build a CRUD dashboard with routing, stable keys, custom hooks, and debounced search.", [
                        ("Components, JSX & reconciliation", "Props, composition, stable list keys, conditional rendering, controlled inputs", 45),
                        ("useState, useEffect & custom hooks", "Effect dependencies, cleanup functions, AbortController, extracting reusable hooks", 55),
                        ("Routing & server-state caching", "React Router, URL params, TanStack Query/axios interceptors, JWT refresh flows", 50),
                    ], hours=14),
                ]),
                _p("Phase 4: Performance & Production Shipping", "Optimize Core Web Vitals and automate frontend tests.", [
                    _m("Web Performance & Testing", "Audit bundle sizes, lazy-load routes, and write component tests.", [
                        ("Core Web Vitals (LCP, CLS, INP)", "Code splitting, React.lazy, image optimization, memoization without premature optimization", 40),
                        ("Testing & deployment", "Vitest, React Testing Library user-event tests, Vercel/Netlify production builds", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 4. Backend Developer
        make_roadmap(
            skill_id="backend_developer",
            title="Backend Web Developer",
            category="Tech & Programming",
            domain_key="backend",
            aliases=["backend", "backend engineer", "api developer"],
            summary="Design scalable REST APIs, relational schemas, authentication systems, and background workers.",
            phases_spec=[
                _p("Phase 1: HTTP, Auth & Web Frameworks", "Master request-response lifecycles, serializers, and access control.", [
                    _m("REST APIs with Django or FastAPI", "Build CRUD endpoints with strict schema validation and pagination.", [
                        ("HTTP verbs, status codes & REST", "GET/POST/PATCH/DELETE idempotency, 200/201/400/401/403/404 semantics, pagination", 40),
                        ("Serializers, Pydantic & validation", "Input validation boundaries, nested DTOs, structured error responses", 45),
                        ("Authentication & authorization", "Argon2/bcrypt password hashing, JWT access/refresh rotation, RBAC object ownership", 50),
                    ], hours=12),
                ]),
                _p("Phase 2: Relational Databases & Performance", "Model normalized schemas and eliminate N+1 bottlenecks.", [
                    _m("PostgreSQL, ORM & Indexing", "Write migrations, inspect EXPLAIN ANALYZE query plans, and add composite indexes.", [
                        ("Normalization & schema design", "Foreign keys, 1:1/1:N/M:N relations, migrations, database constraints", 45),
                        ("ORM optimization & indexing", "select_related/prefetch_related against N+1 queries, B-tree indexes, ACID transactions", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Caching, Queues & Containers", "Offload slow jobs asynchronously and package services reliably.", [
                    _m("Redis Caching, Celery & Docker", "Move email/heavy jobs to worker queues and cache hot read endpoints.", [
                        ("Redis caching & rate limiting", "Cache invalidation TTLs, sliding-window throttling, idempotency keys", 45),
                        ("Async task queues & Docker", "Celery/background workers, multi-stage Dockerfiles, docker-compose Postgres+Redis", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Testing, Observability & Security", "Protect production APIs against OWASP risks and regressions.", [
                    _m("API Testing, Logging & Hardening", "Achieve high integration test coverage with pytest/DRF APIClient.", [
                        ("Integration & security testing", "Cross-tenant isolation tests, SQLi/XSS/CSRF defenses, CORS policies", 45),
                        ("Structured logging & health checks", "JSON logs, request IDs, /healthz probes, OpenAPI Swagger contracts", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 5. Full Stack Developer
        make_roadmap(
            skill_id="full_stack_developer",
            title="Full Stack Web Developer",
            category="Tech & Programming",
            domain_key="frontend",
            aliases=["full stack", "fullstack developer", "mern"],
            summary="Connect modern React/TypeScript UIs with secure backend APIs, SQL databases, and CI/CD.",
            phases_spec=[
                _p("Phase 1: Web UI & TypeScript Foundations", "Create responsive frontends with HTML, Tailwind CSS, and React.", [
                    _m("React + TypeScript UI", "Build modular UI views and reusable form components.", [
                        ("Semantic HTML, CSS Grid & Tailwind", "Responsive page shells, accessible forms, design system tokens", 45),
                        ("React hooks & TypeScript contracts", "Typed props/state, custom hooks, protected route wrappers", 50),
                    ], hours=10),
                ]),
                _p("Phase 2: Backend API & Relational Data", "Expose validated REST endpoints backed by PostgreSQL.", [
                    _m("REST APIs & Database Persistence", "Build user auth, role permissions, and normalized SQL schemas.", [
                        ("Backend routing & validation", "Django DRF or Node/Express controllers, serializers/Zod schemas, status codes", 50),
                        ("PostgreSQL & JWT security", "Migrations, indexing, Argon2 hashing, refresh token rotation", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: End-to-End Integration & Async Workflows", "Wire frontend state with backend jobs and real-time status.", [
                    _m("Full-Stack Data Flow & Queues", "Handle optimistic updates, pagination, and background task polling.", [
                        ("Axios/Fetch API client architecture", "Auth interceptors, auto-refresh retries, centralized error toasts", 40),
                        ("Background jobs & file uploads", "S3-compatible object storage, pre-signed URLs, Celery/BullMQ workers", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Docker Deployment & E2E QA", "Ship containerized full-stack products with automated pipelines.", [
                    _m("Containers, Testing & Cloud Deploy", "Run Playwright smoke tests and deploy with reverse-proxy TLS.", [
                        ("Docker Compose & Nginx", "Frontend + backend + Postgres compose stack, environment secrets", 45),
                        ("Automated CI & Playwright E2E", "GitHub Actions lint/test/build gates, end-to-end login/CRUD verification", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 6. AI Engineer
        make_roadmap(
            skill_id="ai_engineer",
            title="AI Engineer",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["ai engineer", "llm engineer", "agentic ai"],
            summary="Build production LLM applications, Hybrid RAG pipelines, tool-using agents, fine-tuned models, and evals.",
            phases_spec=[
                _p("Phase 1: LLM Foundations & Structured Outputs", "Master tokenization, prompting, JSON schemas, and API reliability.", [
                    _m("LLM APIs, Prompting & JSON Validation", "Build structured extractors enforcing Pydantic schemas with retry repair.", [
                        ("Transformers, context & tokenization", "Attention intuition, context windows, temperature/top-p, token cost tradeoffs", 45),
                        ("Structured JSON & function calling", "Tool schemas, Pydantic output validation, chain-of-thought vs zero-shot", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Hybrid RAG & Vector Search", "Ground model answers strictly in verified corpora without hallucinations.", [
                    _m("Embeddings, Chunking & Hybrid Retrieval", "Build a BM25 + dense vector retriever with metadata filtering and strict URL citations.", [
                        ("Chunking & embedding models", "Overlap strategies, cosine similarity, HNSW vector indexes, domain metadata", 50),
                        ("Hybrid search & reranking", "BM25 lexical + dense fusion (RRF), cross-encoder rerankers, grounded citation checks", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Multi-Step Agentic Systems", "Design deterministic tool loops, memory, and guardrails.", [
                    _m("LangGraph Workflows & Safety Guardrails", "Orchestrate planner/specialist/verifier nodes with max-step caps.", [
                        ("Tool execution & state graphs", "LangGraph StateGraph, typed tool validators, error recovery fallbacks", 50),
                        ("Guardrails & abstention", "Prompt-injection resistance, unverified URL stripping, safe offline fallbacks", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Evaluation, Fine-Tuning & Serving", "Quantify model quality rigorously and fine-tune domain weights.", [
                    _m("LLM Evals, QLoRA & Fast Serving", "Run baseline vs fine-tuned benchmarks and serve Q4_K_M / 4-bit endpoints.", [
                        ("Evaluation suites & regression gates", "Task accuracy, JSON validity, hallucination rate, latency benchmarks", 45),
                        ("QLoRA fine-tuning & GGUF serving", "Unsloth 4-bit LoRA, response-only loss masking, GGUF Q4_K_M / OpenAI-compatible APIs", 55),
                    ], hours=12),
                ]),
            ],
        ),
        # 7. Machine Learning Engineer
        make_roadmap(
            skill_id="machine_learning_engineer",
            title="Machine Learning Engineer",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["ml engineer", "machine learning", "ml"],
            summary="Master statistical math, scikit-learn modeling, deep learning, validation discipline, and ML deployment.",
            phases_spec=[
                _p("Phase 1: Math & Data Foundations", "Build intuition for vectors, gradients, probability, and Pandas pipelines.", [
                    _m("Linear Algebra, Calculus & Probability", "Implement dot products, cosine similarity, and Bayes updates from scratch in NumPy.", [
                        ("Linear algebra for ML", "Vectors, matrices, eigenvalues, norms, projections in NumPy", 45),
                        ("Probability & gradients", "Conditional probability, Bayes theorem, distributions, partial derivatives & chain rule", 50),
                        ("NumPy & Pandas wrangling", "Vectorized arrays, merges, missing-value imputation, vectorized feature transforms", 45),
                    ], hours=12),
                ]),
                _p("Phase 2: Classical Supervised & Unsupervised ML", "Train, tune, and diagnose tabular models without leakage.", [
                    _m("Scikit-Learn Pipelines & Ensembles", "Build leak-free ColumnTransformer + Pipeline workflows on imbalanced datasets.", [
                        ("Leak-free preprocessing & splits", "stratify=y splits, fitting scalers/encoders ONLY on train split, k-fold CV", 45),
                        ("Regression & tree ensembles", "Linear/Logistic Regression, regularization (L1/L2), Random Forest vs XGBoost/LightGBM", 55),
                        ("Metrics & error analysis", "Precision/Recall/F1, PR-AUC/ROC-AUC, bias-variance tradeoff diagnostic curves", 45),
                    ], hours=13),
                ]),
                _p("Phase 3: Deep Learning & Neural Networks", "Train neural architectures smoothly using PyTorch.", [
                    _m("PyTorch Autograd & Architectures", "Train custom Dataset/DataLoader loops with validation early stopping.", [
                        ("Tensors, autograd & backprop", "Forward/backward pass, AdamW optimizer, learning rate schedulers, dropout", 50),
                        ("CNNs & Transformer basics", "Transfer learning fine-tuning, attention blocks, checkpointing", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: ML System Design & Serving", "Package models behind reliable inference APIs and monitor drift.", [
                    _m("Production ML APIs & Drift", "Serve validated batch/real-time endpoints with reproducible artifacts.", [
                        ("FastAPI serving & serialization", "Model artifact versioning, schema validation, p95 latency profiling", 45),
                        ("Data & concept drift", "Shadow deployments, baseline feature distribution checks, retraining triggers", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 8. Deep Learning & PyTorch Engineer
        make_roadmap(
            skill_id="deep_learning_engineer",
            title="Deep Learning & PyTorch Engineer",
            category="AI & Machine Learning",
            domain_key="ai_ml",
            aliases=["deep learning", "pytorch developer"],
            summary="Design custom neural architectures, mixed-precision training loops, and efficient GPU inference.",
            phases_spec=[
                _p("Phase 1: PyTorch Core & Autograd Mechanics", "Master tensor broadcasting, computational graphs, and optimization.", [
                    _m("Tensors, Autograd & Training Loops", "Write clean PyTorch loops from scratch before using high-level trainers.", [
                        ("Tensor views, strides & broadcasting", "Device placement, contiguous memory, einsum contractions", 45),
                        ("Backprop & gradient dynamics", "Vanishing/exploding gradients, BatchNorm vs LayerNorm, Residual skip connections", 50),
                    ], hours=10),
                ]),
                _p("Phase 2: Vision & Sequence Architectures", "Apply CNNs, RNNs, and Self-Attention transformers effectively.", [
                    _m("ConvNets, Attention & Transformers", "Implement scaled dot-product multi-head attention and transfer learning.", [
                        ("CNN architectures & ResNets", "Convolutions, receptive fields, data augmentation, pretrained backbone freezing", 50),
                        ("Self-attention & Transformers", "QKV projections, positional embeddings, causal vs bidirectional masking", 55),
                    ], hours=11),
                ]),
                _p("Phase 3: Scalable & Mixed-Precision Training", "Maximize throughput on limited T4/A100 VRAM.", [
                    _m("AMP, LoRA & Profiling", "Profile GPU utilization and cut VRAM usage cleanly.", [
                        ("Mixed precision & grad accumulation", "fp16/bf16 autocast, GradScaler, gradient checkpointing", 45),
                        ("Parameter-efficient fine-tuning", "LoRA rank selection, 4-bit NF4 quantization, loss masking on targets", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Export & Accelerated Inference", "Compile and serve low-latency models in production.", [
                    _m("ONNX, Quantization & Serving", "Benchmark FP16 vs INT8/Q4 throughput and accuracy delta.", [
                        ("torch.compile & ONNX export", "Graph capture, dynamic axes, KV-cache optimization", 45),
                        ("Inference serving & batching", "Dynamic request batching, VRAM concurrency locks, health checks", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 9. Data Scientist
        make_roadmap(
            skill_id="data_scientist",
            title="Data Scientist",
            category="AI & Machine Learning",
            domain_key="data",
            aliases=["data scientist", "applied data science"],
            summary="Combine statistical inference, causal A/B experimentation, predictive modeling, and executive storytelling.",
            phases_spec=[
                _p("Phase 1: Python, SQL & Exploratory Analysis", "Query messy multi-table datasets and uncover rigorous patterns.", [
                    _m("SQL Analytics & EDA", "Profile distributions, outliers, and cohort trends on real transactional schemas.", [
                        ("SQL window functions & CTEs", "RANK, LAG/LEAD, rolling aggregations, cohort retention tables", 45),
                        ("Pandas EDA & anomaly detection", "Missingness mechanisms (MCAR/MAR), outlier diagnostics, tidy reshaping", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Probability, Inference & Experimentation", "Design statistically powered A/B tests and avoid p-hacking.", [
                    _m("Hypothesis Testing & A/B Design", "Calculate sample size, statistical power, and confidence intervals cleanly.", [
                        ("Distributions & confidence intervals", "CLT intuition, bootstrap resampling, p-values vs practical effect size", 45),
                        ("A/B testing & multiple comparisons", "Power calculations, SRM checks, Bonferroni/FDR corrections, causal caveats", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Predictive Modeling & Feature Engineering", "Build interpretable models aligned with business cost matrices.", [
                    _m("Supervised Models & Explainability", "Compare regularized linear baselines against Gradient Boosting with SHAP.", [
                        ("Feature engineering & leakage checks", "Target encoding with CV folds, lag features, interaction terms", 45),
                        ("Tree ensembles & SHAP interpretation", "LightGBM/XGBoost tuning, calibration curves, SHAP feature attributions", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Business Impact & Communication", "Translate model lift directly into revenue, churn, or ops decisions.", [
                    _m("Decision Framing & Executive Memos", "Present cost-benefit trade-offs clearly to non-technical leaders.", [
                        ("Uplift & expected value framing", "Precision-threshold profitability optimization, baseline ROI comparison", 40),
                        ("Executive storytelling", "Actionable 1-page decision memos, uncertainty visualization", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 10. Data Analyst
        make_roadmap(
            skill_id="data_analyst",
            title="Data Analyst",
            category="AI & Machine Learning",
            domain_key="data",
            aliases=["data analyst", "business data analyst"],
            summary="Clean business datasets, write analytical SQL, build executive BI dashboards, and communicate KPI insights.",
            phases_spec=[
                _p("Phase 1: Spreadsheets & Analytical Thinking", "Master pivot tables, XLOOKUP, KPI trees, and structured data cleaning.", [
                    _m("Excel Mastery & KPI Framing", "Build automated dynamic financial/ops trackers using clean formulas.", [
                        ("Formulas, XLOOKUP & Dynamic Arrays", "XLOOKUP, SUMIFS, INDEX/MATCH, FILTER/UNIQUE, clean data hygiene", 45),
                        ("Pivot tables & KPI decomposition", "Metric trees (Revenue = Traffic x Conversion x AOV), slice-and-dice variance", 40),
                    ], hours=9),
                ]),
                _p("Phase 2: SQL Querying & Joins", "Extract clean analytical cohorts directly from relational warehouses.", [
                    _m("SQL Core to Window Functions", "Answer 25 real product/revenue business questions purely in SQL.", [
                        ("Filtering, grouping & JOINs", "WHERE vs HAVING, INNER vs LEFT JOIN null handling, CASE expressions", 45),
                        ("CTEs & window analytics", "Multi-step WITH CTEs, ROW_NUMBER deduplication, 7-day moving averages", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Python EDA & Visualization", "Automate messy CSV cleaning and chart distributions clearly.", [
                    _m("Pandas Data Cleaning & Charts", "Write reproducible Jupyter/Python notebooks replacing manual copy-paste work.", [
                        ("Pandas cleaning pipelines", "Type coercion, date parsing, groupby pivots, duplicate removal", 45),
                        ("Visual encoding best practices", "Choosing bar/line/scatter/box plots honestly without truncated misleading axes", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: BI Dashboards & Stakeholder Delivery", "Ship interactive Power BI / Tableau dashboards driving weekly decisions.", [
                    _m("Power BI / Tableau & Insights", "Present portfolio dashboards explaining root causes and recommendations.", [
                        ("Star schema & DAX/calc fields", "Fact vs dimension tables, YoY% growth measures, row-level filters", 45),
                        ("Insight presentation", "So-what headline charts, clear caveats, action owner recommendations", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 11. Data Engineer
        make_roadmap(
            skill_id="data_engineer",
            title="Data Engineer",
            category="AI & Machine Learning",
            domain_key="data",
            aliases=["data engineer", "etl developer", "analytics engineer"],
            summary="Architect reliable ETL/ELT pipelines, columnar data warehouses, Airflow orchestration, and Spark processing.",
            phases_spec=[
                _p("Phase 1: Advanced SQL & Data Modeling", "Design dimensional star schemas and warehouse partitions cleanly.", [
                    _m("Warehouse Modeling & SQL Internals", "Model slow-changing dimensions (SCD Type 2) and fact tables.", [
                        ("Kimball dimensional modeling", "Fact/dimension grain, SCD Type 1 vs 2, normalization vs star schema", 50),
                        ("Query optimization & partitioning", "Parquet columnar storage, partition pruning, clustering keys", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: Python ETL & dbt Transformations", "Build idempotent, schema-tested transformation pipelines.", [
                    _m("Idempotent Pipelines & dbt", "Write modular SQL models tested with uniqueness/not-null assertions.", [
                        ("Incremental & idempotent ingestion", "Backfills, upsert/MERGE patterns, dead-letter error handling", 50),
                        ("dbt & data quality contracts", "Staging/mart layers, schema tests, lineage documentation", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Orchestration & Distributed Compute", "Schedule complex DAGs in Airflow and scale with Spark/Kafka.", [
                    _m("Airflow, Spark & Streaming Basics", "Run containerized Airflow pipelines transforming multi-million-row Parquet files.", [
                        ("Apache Airflow orchestration", "DAG dependencies, retries, SLA alerts, XCom/taskflow limits", 45),
                        ("PySpark & event streaming", "Spark shuffles/joins/broadcasts, Kafka topics/offsets, CDC basics", 55),
                    ], hours=11),
                ]),
                _p("Phase 4: Cloud Lakehouse & Observability", "Manage cost, IAM, and freshness SLAs in production.", [
                    _m("Lakehouse Architecture & Monitoring", "Implement freshness alerts and track warehouse query spend.", [
                        ("Cloud storage & catalog layers", "S3/GCS data lakes, Iceberg/Delta ACID tables, Snowflake/BigQuery roles", 45),
                        ("Cost & SLA observability", "Freshness checks, schema evolution alerts, warehouse cost attribution", 40),
                    ], hours=9),
                ]),
            ],
        ),
        # 12. SQL & Relational Databases
        make_roadmap(
            skill_id="sql_databases",
            title="SQL & Relational Databases",
            category="Tech & Programming",
            domain_key="data",
            aliases=["sql", "postgresql", "database engineer"],
            summary="Master relational modeling, complex SQL analytics, query plans, B-tree indexing, and ACID concurrency.",
            phases_spec=[
                _p("Phase 1: Relational Modeling & Core SQL", "Query multi-table schemas cleanly without Cartesian bugs.", [
                    _m("SELECT, JOINs & Normalization", "Design 3NF schemas and query across foreign-key boundaries.", [
                        ("Filtering, grouping & HAVING", "Execution order (FROM->WHERE->GROUP BY->HAVING->SELECT->ORDER BY)", 40),
                        ("JOIN patterns & normalization", "INNER/LEFT/FULL joins, 1NF/2NF/3NF, foreign keys & unique constraints", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Analytical SQL & Window Functions", "Solve complex reporting tasks without app-layer loops.", [
                    _m("CTEs, Subqueries & Windows", "Rank top-N per group and compute running retention curves cleanly.", [
                        ("CTEs & recursive queries", "Readable WITH clauses, recursive hierarchy traversal", 45),
                        ("Window functions", "OVER (PARTITION BY ... ORDER BY ...), RANK/DENSE_RANK, LAG/LEAD", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Indexing & Query Tuning", "Read EXPLAIN ANALYZE plans and fix sequential scan bottlenecks.", [
                    _m("B-Tree Indexes & Execution Plans", "Benchmark indexed vs unindexed queries on 1M+ rows.", [
                        ("B-tree, GIN & partial indexes", "Index selectivity, leftmost prefix rule, write amplification trade-offs", 45),
                        ("EXPLAIN ANALYZE diagnostics", "Seq scan vs Index Scan, Hash Join vs Nested Loop, vacuum & stats", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Transactions, Locks & Backups", "Prevent race conditions and safeguard critical production data.", [
                    _m("ACID, Isolation Levels & Ops", "Use SELECT FOR UPDATE and backups safely under concurrent load.", [
                        ("ACID & isolation levels", "Read Committed vs Repeatable Read vs Serializable, deadlocks", 45),
                        ("Backups, PITR & schema evolution", "pg_dump, zero-downtime lock-safe migrations, read replicas", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 13. DevOps & CI/CD Engineer
        make_roadmap(
            skill_id="devops_engineer",
            title="DevOps & CI/CD Engineer",
            category="Cloud & DevOps",
            domain_key="cloud_devops",
            aliases=["devops", "ci cd engineer", "build release engineer"],
            summary="Automate testing/deployments, manage Linux servers, containerize workloads, and run Terraform IaC.",
            phases_spec=[
                _p("Phase 1: Linux, Networking & Bash Automation", "Navigate Linux systems fluently and script operational checks cleanly.", [
                    _m("Linux Admin & DNS/TLS Basics", "Troubleshoot ports, systemd services, permissions, and Nginx proxies.", [
                        ("Linux filesystem, permissions & systemd", "chmod/chown, journalctl logs, systemd units, process inspection", 45),
                        ("TCP/IP, DNS & HTTP debugging", "curl, dig, ss/netstat, TLS certificates, Nginx reverse proxy config", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Git Workflows & CI/CD Pipelines", "Automate test, lint, security scan, and deployment stages.", [
                    _m("GitHub Actions & Release Automation", "Build pipelines running unit tests, Docker builds, and rollback checks.", [
                        ("Git branching & release tags", "Rebase vs merge, semantic versioning, protected branch gates", 35),
                        ("CI/CD pipelines & secrets", "Matrix jobs, artifact caching, OIDC secretless deploys, blue-green deploys", 50),
                    ], hours=9),
                ]),
                _p("Phase 3: Containers & Infrastructure as Code", "Provision reproducible environments with Docker and Terraform.", [
                    _m("Docker & Terraform IaC", "Author minimal non-root containers and versioned Terraform modules.", [
                        ("Docker multi-stage & compose", "Layer caching, slim base images, healthchecks, non-root users", 45),
                        ("Terraform state & modules", "Providers, remote state locking, plan/apply lifecycle, drift detection", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Observability & Reliability", "Instrument logs, Prometheus metrics, and actionable alert rules.", [
                    _m("Monitoring, Logs & Incident Drills", "Wire Grafana dashboards tracking error rate, latency, and saturation.", [
                        ("Metrics, logs & tracing", "Prometheus scraping, structured JSON logs, distributed request tracing", 45),
                        ("Runbooks & postmortems", "Actionable alert thresholds (not noisy paging), blameless RCAs", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 14. Cloud Engineer
        make_roadmap(
            skill_id="cloud_engineer",
            title="Cloud Engineer (AWS/GCP/Azure)",
            category="Cloud & DevOps",
            domain_key="cloud_devops",
            aliases=["cloud engineer", "aws engineer", "cloud architect"],
            summary="Design secure VPC networks, least-privilege IAM, serverless/container compute, and cost-controlled cloud stacks.",
            phases_spec=[
                _p("Phase 1: Identity, Networking & Core Storage", "Build isolated VPC topologies with least-privilege IAM.", [
                    _m("IAM, VPC & Object Storage", "Design public/private subnet architectures with NAT gateways cleanly.", [
                        ("IAM policies & least privilege", "Roles vs users, policy boundaries, STS temporary credentials, MFA", 45),
                        ("VPC networking", "CIDR blocks, route tables, security groups vs NACLs, Load Balancers", 50),
                        ("Object & block storage", "S3 lifecycle tiers, encryption at rest/transit, pre-signed URLs", 40),
                    ], hours=12),
                ]),
                _p("Phase 2: Compute, Databases & Serverless", "Choose EC2, containers, or serverless based on latency and cost.", [
                    _m("Compute, Managed RDS & Serverless", "Deploy auto-scaling stateless apps connected to private RDS databases.", [
                        ("Auto Scaling & ECS/Cloud Run", "Target tracking scaling, stateless containers, health probes", 45),
                        ("Managed SQL & serverless functions", "RDS Multi-AZ backups, Lambda/Cloud Functions event triggers, API Gateway", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Infrastructure as Code & Automation", "Eliminate click-ops using repeatable Terraform/CloudFormation stacks.", [
                    _m("Terraform Cloud Provisioning", "Deploy dev/staging/prod cloud stacks from Git pull requests.", [
                        ("Modular Terraform cloud stacks", "Reusable VPC/compute modules, workspace isolation, state encryption", 50),
                        ("Automated secrets & config", "Secrets Manager rotation, parameter stores, zero hardcoded keys", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Well-Architected Security & FinOps", "Enforce security baselines and prevent surprise cloud bills.", [
                    _m("Cloud FinOps & Security Posture", "Set billing budgets, audit open ports, and review Well-Architected pillars.", [
                        ("Cost optimization (FinOps)", "Savings plans, spot capacity, idle resource cleanup, tagging", 40),
                        ("Cloud security & DR", "CloudTrail auditing, GuardDuty alerts, RTO/RPO disaster recovery drills", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 15. Docker & Kubernetes Specialist
        make_roadmap(
            skill_id="docker_kubernetes",
            title="Docker & Kubernetes Specialist",
            category="Cloud & DevOps",
            domain_key="cloud_devops",
            aliases=["kubernetes", "docker", "k8s engineer"],
            summary="Master container internals, Kubernetes workloads, networking, Helm/GitOps, and cluster troubleshooting.",
            phases_spec=[
                _p("Phase 1: Container Internals & Docker Best Practices", "Build tiny, fast, secure OCI images.", [
                    _m("Namespaces, Cgroups & Multi-Stage Builds", "Shrink images by 80% using distroless/alpine multi-stage builds.", [
                        ("Linux cgroups, namespaces & overlayfs", "Container isolation model vs VMs, image layer immutability", 40),
                        ("Production Dockerfiles & networks", "Non-root UIDs, buildx cache mounts, bridge networks, named volumes", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Kubernetes Core Architecture & Workloads", "Deploy declarative Pods, Deployments, ConfigMaps, and Probes.", [
                    _m("Control Plane, Pods & Deployments", "Run multi-tier apps on kind/minikube with rolling updates and probes.", [
                        ("Control plane & node components", "API server, etcd, scheduler, controller manager, kubelet, containerd", 45),
                        ("Deployments, Services & Probes", "Readiness vs liveness vs startup probes, ClusterIP/NodePort/Ingress", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Stateful Workloads, RBAC & Autoscaling", "Manage persistent storage, secrets, HPA, and NetworkPolicies.", [
                    _m("Helm, Storage, RBAC & Scaling", "Package charts cleanly and isolate namespaces via RBAC + NetworkPolicies.", [
                        ("PVC storage & StatefulSets", "StorageClasses, volume claims, headless services", 45),
                        ("HPA autoscaling & RBAC/NetworkPolicy", "CPU/memory requests vs limits, zero-trust pod network policies", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: GitOps & Cluster Troubleshooting", "Debug CrashLoopBackOff, ImagePullBackOff, and DNS errors rapidly.", [
                    _m("ArgoCD GitOps & Debugging", "Diagnose broken clusters systematically via kubectl events and logs.", [
                        ("GitOps with ArgoCD/Flux", "Declarative sync loops, progressive rollouts, drift recovery", 45),
                        ("Systematic cluster debugging", "kubectl describe/logs/exec, OOMKilled vs CrashLoopBackOff diagnosis", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 16. Site Reliability Engineer (SRE)
        make_roadmap(
            skill_id="site_reliability_engineer",
            title="Site Reliability Engineer (SRE)",
            category="Cloud & DevOps",
            domain_key="cloud_devops",
            aliases=["sre", "site reliability"],
            summary="Engineer SLIs/SLOs, error budgets, distributed tracing, chaos resilience, and automated toil elimination.",
            phases_spec=[
                _p("Phase 1: Systems & Networking Deep Dive", "Understand kernel bottlenecks, DNS, TLS, and load balancing.", [
                    _m("Linux Performance & Network Reliability", "Diagnose CPU steal, disk I/O saturation, and TCP connection resets.", [
                        ("Linux observability tools", "htop, iostat, vmstat, strace, tcpdump/ss socket states", 45),
                        ("L4/L7 Load balancing & health", "Reverse proxies, connection draining, keepalives, TLS termination", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: SLIs, SLOs & Error Budgets", "Quantify user reliability objectively and govern release velocity.", [
                    _m("Reliability Math & Alert Design", "Define availability/latency SLIs and multi-window burn-rate alerts.", [
                        ("SLIs, SLOs & SLAs", "Percentile latency (p95/p99 vs average), error budget policies", 45),
                        ("Multi-burn-rate alerting", "Eliminating false-positive paging while catching fast outages early", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Resilience Patterns & Capacity", "Prevent cascading failures during partial dependency outages.", [
                    _m("Circuit Breakers, Retries & Load Shedding", "Build jittered exponential backoff and test graceful degradation.", [
                        ("Timeouts, retries with jitter & circuit breakers", "Avoiding retry storms, bulkheads, idempotent mutations", 50),
                        ("Capacity planning & load testing", "k6/Locust stress tests, bottleneck profiling, autoscaling tuning", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Incident Command & Toil Automation", "Lead calm incident response and automate recurring ops fixes.", [
                    _m("Incident Lifecycle & Automation", "Run chaos game-days and write blameless postmortems with tracked actions.", [
                        ("ICS roles & blameless postmortems", "Incident Commander vs Comms Lead, root-cause timelines, action follow-through", 40),
                        ("Toil elimination & chaos tests", "Self-healing runbooks, Chaos Mesh / fault injection drills", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 17. Cyber Security Specialist
        make_roadmap(
            skill_id="cyber_security",
            title="Cyber Security Specialist",
            category="Cybersecurity",
            domain_key="security",
            aliases=["cyber security", "infosec", "security engineer"],
            summary="Master networking defense, OS hardening, cryptography, OWASP web vulnerabilities, and security operations.",
            phases_spec=[
                _p("Phase 1: Networking, OS & Security Fundamentals", "Learn TCP/IP packets, OSI layers, Linux/Windows internals, and CIA triad.", [
                    _m("Networking Protocols & OS Hardening", "Capture and inspect packets in Wireshark and lock down SSH/firewalls.", [
                        ("TCP/IP, DNS, HTTP & Wireshark", "Ports, 3-way handshake, packet analysis, ARP/DNS spoofing mechanics", 50),
                        ("CIA triad & Linux/Windows security", "Least privilege, PAM, sudoers, UFW/iptables, Windows Event Logs", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: Cryptography & Identity Security", "Apply hashing, TLS PKI, and authentication safely.", [
                    _m("Applied Cryptography & IAM", "Trace TLS handshakes and implement safe key/token management.", [
                        ("Symmetric vs asymmetric encryption & PKI", "AES-GCM, RSA/ECC, X.509 certificates, TLS 1.3 handshake", 45),
                        ("Hashing, MFA & OAuth/OIDC", "Salted Argon2/bcrypt vs broken MD5, SSO/OIDC pitfalls, session fixation", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Application & Network Security (OWASP)", "Identify and remediate common software and network exploits cleanly.", [
                    _m("OWASP Top 10 & Secure Coding", "Practice remediating SQLi, XSS, IDOR, SSRF, and CSRF in sandbox labs.", [
                        ("Injection & broken access control", "Parameterized queries vs SQLi, IDOR ownership checks, SSRF allowlists", 50),
                        ("XSS, CSRF & security headers", "Output encoding, CSP, SameSite cookies, dependency CVE scanning", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Threat Detection, Risk & Compliance", "Detect anomalies in SIEM logs and prioritize remediation cleanly.", [
                    _m("Threat Modeling & Incident Response", "Run STRIDE threat models on sample architectures.", [
                        ("STRIDE threat modeling", "Spoofing, Tampering, Repudiation, Info Disclosure, DoS, Elevation of Privilege", 40),
                        ("SIEM logs & IR lifecycle", "Prepare -> Detect -> Contain -> Eradicate -> Recover, MITRE ATT&CK basics", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 18. Penetration Tester & Ethical Hacker
        make_roadmap(
            skill_id="penetration_tester",
            title="Penetration Tester & Ethical Hacker",
            category="Cybersecurity",
            domain_key="security",
            aliases=["pentester", "ethical hacker", "offensive security"],
            summary="Execute legal reconnaissance, web/network exploitation, Active Directory attacks, and executive remediation reports.",
            phases_spec=[
                _p("Phase 1: Legal Scoping, Recon & Enumeration", "Map attack surfaces cleanly via OSINT and service fingerprinting.", [
                    _m("Reconnaissance & Network Scanning", "Conduct authorized port, service, and directory enumeration in lab VMs.", [
                        ("Rules of engagement & passive OSINT", "Written authorization scope, subdomain discovery, tech fingerprinting", 40),
                        ("Nmap, Netcat & SMB/HTTP enum", "SYN/version scans, banner grabbing, Gobuster/ffuf endpoint discovery", 50),
                    ], hours=9),
                ]),
                _p("Phase 2: Web Application Exploitation", "Find logic flaws, injections, and auth bypasses manually.", [
                    _m("Burp Suite & OWASP Exploitation", "Intercept traffic in Burp Proxy to test access control and injection flaws.", [
                        ("Burp Suite Repeater & Intruder", "Request tampering, JWT alg=none/key flaws, IDOR enumeration", 50),
                        ("SQLi, XSS, SSRF & Command Injection", "Manual union/blind SQLi payloads, DOM XSS, SSRF metadata pivoting", 55),
                    ], hours=11),
                ]),
                _p("Phase 3: Privilege Escalation & Active Directory", "Escalate local privileges on Linux/Windows and audit AD paths.", [
                    _m("Linux/Windows PrivEsc & AD Attacks", "Identify SUID, sudo, service path, and Kerberos misconfigurations in labs.", [
                        ("Linux & Windows local escalation", "SUID binaries, cron jobs, weak service permissions, token impersonation", 50),
                        ("Active Directory fundamentals", "BloodHound attack paths, Kerberoasting, Pass-the-Hash mitigations", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Executive & Technical Reporting", "Write reproducible PoCs and prioritized business-risk remediations.", [
                    _m("CVSS Scoring & Pentest Reports", "Deliver crystal-clear remediation reports engineers can act on immediately.", [
                        ("CVSS v3/v4 risk rating", "Exploitability vs business impact scoring, false-positive verification", 35),
                        ("Actionable PoC documentation", "Step-by-step curl/Burp reproduction + exact code-level fix", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 19. SOC Analyst & Incident Response
        make_roadmap(
            skill_id="soc_analyst",
            title="SOC Analyst & Incident Response",
            category="Cybersecurity",
            domain_key="security",
            aliases=["soc analyst", "blue team", "incident response"],
            summary="Monitor SIEM alerts, triage phishing/malware events, correlate logs, and contain active incidents quickly.",
            phases_spec=[
                _p("Phase 1: Security Monitoring & Log Foundations", "Read Windows, Linux, firewall, and DNS logs accurately.", [
                    _m("Telemetry Sources & Event Logs", "Trace login anomalies, PowerShell executions, and DNS exfiltration signs.", [
                        ("Windows Security & Sysmon logs", "Event IDs 4624/4625/4688, process parent-child trees, Sysmon telemetry", 50),
                        ("Firewall, Proxy & DNS logs", "Beaconing intervals, unusual user-agents, outbound C2 traffic patterns", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: SIEM Engineering & Alert Triage", "Write Sigma/KQL/SPL queries that separate signal from alert fatigue.", [
                    _m("SIEM Search & MITRE ATT&CK", "Map alerts directly to MITRE tactics and tune noisy rules.", [
                        ("Detection queries (SPL/KQL/Sigma)", "Aggregations, impossible-travel detections, lateral movement hunting", 50),
                        ("MITRE ATT&CK & Cyber Kill Chain", "Initial access, persistence, credential dumping, data exfiltration indicators", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Phishing & Malware Triage", "Safely detonate suspicious links/attachments and extract IOCs.", [
                    _m("Email Headers & Static Analysis", "Analyze SPF/DKIM/DMARC headers and extract hashes safely in sandboxes.", [
                        ("Phishing header forensics", "SPF/DKIM/DMARC spoofing checks, malicious macro/link analysis", 40),
                        ("Safe IOC extraction", "Hashes, strings, VirusTotal/sandbox lookups, YARA rule basics", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Containment & Playbook Execution", "Isolate compromised endpoints cleanly while preserving forensic memory.", [
                    _m("EDR Containment & Case Handoff", "Execute ransomware/compromise playbooks under time pressure.", [
                        ("Host isolation & credential reset", "EDR quarantine, revoking OAuth/session tokens, preserving volatile logs", 45),
                        ("Escalation & shift handoff", "Concise incident timelines, false-positive tuning feedback", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 20. Cloud Security Engineer
        make_roadmap(
            skill_id="cloud_security_engineer",
            title="Cloud Security Engineer",
            category="Cybersecurity",
            domain_key="security",
            aliases=["cloud security", "devsecops"],
            summary="Secure multi-cloud IAM, Kubernetes clusters, CI/CD supply chains, and automated CSPM compliance.",
            phases_spec=[
                _p("Phase 1: Cloud Identity & Zero-Trust Boundaries", "Lock down IAM permissions, organization SCPs, and VPC egress.", [
                    _m("Cloud IAM, KMS & Network Segmentation", "Audit wild-card IAM roles and enforce private-only database/bucket access.", [
                        ("IAM policy evaluation logic", "Explicit deny, permission boundaries, cross-account trust policies, OIDC federation", 50),
                        ("KMS encryption & VPC microsegmentation", "CMK key policies, private endpoints, WAF rules, S3 public-access blocks", 45),
                    ], hours=10),
                ]),
                _p("Phase 2: DevSecOps & Software Supply Chain", "Block vulnerable images and leaked secrets inside CI/CD before deploy.", [
                    _m("SAST, SCA, Secrets & Image Signing", "Wire automated Trivy/Semgrep/Gitleaks checks into GitHub Actions.", [
                        ("Secret scanning & SAST/SCA", "Gitleaks pre-commit, Semgrep custom rules, SBOM vulnerability triage", 45),
                        ("Container hardening & signing", "Distroless images, Cosign image verification, admission controllers", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Kubernetes & Serverless Security", "Eliminate privileged pods and over-scoped serverless execution roles.", [
                    _m("K8s Pod Security & Runtime", "Apply Pod Security Standards and audit runtime syscall anomalies.", [
                        ("K8s RBAC & Pod Security Standards", "Restricted pods, non-root fs, readOnlyRootFilesystem, ServiceAccount scoping", 45),
                        ("Serverless & metadata protection", "IMDSv2 enforcement, per-function IAM roles, event injection guards", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: CSPM & Automated Cloud Response", "Detect configuration drift automatically and auto-remediate exposure.", [
                    _m("CSPM, CloudTrail & Auto-Remediation", "Alert on open security groups or IAM key creation within seconds.", [
                        ("Audit log correlation", "CloudTrail/AuditLogs forensics, anomaly alerts, CIS benchmark checks", 45),
                        ("Compliance-as-Code", "OPA/Rego/Checkov Terraform policy gates blocking insecure infra PRs", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 21. Android Developer (Kotlin)
        make_roadmap(
            skill_id="android_developer",
            title="Android Developer (Kotlin)",
            category="Mobile Development",
            domain_key="mobile",
            aliases=["android", "kotlin developer", "jetpack compose"],
            summary="Build offline-capable native Android apps with Kotlin, Jetpack Compose, Coroutines, Room, and Play release.",
            phases_spec=[
                _p("Phase 1: Kotlin Foundations & Android Lifecycle", "Write idiomatic null-safe Kotlin and understand activity lifecycles cleanly.", [
                    _m("Kotlin & App Architecture Basics", "Build multi-screen apps handling configuration changes safely.", [
                        ("Kotlin null-safety, classes & lambdas", "val/var, data classes, sealed classes, extension functions, scope functions", 45),
                        ("Activity, ViewModel & lifecycle", "Surviving rotation with ViewModel + StateFlow, Gradle build configuration", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Jetpack Compose Modern UI", "Build declarative, accessible Material 3 UIs smoothly.", [
                    _m("Compose State, Layouts & Navigation", "Implement unidirectional data flow across nested Compose screens.", [
                        ("Composable functions & modifiers", "Column/Row/LazyColumn, Material 3 theming, state hoisting", 50),
                        ("Navigation & animations", "Type-safe Compose Navigation, shared transitions, accessibility talkback", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Async Coroutines, Networking & Offline DB", "Combine Retrofit network sync with local Room persistence.", [
                    _m("Coroutines, Retrofit & Room SQLite", "Build offline-first sync caching remote REST items locally.", [
                        ("Coroutines & Flow", "Structured concurrency, viewModelScope, Dispatchers.IO, cold vs hot Flows", 50),
                        ("Retrofit, Moshi/Serialization & Room", "Offline-first repository pattern, DAOs, migrations, WorkManager background sync", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: DI, Testing & Play Store Shipping", "Wire Hilt dependency injection, unit/UI tests, and R8 release builds.", [
                    _m("Hilt, Testing & Release", "Profile frame jank and publish signed AAB bundles safely.", [
                        ("Hilt DI & testing", "ViewModel unit tests with Turbine, Compose UI tests, MockWebServer", 45),
                        ("Performance & Play Store release", "Baseline Profiles, ProGuard/R8 shrinking, signing keys, Play Console rollout", 40),
                    ], hours=9),
                ]),
            ],
        ),
        # 22. iOS Developer (Swift)
        make_roadmap(
            skill_id="ios_developer",
            title="iOS Developer (Swift)",
            category="Mobile Development",
            domain_key="mobile",
            aliases=["ios", "swift", "swiftui developer"],
            summary="Build polished native iOS apps with Swift, SwiftUI, Swift Concurrency, SwiftData, and App Store workflows.",
            phases_spec=[
                _p("Phase 1: Swift Language & Memory Safety", "Master value types, optionals, protocols, and ARC memory management.", [
                    _m("Idiomatic Swift & ARC", "Solve Swift protocol-oriented exercises avoiding retain cycles.", [
                        ("Optionals, structs vs classes & enums", "Optional binding/chaining, associated values, value semantics", 45),
                        ("Protocols, generics & ARC", "Protocol extensions, weak/unowned capture lists preventing retain cycles", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: SwiftUI Declarative Interfaces", "Craft adaptive Human Interface Guidelines (HIG) layouts across iPhones/iPads.", [
                    _m("SwiftUI Views, @Observable & Navigation", "Build accessible Dynamic Type views with NavigationStack.", [
                        ("Layout containers & @Observable", "VStack/Grid/List, @State, @Binding, @Environment reactive updates", 50),
                        ("Navigation & HIG polish", "NavigationStack, sheets, Dynamic Type, VoiceOver accessibility", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: Concurrency, Networking & Persistence", "Fetch Codable JSON via async/await and persist safely with SwiftData/Keychain.", [
                    _m("Async/Await, URLSession & SwiftData", "Store auth tokens securely in Keychain and cache models offline.", [
                        ("Swift structured concurrency", "async/await, Task groups, @MainActor isolation, actors", 50),
                        ("URLSession, Codable & Keychain/SwiftData", "Typed API clients, local SwiftData queries, Keychain secret storage", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Profiling, XCTest & App Store Release", "Catch UI/memory bottlenecks in Instruments and ship via TestFlight.", [
                    _m("XCTest, Instruments & TestFlight", "Write unit/UI tests and manage provisioning profiles cleanly.", [
                        ("XCTest & dependency mocking", "Protocol-injected API mocks, async expectation tests, UI snapshots", 40),
                        ("Instruments & App Store Connect", "Leaks/Time Profiler checks, TestFlight beta builds, Privacy Manifests", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 23. Flutter Developer
        make_roadmap(
            skill_id="flutter_developer",
            title="Flutter Developer",
            category="Mobile Development",
            domain_key="mobile",
            aliases=["flutter", "dart mobile developer"],
            summary="Ship high-FPS cross-platform iOS/Android apps from a single Dart/Flutter codebase cleanly.",
            phases_spec=[
                _p("Phase 1: Dart Language & Widget Tree Core", "Understand Dart null safety, async streams, and Flutter's rendering tree.", [
                    _m("Dart Core & Declarative Widgets", "Build responsive UIs comparing Stateless vs Stateful widget rebuilds.", [
                        ("Dart sound null safety & async", "Future, async/await, Stream, mixins, records & pattern matching", 45),
                        ("Widget, Element & Render trees", "LayoutBuilder constraints, ListView.builder virtualization, keys", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: State Management & Routing", "Scale medium/large apps cleanly using Riverpod or BLoC + GoRouter.", [
                    _m("Riverpod/BLoC & GoRouter", "Separate UI presentation cleanly from domain state and repositories.", [
                        ("Riverpod or BLoC architecture", "Providers/cubits, immutable state models (Freezed), error/loading states", 55),
                        ("GoRouter & deep linking", "Declarative nested routes, auth redirect guards, deep links", 40),
                    ], hours=10),
                ]),
                _p("Phase 3: Networking, Local Storage & Native Bridges", "Integrate REST APIs, offline SQLite/Hive, and platform channels.", [
                    _m("Dio Networking, Drift & Platform Channels", "Add token-refresh interceptors, local persistence, and camera/biometric plugins.", [
                        ("Dio HTTP & JSON serialization", "Interceptors, retry logic, Freezed/json_serializable DTOs", 45),
                        ("Local persistence & MethodChannels", "Drift/SQLite offline cache, FlutterSecureStorage, native Kotlin/Swift bridges", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Performance Profiling & Store Release", "Eliminate shader jank in DevTools and publish both iOS & Android builds.", [
                    _m("DevTools Profiling & CI Release", "Automate widget/integration tests and Fastlane/Codemagic store deploys.", [
                        ("Flutter DevTools & Impeller", "Checking frame build times (<16ms), const widgets, isolate offloading", 40),
                        ("Testing & store distribution", "Widget tests, mocktail, Play Console AAB & App Store IPA release", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 24. React Native Developer
        make_roadmap(
            skill_id="react_native_developer",
            title="React Native Developer",
            category="Mobile Development",
            domain_key="mobile",
            aliases=["react native", "expo developer"],
            summary="Build production cross-platform mobile apps with TypeScript, Expo, native navigation, and smooth animations.",
            phases_spec=[
                _p("Phase 1: React Native Core & Expo Workflows", "Build native mobile layouts using Flexbox, StyleSheet, and Expo SDK.", [
                    _m("Core Components & Expo Router", "Render smooth native lists and manage platform-specific iOS/Android tweaks.", [
                        ("Native primitives & Flex layouts", "View, Text, Pressable, FlatList/FlashList virtualization, SafeAreaView", 45),
                        ("Expo Router & deep links", "File-based tabs/stacks, Platform.select styling, permissions", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: State, Server Sync & Offline Storage", "Manage auth sessions, optimistic caches, and offline MMKV/SQLite.", [
                    _m("TanStack Query, Zustand & Secure Storage", "Handle token refresh, offline banners, and background refetches cleanly.", [
                        ("Server state & client stores", "TanStack Query caching, Zustand lightweight stores, React Hook Form", 45),
                        ("MMKV, SQLite & SecureStore", "Encrypted token storage vs fast key-value persistence", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Native Modules, Reanimated & Notifications", "Deliver 60-120fps UI thread animations and push notifications.", [
                    _m("Reanimated, Gestures & Push", "Move heavy gesture animations to the native UI thread via worklets.", [
                        ("Reanimated 3 & Gesture Handler", "Shared values, animated styles, bottom sheets, swipe gestures", 50),
                        ("Push notifications & native bridge", "FCM/APNs push setup, deep-link routing, native module config plugins", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Performance, Testing & EAS Ship", "Optimize startup time and ship OTA + store binaries via EAS Build.", [
                    _m("Hermes, Testing & EAS Deploy", "Profile JS FPS vs UI FPS and configure Detox/Jest test pipelines.", [
                        ("Hermes & bundle optimization", "Avoiding JS thread blocks, image caching, memory profiling", 40),
                        ("Automated tests & EAS OTA", "React Native Testing Library, Detox E2E, EAS Build + Expo Updates", 45),
                    ], hours=9),
                ]),
            ],
        ),
        # 25. Java & Spring Boot Developer
        make_roadmap(
            skill_id="java_developer",
            title="Java & Spring Boot Developer",
            category="Tech & Programming",
            domain_key="backend",
            aliases=["java", "spring boot", "java backend"],
            summary="Build enterprise microservices and high-concurrency APIs with Modern Java, Spring Boot, JPA, and Kafka.",
            phases_spec=[
                _p("Phase 1: Modern Java & Concurrency", "Master OOP, Java 17/21 records/streams, collections, and threads.", [
                    _m("Modern Java (17/21) & Collections", "Write clean stream pipelines, immutable records, and handle exceptions cleanly.", [
                        ("OOP, interfaces, generics & records", "SOLID principles, sealed classes, Java records, Optional null safety", 45),
                        ("Collections, Streams & Concurrency", "HashMap/TreeMap/ConcurrentHashMap, Streams API, ExecutorService, Virtual Threads", 55),
                    ], hours=10),
                ]),
                _p("Phase 2: Spring Boot Core & REST APIs", "Master dependency injection, Bean validation, and exception handling.", [
                    _m("Spring IoC, MVC & Security", "Build clean layered REST APIs with Spring Security JWT filters.", [
                        ("IoC container, DI & configuration", "Beans, profiles, constructor injection, Actuator health checks", 45),
                        ("Spring Web & Validation", "Controllers, @Valid DTOs, @ControllerAdvice global exception handlers", 45),
                        ("Spring Security & OAuth2/JWT", "FilterChain, BCrypt, stateless JWT auth, method-level @PreAuthorize", 50),
                    ], hours=14),
                ]),
                _p("Phase 3: Spring Data JPA & Migrations", "Eliminate Hibernate N+1 queries and manage schema migrations with Flyway.", [
                    _m("JPA/Hibernate, Flyway & Postgres", "Inspect generated SQL logs and optimize fetch joins and transactions.", [
                        ("JPA entity mapping & N+1 fixes", "Lazy vs eager fetching, @EntityGraph, JOIN FETCH, Spring Data specs", 50),
                        ("Transactions & Flyway migrations", "@Transactional boundaries/propagation, deterministic Flyway SQL scripts", 45),
                    ], hours=10),
                ]),
                _p("Phase 4: Messaging, Testing & Containers", "Run Testcontainers integration tests with real Postgres and Kafka.", [
                    _m("JUnit 5, Testcontainers & Kafka", "Verify endpoints end-to-end against ephemeral Docker databases.", [
                        ("Unit & Testcontainers tests", "JUnit 5, Mockito unit tests, real Postgres integration via Testcontainers", 45),
                        ("Kafka events & container builds", "Event producers/consumers, dead-letter topics, layered Jib/Docker builds", 45),
                    ], hours=9),
                ]),
            ],
        ),
    ]
