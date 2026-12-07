"""World's Top 100 Skills (79-100): Communication, Soft Skills, Design, Video & Productivity."""

from __future__ import annotations

from typing import Any

from ._builder import make_roadmap


def _p(title: str, objective: str, modules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "objective": objective, "modules": modules}


def _m(title: str, how_to_learn: str, topics: list[tuple[str, str, int]], hours: int = 8) -> dict[str, Any]:
    return {"title": title, "how_to_learn": how_to_learn, "topics": topics, "est_hours": hours}


def build_communication_design_roadmaps() -> list[dict[str, Any]]:
    return [
        # 79. Public Speaking & Presentations
        make_roadmap(
            skill_id="public_speaking",
            title="Public Speaking & High-Impact Presentations",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["public speaking", "presentations", "viva speaking"],
            summary="Command rooms and technical vivas cleanly with structured stories, calm pacing, slide restraint, and sharp Q&A poise.",
            phases_spec=[
                _p("Phase 1: Audience Hook & Talk Architecture", "Replace rambling chronological dumps with sharp hook -> tension -> clarity -> call-to-action arcs.", [
                    _m("Opening Hooks & Rule of Three", "Record 2-minute openings until the core message lands within 15 seconds.", [
                        ("Rule of Three & core thesis", "Distilling complex talks to one takeaway audience remembers tomorrow", 35),
                        ("Strong openings & signposting", "Avoiding 'So today I'm going to talk about...' with bold stakes/questions", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Vocal Control, Pacing & Stage Presence", "Use deliberate silence, breath control, and eye contact to project calm authority.", [
                    _m("Pauses, Cadence & Filler Elimination", "Watch 3-minute self-recordings to spot um/uh fillers and rushed sentences.", [
                        ("Strategic 2-second pauses", "Replacing 'um/like' with silent breathing beats before key points", 40),
                        ("Vocal variety, posture & gaze", "Slowing down on complex numbers, grounded stance, warm eye anchoring", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Visual Slide Restraint", "Build slides supporting spoken points visually rather than forcing audiences to read paragraphs.", [
                    _m("One-Idea-Per-Slide Design", "Cut slide word count by 70% into clean diagrams, charts, and bold anchors.", [
                        ("Visual hierarchy & whitespace", "Eliminating dense bullet walls, highlighting exact chart take-aways", 35),
                        ("Live demo fail-safes", "Pre-recorded backup clips, large terminal fonts, crisp flow transitions", 35),
                    ], hours=7),
                ]),
                _p("Phase 4: Confident Q&A & Viva Defense", "Handle tough or skeptical questions cleanly without getting defensive.", [
                    _m("Pause-Clarify-Bridge Q&A", "Practice adversarial viva/board questions out loud with timed 45s answers.", [
                        ("Honest handling of unknowns", "Saying 'I don't know X yet, here is how I verify it' with confidence", 35),
                        ("Concise direct answers", "Answering the exact question in sentence one before adding nuance", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 80. Business & Executive Communication
        make_roadmap(
            skill_id="business_communication",
            title="Business & Executive Communication",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["executive communication", "business writing", "workplace comms"],
            summary="Write crisp BLUF emails, async Slack updates, persuasive proposals, and concise executive briefings.",
            phases_spec=[
                _p("Phase 1: Bottom Line Up Front (BLUF)", "Lead every email, Slack post, and memo with the decision, ask, or status immediately.", [
                    _m("BLUF Writing & Scannable Structure", "Edit three old long emails down to half length while sharpening the ask.", [
                        ("BLUF & action-needed headers", "Who needs to do what by when — right at Line 1", 35),
                        ("Bold lead-ins & whitespace", "Using clean bullets and tables executives scan cleanly in 20 seconds", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Async Collaboration & Meeting Hygiene", "Replace pointless status meetings with clear written briefs and focused decision agendas.", [
                    _m("Async Updates & Decision Memos", "Send 6-line pre-reads ahead of meetings so live calls focus purely on debate.", [
                        ("High-signal Slack/Teams updates", "Full context, explicit deadline/default decision, zero vague 'Hey' pings", 35),
                        ("Crisp meeting recaps", "Documenting decisions, owners, and due dates within 1 hour of closing", 35),
                    ], hours=7),
                ]),
                _p("Phase 3: Communicating Risk & Bad News Early", "Escalate blockers constructively alongside options instead of hiding misses until deadlines.", [
                    _m("Early Escalation & Option Framing", "Present trade-offs neutrally (Option A vs B vs C + recommendation).", [
                        ("Escalating without panic", "Root cause -> impact -> mitigation options -> exact ask from sponsor", 40),
                        ("Cross-functional translation", "Translating deep tech constraints into customer, cost, or timeline impact", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Persuasive Proposals & Upward Alignment", "Tailor depth seamlessly between team peers, managers, and C-suite sponsors.", [
                    _m("Executive Briefings & One-Pagers", "Write 1-page pitch memos addressing budget, risks, and measurable ROI upfront.", [
                        ("Tailoring altitude to audience", "Zooming out to ROI/risk for execs; keeping step details for implementers", 35),
                        ("Handling tough written pushback", "De-escalating defensive threads respectfully onto constructive alignment", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 81. Technical Writing & Documentation
        make_roadmap(
            skill_id="technical_writing",
            title="Technical Writing & Developer Documentation",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["technical writer", "api documentation", "docs engineer"],
            summary="Structure clear Diataxis documentation, OpenAPI guides, architecture runbooks, and beginner-friendly tutorials.",
            phases_spec=[
                _p("Phase 1: Diataxis Documentation Architecture", "Separate Tutorials, How-To Guides, Reference, and Explanation cleanly.", [
                    _m("Audience-Aware Information Design", "Reorganize messy docs using the 4-quadrant Diataxis model cleanly.", [
                        ("Diataxis 4-quadrant separation", "Never mix quick-start tutorials with exhaustive API parameter tables", 40),
                        ("Plain clear English editing", "Active voice, one action per numbered step, zero undefined acronyms", 35),
                    ], hours=8),
                ]),
                _p("Phase 2: Runnable Examples & API Reference", "Write tested code samples, curl requests, error guides, and OpenAPI specs.", [
                    _m("API Docs & Copy-Paste Ready Snippets", "Verify every snippet runs identically on clean machines before publishing.", [
                        ("OpenAPI/Swagger & schemas", "Documenting auth headers, rate limits, pagination, and exact error codes", 45),
                        ("Minimal runnable quickstarts", "Getting developers from zero to first Hello-World API success in <5 minutes", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Architecture Diagrams, ADRs & Runbooks", "Capture engineering trade-offs in Architecture Decision Records and clear SOPs.", [
                    _m("ADRs, Mermaid & Incident Runbooks", "Author crisp system flowcharts and step-by-step on-call recovery runbooks.", [
                        ("ADRs & system overviews", "Context -> Decision -> Consequences so future hires understand the 'why'", 40),
                        ("Scannable emergency runbooks", "Copyable diagnostic commands with expected healthy/bad outputs", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Docs-as-Code & Quality Governance", "Maintain documentation alongside Git PRs with automated link and style linters.", [
                    _m("Docs-as-Code, Vale & Maintenance", "Fail CI builds on broken internal/external links or stale code examples.", [
                        ("Markdown, Git PRs & Vale lint", "Pull-request docs checks alongside feature code changes cleanly", 35),
                        ("Measuring docs effectiveness", "Tracking search-zero-results queries and support-ticket deflection", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 82. Negotiation & Conflict Resolution
        make_roadmap(
            skill_id="negotiation_conflict",
            title="Negotiation & Conflict Resolution",
            category="Communication & Soft Skills",
            domain_key="sales",
            aliases=["negotiation", "conflict resolution", "salary negotiation"],
            summary="Turn zero-sum arguments into interest-based agreements covering compensation, scope, and team conflicts.",
            phases_spec=[
                _p("Phase 1: Preparation, BATNA & Interests vs Positions", "Separate rigid stated demands from underlying human fears and priorities.", [
                    _m("Getting to Yes & BATNA Mapping", "Prepare target, reservation point, and alternative BATNA before every negotiation.", [
                        ("Positions vs underlying interests", "Asking 'Help me understand what makes X critical for your team?'", 40),
                        ("Strengthening your BATNA", "Developing credible alternatives removing desperation pressure", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Tactical Empathy & De-Escalation", "Calm heated disagreements using labeling, mirroring, and non-judgmental curiosity.", [
                    _m("Calibrated Questions & Mirroring", "Practice tactical labeling ('It sounds like you're worried about...') in roleplays.", [
                        ("Emotional labeling & active pauses", "Diffusing anger fast by naming concerns accurately without agreeing", 45),
                        ("'How/What' calibrated questions", "'How can we make timeline X work without compromising quality?'", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Expanding the Pie & Fair Packages", "Trade unequal-value items (timing, scope, equity, flexibility, terms) creatively.", [
                    _m("Multi-Issue Package Trades", "Negotiate salary/contracts holistically across base, bonus, scope, and timelines.", [
                        ("Finding asymmetric value", "Things cheap for them to grant yet high-value for you", 40),
                        ("Objective fair benchmarks", "Anchoring asks gracefully on published market data and concrete proof", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Hard Tactics & Durable Agreements", "Neutralize manipulation calmly and write clear mutually committed recaps.", [
                    _m("Countering Pressure & Written Recaps", "Handle good-cop/bad-cop or fake urgency cleanly by checking mutual fairness.", [
                        ("Recognizing manipulation tricks", "Slowing down artificial rush, re-anchoring on agreed criteria", 35),
                        ("Clean follow-through recaps", "Confirming exact mutual commitments in writing to stop future drift", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 83. Persuasion & Storytelling
        make_roadmap(
            skill_id="persuasion_storytelling",
            title="Persuasion & Business Storytelling",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["storytelling", "persuasive communication", "influence"],
            summary="Move skeptical audiences to action ethically by weaving concrete human stakes, conflict, data, and clear next steps.",
            phases_spec=[
                _p("Phase 1: Ethos, Pathos & Logos Balance", "Combine earned credibility, relatable stakes, and undeniable proof cleanly.", [
                    _m("Persuasion Architecture", "Identify where an audience is stuck (belief, emotion, or logistics) before speaking.", [
                        ("Audience empathy & friction mapping", "Why pure spreadsheets fail without felt urgency and clear next steps", 40),
                        ("Steelmanning counter-arguments", "Addressing skepticism proactively to double credibility fast", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Data-Driven Storytelling", "Make numbers memorable via relatable human scale, analogies, and clear contrast.", [
                    _m("Turning Metrics into Memorable Stories", "Practice turning raw KPI tables into 60-second contrast stories.", [
                        ("Scale analogies & contrast", "'Before vs After' human examples turning abstractions tangible", 40),
                        ("Aha-insight sequencing", "Setting up curiosity gap before revealing the unexpected data truth", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Narrative Arcs for Careers & Products", "Craft unforgettable customer transformation and personal career stories.", [
                    _m("Sparkline & Transformation Arcs", "Contrast 'what is' vs 'what could be' cleanly in pitches and interviews.", [
                        ("Customer/project hero arc", "Stakes -> struggle -> pivot insight -> measurable transformation", 40),
                        ("Short micro-stories (<90s)", "Keeping vivid specific details without boring setup tangents", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Ethical Influence Without Authority", "Rally peers across departments around shared incentives without pulling rank.", [
                    _m("Leading Across Boundaries", "Align initiatives directly to teammates' existing priorities cleanly.", [
                        ("Reciprocity, clarity & social proof", "Making saying 'yes' safe, clear, and mutually rewarding", 35),
                        ("Inspiring clear action", "Ending every story with one specific doable step today", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 84. Critical Thinking & Structured Problem Solving
        make_roadmap(
            skill_id="critical_thinking",
            title="Critical Thinking & Structured Problem Solving",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["critical thinking", "problem solving", "first principles"],
            summary="Reason cleanly from first principles, dismantle cognitive biases, verify evidence quality, and solve root causes.",
            phases_spec=[
                _p("Phase 1: First-Principles & Problem Definition", "Stop solving symptoms and frame the exact underlying root question cleanly.", [
                    _m("Reframing & 5-Whys Root Cause", "Write crisp one-sentence problem statements testing whether assumptions hold.", [
                        ("First-principles decomposition", "Separating physical/logical truths from inherited 'we always did it this way'", 40),
                        ("Symptom vs root-cause diagnosis", "5-Whys chains and fishbone cause separation", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Evidence Quality & Cognitive Biases", "Spot confirmation bias, survivorship bias, Base Rate neglect, and correlation traps.", [
                    _m("Debiasing & Logical Fallacies", "Audit real news articles and workplace proposals for hidden statistical traps.", [
                        ("Survivorship & selection bias", "Asking 'What failed examples are missing from this dataset?'", 45),
                        ("Correlation, causation & base rates", "Confounding variables, Simpson's paradox, Bayes intuition", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Mental Models & Probabilistic Thinking", "Evaluate decisions using expected value, second-order effects, and inversion.", [
                    _m("Inversion, Second-Order & Expected Value", "Use pre-mortems ('Assume this failed 6 months from now — why?') before major bets.", [
                        ("Inversion & pre-mortem analysis", "Finding fatal failure modes before committing time/capital", 40),
                        ("Type 1 vs Type 2 decisions", "Moving fast on reversible bets; slowing down on irreversible ones", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Synthesis & Disagreement Hygiene", "Update beliefs rapidly when new evidence contradicts prior plans.", [
                    _m("Intellectual Honesty & Argument Mapping", "Practice changing your mind publicly when data invalidates your hypothesis.", [
                        ("Steelmanning opposing views", "Representing counter-arguments at their strongest form", 35),
                        ("Kill-criteria discipline", "Setting measurable disprove conditions upfront", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 85. Emotional Intelligence (EQ)
        make_roadmap(
            skill_id="emotional_intelligence",
            title="Emotional Intelligence (EQ) & Self-Mastery",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["emotional intelligence", "eq", "self awareness"],
            summary="Master emotional regulation under stress, read interpersonal dynamics accurately, and build resilient empathy.",
            phases_spec=[
                _p("Phase 1: Self-Awareness & Trigger Mapping", "Catch automatic anger, defensiveness, or imposter spirals in real time.", [
                    _m("Trigger Journaling & Naming", "Keep a 2-week trigger log spotting physical stress cues before reacting.", [
                        ("Affect labeling & physiological cues", "Recognizing adrenaline/defensiveness spikes before typing replies", 40),
                        ("Personal values & ego separation", "Receiving code/work critique without conflating self-worth", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Self-Regulation & Stress Composure", "Create a calm pause between stimulus and response in high-stakes rooms.", [
                    _m("Pause Techniques & Cognitive Reframing", "Adopt 24-hour draft rules on frustrated emails and physiological resets.", [
                        ("Box breathing & response delay", "Interrupting fight-or-flight hijack under urgent pressure", 35),
                        ("Control vs concern circles", "Redirecting wasted worry strictly onto actionable levers", 40),
                    ], hours=7),
                ]),
                _p("Phase 3: Cognitive & Affective Empathy", "Understand another person's pressures deeply without absorbing burnout.", [
                    _m("Perspective-Taking & Boundaries", "Separate healthy empathy from rescuing others' responsibilities.", [
                        ("Reading unspoken room cues", "Noticing quiet withdrawal, defensive tone shifts, overwhelmed peers", 40),
                        ("Compassionate boundary setting", "Saying no clearly and warmly without guilt or resentment", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Social Fluency & Psychological Safety", "Repair misunderstandings quickly and inspire calm confidence across teams.", [
                    _m("Rupture Repair & Steady Leadership", "Practice genuine non-defensive apologies owning your share cleanly.", [
                        ("Ownership & fast repair", "Acknowledging impact cleanly to rebuild strained work trust", 35),
                        ("Calming anxious teams", "Modeling grounded optimism grounded in concrete plans", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 86. Time Management & Deep Work
        make_roadmap(
            skill_id="time_management_deep_work",
            title="Time Management, Focus & Deep Work",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["time management", "deep work", "productivity"],
            summary="Protect uninterrupted deep-work blocks, prioritize high-leverage goals ruthlessly, and sustain energy cleanly.",
            phases_spec=[
                _p("Phase 1: Attention Audits & Leverage Prioritization", "Audit where hours actually go and apply the 80/20 Eisenhower leverage filter.", [
                    _m("Time Audit & Important-Not-Urgent Focus", "Log 5 days honestly to spot context-switching and reactive busywork.", [
                        ("Cost of context switching", "Why checking chat every 6 minutes destroys cognitive depth", 35),
                        ("Quadrant 2 leverage prioritization", "Saying no/deferring low-value urgent noise for high-impact skills", 40),
                    ], hours=7),
                ]),
                _p("Phase 2: Time Blocking & Deep Work Rituals", "Schedule daily 90-minute distraction-free execution blocks before checking feeds.", [
                    _m("Cal Newport Deep Work Scheduling", "Design repeatable start/shutdown rituals shutting notifications completely.", [
                        ("90-minute focus blocks", "Phone in another room, single-tab focus, clear milestone target per block", 40),
                        ("Time blocking & buffer sizing", "Building realistic 20% slack so surprises don't wreck the whole week", 35),
                    ], hours=8),
                ]),
                _p("Phase 3: Trusted Capture Systems & Task Hygiene", "Keep zero tasks in fragile working memory via lightweight GTD capture and weekly reviews.", [
                    _m("Capture, Weekly Reviews & Shutdown", "Run a 20-minute Friday review resetting calendars and top-3 priorities cleanly.", [
                        ("Inbox zero vs work clarity", "Separating raw capture from scheduled next physical actions", 35),
                        ("Daily shutdown ritual", "Writing tomorrow's first concrete task before stopping work", 35),
                    ], hours=7),
                ]),
                _p("Phase 4: Sustainable Energy & Anti-Burnout", "Protect sleep, recovery, and chronic consistency over heroic short-term sprints.", [
                    _m("Energy Rhythms & Habit Consistency", "Match hardest analytical work to your biological peak focus window.", [
                        ("Ultradian energy management", "Guarding sleep and real breaks so deep focus never collapses", 35),
                        ("Minimum viable daily habits", "Never missing twice — scaling down to 20-min versions on busy days", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 87. Active Listening & Interpersonal Communication
        make_roadmap(
            skill_id="active_listening",
            title="Active Listening & Interpersonal Communication",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["active listening", "interpersonal skills", "relationship building"],
            summary="Listen deeply past surface words, build rapid rapport across personalities, and handle delicate conversations warmly.",
            phases_spec=[
                _p("Phase 1: Eliminating Listening Barriers", "Stop formulating rebuttals while the other person is still speaking.", [
                    _m("Presence & Silence Discipline", "Practice holding 2 full seconds of quiet attention after someone finishes talking.", [
                        ("Listening to understand vs reply", "Catching assumptions, interrupting habits, and device distractions", 35),
                        ("Non-verbal attentiveness", "Calm nodding, open posture, natural eye engagement", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Paraphrasing & Clarifying Questions", "Make people feel genuinely understood before sharing your perspective.", [
                    _m("Steelmanning & Summary Checks", "Use 'Let me make sure I got that right...' accurately before pivoting.", [
                        ("Reflective paraphrasing", "Reflecting both facts and unspoken concerns accurately", 40),
                        ("Open-ended curiosity prompts", "Moving conversations deeper with 'What...' and 'Tell me more about...'", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Adapting to Communication Styles", "Adjust detail level and pacing cleanly across analytical, direct, and expressive peers.", [
                    _m("Cross-Style & Cultural Fluency", "Match concise exec summaries for fast drivers vs rich detail for analysts.", [
                        ("Recognizing communication preferences", "Adapting pace, directness, and context cleanly across cultures", 40),
                        ("Inclusive meeting facilitation", "Inviting quiet high-signal contributors cleanly without forcing awkwardness", 35),
                    ], hours=7),
                ]),
                _p("Phase 4: Trust Capital & Everyday Warmth", "Turn routine daily interactions into lasting professional goodwill.", [
                    _m("Remembering Context & Follow-Through", "Do exactly what you casually promised — small reliability builds deep trust.", [
                        ("Specific sincere appreciation", "Praising exact behaviors instead of generic praise", 35),
                        ("Graceful disagreement", "Challenging ideas firmly while affirming respect for the person", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 88. Cross-Functional Stakeholder Management
        make_roadmap(
            skill_id="stakeholder_management",
            title="Cross-Functional Stakeholder Management",
            category="Communication & Soft Skills",
            domain_key="management",
            aliases=["stakeholder management", "cross functional leadership"],
            summary="Align competing engineering, sales, legal, and executive priorities smoothly without endless meeting churn.",
            phases_spec=[
                _p("Phase 1: Stakeholder Power, Incentives & Mapping", "Understand every team's KPIs, constraints, and quiet fears before proposing changes.", [
                    _m("Incentive & Power-Interest Grids", "Map Legal, Sales, Ops, and Finance incentives clearly on big projects.", [
                        ("Seeing through their KPIs", "Why Sales optimizes speed while Security/Legal optimizes downside protection", 40),
                        ("No-surprise communication rhythm", "Proactive async updates tailored to high-power sponsors", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Pre-Wiring & Decision Governance", "Resolve thorny objections 1-on-1 before group review meetings turn theatrical.", [
                    _m("RAPID/DACI & Pre-Meeting Alignment", "Explicitly name ONE Decider on every cross-team decision so nothing stalls.", [
                        ("DACI/RAPID clarity", "Driver, Approver, Contributors, Informed — eliminating endless committee loops", 40),
                        ("Shuttle diplomacy & pre-wiring", "Building consensus offline so group meetings ratify smoothly", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Saying No & Managing Scope Pressure", "Protect team focus gracefully by showing explicit trade-offs ('Yes to X means pausing Y').", [
                    _m("Trade-off Framing Under Pressure", "Never give silent yeses that cause missed deadlines later.", [
                        ("Scope-Time-Quality trade-off tables", "Letting sponsors choose priorities explicitly rather than burning out devs", 40),
                        ("De-escalating urgent exec drops", "Triaging true emergencies vs reactive shiny ideas", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Shared Credit & Durable Alliances", "Share wins loudly across partner teams and own misses transparently yourself.", [
                    _m("Building Long-Term Trust Capital", "Deliver cross-team promises cleanly and celebrate supporting teams publicly.", [
                        ("Shared win attribution", "Crediting legal/QA/support partners visibly in launch notes", 35),
                        ("Retrospective alliance tuning", "Improving cross-team handoffs calmly after every launch", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 89. Career Strategy & Interview Preparation
        make_roadmap(
            skill_id="interview_career_strategy",
            title="Career Strategy & Technical/Behavioral Interview Prep",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["interview preparation", "career strategy", "job search"],
            summary="Target high-upside roles strategically, prove skills via concrete portfolios, and ace behavioral + technical rounds.",
            phases_spec=[
                _p("Phase 1: Market Positioning & Resume Engineering", "Replace vague job duties with high-impact quantified XYZ achievements.", [
                    _m("ATS-Clean Resumes & Portfolio Proof", "Rewrite every bullet as: Accomplished [X] measured by [Y] by doing [Z].", [
                        ("Google XYZ bullet formula", "Quantified impact, specific stack/scope, zero fluffy adjectives", 40),
                        ("Live GitHub/case-study proof", "Clean READMEs, architecture diagrams, demo screenshots proving ownership", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Targeted Outreach & Referrals", "Bypass black-hole job portals via warm referrals, alumni notes, and proof-of-work.", [
                    _m("Warm Networking & Hiring Manager Notes", "Send concise value-first outreach referencing genuine company challenges.", [
                        ("High-signal referral requests", "Making it effortless for employees to refer you with a 3-line summary", 35),
                        ("Strategic role targeting", "Focusing deeply on 15 great-fit companies over 200 blind clicks", 35),
                    ], hours=7),
                ]),
                _p("Phase 3: Behavioral STAR & Role-Specific Mastery", "Prepare 8 sharp STAR stories adaptable across conflict, failure, ownership, and impact prompts.", [
                    _m("STAR Stories & Live Problem Solving", "Practice thinking out loud cleanly during mock technical/case interviews.", [
                        ("STAR + Lesson reflection", "Situation, Task, Action (your 'I', not 'we'), Results, What changed", 45),
                        ("Thinking out loud & clarifying", "Restating edge cases, discussing trade-offs before jumping to code", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Evaluating Offers & Smart Negotiation", "Benchmark total compensation, learning slope, manager quality, and negotiate gracefully.", [
                    _m("Role Diligence & Compensation Negotiation", "Ask sharp reverse-interview questions spotting toxic teams early.", [
                        ("Reverse-interview diagnostics", "Probing engineering culture, autonomy, promotion criteria, runway", 35),
                        ("Principled offer negotiation", "Expressing enthusiasm first while negotiating base/sign-on with data", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 90. Freelancing & Client Acquisition
        make_roadmap(
            skill_id="freelancing_client_acquisition",
            title="Freelancing & High-Trust Client Acquisition",
            category="Communication & Soft Skills",
            domain_key="sales",
            aliases=["freelancer", "upwork", "consulting client acquisition"],
            summary="Position specialized services, win high-rate clients via tailored proposals, protect scope, and drive referrals.",
            phases_spec=[
                _p("Phase 1: Specialized Positioning & Productized Offers", "Stop competing as a cheap generalist — solve specific high-value client outcomes.", [
                    _m("Niche Offer & Portfolio Positioning", "Package clear fixed-scope audits or sprint deliverables buyers immediately grasp.", [
                        ("Outcome positioning vs hourly labor", "Framing technical skills as revenue/speed/reliability wins for buyers", 40),
                        ("Case-study portfolio assets", "Before/after live results, client testimonials, concise 2-min Loom demos", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Tailored Proposals & Discovery", "Win Upwork/direct leads in the first 2 sentences by diagnosing the client's exact problem.", [
                    _m("High-Conversion Proposals & Discovery", "Replace copy-paste bio templates with 1 customized observation + 2 smart questions.", [
                        ("Winning hook proposals", "Leading with their goal, sharing 1 relevant sample, clear next call", 40),
                        ("Discovery pricing anchors", "Value pricing milestones vs lowball hourly race-to-the-bottom", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Contracts, Milestones & Scope Protection", "Eliminate unpaid work and endless revisions with crisp SOWs and deposits.", [
                    _m("SOW Hygiene & Weekly Client Updates", "Send Friday progress Looms proactively so clients feel total confidence.", [
                        ("Deposits, milestones & IP clauses", "40-50% upfront deposit, clear deliverable limits, revision caps", 40),
                        ("Handling scope creep warmly", "'Happy to add feature X — here's a quick add-on quote & timeline impact'", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Retainers & Referral Flywheels", "Convert finished projects into predictable monthly retainers and warm referrals.", [
                    _m("Retainer Packaging & Testimonials", "Ask for specific referrals/reviews right at peak client delight after launch.", [
                        ("Ongoing optimization retainers", "Maintenance, CRO/feature sprints providing recurring baseline income", 35),
                        ("Repeatable referral asks", "Clean offboarding checklists leaving documentation clients rave about", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 91. Research Synthesis & Decision Making
        make_roadmap(
            skill_id="research_decision_making",
            title="Research Synthesis & High-Stakes Decision Making",
            category="Communication & Soft Skills",
            domain_key="communication",
            aliases=["research synthesis", "decision science", "market intelligence"],
            summary="Synthesize noisy primary/secondary sources rigorously, triangulate conflicting data, and write clear decision docs.",
            phases_spec=[
                _p("Phase 1: Question Scoping & Source Triangulation", "Avoid Google-first confirmation bias by verifying claims across primary sources.", [
                    _m("Primary Sources & Evidence Tiers", "Cross-check official docs, raw filings, and direct users against secondary blogs.", [
                        ("Hierarchy of evidence", "Primary behavioral data & primary docs vs opinion summaries", 40),
                        ("Search operators & literature mapping", "Structured research logs recording URL, date, sample size, and bias", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Qualitative & Quantitative Synthesis", "Cluster patterns using affinity mapping and separate strong signals from loud outliers.", [
                    _m("Affinity Coding & Triangulation", "Synthesize 15+ docs or transcripts into 4-5 weighted core themes.", [
                        ("Cross-referencing quant + qual", "Explaining the 'why' behind dashboard spikes with user interviews", 40),
                        ("Avoiding outlier overfitting", "Weighting insight frequency and buyer severity cleanly", 35),
                    ], hours=8),
                ]),
                _p("Phase 3: Multi-Criteria Decision Analysis", "Compare complex options objectively using weighted criteria and sensitivity checks.", [
                    _m("Weighted Decision Matrices & Bets", "Expose hidden assumptions cleanly so groups debate facts instead of politics.", [
                        ("Weighted scoring & must-have gates", "Eliminating disqualifiers cleanly before comparing scores", 40),
                        ("Decision logs & assumption tracking", "Recording predicted vs actual outcomes to calibrate judgment over time", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Decision Memos & Honest Uncertainty", "Communicate confidence bands clearly without false precision or paralysis.", [
                    _m("Confidence Intervals & Actionable Recs", "End research reports cleanly with clear recommendations and known unknowns.", [
                        ("Traffic-light confidence tags", "High/medium/low evidence backing so leaders weigh risks accurately", 35),
                        ("Bias-against-inaction thresholds", "Deciding cleanly at 70% information instead of waiting forever", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 92. Coaching, Mentoring & Feedback Delivery
        make_roadmap(
            skill_id="coaching_mentoring",
            title="Coaching, Mentoring & Feedback Delivery",
            category="Communication & Soft Skills",
            domain_key="management",
            aliases=["mentoring", "executive coaching", "feedback skills"],
            summary="Accelerate junior growth via Socratic questioning, clean SBI feedback, pairing practices, and autonomy building.",
            phases_spec=[
                _p("Phase 1: Coaching vs Mentoring vs Managing", "Know when to share direct answers vs guide discovery cleanly.", [
                    _m("Socratic Guidance & Deep Listening", "Resist grabbing the keyboard — ask diagnostic questions helping learners reason.", [
                        ("Asking before telling", "'What have you ruled out so far?' vs jumping straight to the fix", 35),
                        ("Diagnosing skill vs clarity gaps", "Checking whether someone lacks knowledge, confidence, or instructions", 40),
                    ], hours=7),
                ]),
                _p("Phase 2: Timely Candor & SBI Feedback", "Deliver tough growth feedback kindly, specifically, and right away.", [
                    _m("Situation-Behavior-Impact & Radical Candor", "Practice caring personally while challenging directly without sugarcoating.", [
                        ("SBI observation clarity", "Objective observed action + concrete team/user impact + clear expectation", 40),
                        ("Receiving feedback gracefully", "Thanking first, probing examples, separating intent from impact", 35),
                    ], hours=8),
                ]),
                _p("Phase 3: Hands-On Pairing & Code/Work Reviews", "Teach mental models cleanly during PR reviews and shadow sessions.", [
                    _m("Educational Code & Work Reviews", "Explain the 'why' behind principles once and automate style nits via linters.", [
                        ("Prefixing review comments", "Labeling [Blocking bug] vs [Suggestion] vs [Nit] clearly", 35),
                        ("Progressive autonomy scaffolding", "I do -> We do -> You do with guardrails -> Autonomous review", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Sponsorship & Long-Term Trajectory", "Advocate for high-potential mentees behind closed doors cleanly.", [
                    _m("Stretch Assignments & Sponsorship", "Recommend mentees onto visible projects matching their next career bar.", [
                        ("Designing safe stretch challenges", "Calibrating ambiguity slightly above current comfort zone", 35),
                        ("Reflective growth check-ins", "Quarterly skill audits tracking visible independence gains", 30),
                    ], hours=7),
                ]),
            ],
        ),
        # 93. UX Design & User Research
        make_roadmap(
            skill_id="ux_design_research",
            title="UX Design & User Research",
            category="Design & Creative",
            domain_key="design",
            aliases=["ux designer", "ux researcher", "usability testing"],
            summary="Uncover real mental models, design intuitive information architecture, run usability tests, and meet WCAG accessibility.",
            phases_spec=[
                _p("Phase 1: Human-Centered Discovery & Research", "Observe real users struggling cleanly instead of guessing inside conference rooms.", [
                    _m("Contextual Inquiry & Usability Testing", "Run 5 think-aloud moderated usability tests on prototypes before writing code.", [
                        ("Nielsen 10 usability heuristics", "Visibility of system status, error prevention, recognition over recall", 40),
                        ("Task-based usability scripts", "Avoiding leading hints while watching users attempt realistic tasks", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Information Architecture & User Flows", "Organize navigation, edge cases, empty states, and frictionless multi-step forms.", [
                    _m("IA, Card Sorting & Happy/Sad Flows", "Map complete system flows including loading, empty, error, and permission states.", [
                        ("Card sorting & tree testing", "Matching navigation labels strictly to user mental models", 40),
                        ("Mapping edge & error states", "Zero-data empty screens, inline validation, undo recovery", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Wireframing & Rapid Prototyping", "Iterate low-fidelity paper/wireframe concepts rapidly before investing in pixels.", [
                    _m("Low-Fi Flows to Interactive Prototypes", "Compare 3 divergent layout concepts before polishing a single visual screen.", [
                        ("Concept divergence & critique", "Exploring drastically different task structures rapidly", 40),
                        ("Clickable Figma prototypes", "Validating task completion rate quickly with target users", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Accessibility (WCAG) & UX Impact", "Ensure every flow works smoothly via keyboard, screen readers, and color contrast.", [
                    _m("WCAG AA/AAA & Impact Metrics", "Audit contrast ratios, focus rings, and task-success rate improvements.", [
                        ("Keyboard & screen-reader parity", "Logical tab order, >=4.5:1 text contrast, non-color-only errors", 40),
                        ("Portfolio UX case studies", "Documenting problem -> failed first idea -> research pivot -> outcome", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 94. UI Design & Figma Design Systems
        make_roadmap(
            skill_id="ui_figma_systems",
            title="UI Design & Figma Design Systems",
            category="Design & Creative",
            domain_key="design",
            aliases=["ui designer", "figma", "design systems"],
            summary="Craft crisp typography, spacing grids, responsive Figma Auto Layout components, design tokens, and dev handoff.",
            phases_spec=[
                _p("Phase 1: Visual Hierarchy, Typography & Color", "Guide eye attention effortlessly using scale, contrast, alignment, and whitespace.", [
                    _m("Grid Systems, Type Scales & Contrast", "Rebuild 3 respected app screens pixel-for-pixel in Figma to train spatial eye.", [
                        ("8pt spatial grids & whitespace", "Intentional padding/margin hierarchy grouping related controls cleanly", 45),
                        ("Typography scales & semantic color", "Line height, font weights, accessible neutral/surface/accent palettes", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Figma Mastery & Auto Layout", "Build responsive, fluid frames mimicking real CSS Flexbox behavior cleanly.", [
                    _m("Auto Layout, Constraints & Variants", "Construct components adapting seamlessly across mobile, tablet, and desktop widths.", [
                        ("Nested Auto Layout & hug/fill", "Responsive cards, navbars, tables behaving like production CSS", 45),
                        ("Component properties & variants", "Hover/focus/disabled/loading states cleanly structured in one system", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Design Tokens & Scalable Design Systems", "Manage colors, spacing, and typography cleanly across light/dark modes via Variables.", [
                    _m("Figma Variables & Token Naming", "Define primitive -> semantic -> component tokens syncing cleanly to CSS.", [
                        ("Semantic design tokens", "surface-primary, text-muted, border-focus instead of hardcoded hex codes", 45),
                        ("Light/dark mode & density themes", "Switching entire UI themes automatically via Variable modes", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Dev Mode Handoff & Polish", "Deliver crystal-clear responsive specs, redlines, and SVG/asset hygiene engineers love.", [
                    _m("Figma Dev Mode & Design QA", "Review live staging builds side-by-side catching spacing, font, and state drift.", [
                        ("Clean Dev Mode specs & assets", "Named semantic layers, exported SVG viewBoxes, responsive state matrices", 40),
                        ("Interactive micro-interactions", "Smart Animate easing curves matching realistic UI motion", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 95. End-to-End Product Design
        make_roadmap(
            skill_id="product_designer",
            title="End-to-End Product Designer",
            category="Design & Creative",
            domain_key="design",
            aliases=["product designer", "ui ux designer", "saas designer"],
            summary="Own the entire loop from business KPIs and user discovery to sleek Figma systems, shippable flows, and A/B impact.",
            phases_spec=[
                _p("Phase 1: Product Thinking & Strategy", "Tie design investments directly to retention, activation, and customer clarity.", [
                    _m("Business Metrics & User Journeys", "Diagnose onboarding friction alongside PM/engineering constraints early.", [
                        ("Designing for business + user overlap", "Balancing acquisition clarity, activation speed, and long-term trust", 40),
                        ("Service & end-to-end journey maps", "Aligning notifications, emails, mobile, and web touchpoints cohesively", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Interaction Architecture & Rapid Prototyping", "Validate complex SaaS workflows rapidly using interactive Figma components.", [
                    _m("Complex SaaS Flows & States", "Design data tables, filters, bulk actions, onboarding, and billing flows.", [
                        ("Enterprise data density & clarity", "Progressive disclosure keeping power tools clean for beginners", 45),
                        ("Prototyping realistic user states", "Testing messy real strings (long names, empty charts) rather than Lorem Ipsum", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Visual Craft & System Governance", "Contribute reusable patterns seamlessly back into shared UI component libraries.", [
                    _m("UI Polish & Component Systems", "Ensure accessibility, typography restraint, and dark/light visual harmony.", [
                        ("Cohesive tokens & typography", "Maintaining sharp hierarchy across dashboards, forms, and drawers", 45),
                        ("Engineering feasibility trade-offs", "Partnering pragmatically with developers to ship high-value V1s fast", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Post-Launch Analytics & Case Studies", "Track real feature adoption post-ship and present persuasive product design portfolios.", [
                    _m("Measuring Shipped Impact", "Iterate based on Mixpanel/PostHog drop-offs and customer support tickets.", [
                        ("Validating post-release metrics", "Comparing intended UX goals against real funnel conversion", 35),
                        ("Story-driven design portfolios", "Explaining trade-offs, discarded explorations, and measurable outcomes", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 96. Graphic Design & Visual Identity
        make_roadmap(
            skill_id="graphic_designer",
            title="Graphic Design & Visual Identity",
            category="Design & Creative",
            domain_key="design",
            aliases=["graphic designer", "brand identity", "visual designer"],
            summary="Master composition, typography pairing, vector logo craft, color theory, print/digital specs, and brand books.",
            phases_spec=[
                _p("Phase 1: Design Elements & Composition", "Control visual balance, contrast, alignment, proximity, and focal points instinctively.", [
                    _m("Layout Grids, Balance & Visual Rhythm", "Design 10 editorial posters practicing strict typographic hierarchy without illustrations.", [
                        ("Swiss grid & negative space", "Asymmetric tension, margin breathing room, focal anchor clarity", 40),
                        ("Color harmony & psychology", "60-30-10 color balance, CMYK print vs sRGB web gamut discipline", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Typography & Vector Logo Craft", "Pair expressive display fonts cleanly with readable body type and craft scalable marks.", [
                    _m("Type Pairing & Vector Pen Mastery", "Refine logos at 16px favicon scale and monochrome black/white before adding color.", [
                        ("Kerning, leading & font pairing", "Contrast without clashing — serif + sans pairing harmony", 40),
                        ("Vector Bezier precision", "Clean anchor points, optical alignment vs math center, scalable SVG marks", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Brand Identity Systems & Collateral", "Translate logos into full cohesive systems covering social, packaging, decks, and signage.", [
                    _m("Visual Systems & Brand Guidelines", "Deliver cohesive 15-page brand books with spacing clearspace rules and templates.", [
                        ("Cohesive campaign templates", "Ad creatives, pitch decks, social carousels sharing unmistakable DNA", 40),
                        ("Print bleed, DPI & prepress", "300 DPI raster prep, bleed/crop marks, packaging dielines", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Client Critique & Portfolio Packaging", "Present design rationale strategically tied to client audience rather than personal taste.", [
                    _m("Presenting Mockups & Mock Revisions", "Present 2 distinct strategic directions with contextual real-world mockups.", [
                        ("Strategic client presentation", "Framing every visual choice around brand positioning and legibility", 35),
                        ("Curating tight case portfolios", "Showing process sketches + applied brand environments cleanly", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 97. Video Editing & Post-Production
        make_roadmap(
            skill_id="video_editor",
            title="Video Editing & Post-Production",
            category="Design & Creative",
            domain_key="design",
            aliases=["video editor", "premiere pro", "davinci resolve", "youtube editor"],
            summary="Master narrative pacing, J/L audio cuts, sound mixing, DaVinci color grading, and high-retention editing.",
            phases_spec=[
                _p("Phase 1: Story Pacing, Cuts & Media Organization", "Assemble tight story edits matching rhythm, reaction, and zero dead air.", [
                    _m("A-Roll Assembly, J/L Cuts & Rhythm", "Practice cutting 10-minute talking footage down to crisp 3-minute story arcs.", [
                        ("Proxy workflows & bin hygiene", "Clean project folders, proxy transcoding keeping timelines buttery fast", 35),
                        ("J-cuts, L-cuts & pacing", "Cutting on motion, deleting verbal bloat cleanly without jarring jumps", 45),
                    ], hours=8),
                ]),
                _p("Phase 2: Sound Design & Dialogue Mixing", "Make viewers forgive average camera quality with crisp, balanced broadcast audio.", [
                    _m("Dialogue EQ, Compression & SFX Layers", "Mix dialogue cleanly around -14 LUFS with subtle room tone, ducking, and risers.", [
                        ("Dialogue clarity & noise cleanup", "High-pass filters, vocal EQ, compression, consistent -14/-16 LUFS", 45),
                        ("Music ducking & subtle SFX", "Whooshes/ambience supporting transitions cleanly without distracting", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Color Correction & DaVinci Grading", "Match multi-camera shots smoothly and read scopes instead of guessing on laptops.", [
                    _m("Waveform/Vectorscope & Look Dev", "Balance skin tones accurately along the skin-tone vectorscope line.", [
                        ("Exposure, white balance & shot matching", "Log-to-Rec709 transforms, scopes/parade reading, natural contrast", 45),
                        ("Secondary skin protection & looks", "Power windows guiding attention softly without cheesy teal-orange crush", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Retention Hooks, Graphics & Delivery", "Integrate clean lower-thirds, vertical repurposing, and crisp bitrate exports.", [
                    _m("Retention Editing & Codec Mastering", "Optimize opening 15-second payoff hooks and clean H.264/H.265/ProRes masters.", [
                        ("Visual B-roll & dynamic captions", "Clean readable subtitles, B-roll illustrating spoken concepts immediately", 40),
                        ("Aspect-ratio & export specs", "16:9 YouTube vs 9:16 Reels safe zones, color-accurate exports", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 98. Motion Graphics & Visual Storytelling
        make_roadmap(
            skill_id="motion_graphics",
            title="Motion Graphics & Visual Storytelling",
            category="Design & Creative",
            domain_key="design",
            aliases=["motion graphics", "after effects", "animator"],
            summary="Bring brands and complex product concepts to life with Disney-grade easing, kinetic type, and clean compositing.",
            phases_spec=[
                _p("Phase 1: Principles of Motion & Graph Editor", "Eliminate stiff linear keyframes using deliberate anticipation, overshoot, and easing.", [
                    _m("Disney Principles & Speed/Value Graphs", "Animate 5 simple geometric transitions focusing purely on weight and timing.", [
                        ("Spacing, squash/stretch & follow-through", "Why easing curves define professional vs amateur motion immediately", 45),
                        ("Graph Editor curve shaping", "Snappy ease-in-out timing, overlapping action, motion blur restraint", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Kinetic Typography & Vector Explainers", "Animate crisp titles, UI explainers, morphing icons, and Lottie/Rive web animations.", [
                    _m("Kinetic Type, Masks & Shape Layers", "Build a 30-second UI product launch teaser using clean vector keyframes.", [
                        ("Text animators & track mattes", "Readable title pacing, smooth mask reveals, kinetic emphasis", 45),
                        ("Vector morphs & trim paths", "Continuous camera transitions guiding eyes smoothly between scenes", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Compositing, Expressions & Cameras", "Automate repetitive rigs cleanly with expressions and clean 2.5D camera parallax.", [
                    _m("Null Rigs, Expressions & 2.5D Space", "Use loopOut, wiggle, and slider controls to make reusable MOGRT templates.", [
                        ("Parenting & null camera rigs", "Smooth 3D layer parallax without nauseating camera spins", 40),
                        ("Practical After Effects expressions", "Slider-driven dynamic charts, responsive text boxes, clean MOGRTs", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Interactive UI Motion & Delivery", "Export lightweight Lottie/Rive JSON animations alongside broadcast video deliverables.", [
                    _m("Lottie/Rive Web Exports & Render Ops", "Keep file weights tiny (<50KB) for web/mobile apps while shipping crisp ProRes reels.", [
                        ("Interactive Rive/Lottie pipelines", "State-machine micro-animations for web and mobile UIs", 40),
                        ("Audio sync & showreel curation", "Cutting 45-second punchy demo reels with only top work", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 99. No-Code & Workflow Automation
        make_roadmap(
            skill_id="nocode_automation",
            title="No-Code App Building & Workflow Automation",
            category="Productivity & Automation",
            domain_key="communication",
            aliases=["nocode", "n8n", "zapier", "make.com", "workflow automation"],
            summary="Automate multi-app business operations reliably using webhooks, JSON parsing, error retries, and internal no-code UIs.",
            phases_spec=[
                _p("Phase 1: Data Models, APIs & Webhook Triggers", "Understand REST payloads, JSON arrays, auth headers, and webhook triggers cleanly.", [
                    _m("Webhooks, JSON & REST Basics", "Inspect live webhook payloads in Postman/webhook testers before building flows.", [
                        ("Instant webhooks vs scheduled polls", "Reducing wasted operations and latency via event triggers", 40),
                        ("JSON objects, arrays & filters", "Mapping nested fields, handling nulls, conditional branching", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Multi-Step Orchestration (n8n/Make/Zapier)", "Build resilient sync pipelines connecting forms, CRM, Slack, billing, and spreadsheets.", [
                    _m("n8n / Make Routing & Loops", "Handle array iteration, pagination, and deduplication without duplicate charges.", [
                        ("Iterators, aggregators & routers", "Processing batch rows cleanly without rate-limit bans", 45),
                        ("Idempotency & dedup keys", "Upserting records by external ID so retries never duplicate rows", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Internal Tools & Databases (Airtable/Retool/Bubble)", "Build clean internal ops portals backed by relational tables and role permissions.", [
                    _m("Relational Tables & Internal Portals", "Design linked CRM/inventory Airtable bases and Retool/Softr dashboards cleanly.", [
                        ("Clean relational schemas", "Avoiding mega-spreadsheets via linked tables, views, and rollups", 40),
                        ("Role-gated portals & approvals", "Client/staff access permissions, clean form validation", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Error Handling, Security & Documentation", "Monitor silent workflow failures with automated Slack/email alerts and fallback queues.", [
                    _m("Retry Alerts & Documentation", "Add error-catcher branches logging broken payloads for zero silent data loss.", [
                        ("Dead-letter error workflows", "Exponential backoff on 429/5xx API hiccups + alert notifications", 40),
                        ("Credential rotation & docs", "Scoped API keys, plain-English workflow maps for non-tech teams", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 100. AI Productivity & Knowledge Systems
        make_roadmap(
            skill_id="ai_productivity_workflows",
            title="AI Productivity & Knowledge Workflows",
            category="Productivity & Automation",
            domain_key="ai_ml",
            aliases=["ai productivity", "ai workflows", "knowledge management"],
            summary="Multiply research, writing, coding review, and personal knowledge synthesis speed safely using AI verification habits.",
            phases_spec=[
                _p("Phase 1: High-Signal Context & Workflow Design", "Stop using vague one-shot chat prompts — feed rich domain context and explicit roles.", [
                    _m("Reusable Prompt Templates & Context Packs", "Build personal prompt libraries for code review, research synthesis, and drafting.", [
                        ("Context-rich briefing", "Supplying audience, constraints, anti-examples, and output formats upfront", 35),
                        ("Iterative critique loops", "Asking AI to critique drafts from a skeptical persona before finalizing", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Verification & Zero-Hallucination Discipline", "Catch subtle fabricated citations, math slips, and insecure code before shipping.", [
                    _m("Verification & Fact-Checking Habits", "Never paste unverified URLs, statistics, or legal/financial claims blindly.", [
                        ("Citation & code verification", "Testing snippets, verifying source URLs directly, spotting confident errors", 40),
                        ("Data privacy & PII hygiene", "Redacting secrets/client PII before touching external AI tools", 35),
                    ], hours=8),
                ]),
                _p("Phase 3: Personal Knowledge Bases & Retrieval", "Turn scattered notes, PDFs, and meetings into searchable evergreen insight libraries.", [
                    _m("Evergreen Notes & RAG Retrieval", "Structure Markdown/Notion/Obsidian notes with atomic summaries and backlinks.", [
                        ("Progressive summarization", "Capturing concise actionable takeaways over hoarding unread links", 35),
                        ("AI-assisted literature synthesis", "Comparing arguments cleanly across 5+ papers/docs with page citations", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Custom GPTs, Agents & Time ROI", "Measure actual hours saved weekly while sharpening core human judgment rather than atrophying skills.", [
                    _m("Workflow Audits & Skill Preservation", "Automate tedious formatting/boilerplate while keeping critical thinking sharp.", [
                        ("High-ROI automation candidates", "Meeting action extraction, test scaffolding, data cleanup scripts", 35),
                        ("Avoiding cognitive offloading", "Writing first outlines and debugging tough logic personally", 35),
                    ], hours=7),
                ]),
            ],
        ),
    ]
