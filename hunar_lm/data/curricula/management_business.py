"""World's Top 100 Skills (43-60): Management, Leadership, Strategy, Operations & Finance."""

from __future__ import annotations

from typing import Any

from ._builder import make_roadmap


def _p(title: str, objective: str, modules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "objective": objective, "modules": modules}


def _m(title: str, how_to_learn: str, topics: list[tuple[str, str, int]], hours: int = 8) -> dict[str, Any]:
    return {"title": title, "how_to_learn": how_to_learn, "topics": topics, "est_hours": hours}


def build_management_business_roadmaps() -> list[dict[str, Any]]:
    return [
        # 43. Product Management
        make_roadmap(
            skill_id="product_manager",
            title="Product Management",
            category="Management & Business",
            domain_key="management",
            aliases=["product manager", "pm", "product lead"],
            summary="Discover high-value user problems, prioritize with clear ROI metrics, write crisp PRDs, and ship winning products.",
            phases_spec=[
                _p("Phase 1: Customer Discovery & Problem Framing", "Separate customer symptoms from root problems via structured discovery.", [
                    _m("User Interviews & Jobs-To-Be-Done", "Conduct 5+ non-leading discovery interviews following Mom Test rules.", [
                        ("Continuous discovery & non-leading questions", "Asking about past workflows instead of pitching hypothetical ideas", 40),
                        ("Jobs-To-Be-Done & opportunity trees", "Mapping desired outcomes, pain severity, and opportunity sizing", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Strategy, Roadmapping & Prioritization", "Say no cleanly using North Star metrics, RICE, and outcome roadmaps.", [
                    _m("Product Strategy, Metrics & RICE", "Build an Now/Next/Later outcome roadmap tied to leading KPIs.", [
                        ("North Star metrics & AARRR funnel", "Acquisition, Activation, Retention, Referral, Revenue guardrail metrics", 45),
                        ("RICE/ICE & outcome prioritization", "Reach x Impact x Confidence / Effort scoring, cost-of-delay trade-offs", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Execution, PRDs & Cross-Functional Delivery", "Align engineering, design, and marketing around crisp acceptance criteria.", [
                    _m("Crisp PRDs, Scoping & Trade-offs", "Write 1-page specs with user flows, non-goals, and edge-case tables.", [
                        ("One-page PRDs & user stories", "Problem statement, metrics, edge cases, explicit out-of-scope rules", 45),
                        ("Working with engineering & design", "MVP vertical slicing, technical debt trade-offs, sprint triage", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Experimentation, Launches & Iteration", "Measure real behavioral adoption post-launch via A/B tests and cohorts.", [
                    _m("GTM Launches & Product Analytics", "Run A/B rollouts, monitor funnel drop-offs, and kill features that fail.", [
                        ("Feature flags & A/B experiments", "Hypothesis -> guardrail metrics -> statistical significance decision", 45),
                        ("Go-To-Market & post-launch review", "Sales/support enablement, 30-day cohort retention postmortem", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 44. Project Management
        make_roadmap(
            skill_id="project_manager",
            title="Project Management (Delivery & PMP Core)",
            category="Management & Business",
            domain_key="management",
            aliases=["project manager", "pmp", "delivery manager"],
            summary="Plan scope, WBS schedules, budgets, critical paths, RAID risk logs, and stakeholder delivery predictably.",
            phases_spec=[
                _p("Phase 1: Project Initiation & Scope Charter", "Lock down clear business objectives, sponsors, and change boundaries upfront.", [
                    _m("Charters, RACI & Stakeholder Mapping", "Build a project charter + RACI matrix resolving ownership ambiguity early.", [
                        ("Project charter & success criteria", "Objectives, constraints, budget envelope, sign-off governance", 40),
                        ("Stakeholder power-interest grid & RACI", "Responsible, Accountable, Consulted, Informed clarity across teams", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: WBS, Critical Path & Budgeting", "Break ambiguous deliverables into estimable tasks and track true schedule float.", [
                    _m("WBS, CPM & Earned Value", "Build a dependency schedule and spot critical-path bottlenecks immediately.", [
                        ("Work Breakdown Structure (WBS)", "100% rule decomposition, deliverable packages, realistic buffer sizing", 45),
                        ("Critical Path Method (CPM) & EVM", "Forward/backward pass float, CPI/SPI cost/schedule variance tracking", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Risk, Quality & Change Control", "Mitigate delivery threats early via live RAID logs instead of firefighting.", [
                    _m("RAID Logs & Change Governance", "Score probability x impact risks and assign named mitigation owners.", [
                        ("RAID log (Risks, Assumptions, Issues, Dependencies)", "Proactive contingency triggers vs reactive issue escalation", 40),
                        ("Scope creep & formal change control", "Evaluating schedule/cost/quality impact before approving additions", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Execution Cadence & Closure", "Run crisp status updates, handovers, and lessons-learned closures.", [
                    _m("Reporting & Clean Project Closure", "Deliver red/amber/green executive briefings focused on blockers and decisions.", [
                        ("RAG status reporting", "Traffic-light summaries, milestone burn-up, decision-needed asks", 35),
                        ("Handover, sign-off & retrospectives", "Operational runbooks, invoice closeout, documented lessons learned", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 45. Agile & Scrum Master
        make_roadmap(
            skill_id="scrum_master",
            title="Agile & Scrum Master",
            category="Management & Business",
            domain_key="management",
            aliases=["scrum master", "agile coach", "kanban"],
            summary="Coach self-organizing teams through empiricism, clean Sprint events, Kanban flow metrics, and blocker removal.",
            phases_spec=[
                _p("Phase 1: Agile Empiricism & Scrum Roles", "Understand transparency-inspection-adaptation and distinct accountabilities cleanly.", [
                    _m("Scrum Guide & Flow Principles", "Contrast rigid command-and-control against outcome-driven empiricism.", [
                        ("Empiricism, values & pillars", "Transparency, inspection, adaptation; Scrum vs Kanban fit", 40),
                        ("PO, Scrum Master & Developers", "Servant leadership without becoming a Jira secretary or mini-boss", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: High-Signal Scrum Ceremonies", "Facilitate energetic, timeboxed Sprint events teams actually value.", [
                    _m("Planning, Dailies, Reviews & Retros", "Run focused Sprint Reviews with live working increments and real feedback.", [
                        ("Backlog refinement & Sprint Planning", "Vertical slicing (INVEST), Sprint Goals over task checklists", 45),
                        ("Focused Daily Scrum & Sprint Review", "Inspecting Sprint Goal risk in 15 mins; stakeholder demo feedback", 40),
                        ("Actionable Retrospectives", "Psychological safety, Sailboat/4Ls formats, 1-2 tracked experiments", 40),
                    ], hours=11),
                ]),
                _p("Phase 3: Flow Metrics & Kanban Mastery", "Cut cycle time dramatically using WIP limits and bottleneck visualization.", [
                    _m("WIP Limits, Cycle Time & Velocity", "Measure throughput and CFD bottlenecks instead of weaponizing story points.", [
                        ("WIP limits & Little's Law", "Reducing context switching, cycle time vs lead time, blockers", 45),
                        ("Healthy metrics vs anti-patterns", "Why comparing velocity across teams destroys estimation honesty", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Organizational Coaching & Scaling", "Remove cross-team dependencies and coach stakeholders on iterative funding.", [
                    _m("Impediment Removal & Multi-Team Sync", "Manage cross-squad dependencies cleanly without heavy bureaucracy.", [
                        ("Cross-team dependency mapping", "Scrum of Scrums, feature toggles over big-bang integration branches", 40),
                        ("Executive Agile alignment", "Shifting from output date obsession to outcome discovery", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 46. Engineering Management & Tech Leadership
        make_roadmap(
            skill_id="engineering_manager",
            title="Engineering Management & Tech Leadership",
            category="Management & Business",
            domain_key="management",
            aliases=["engineering manager", "tech lead", "vp engineering"],
            summary="Lead high-trust software teams, run effective 1:1s, manage delivery vs tech debt, and hire/grow engineers.",
            phases_spec=[
                _p("Phase 1: Transition from IC to Multiplier", "Shift from writing every line yourself to raising team leverage and clarity.", [
                    _m("1:1s, Feedback & Delegation", "Run structured 1:1s focused on growth, blockers, and morale.", [
                        ("High-trust 1:1 cadence", "Listening first, career growth check-ins, early burnout detection", 40),
                        ("SBI feedback & safe delegation", "Situation-Behavior-Impact feedback, delegating ownership with guardrails", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Execution Predictability & Tech Debt", "Balance rapid product shipping against reliability and maintainable architecture.", [
                    _m("DORA Metrics & Debt Budgets", "Negotiate explicit reliability/refactor capacity alongside PM features.", [
                        ("DORA delivery health", "Deployment frequency, lead time, CFR, MTTR balancing speed and stability", 45),
                        ("Tech debt & architecture reviews", "RFC design docs, framing maintenance ROI in business risk terms", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Hiring, Onboarding & Performance Calibration", "Design bias-reducing structured interviews and clear career ladders.", [
                    _m("Structured Hiring & Reviews", "Create 30-60-90 onboarding checklists accelerating new-hire ramp.", [
                        ("Rubric-based interviews", "Practical work-sample assessments, calibration debriefs", 40),
                        ("Performance reviews & PIPs", "No-surprise reviews grounded in concrete artifacts and expectations", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Cross-Functional Strategy & Headcount", "Represent engineering trade-offs effectively in leadership planning.", [
                    _m("Quarterly Planning & Org Design", "Align team topology cleanly around product value streams.", [
                        ("Quarterly capacity planning", "Headcount proposals, build-vs-buy ROI, on-call health", 40),
                        ("Conway's Law & Team Topologies", "Stream-aligned vs platform teams minimizing handoff friction", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 47. Strategic Management & Business Strategy
        make_roadmap(
            skill_id="strategic_management",
            title="Strategic Management & Business Strategy",
            category="Management & Business",
            domain_key="management",
            aliases=["business strategy", "corporate strategy", "strategic planning"],
            summary="Analyze competitive moats, unit economics, market positioning, and capital allocation to build durable advantage.",
            phases_spec=[
                _p("Phase 1: Industry Structure & Competitive Moats", "Evaluate market attractiveness and defensibility objectively.", [
                    _m("Porter's Five Forces & 7 Powers", "Analyze two real public companies to identify what actually protects margins.", [
                        ("Industry & macro analysis", "Porter's Five Forces, PESTEL regulatory/tech shifts, value chains", 45),
                        ("Competitive moats (7 Powers)", "Scale economies, network effects, switching costs, counter-positioning", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Strategy Kernel & Clear Trade-offs", "Define sharp winning choices — what the company will NOT do.", [
                    _m("Rumelt's Kernel & Playing to Win", "Write a 1-page strategic memo moving from diagnosis -> policy -> coherent actions.", [
                        ("Diagnosis -> Guiding Policy -> Actions", "Separating real strategy from hollow goal/wish-list slogans", 45),
                        ("Where-to-play & how-to-win", "Customer segment focus, pricing power, explicit non-priorities", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Business Models & Unit Economics", "Connect strategy directly to contribution margin, LTV/CAC, and payback.", [
                    _m("Unit Economics & Capital Allocation", "Stress-test pricing and expansion assumptions in spreadsheet models.", [
                        ("Contribution margin, LTV/CAC & payback", "Gross vs net margin, cohort retention impact on enterprise value", 45),
                        ("Organic growth, M&A & partnerships", "Build vs buy vs partner frameworks, integration risk", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: OKRs & Strategic Execution", "Translate long-range bets into aligned quarterly measurable outcomes.", [
                    _m("OKRs, Scenarios & Governance", "Avoid rigid checkbox OKRs by tying objectives to leading bets.", [
                        ("Outcome OKRs & leading indicators", "Quarterly review cadence, kill criteria for failing initiatives", 40),
                        ("Scenario planning & war-gaming", "Competitor response trees, downside/upside sensitivity contingencies", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 48. Operations & Lean Six Sigma
        make_roadmap(
            skill_id="operations_lean_six_sigma",
            title="Operations Management & Lean Six Sigma",
            category="Management & Business",
            domain_key="management",
            aliases=["operations management", "lean six sigma", "process improvement"],
            summary="Eliminate workflow waste, relieve Theory of Constraints bottlenecks, and cut defect variance using DMAIC.",
            phases_spec=[
                _p("Phase 1: Process Mapping & Value Stream Analysis", "See where work waits idle vs where true customer value happens.", [
                    _m("SIPOC, Value Streams & 8 Wastes", "Shadow a real workflow end-to-end and map wait-time percentages.", [
                        ("SIPOC & Value Stream Mapping (VSM)", "Touch time vs cycle time, handoff friction, bottleneck detection", 45),
                        ("Lean 8 Wastes (DOWNTIME)", "Defects, Overproduction, Waiting, Non-utilized talent, Motion, Inventory", 40),
                    ], hours=9),
                ]),
                _p("Phase 2: Theory of Constraints & Flow", "Boost total system throughput by optimizing the true constraint rather than local steps.", [
                    _m("Throughput, Takt Time & Pull Systems", "Apply TOC 5 focusing steps and visual Kanban replenishment.", [
                        ("Theory of Constraints (TOC)", "Identify -> Exploit -> Subordinate -> Elevate -> Repeat", 45),
                        ("Kanban pull, 5S & Poka-Yoke", "Mistake-proofing steps, standard work SOPs, visual management", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Six Sigma DMAIC & Statistical Control", "Separate common-cause noise from special-cause process failures.", [
                    _m("DMAIC & Control Charts", "Run root-cause Fishbone/5-Whys and monitor SPC variation.", [
                        ("DMAIC lifecycle", "Define -> Measure -> Analyze -> Improve -> Control rigor", 45),
                        ("SPC charts & root cause analysis", "Pareto 80/20 defects, Fishbone diagrams, control limits, Cp/Cpk", 50),
                    ], hours=10),
                ]),
                _p("Phase 4: Scaling Continuous Improvement", "Build operator-led Kaizen habits and SLA governance that sustain gains.", [
                    _m("SOPs, SLAs & Kaizen Culture", "Measure post-change control metrics 90 days later so waste does not return.", [
                        ("Tiered daily huddles & KPIs", "OEE, SLA adherence, cost-per-unit, defect-per-million trends", 40),
                        ("Standardizing & auditing gains", "Control plans, handover checklists, continuous improvement loops", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 49. People Management & Team Leadership
        make_roadmap(
            skill_id="people_management",
            title="People Management & Team Leadership",
            category="Management & Business",
            domain_key="management",
            aliases=["people manager", "team leader", "supervisor leadership"],
            summary="Build psychologically safe high-performing teams through clear expectations, coaching, accountability, and recognition.",
            phases_spec=[
                _p("Phase 1: Trust, Expectations & Psychological Safety", "Create clarity so team members know what great looks like without micromanagement.", [
                    _m("Role Clarity & Psychological Safety", "Co-create working agreements and clear decision boundaries with your team.", [
                        ("Expectation alignment & charters", "Defining ownership, quality bars, and escalation thresholds", 40),
                        ("Psychological safety in practice", "Inviting dissent cleanly without tolerating low accountability", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Coaching, Feedback & Motivation", "Adapt leadership style between coaching, directing, and delegating based on readiness.", [
                    _m("GROW Coaching & Crucial Conversations", "Practice difficult performance conversations respectfully before real meetings.", [
                        ("GROW coaching model", "Goal -> Reality -> Options -> Will; helping teammates solve vs rescuing", 40),
                        ("Candid timely feedback", "Addressing attitude/output dips in days rather than saving for annual reviews", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Conflict Resolution & Inclusion", "Resolve cross-personality friction objectively around shared team goals.", [
                    _m("Mediating Conflict & Fair Recognition", "Prevent invisible glue-work burnout and distribute growth opportunities fairly.", [
                        ("De-escalating team conflict", "Separating intent from impact, interest-based resolution", 40),
                        ("Motivation & meaningful recognition", "Autonomy, mastery, purpose, public vs private praise", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Retention & Career Development", "Retain top talent by aligning business priorities with personal career paths.", [
                    _m("Development Plans & Engagement", "Co-author 6-month stretch growth plans in quarterly career chats.", [
                        ("Individual Development Plans (IDPs)", "Matching stretch projects with skill ambitions", 35),
                        ("Stay interviews & workload hygiene", "Proactively spotting flight risks and protecting sustainable pace", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 50. Business Analysis & Requirements Engineering
        make_roadmap(
            skill_id="business_analyst",
            title="Business Analysis & Requirements Engineering",
            category="Management & Business",
            domain_key="management",
            aliases=["business analyst", "ba", "requirements analyst"],
            summary="Elicit true stakeholder needs, model BPMN workflows, write testable specifications, and verify UAT ROI.",
            phases_spec=[
                _p("Phase 1: Enterprise Context & Elicitation", "Uncover hidden business rules behind vague stakeholder requests.", [
                    _m("Workshops, Shadowing & Root Cause", "Shadow operational staff before writing requirements to spot undocumented workarounds.", [
                        ("Stakeholder workshops & interviews", "Facilitating consensus across conflicting sales/ops/compliance goals", 40),
                        ("Current-state As-Is vs To-Be gap analysis", "Documenting pain points, handoffs, and measurable cost-of-problem", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Process Modeling & Business Rules", "Map unambiguous workflows with BPMN 2.0, ERDs, and decision tables.", [
                    _m("BPMN 2.0, Use Cases & Data Dictionaries", "Eliminate edge-case ambiguity for developers using crisp decision tables.", [
                        ("BPMN swimlane diagrams", "Events, gateways, exception paths, SLA handoffs", 45),
                        ("Functional vs non-functional specs", "Performance, audit, security, compliance, and localization criteria", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Agile Backlog & Acceptance Criteria", "Write crystal-clear Given/When/Then Gherkin criteria engineers and QA love.", [
                    _m("User Stories, Gherkin & MoSCoW", "Slice complex regulatory rules cleanly into thin testable increments.", [
                        ("BDD Given/When/Then criteria", "Testable unhappy paths, validation rules, error state copy", 45),
                        ("Backlog prioritization & traceability", "MoSCoW scoping, tracing every requirement to business ROI", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: SQL Verification, UAT & Benefit Tracking", "Query live data to validate assumptions and lead structured UAT sign-off.", [
                    _m("UAT Execution & Post-Launch ROI", "Run SQL sanity queries and confirm real post-release adoption metrics.", [
                        ("UAT test scripts & sign-off", "Managing business-user testing cycles and defect severity triage", 40),
                        ("SQL sanity queries & KPI validation", "Checking baseline vs post-launch efficiency gains objectively", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 51. Management Consulting & Structured Problem Solving
        make_roadmap(
            skill_id="management_consulting",
            title="Management Consulting & Structured Problem Solving",
            category="Management & Business",
            domain_key="management",
            aliases=["management consultant", "strategy consulting", "mbb prep"],
            summary="Decompose ambiguous C-suite problems via MECE issue trees, fast market sizing, 80/20 analysis, and Pyramid slides.",
            phases_spec=[
                _p("Phase 1: MECE Decomposition & Issue Trees", "Structure messy profit/growth problems without overlaps or blind spots.", [
                    _m("MECE Logic & Profitability Trees", "Practice breaking down declining profitability into revenue vs cost drivers cleanly.", [
                        ("MECE principle & issue trees", "Mutually Exclusive, Collectively Exhaustive branches, hypothesis-driven pruning", 45),
                        ("Market entry & M&A frameworks", "Customer, competition, capabilities, economics, synergies (beyond rigid templates)", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Quantitative Modeling & Guesstimation", "Run rapid top-down/bottom-up market sizing and breakeven math cleanly.", [
                    _m("Fermi Estimation & Commercial Math", "Solve pricing, elasticity, and payback cases mentally with zero errors.", [
                        ("Top-down & bottom-up sizing", "Sanity-checking population/frequency/unit-price assumptions cleanly", 40),
                        ("Breakeven, margin & sensitivity math", "Contribution margin mix shifts, cannibalization risk, unit economics", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Pyramid Principle & Executive Decks", "Present recommendations conclusion-first using crisp action titles.", [
                    _m("Minto Pyramid & Ghost Decks", "Draft 10-slide storyboards where action titles alone tell the full story.", [
                        ("Answer-first SCQA framing", "Situation -> Complication -> Question -> Answer executive synthesis", 45),
                        ("Action titles & high-density charts", "Marimekko, waterfall bridges, clean takeaways eliminating chart junk", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Client Alignment & Implementation", "Earn buy-in from skeptical middle managers so recommendations actually stick.", [
                    _m("SteerCo Alignment & Change Delivery", "Design 100-day implementation roadmaps with quick visible wins.", [
                        ("Co-creating with client owners", "Pre-wiring SteerCo meetings, handling resistance gracefully", 40),
                        ("100-day value capture tracking", "Initiative charters, PMO milestone gating, value realization", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 52. Change Management
        make_roadmap(
            skill_id="change_management",
            title="Organizational Change Management",
            category="Management & Business",
            domain_key="management",
            aliases=["change management", "prosci adkar", "transformation lead"],
            summary="Guide human adoption during tech/process transformations using ADKAR, sponsor coalitions, and resistance playbooks.",
            phases_spec=[
                _p("Phase 1: Change Impact & Readiness Assessment", "Map exactly who loses/gains what before announcing restructurings or tools.", [
                    _m("Impact Heatmaps & Sponsor Readiness", "Identify high-impact roles and quiet cultural blockers early.", [
                        ("ADKAR & Kotter change models", "Awareness -> Desire -> Knowledge -> Ability -> Reinforcement lifecycle", 45),
                        ("Role impact & readiness audits", "Scoring process, system, and behavior shifts per department", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Sponsorship & Coalition Building", "Activate visible executive sponsors and peer champions instead of HR-only memos.", [
                    _m("Executive Coaching & Champion Networks", "Write crisp sponsor scripts covering the personal 'Why Now / What's In It For Me'.", [
                        ("ABC of effective sponsorship", "Active/visible leadership, coalition building, direct peer comms", 40),
                        ("Change champion networks", "Recruiting respected frontline peers to model new workflows early", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Training & Comms Sequencing", "Deliver role-specific training right before go-live — never generic tool dumps.", [
                    _m("Multi-Channel Comms & Enablement", "Match message cadence to stakeholder anxiety milestones.", [
                        ("Stakeholder comms matrices", "Tailored FAQs, townhalls, manager toolkits before rumor fills the void", 40),
                        ("Hands-on role-based enablement", "Short task-specific job aids, sandbox labs, floorwalker support", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Resistance Diagnosis & Reinforcement", "Track real behavioral adoption telemetry and prevent old habits returning.", [
                    _m("Adoption KPIs & Sustainment", "Audit usage drop-offs post-launch and update incentives/SOPs cleanly.", [
                        ("Diagnosing root resistance", "Distinguishing lack of skill vs fear of loss vs broken new workflow", 40),
                        ("Reinforcement & sunsetting old tools", "Celebrating early adopters, retiring legacy workarounds cleanly", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 53. Supply Chain & Logistics Management
        make_roadmap(
            skill_id="supply_chain_management",
            title="Supply Chain & Logistics Management",
            category="Management & Business",
            domain_key="finance",
            aliases=["supply chain", "logistics", "procurement"],
            summary="Optimize demand forecasting, safety-stock inventory, strategic sourcing, freight logistics, and disruption resilience.",
            phases_spec=[
                _p("Phase 1: End-to-End Supply Chain Strategy", "Align supply chain design cleanly to responsive vs cost-efficient goals.", [
                    _m("Network Flow & SCOR Fundamentals", "Map upstream tiers, lead times, and cash-conversion cycle drivers.", [
                        ("Cash-to-cash & working capital", "DIO, DSO, DPO tradeoffs between inventory buffer and liquidity", 45),
                        ("Push vs pull & decoupling points", "Make-to-stock vs make-to-order trade-offs", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Demand Planning & Inventory Optimization", "Balance stockout cost against holding cost using EOQ and safety stock math.", [
                    _m("Forecasting, ABC-XYZ & Safety Stock", "Calculate reorder points and SKU segmentation in spreadsheets cleanly.", [
                        ("Demand forecasting & bullwhip effect", "Seasonality decomposition, MAPE error tracking, sharing POS signals", 45),
                        ("EOQ, safety stock & ABC/XYZ", "Service-level Z-scores, reorder points, managing slow/obsolete SKUs", 50),
                    ], hours=10),
                ]),
                _p("Phase 3: Strategic Procurement & Vendor SLAs", "Negotiate resilient supplier contracts beyond cheapest unit price alone.", [
                    _m("TCO Sourcing & Supplier Risk", "Evaluate Total Cost of Ownership including freight, duties, and defect rates.", [
                        ("Should-cost & TCO modeling", "RFPs, dual-sourcing critical SKUs, Incoterms (FOB/CIF/DDP)", 45),
                        ("Vendor scorecards & contracts", "OTIF (On-Time In-Full), quality penalties, lead-time SLAs", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Warehousing, Freight & S&OP", "Coordinate sales, finance, and operations monthly via Sales & Operations Planning.", [
                    _m("Logistics Routing & S&OP Execution", "Optimize mode selection (ocean/air/trucking) and monthly S&OP consensus.", [
                        ("WMS, 3PLs & freight optimization", "Cross-docking, container utilization, last-mile cost controls", 40),
                        ("S&OP governance", "Reconciling unconstrained demand against factory/supplier capacity", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 54. Financial Modeling & Corporate Finance
        make_roadmap(
            skill_id="financial_modeling",
            title="Financial Modeling & Corporate Finance",
            category="Management & Business",
            domain_key="finance",
            aliases=["financial modeling", "corporate finance", "fp&a", "valuation"],
            summary="Build dynamic 3-statement Excel models, DCF valuations, WACC/capital budgeting, and board scenario decks.",
            phases_spec=[
                _p("Phase 1: Excel Financial Hygiene & Accounting Links", "Build auditable, zero-hardcode models linking IS, BS, and Cash Flow cleanly.", [
                    _m("3-Statement Architecture & Best Practices", "Verify Balance Sheet checks cleanly to 0.00 across every forecast year.", [
                        ("Modeling conventions & shortcuts", "Color coding (blue inputs, black formulas), dynamic flags, clean layouts", 40),
                        ("IS -> BS -> CFS linkages", "Working capital schedules, D&A capex roll-forwards, debt/interest sweeps", 55),
                    ], hours=10),
                ]),
                _p("Phase 2: Corporate Valuation (DCF & Comps)", "Value operating assets rigorously via Unlevered Free Cash Flow and multiples.", [
                    _m("DCF, WACC & Comparable Multiples", "Build dynamic sensitivity tables across terminal growth and discount rates.", [
                        ("Unlevered FCF & WACC calculation", "NOPAT, NWC, CapEx, CAPM cost of equity, optimal capital structure", 50),
                        ("Terminal value & public/deal comps", "Gordon Growth vs Exit Multiple EV/EBITDA cross-checks", 45),
                    ], hours=10),
                ]),
                _p("Phase 3: FP&A Budgeting & Scenario Analysis", "Driver-based revenue forecasting and bull/base/bear cash runway planning.", [
                    _m("Driver Models & Variance Analysis", "Diagnose price vs volume vs mix revenue variances cleanly.", [
                        ("SaaS & unit-economics drivers", "Cohort ARR bridges, gross margin expansion, runway stress tests", 45),
                        ("Budget vs Actual (BvA) variance", "Pinpointing price/volume/timing variances for CFO reviews", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Capital Allocation & Executive Memos", "Recommend investments cleanly using NPV, IRR, and downside stress cases.", [
                    _m("NPV/IRR & Investment Memos", "Present clear capital recommendations summarizing risks and sensitivity bands.", [
                        ("NPV, IRR & ROIC discipline", "Why IRR misleads on mutually exclusive projects vs NPV", 40),
                        ("Data tables & error auditing", "Tornado charts, circularity switches, presentation summary tabs", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 55. Accounting & Financial Statement Analysis
        make_roadmap(
            skill_id="accounting_analysis",
            title="Accounting & Financial Statement Analysis",
            category="Management & Business",
            domain_key="finance",
            aliases=["accounting", "financial analyst", "bookkeeping", "ifrs"],
            summary="Master accrual accounting, GAAP/IFRS principles, ratio diagnostics, cash quality audits, and internal controls.",
            phases_spec=[
                _p("Phase 1: Double-Entry & Accrual Mechanics", "Record journal entries cleanly and see why cash flow differs from net profit.", [
                    _m("Debits, Credits & Accrual Principles", "Trace 20 realistic business transactions across trial balance to financial statements.", [
                        ("Accounting equation & journal entries", "Assets = Liabilities + Equity, deferred revenue, prepaid expenses", 45),
                        ("Revenue recognition (ASC 606/IFRS 15)", "Timing of recognition vs cash collected, matching principle", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Reading the Three Core Statements", "Analyze annual reports cleanly to assess solvency, profitability, and cash burn.", [
                    _m("P&L, Balance Sheet & Cash Flow Statement", "Reconcile Net Income cleanly to Operating Cash Flow.", [
                        ("Gross/Operating/Net margins & EBITDA", "COGS vs OpEx classification, non-operating items", 40),
                        ("Operating, Investing & Financing Cash", "Why fast-growing companies still run out of cash (working capital trap)", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Ratio & Earnings-Quality Forensics", "Spot aggressive accounting red flags before relying on headline earnings.", [
                    _m("Liquidity, Leverage & Red Flags", "Benchmark two competing firms via DuPont ROE decomposition.", [
                        ("DuPont ROE, ROA, Current & Quick ratios", "Profit margin x Asset turnover x Financial leverage decomposition", 45),
                        ("Earnings-quality checks", "Ballooning receivables vs sales, inventory write-down risk, off-balance leases", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Cost Accounting & Internal Controls", "Manage unit cost margins, month-end close, and fraud-preventing controls.", [
                    _m("Costing, Close Checklists & Controls", "Design separation of duties and clean monthly reconciliation schedules.", [
                        ("Fixed vs variable contribution costing", "Breakeven volume, overhead allocation pitfalls", 40),
                        ("Month-end close & audit trails", "Bank reconciliations, approval matrices, segregation of duties", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 56. Investment & Wealth Fundamentals
        make_roadmap(
            skill_id="investment_wealth",
            title="Investment & Wealth Fundamentals",
            category="Management & Business",
            domain_key="finance",
            aliases=["investing", "portfolio management", "wealth building"],
            summary="Apply asset allocation, compounding, equity/bond fundamentals, risk diversification, and behavioral discipline.",
            phases_spec=[
                _p("Phase 1: Time Value of Money & Risk-Return", "Understand inflation drag, real returns, compounding, and liquidity reserves.", [
                    _m("Compounding, Inflation & Emergency Buffers", "Model long-term net real returns after fees, inflation, and taxes cleanly.", [
                        ("Real vs nominal returns & fee drag", "Why 1-2% annual expense fees compound away massive wealth", 40),
                        ("Emergency funds & debt triage", "High-interest debt elimination before volatile market risk", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Asset Classes & Diversification", "Evaluate equities, fixed-income bonds, cash equivalents, and real assets clearly.", [
                    _m("Stocks, Bonds, ETFs & Correlation", "Build balanced sample portfolios analyzing drawdown vs expected return.", [
                        ("Equity ownership & index funds/ETFs", "Market-cap weighting, low-cost broad indices vs stock picking odds", 45),
                        ("Bonds, duration & yield curves", "Interest-rate sensitivity, credit quality, inflation protection", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Fundamental Valuation & Portfolio Construction", "Evaluate business quality, P/E vs FCF yield, and risk tolerance.", [
                    _m("Asset Allocation & Rebalancing", "Write an Investment Policy Statement defining target weights and rebalancing bands.", [
                        ("Valuation intuition (FCF yield, P/E, ROE)", "Margin of safety, avoiding speculative narrative bubbles", 45),
                        ("Rebalancing & tax efficiency", "Systematic DCA schedules, annual/threshold rebalancing", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Behavioral Finance & Capital Preservation", "Avoid panic selling and FOMO chasing during real market drawdowns.", [
                    _m("Biases, Scams & Drawdown Discipline", "Create mechanical checklist rules preventing emotional portfolio errors.", [
                        ("Loss aversion, recency & herd bias", "Managing bear-market psychology and overconfidence", 40),
                        ("Fraud red flags & concentration risk", "Spotting Ponzi guarantees and single-employer stock concentration", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 57. HR & Talent Acquisition
        make_roadmap(
            skill_id="hr_talent_acquisition",
            title="HR & Talent Acquisition Specialist",
            category="Management & Business",
            domain_key="management",
            aliases=["hr specialist", "recruiter", "talent acquisition", "people ops"],
            summary="Source scarce candidates, run bias-resistant structured interviews, design fair compensation, and boost retention.",
            phases_spec=[
                _p("Phase 1: Role Intake & Candidate Sourcing", "Turn vague manager wishlists into realistic scorecards and Boolean pipelines.", [
                    _m("Hiring Intake, Scorecards & Sourcing", "Write clear outcome-based job posts replacing inflated requirement checklists.", [
                        ("Hiring manager calibration", "Must-have outcomes for first 6 months vs teachable nice-to-haves", 40),
                        ("Active sourcing & outreach", "LinkedIn Boolean search, high-response personalized outreach messages", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Structured Interviewing & Candidate Experience", "Improve predictive hiring accuracy with standardized behavioral/work-sample rubrics.", [
                    _m("Behavioral Rubrics & Work Samples", "Coach interviewers away from gut-feel bias toward evidence-based scoring.", [
                        ("STAR behavioral & work-sample design", "1-4 anchored scoring rubrics, consistent question banks", 45),
                        ("Fast candidate communication", "Transparent timelines, respectful rejections protecting employer brand", 35),
                    ], hours=8),
                ]),
                _p("Phase 3: Compensation Bands, Offers & Compliance", "Benchmark fair market pay, present total rewards, and manage onboarding cleanly.", [
                    _m("Pay Equity, Offers & Onboarding", "Close offers cleanly by aligning role impact, growth, and fair pay.", [
                        ("Compensation benchmarking & bands", "Base vs bonus/equity, internal equity hygiene", 40),
                        ("Offer closing & 90-day onboarding", "Handling counter-offers calmly, buddy systems, compliance basics", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: People Analytics & Employee Relations", "Track funnel conversion, time-to-productivity, and early attrition drivers cleanly.", [
                    _m("HR Metrics & Sensitive Relations", "Investigate workplace grievances neutrally with thorough documentation.", [
                        ("Recruiting & retention metrics", "Source quality, offer acceptance rate, 1st-year regrettable attrition", 40),
                        ("Performance & employee relations", "Confidential documentation, fair conflict/compliance handling", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 58. Entrepreneurship & Startup Building
        make_roadmap(
            skill_id="entrepreneurship",
            title="Entrepreneurship & Startup Building",
            category="Management & Business",
            domain_key="management",
            aliases=["entrepreneur", "startup founder", "saas founder"],
            summary="Validate painful customer problems before coding, sell early MVPs, manage burn/runway, and iterate to PMF.",
            phases_spec=[
                _p("Phase 1: Problem Discovery & Fast Validation", "Prove strangers will pay time or money before building full software.", [
                    _m("Customer Pain & Pre-Sales Validation", "Interview 20 target buyers and test commitment with paid pilots or LOIs.", [
                        ("Hair-on-fire problem selection", "High urgency/frequency B2B/consumer pain vs vitamin ideas", 40),
                        ("Pre-selling & concierge MVPs", "Manual concierge delivery, landing page tests, founder-led sales", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: MVP Shipping & Early Distribution", "Build the smallest lovable wedge and lock down one repeatable acquisition channel.", [
                    _m("Wedge Product & First 10 Customers", "Deliver high-touch onboarding to first users and fix friction daily.", [
                        ("Scope discipline for MVPs", "Cutting 80% of speculative features to launch within weeks", 40),
                        ("Founder-led GTM & distribution", "Cold outreach, community partnerships, content/SEO loops", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Product-Market Fit & Unit Economics", "Recognize genuine retention pull and prove healthy unit economics early.", [
                    _m("Retention Cohorts, Pricing & Margins", "Ensure LTV exceeds CAC with sub-12 month payback before scaling spend.", [
                        ("Measuring Product-Market Fit", "Flat retention cohorts, organic referrals, Sean Ellis >40% benchmark", 45),
                        ("Pricing & packaging experiments", "Value-based tiers, annual prepay boosting working capital", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Cash Runway, Hiring & Fundraising Readiness", "Manage burn rate wisely, choose bootstrapping vs VC honestly, and build A+ early teams.", [
                    _m("Cash Hygiene & Scaling Discipline", "Track weekly cash balance/burn and hire slow for generalist ownership.", [
                        ("Burn rate, runway & legal basics", "Co-founder vesting cliffs, clean cap tables, 18-month cash buffer", 40),
                        ("Bootstrapping vs Venture Capital", "Milestone-backed pitch narratives vs profitable calm growth", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 59. SaaS Growth & Revenue Operations (RevOps)
        make_roadmap(
            skill_id="saas_revops",
            title="SaaS Growth & Revenue Operations (RevOps)",
            category="Management & Business",
            domain_key="sales",
            aliases=["revops", "revenue operations", "saas operations"],
            summary="Unify marketing, sales, and customer success data, optimize funnel velocity, and forecast ARR accurately.",
            phases_spec=[
                _p("Phase 1: Bowtie Revenue Funnel & SaaS Metrics", "Connect acquisition -> activation -> expansion -> NRR retention across teams.", [
                    _m("ARR, NRR, CAC Payback & Bowtie Funnel", "Audit full-funnel conversion rates from MQL -> SQL -> Closed Won -> Renewal.", [
                        ("SaaS core metrics mastery", "MRR/ARR, Net Revenue Retention (NRR >110%), Magic Number, LTV/CAC", 45),
                        ("Bowtie lifecycle definitions", "Shared SLA definitions between Marketing, SDRs, AEs, and CS", 40),
                    ], hours=9),
                ]),
                _p("Phase 2: CRM Architecture & Attribution Hygiene", "Eliminate duplicate records, messy stages, and conflicting attribution spreadsheets.", [
                    _m("CRM Data Governance & Routing", "Enforce required stage-exit criteria and instant lead routing SLAs.", [
                        ("Lead scoring & instant routing", "Enrichment APIs, round-robin SLA timers, territory rules", 45),
                        ("Stage exit criteria & hygiene", "Objective buyer-verified stage gates eliminating happy-ears forecasts", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Territory, Quota & Forecasting Rigor", "Design fair quota capacity plans and run accurate weekly commit calls.", [
                    _m("Capacity Modeling & Pipeline Pacing", "Calculate AE ramp time, pipeline coverage (3-4x), and forecast accuracy.", [
                        ("Quota & capacity models", "AE ramp assumptions, attrition buffers, balanced territory potential", 45),
                        ("Weighted commit vs best-case", "Historical stage win-rate cohorts, deal slip diagnosis", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Tool Stack Automation & Expansion Plays", "Trigger CS health alerts and usage-based expansion plays automatically.", [
                    _m("Gainsight/HubSpot Signals & Playbooks", "Detect seat-utilization spikes for upsells and usage drops before churn.", [
                        ("Product-qualified lead (PQL) signals", "Usage milestones triggering automated AE/CS outreach", 40),
                        ("Stack consolidation & enablement", "Cutting shelfware tools and shipping rep playbooks inside CRM views", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 60. Governance, Risk & Compliance (GRC)
        make_roadmap(
            skill_id="grc_analyst",
            title="Governance, Risk & Compliance (GRC)",
            category="Management & Business",
            domain_key="security",
            aliases=["grc analyst", "soc 2", "iso 27001", "compliance"],
            summary="Manage enterprise risk registers, SOC 2/ISO 27001 controls, vendor security reviews, and audit evidence pipelines.",
            phases_spec=[
                _p("Phase 1: Enterprise Risk & Control Frameworks", "Translate business regulations cleanly into actionable engineering controls.", [
                    _m("Risk Registers & ISO 27001/NIST/SOC 2", "Build a scored risk register with treatment choices (mitigate/accept/transfer).", [
                        ("Risk assessment methodology", "Asset valuation, likelihood x impact matrices, residual risk sign-off", 45),
                        ("SOC 2 Trust Services & ISO 27001", "Security, Availability, Confidentiality, Annex A control mapping", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Policies, Evidence & Automation", "Collect tamper-proof audit evidence automatically rather than annual spreadsheet scrambles.", [
                    _m("Policy Authoring & Continuous Compliance", "Map cloud IAM/CI checks directly to audit control requirements.", [
                        ("Pragmatic security policies", "Readable access-control, incident response, and backup policies teams follow", 40),
                        ("Automated evidence pipelines", "Access reviews, PR approvals, vulnerability SLAs, Vanta/Drata checks", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Third-Party Risk & Privacy (GDPR)", "Assess SaaS vendor posture fast and govern cross-border personal data safely.", [
                    _m("Vendor Risk (TPRM) & Privacy Basics", "Evaluate SOC 2 reports/DPAs and classify vendor data criticality.", [
                        ("Third-party vendor risk tiers", "Reviewing sub-processors, SOC 2 exceptions, contract security addenda", 40),
                        ("GDPR/CCPA privacy fundamentals", "Data minimization, lawful basis, DSR deletion workflows, breach windows", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Audit Readiness & Board Risk Reporting", "Lead smooth external audits and brief executives clearly on risk exposure.", [
                    _m("External Audits & Executive Briefings", "Run mock readiness walkthroughs and close findings permanently.", [
                        ("Managing external auditors", "Sampling walkthroughs, clean remediation CAPs, zero audit surprises", 40),
                        ("Board-level risk KPIs", "Tracking control pass rates, critical overdue risk remediation", 35),
                    ], hours=8),
                ]),
            ],
        ),
    ]
