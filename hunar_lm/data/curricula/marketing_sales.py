"""World's Top 100 Skills (61-78): Marketing, Growth, E-Commerce, B2B Sales & CRM."""

from __future__ import annotations

from typing import Any

from ._builder import make_roadmap


def _p(title: str, objective: str, modules: list[dict[str, Any]]) -> dict[str, Any]:
    return {"title": title, "objective": objective, "modules": modules}


def _m(title: str, how_to_learn: str, topics: list[tuple[str, str, int]], hours: int = 8) -> dict[str, Any]:
    return {"title": title, "how_to_learn": how_to_learn, "topics": topics, "est_hours": hours}


def build_marketing_sales_roadmaps() -> list[dict[str, Any]]:
    return [
        # 61. Digital Marketing (Full-Funnel)
        make_roadmap(
            skill_id="digital_marketing",
            title="Digital Marketing (Full-Funnel Growth)",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["digital marketer", "growth marketing", "online marketing"],
            summary="Orchestrate ICP positioning, SEO, paid acquisition, lifecycle email, and GA4 attribution profitably.",
            phases_spec=[
                _p("Phase 1: Market Positioning & ICP Clarity", "Define exact buyer segments, pains, value propositions, and offer positioning.", [
                    _m("ICP Research & Value Messaging", "Interview customers and extract real phrases buyers use before running ads.", [
                        ("ICP & jobs-to-be-done messaging", "Pain triggers, category entry points, crisp USP hooks", 40),
                        ("Funnel & channel economics", "TOFU/MOFU/BOFU intent mapping, CAC vs LTV guardrails", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Organic Search & Content Distribution", "Build compounding inbound traffic via SEO search intent and high-signal content.", [
                    _m("SEO & Owned Content Loops", "Map keyword intent clusters to problem-led guides and comparison pages.", [
                        ("Search intent & content hubs", "Pillar-cluster architecture, on-page structure, internal linking", 45),
                        ("Lead magnets & landing pages", "Above-the-fold proof, high-converting opt-ins, friction removal", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Paid Ads & Lifecycle Retargeting", "Test creative angles across Meta/Google Ads and convert via segmented email flows.", [
                    _m("Paid Campaigns & Email Automation", "Launch small controlled ad tests and kill low-ROAS creatives rapidly.", [
                        ("Google Search vs Meta Social ads", "High-intent capture vs creative-led demand generation", 45),
                        ("Automated welcome & nurture flows", "Behavioral email triggers, onboarding sequences, cart recovery", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: GA4 Attribution & CRO Optimization", "Fix checkout/landing drop-offs and measure incremental lift accurately.", [
                    _m("GA4 Tracking, UTMs & Conversion Tests", "Enforce clean UTM taxonomy across every link before spending budget.", [
                        ("GA4 events & UTM hygiene", "Clean source/medium governance, server-side pixel events", 40),
                        ("Landing page CRO testing", "Headline/CTA experiments, social proof placement, speed audits", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 62. Search Engine Optimization (SEO)
        make_roadmap(
            skill_id="seo_specialist",
            title="Search Engine Optimization (SEO)",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["seo", "technical seo", "organic growth"],
            summary="Drive sustainable organic search revenue via technical crawlability, intent clustering, content quality, and links.",
            phases_spec=[
                _p("Phase 1: Search Mechanics & Technical SEO", "Ensure Googlebot crawls, renders, and indexes priority pages cleanly.", [
                    _m("Crawling, Indexing & Core Web Vitals", "Audit sitemaps, robots.txt, canonicals, and schema markup on a live site.", [
                        ("Crawl budget, robots & canonicals", "Preventing duplicate index bloat, status codes (301/404/410), sitemaps", 45),
                        ("Structured schema & Core Web Vitals", "JSON-LD Product/FAQ/Article schema, LCP/CLS speed wins", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Keyword Clustering & Search Intent", "Match informational, commercial, and transactional queries to exact page types.", [
                    _m("Intent Mapping & Topic Clusters", "Eliminate keyword cannibalization by mapping one primary intent per URL.", [
                        ("BOFU/MOFU/TOFU intent mapping", "Capturing high-converting comparison & alternatives searches first", 45),
                        ("SERP analysis & entity gaps", "Auditing top-10 ranking formats, searchers' unanswered questions", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: On-Page & Internal Link Architecture", "Structure headings, semantic entities, and internal PageRank distribution.", [
                    _m("On-Page Optimization & Content Refresh", "Update decaying articles with fresher examples and clearer structure.", [
                        ("Titles, H-tags & semantic UX", "Compelling CTR titles, answer-first summaries, descriptive anchors", 40),
                        ("Internal link graphs & pruning", "Fixing orphan pages, hub-spoke internal links, refreshing decaying URLs", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Digital PR, Authority & Measurement", "Earn genuine editorial links via original data studies and measure organic pipeline.", [
                    _m("Authority Building & Search Console", "Track Search Console impressions/CTR and organic assisted conversions.", [
                        ("Digital PR & linkable assets", "Original benchmarks, free calculators, journalist outreach (no spam links)", 45),
                        ("GSC forensics & reporting", "Regex query filters, tracking pipeline/revenue rather than vanity clicks", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 63. Performance Marketing (Google & Meta Ads)
        make_roadmap(
            skill_id="performance_marketing",
            title="Performance Marketing (Google & Meta Ads)",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["paid ads", "media buyer", "ppc specialist", "google ads", "meta ads"],
            summary="Manage profitable paid media campaigns using clean conversion tracking, creative testing, and incrementality.",
            phases_spec=[
                _p("Phase 1: Ad Economics & Conversion Tracking", "Measure MER, blended CAC, contribution margin, and accurate CAPI events.", [
                    _m("Unit Economics & Server-Side Tracking", "Calculate break-even ROAS per product margin before launching ads.", [
                        ("Target CPA, ROAS & MER", "Contribution margin after COGS/shipping vs misleading platform ROAS", 45),
                        ("Pixels, Conversions API & dedup", "Browser + server CAPI event deduplication, clean UTM naming", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Google Search & Shopping Intent Capture", "Structure tight search themes, negative keywords, and high-relevance landing pages.", [
                    _m("Search Architecture & Bid Strategies", "Eliminate wasted non-converting search terms weekly via n-gram audits.", [
                        ("Match types, negatives & ad extensions", "Exact/phrase hygiene, RSA pin testing, Merchant Center feed titles", 45),
                        ("Smart Bidding & value-based signals", "Feeding offline closed-won / margin values into tROAS bidding", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Meta Creative Strategy & Testing", "Treat video/UGC hooks as your primary targeting lever in modern Meta algorithms.", [
                    _m("Creative Angles, Hooks & Iteration", "Test 3-second thumbstop hooks weekly on consolidated Advantage+ campaigns.", [
                        ("3-second hooks & UGC formats", "Problem-agitate-solve scripts, founder stories, comparison graphics", 45),
                        ("Campaign consolidation & scaling", "Avoiding fragmented ad-set learning-phase resets during budget scales", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Incrementality & Post-Click CRO", "Verify true lift with geo/holdout tests and raise landing conversion rate.", [
                    _m("Lift Tests & Landing Page Alignment", "Align ad hook promise seamlessly with landing page hero section.", [
                        ("Holdout & geo-lift experiments", "Separating true incremental conversions from branded search cannibalization", 40),
                        ("Ad-to-landing message match", "Dedicated offer landers, mobile speed, frictionless forms", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 64. Content Marketing & Editorial Strategy
        make_roadmap(
            skill_id="content_marketing",
            title="Content Marketing & Editorial Strategy",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["content marketer", "content strategist"],
            summary="Build authoritative editorial engines turning deep domain expertise into compounding traffic, trust, and leads.",
            phases_spec=[
                _p("Phase 1: Audience Research & Editorial Positioning", "Find underserved audience questions competitors cover only superficially.", [
                    _m("Subject-Matter Extraction & Narrative", "Interview internal sales/support reps to turn real objections into flagship posts.", [
                        ("Audience pain & point-of-view", "Unique editorial thesis over generic summarized listicles", 40),
                        ("SME interviews & topic prioritization", "Evaluating traffic upside, product fit, and business urgency", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: High-Signal Formats & Storytelling", "Craft case studies, teardown playbooks, templates, and product-led guides.", [
                    _m("Product-Led Guides & Case Studies", "Write customer proof stories grounded in concrete before/after metrics.", [
                        ("Problem-solution customer case studies", "Challenge -> approach -> verified quantified results structure", 45),
                        ("Teardowns, tools & comparison assets", "Creating interactive templates and original mini-benchmarks", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Multi-Channel Repurposing & Distribution", "Turn one flagship research asset into newsletter, LinkedIn, video, and docs clips.", [
                    _m("Content Atomization Workflows", "Spend 50% of time creating and 50% actively distributing across channels.", [
                        ("Hub-and-spoke repurposing", "Long guide -> LinkedIn threads -> short video clips -> email digest", 40),
                        ("Newsletter & partner syndication", "Co-marketing webinars, community AMAs, owned email growth", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Content Operations & Pipeline Attribution", "Manage editorial calendars smoothly and measure self-reported + assisted pipeline.", [
                    _m("Editorial SOPs & Pipeline ROI", "Audit top/bottom 20% pieces quarterly to double down cleanly.", [
                        ("Brief templates & quality checklists", "Fact-checking, voice consistency, smooth freelancer onboarding", 35),
                        ("Pipeline influence measurement", "Cohort conversion rates, assisted revenue, sales-enablement usage", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 65. Copywriting & Conversion Writing
        make_roadmap(
            skill_id="copywriting",
            title="Copywriting & Conversion Writing",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["copywriter", "conversion copywriting", "ux writing"],
            summary="Write persuasive, voice-of-customer copy for landing pages, ads, emails, and product onboarding flows.",
            phases_spec=[
                _p("Phase 1: Voice of Customer & Persuasion Psychology", "Mine reviews, support tickets, and call transcripts for high-converting language.", [
                    _m("VOC Mining & Objection Mapping", "Build swipe files organized by customer anxieties, desires, and switching triggers.", [
                        ("Review mining & customer language", "Stealing exact vivid phrases customers use instead of jargon", 40),
                        ("Value vs friction balance", "Addressing skepticism proactively near CTAs with specific proof", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Core Frameworks (PAS, AIDA, StoryBrand)", "Choose clear structures matching buyer awareness stage (unaware -> most aware).", [
                    _m("Awareness Stages & Messaging Formulas", "Rewrite weak feature headlines into sharp benefit + specificity headlines.", [
                        ("Schwartz stages of awareness", "Matching copy length and lead style to cold vs warm prospects", 45),
                        ("Specificity, clarity & rhythm", "Cutting empty superlatives ('best-in-class') for concrete numbers/outcomes", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Landing Pages, Emails & Microcopy", "Draft high-converting hero sections, email campaigns, and frictionless UX copy.", [
                    _m("Landing Pages & Lifecycle Sequences", "Wireframe full SaaS/product pages with section-by-section objection flow.", [
                        ("Hero hook, proof & CTA microcopy", "Outcome headline, subhead mechanism clarity, zero-risk CTA text", 45),
                        ("Email copywriting & onboarding", "Curiosity subject lines without clickbait, single clear CTA per mail", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Editing, A/B Testing & Brand Voice", "Cut fluff ruthlessly in line-edits and validate hypotheses via split tests.", [
                    _m("Ruthless Editing & Message Testing", "Run 5-second clarity tests and multivariate headline experiments.", [
                        ("5-second comprehension tests", "Can a stranger immediately say what it is, who it helps, why act?", 35),
                        ("Brand tone matrices", "Consistent voice sliders across ads, errors, and sales outreach", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 66. Social Media Marketing & Community Growth
        make_roadmap(
            skill_id="social_media_marketing",
            title="Social Media Marketing & Community Growth",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["social media manager", "community manager"],
            summary="Grow engaged organic audiences through platform-native formats, short video hooks, creators, and active communities.",
            phases_spec=[
                _p("Phase 1: Platform Mechanics & Content Pillars", "Align channel choices cleanly with LinkedIn, X, Instagram, TikTok, or YouTube audiences.", [
                    _m("Audience Fit & Content Pillars", "Define 3-4 repeatable pillars (teach, behind-the-scenes, proof, opinion).", [
                        ("Algorithm signals & retention", "Saves, shares, watch completion, and early comment velocity", 40),
                        ("Voice & repeatable content pillars", "Balancing educational value with authentic human personality", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Short-Form Video, Carousels & Hooks", "Master visual storytelling hooks capturing attention ethically within 2 seconds.", [
                    _m("Hooks, Scripts & Visual Formats", "Produce native carousels and 45-second vertical explainers cleanly.", [
                        ("Pattern-interrupt visual hooks", "Delivering immediate payoff without dragging intros", 45),
                        ("Carousels & native formatting", "Skimmable slide pacing, accessible captions, clean aspect ratios", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Community Building & Creator Collabs", "Turn passive followers into active peer advocates and partner ecosystems.", [
                    _m("Community Rituals & Creator Co-Marketing", "Run weekly rituals, reply loops, and mutually beneficial creator features.", [
                        ("Active comment & DM flywheels", "Proactive engagement in niche conversations, zero robotic spam", 40),
                        ("Creator & micro-influencer collabs", "Briefing creators authentically instead of stiff scripted ads", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Analytics, Crisis Comms & ROI", "Identify top-performing outliers objectively and handle public feedback calmly.", [
                    _m("Content Audits & Crisis Playbooks", "Replicate winning hook structures quarterly and track dark-social attribution.", [
                        ("Outlier metrics & dark social", "Engagement rate by reach, 'How did you hear about us?' pipeline signals", 40),
                        ("Community moderation & crisis poise", "De-escalating complaints transparently, escalation thresholds", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 67. Email Marketing & Lifecycle Automation
        make_roadmap(
            skill_id="email_marketing",
            title="Email Marketing & Lifecycle Automation",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["email marketer", "crm lifecycle", "klaviyo", "retention marketing"],
            summary="Protect sender deliverability, build behavior-triggered lifecycle flows, and lift repeat revenue safely.",
            phases_spec=[
                _p("Phase 1: Deliverability & Authentication Hygiene", "Keep campaigns in the Primary inbox via SPF/DKIM/DMARC and list cleaning.", [
                    _m("SPF, DKIM, DMARC & List Hygiene", "Audit DNS records and sunset unengaged subscribers proactively.", [
                        ("Domain authentication & warmup", "SPF, DKIM, DMARC alignment, dedicated sending subdomains", 45),
                        ("Sunset policies & spam traps", "Removing 90-day inactive contacts, double opt-in protecting reputation", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Automated Lifecycle Flows", "Design welcome, activation, abandoned-cart, win-back, and renewal drips.", [
                    _m("Behavior-Triggered Automations", "Map event triggers across trial signup -> aha moment -> renewal.", [
                        ("Welcome & onboarding flows", "Driving first value activation rather than premature hard sells", 45),
                        ("Recovery, upsell & win-back", "Cart/browse triggers, sunset warnings, VIP loyalty tiers", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Segmentation & Personalization", "Tailor messaging dynamically by purchase frequency, plan tier, and lifecycle intent.", [
                    _m("RFM Segmentation & Dynamic Blocks", "Send relevant offers to distinct cohorts instead of blasting everyone identically.", [
                        ("RFM (Recency, Frequency, Monetary)", "Separating high-AOV VIPs from discount-only buyers cleanly", 40),
                        ("Zero-party data personalization", "Using onboarding quiz/preference answers inside email logic", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Experimentation & Post-Privacy Measurement", "Run clean A/B tests focused on clicks and revenue rather than inflated Apple MPP opens.", [
                    _m("Holdouts, Clicks & Revenue Per Recipient", "Measure incremental flow lift accurately with control holdout groups.", [
                        ("Measuring post-MPP metrics", "CTO click rate, revenue per recipient, unsubscribe thresholds", 40),
                        ("A/B testing rigor", "Testing offer framing/timing at sufficient sample sizes", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 68. Brand Strategy & Positioning
        make_roadmap(
            skill_id="brand_strategy",
            title="Brand Strategy & Market Positioning",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["brand strategist", "brand positioning", "product marketing"],
            summary="Carve distinct category positioning, memorable brand codes, and cohesive verbal/visual identity.",
            phases_spec=[
                _p("Phase 1: Competitive Anchors & Category Strategy", "Define exactly who you replace, why you're meaningfully different, and for whom.", [
                    _m("April Dunford Positioning Stack", "Map competitive alternatives -> unique attributes -> proven customer value.", [
                        ("Positioning vs tagline slogans", "Anchoring against the real status-quo alternative buyers use today", 45),
                        ("Category design & differentiation", "Compelling sharp contrast over bland parity checklists", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Brand Archetype, Voice & Messaging Architecture", "Build tiered messaging hierarchies spanning executive pitch down to feature proofs.", [
                    _m("Messaging House & Verbal Identity", "Create clear Do/Don't copy guidelines teams actually apply daily.", [
                        ("Core narrative & value pillars", "3 crisp proof-backed pillars mapped to primary personas", 40),
                        ("Tone of voice & verbal style", "Consistent attitude across UI, ads, crisis replies, and sales decks", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Distinctive Brand Assets & Memory", "Make brand visuals, colors, typography, and sonic/motion cues instantly recognizable.", [
                    _m("Distinctive Brand Codes", "Audit visual consistency across landing pages, decks, and packaging.", [
                        ("Visual identity consistency", "Color/font restraint, custom illustration rules, distinctive icons", 40),
                        ("Mental availability cues", "Building memory links before buyers enter the market", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Launch & Brand Health Tracking", "Roll out rebrands smoothly internally first and track unaided recall/branded search.", [
                    _m("Rollout Governance & Brand Equity", "Track branded search growth, direct traffic, and share-of-voice trends.", [
                        ("Internal brand enablement", "Sales/support alignment so product experience matches brand promise", 35),
                        ("Branded search & sentiment metrics", "Organic brand query trends, NPS, price elasticity power", 40),
                    ], hours=7),
                ]),
            ],
        ),
        # 69. Growth Marketing & Experimentation (CRO)
        make_roadmap(
            skill_id="growth_cro",
            title="Growth Marketing & Experimentation (CRO)",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["cro", "conversion optimization", "growth hacker"],
            summary="Compound signups, activation, and checkout conversion through qualitative diagnosis and rigorous A/B testing.",
            phases_spec=[
                _p("Phase 1: Quantitative Funnel Audits & Friction Mapping", "Spot biggest dollar-leakage steps using funnel math and session replays.", [
                    _m("Funnel Diagnostics & Replay Audits", "Watch 25 real user recordings on key checkout/onboarding steps.", [
                        ("Drop-off & time-to-value math", "Pinpointing highest-leverage conversion step before brainstorming tests", 40),
                        ("Session replays, heatmaps & polls", "Uncovering rage-clicks, hidden mobile errors, and pricing confusion", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: High-Leverage Growth Loops", "Design sustainable viral, content, or paid-reinvestment loops outlasting one-off hacks.", [
                    _m("Acquisition & Activation Loops", "Map viral coefficients, UGC/programmatic SEO, and onboarding activation hooks.", [
                        ("Loops vs linear funnels", "User invites, embeddable powered-by widgets, user-generated sharing", 45),
                        ("Aha-moment activation engineering", "Cutting onboarding steps to deliver user value in <3 minutes", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Hypothesis Backlog & Experiment Rigor", "Prioritize high-impact hypotheses (PXL/ICE) and calculate MDE sample sizes cleanly.", [
                    _m("Test Prioritization & Sample Power", "Avoid peeking early or ending tests prematurely on false positives.", [
                        ("Hypothesis & guardrail design", "If [change] -> [metric] improves because [insight], guarded by [metric]", 40),
                        ("MDE, significance & SRM checks", "Sample size calculators, fixed horizon discipline, QA across browsers", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Pricing, Retention & Compounding Culture", "Optimize pricing packaging, annual plans, and cancellation save flows.", [
                    _m("Monetization & Churn Save Flows", "Test cancellation pause/downgrade alternatives and annual billing nudges.", [
                        ("Pricing tier & anchor experiments", "Good-Better-Best framing, usage metrics matching customer value", 45),
                        ("Experiment repository & velocity", "Sharing losing tests transparently to build institutional learning", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 70. Marketing Analytics & GA4 Attribution
        make_roadmap(
            skill_id="marketing_analytics",
            title="Marketing Analytics & GA4 Attribution",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["marketing analyst", "ga4", "gtm", "attribution"],
            summary="Implement trustworthy GTM/GA4 event pipelines, query BigQuery exports, and model multi-touch / MMM ROI.",
            phases_spec=[
                _p("Phase 1: Measurement Plans & Tag Manager (GTM)", "Design clean dataLayer schemas tracking key micro/macro events cleanly.", [
                    _m("Measurement Architecture & GTM", "Deploy clean custom events and debug in GTM Preview without double-firing.", [
                        ("Business-to-event taxonomy", "Snake_case GA4 events, required properties, zero PII leakage", 40),
                        ("Google Tag Manager & Consent", "Triggers, dataLayer pushes, Consent Mode v2 compliance", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: GA4 Explorations & BigQuery SQL", "Bypass GA4 UI sampling limits using raw BigQuery event-table SQL.", [
                    _m("GA4 & BigQuery Unnesting SQL", "UNNEST event_params smoothly to build exact cohort/funnel queries.", [
                        ("GA4 custom reports & funnels", "Path explorations, cohort retention, clean channel groupings", 40),
                        ("BigQuery GA4 SQL exports", "Querying raw session_id/user_pseudo_id attribution directly", 50),
                    ], hours=9),
                ]),
                _p("Phase 3: Attribution, Incrementality & MMM", "Understand multi-touch limitations and triangulate truth using geo-lift & MMM.", [
                    _m("MTA, Holdouts & Marketing Mix", "Compare last-click vs data-driven vs lightweight MMM budget allocation.", [
                        ("Attribution model biases", "Why last-click overcredits retargeting/branded search", 40),
                        ("MMM & incrementality triangulation", "Blending platform lift studies with regression adstock curves", 45),
                    ], hours=9),
                ]),
                _p("Phase 4: Executive ROI & Automated Dashboards", "Connect Looker Studio/Power BI to blended ad spend vs CRM revenue.", [
                    _m("Blended CAC & Payback Reporting", "Automate weekly channel pacing dashboards CFOs and CMOs trust.", [
                        ("Cohort LTV & payback dashboards", "Blended MER, channel marginal CAC curves, budget pacing alerts", 40),
                        ("Data quality monitoring", "Automated drop-alerts when pixel events break after site deploys", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 71. E-Commerce & Shopify Growth
        make_roadmap(
            skill_id="ecommerce_specialist",
            title="E-Commerce & Shopify Growth Specialist",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["ecommerce", "shopify", "d2c growth"],
            summary="Build high-converting storefronts, optimize AOV/checkout flows, manage margin/inventory, and scale D2C retention.",
            phases_spec=[
                _p("Phase 1: Product Economics & Store Architecture", "Validate healthy gross margins (>=60%), shipping costs, and high-trust storefronts.", [
                    _m("Store UX, Margins & Checkout", "Build responsive mobile-first PDPs answering sizing, shipping, and return doubts.", [
                        ("D2C unit economics & landed cost", "COGS, shipping, payment fees, return rate buffer calculations", 40),
                        ("High-converting PDP anatomy", "Clear gallery/video, social proof reviews, sticky mobile CTA, transparent shipping", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Merchandising & Average Order Value (AOV)", "Lift cart size naturally via tiered bundles, threshold perks, and clean upsells.", [
                    _m("Bundles, Cross-Sells & Site Search", "Increase AOV 15-25% without bloated pop-up annoyance.", [
                        ("Value bundles & free-shipping thresholds", "Setting shipping bars slightly above median AOV", 40),
                        ("Collection filtering & checkout speed", "Faceted filters, Shop Pay/one-click wallets, post-purchase upsells", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Omnichannel Acquisition & Catalog Feeds", "Connect clean product feeds to Google Shopping, Meta Catalog, and organic SEO.", [
                    _m("Product Feeds & Paid Acquisition", "Optimize GTINs, Google Shopping feed titles, and catalog DPA retargeting.", [
                        ("Merchant Center feed optimization", "Brand + product type + attribute titles, margin label rules", 45),
                        ("Creator whitelisting & paid social", "Creative angles tackling comparison, unboxing, and warranty trust", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: Retention, Repeat Orders & Fulfillment Ops", "Drive 2nd and 3rd purchases via post-purchase replenishment and smooth returns.", [
                    _m("Replenishment Flows & Ops Quality", "Build automated 30/60-day reorder flows and fast 3PL SLA checks.", [
                        ("Repeat-purchase email/SMS flows", "Unboxing follow-ups, usage tips, timed refill reminders", 40),
                        ("Inventory turnover & support", "Preventing hero-SKU stockouts before peak Q4/Eid sales promos", 40),
                    ], hours=8),
                ]),
            ],
        ),
        # 72. B2B Enterprise Sales & Pipeline Management
        make_roadmap(
            skill_id="b2b_enterprise_sales",
            title="B2B Enterprise Sales & Pipeline Management",
            category="Marketing & Sales",
            domain_key="sales",
            aliases=["b2b sales", "account executive", "enterprise sales"],
            summary="Qualify complex deals with MEDDPICC, navigate multi-threaded buying committees, and close enterprise contracts.",
            phases_spec=[
                _p("Phase 1: ICP Targeting & Pipeline Generation", "Identify high-fit accounts experiencing trigger events and run multi-channel prospecting.", [
                    _m("Account Selection & Multi-Threading", "Never rely on a single junior contact — map economic buyers early.", [
                        ("Trigger-based account research", "Hiring signals, tech changes, earnings/expansion initiatives", 40),
                        ("Multi-threading buying committees", "End user vs Champion vs Economic Buyer vs Security/Procurement", 45),
                    ], hours=9),
                ]),
                _p("Phase 2: Qualification Discipline (MEDDPICC)", "Disqualify dead deals early so you focus time strictly on winnable revenue.", [
                    _m("MEDDPICC Deal Qualification", "Inspect live deals ruthlessly against Paper Process and Champion strength.", [
                        ("Metrics, Economic Buyer & Decision Criteria", "Quantifying ROI in the buyer's KPIs before pitching pricing", 45),
                        ("Champion building vs friendly coach", "Testing whether your champion can/will sell internally without you", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Mutual Action Plans & Procurement", "Co-author backward close timelines covering InfoSec, Legal MSA, and redlines.", [
                    _m("Mutual Action Plans (MAPs)", "Eliminate quarter-end surprise stalls by scheduling legal/security weeks earlier.", [
                        ("Co-created Mutual Action Plans", "Backward milestone dates from target go-live value date", 40),
                        ("Navigating Security, Legal & Redlines", "SOC 2 packs, redline trade-offs, procurement negotiation prep", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Executive Business Cases & Forecasting", "Write CFO-ready ROI memos and forecast weighted commits with strict realism.", [
                    _m("Business Cases & Clean Commits", "Present one-page CFO ROI summaries champions forward upward cleanly.", [
                        ("Cost-of-inaction & ROI memos", "Status-quo risk + conservative payback period calculation", 40),
                        ("Clean pipeline hygiene", "Dead-deal disqualification discipline and accurate stage velocity", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 73. Consultative Selling & Discovery Calls
        make_roadmap(
            skill_id="consultative_selling",
            title="Consultative Selling & Discovery Calls",
            category="Marketing & Sales",
            domain_key="sales",
            aliases=["discovery calls", "consultative sales", "solutions selling"],
            summary="Lead high-trust diagnostic discovery calls that uncover root pain, urgency, and bespoke demo value.",
            phases_spec=[
                _p("Phase 1: Pre-Call Research & Upfront Contracts", "Earn immediate peer credibility in the first 3 minutes without awkward small talk.", [
                    _m("Hypothesis Prep & Call Openers", "Set clear agenda + mutual opt-out permission right at minute one.", [
                        ("Researching buyer context in 5 mins", "Forming a smart point-of-view hypothesis to validate/disprove", 35),
                        ("Upfront Contract agenda setting", "Confirming time, goals, and comfortable 'no' permission upfront", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Diagnostic Questioning (SPIN / Gap)", "Uncover Situation -> Pain -> Impact -> Critical Event using genuine curiosity.", [
                    _m("Deep Discovery Frameworks", "Practice letting buyers speak 65%+ of the call via layered follow-ups.", [
                        ("Current vs desired state gaps", "Probing root causes, failed prior attempts, and personal stakes", 45),
                        ("Quantifying business impact", "Turning vague frustrations into annual hours/dollars lost cleanly", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Tailored Micro-Demos & Storytelling", "Show ONLY the 3 workflows solving stated pains — never a 45-minute feature tour.", [
                    _m("Value-Led Demos & Case Stories", "Lead every screen click with: 'Earlier you mentioned X — here is how Y fixes it.'", [
                        ("Tell-Show-Tell micro-demos", "Checking resonance immediately after each core capability", 40),
                        ("Social proof case stories", "Relevant peer customer transformations in under 60 seconds", 35),
                    ], hours=8),
                ]),
                _p("Phase 4: Objection Empathy & Clear Next Steps", "Clarify real objections calmly with Clarify-Isolate-Respond and book concrete next steps.", [
                    _m("Handling Objections & Next-Step Control", "Always schedule concrete next meetings on calendar before hanging up.", [
                        ("Diagnosing stall vs real concern", "Digging behind 'send me a deck' or 'budget is tight' politely", 40),
                        ("Clean BAMFAM next-step locking", "Clear decision recap email within 2 hours of every call", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 74. Cold Outreach & Lead Generation
        make_roadmap(
            skill_id="cold_outreach_sdr",
            title="Cold Outreach & B2B Lead Generation",
            category="Marketing & Sales",
            domain_key="sales",
            aliases=["sdr", "bdr", "cold email", "cold calling", "lead generation"],
            summary="Build clean verified prospect lists, write high-reply personalized emails, open cold calls calmly, and book qualified meetings.",
            phases_spec=[
                _p("Phase 1: List Hygiene & Trigger Segmentation", "Prioritize precision-verified accounts over spraying thousands of generic templates.", [
                    _m("Verified Data & Signal Lists", "Verify email deliverability (<2% bounce) and enrich triggers cleanly.", [
                        ("ICP filtering & domain health", "Secondary sending domains, SPF/DKIM warmup, bounce verification", 40),
                        ("Trigger-led bucketing", "Grouping prospects by shared tech stack, hiring, or pain event", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Short Plain-Text Cold Emails", "Write sub-80-word emails leading with an observed trigger and soft interest CTA.", [
                    _m("Trigger-Problem-Proof-CTA Copy", "Eliminate 'Hope this finds you well' and fake-friendly spam openers completely.", [
                        ("3-part structure under 75 words", "Relevant observation -> specific pain hypothesis -> low-friction ask", 45),
                        ("No-pitch interest CTAs & follow-ups", "'Open to seeing how X works?' + threaded non-annoying value bumps", 40),
                    ], hours=8),
                ]),
                _p("Phase 3: Confident Cold Calling & Voicemails", "Use calm tone and permission-based openers turning cold dials into real conversations.", [
                    _m("Permission Openers & Brush-Offs", "Practice 20+ mock cold-call openers with tonality and pacing control.", [
                        ("Permission-based openers", "'Mind if I take 30 seconds to tell you why I called, and you tell me if relevant?'", 45),
                        ("Handling 'busy' / 'send info' calmly", "Respectful tone, quick relevance pivot without arguing", 40),
                    ], hours=9),
                ]),
                _p("Phase 4: LinkedIn Social Outreach & Cadence Testing", "Combine email, phone, and LinkedIn voice/text touches without sounding automated.", [
                    _m("Multi-Channel Cadence Analytics", "Track positive reply rate and meetings held — optimize bottlenecks weekly.", [
                        ("Authentic LinkedIn touches", "Engaging thoughtful posts, short relevant connection notes", 35),
                        ("Reply-rate & conversion tracking", "Diagnosing deliverability vs hook vs offer bottlenecks systematically", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 75. Sales Negotiation & High-Ticket Closing
        make_roadmap(
            skill_id="sales_negotiation",
            title="Sales Negotiation & High-Ticket Closing",
            category="Marketing & Sales",
            domain_key="sales",
            aliases=["sales closing", "deal negotiation", "pricing defense"],
            summary="Defend value without panic-discounting, trade concessions strategically, and close mutually profitable contracts.",
            phases_spec=[
                _p("Phase 1: Anchoring Value Before Pricing", "Ensure buyers understand quantified cost-of-problem long before seeing numbers.", [
                    _m("Value Anchoring & Scope Framing", "Present 3-tier options rather than single take-it-or-leave-it quotes.", [
                        ("Cost-of-inaction anchoring", "Making contract price feel small compared to ongoing pain/loss", 40),
                        ("Multi-option tier framing", "Essential vs Growth vs Enterprise packages guiding anchor value", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Principled Negotiation & Give-Gets", "Never grant a discount for free — always trade for concrete buyer value.", [
                    _m("BATNA, Silence & Give-Get Matrices", "Build an approved Give-Get sheet (multi-year, upfront pay, case study, fast sign).", [
                        ("Trading concessions (If-Then)", "'We can adjust X only if we lock annual payment / Q-end signature'", 45),
                        ("Tactical silence & framing", "Stating price calmly and pausing cleanly instead of talking over nervousness", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Procurement & Late-Stage Risks", "Collaborate smoothly with procurement while protecting deal scope and champion trust.", [
                    _m("Procurement Tactics & Scope Protection", "Spot fake competition bluffs and separate budget limits from cash-timing issues.", [
                        ("Procurement unbundling & bluffs", "De-scoping deliverables honestly instead of slashing margin silently", 40),
                        ("Executive sponsor escalation", "Breaking late-stage stalemates respectfully via executive alignment", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Clean Closing & CS Handoff", "Transition signed deals smoothly so promises made in sales match delivery reality.", [
                    _m("Zero-Surprise Sales-to-CS Handoff", "Document buyer success metrics, stakeholders, and redlines cleanly for CS.", [
                        ("Ethical urgency vs fake deadlines", "Back-planning from buyer's launch/audit deadline honestly", 35),
                        ("Onboarding handoff briefs", "Capturing exact expected KPIs so renewals start strong Day 1", 35),
                    ], hours=7),
                ]),
            ],
        ),
        # 76. Key Account Management & Customer Success
        make_roadmap(
            skill_id="customer_success_kam",
            title="Key Account Management & Customer Success",
            category="Marketing & Sales",
            domain_key="sales",
            aliases=["customer success manager", "account manager", "csm"],
            summary="Onboard accounts rapidly to measurable value, spot silent churn early, run QBRs, and expand Net Revenue Retention.",
            phases_spec=[
                _p("Phase 1: Onboarding & First Time-To-Value", "Drive rapid customer adoption milestones within the first 30 days.", [
                    _m("Success Plans & Kickoff Playbooks", "Align kickoff meetings strictly on customer business outcomes over feature tours.", [
                        ("Time-to-First-Value (TTFV)", "Removing setup blockers in Week 1-2 with proactive check-ins", 40),
                        ("Joint Customer Success Plans", "Documenting buyer KPIs, owners, and 90-day target milestones", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Health Scoring & Proactive Churn Defense", "Detect sponsor departures and usage declines months before renewal.", [
                    _m("Customer Health & Risk Saves", "Build balanced health scores mixing usage, depth, support tickets, and relationship.", [
                        ("Leading churn indicators", "Champion job changes, declining active seats, unanswered tickets", 45),
                        ("Executive risk recovery", "Re-engaging stalled sponsors with fresh value hypotheses calmly", 40),
                    ], hours=9),
                ]),
                _p("Phase 3: Executive Business Reviews (EBRs/QBRs)", "Turn QBRs from boring slide status updates into forward-looking strategy sessions.", [
                    _m("Outcome-Led QBRs", "Spend 20% recapping proven ROI and 80% mapping next-quarter growth bets.", [
                        ("Quantified value realization", "Translating product telemetry into hours/revenue gained for the buyer", 40),
                        ("Strategic roadmap alignment", "Introducing expansion use-cases naturally tied to client goals", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Renewals & Net Revenue Expansion", "Turn happy customers into multi-department expansions and reference advocates.", [
                    _m("White-Space Expansion & Advocacy", "Run 120-day renewal readiness checks keeping NRR consistently >110%.", [
                        ("White-space cross-sell mapping", "Identifying adjacent teams/regions lacking coverage ethically", 40),
                        ("Reference & NPS advocacy loops", "Closing feedback loops on negative scores rapidly", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 77. CRM Administration (HubSpot / Salesforce)
        make_roadmap(
            skill_id="crm_administration",
            title="CRM Administration (HubSpot & Salesforce)",
            category="Marketing & Sales",
            domain_key="sales",
            aliases=["crm admin", "salesforce admin", "hubspot admin"],
            summary="Architect clean CRM object models, automated workflows, permission security, and reliable executive reporting.",
            phases_spec=[
                _p("Phase 1: CRM Data Model & Object Architecture", "Model Contacts, Companies, Deals, Tickets, and custom objects cleanly without duplicates.", [
                    _m("Standard/Custom Objects & Data Hygiene", "Configure required fields, picklists, and duplicate merge rules properly.", [
                        ("Relational object associations", "1:N / N:N associations cleanly tracking multi-contact B2B deals", 40),
                        ("Deduplication & naming hygiene", "Unique domain keys, normalized phone/country formats, validation rules", 40),
                    ], hours=8),
                ]),
                _p("Phase 2: Process Automation & Flows", "Build clean non-conflicting automation flows routing leads, SLAs, and renewal tasks.", [
                    _m("Salesforce Flows & HubSpot Workflows", "Test edge cases in sandbox first with recursion guards and error notifications.", [
                        ("Automated routing & alerts", "Round-robin lead distribution, stalled-deal Slack alerts, renewal tasks", 45),
                        ("Flow order-of-execution & limits", "Avoiding infinite trigger loops and hitting governor limits", 45),
                    ], hours=9),
                ]),
                _p("Phase 3: Security, Permissions & Governance", "Enforce least-privilege profiles, permission sets, and field history auditing.", [
                    _m("RBAC Profiles, Permission Sets & Audits", "Prevent accidental CSV export leaks or unauthorized pipeline edits.", [
                        ("Profiles, roles & sharing rules", "Record-level visibility hierarchy, field-level read/edit locks", 40),
                        ("Change sets & sandbox discipline", "Testing schema edits in sandbox before promoting to live reps", 40),
                    ], hours=8),
                ]),
                _p("Phase 4: Integrations, Reporting & Rep Adoption", "Connect billing/product webhooks cleanly and design dashboards reps actually use.", [
                    _m("API Syncs & Pipeline Dashboards", "Monitor webhook sync logs and simplify page layouts to boost rep velocity.", [
                        ("ERP/billing/product data syncs", "Source-of-truth precedence between Stripe, product DB, and CRM", 40),
                        ("High-signal rep & VP dashboards", "Decluttered layouts, stage conversion funnel charts, aging alerts", 35),
                    ], hours=8),
                ]),
            ],
        ),
        # 78. Personal Branding & LinkedIn Authority
        make_roadmap(
            skill_id="personal_branding",
            title="Personal Branding & LinkedIn Authority",
            category="Marketing & Sales",
            domain_key="marketing",
            aliases=["personal branding", "linkedin growth", "thought leadership"],
            summary="Build undeniable career credibility online through proof-of-work case posts, clear positioning, and authentic networking.",
            phases_spec=[
                _p("Phase 1: Niche Credibility & Profile Conversion", "Clarify your exact specialty and turn your profile into a high-trust landing page.", [
                    _m("Outcome Positioning & Profile Polish", "Rewrite vague headlines into clear 'Who I help / What I build' statements.", [
                        ("Headline, banner & About story", "Leading with tangible outcomes, proof metrics, and Featured artifacts", 35),
                        ("Defining 3 niche authority topics", "Choosing specific intersections competitors ignore", 35),
                    ], hours=7),
                ]),
                _p("Phase 2: Proof-of-Work Content Systems", "Share real builds, lessons learned, tear-downs, and workflows without cringe fluff.", [
                    _m("Writing High-Signal Posts", "Write 3 concise posts weekly documenting real projects and hard trade-offs.", [
                        ("Show-your-work formats", "Mistake breakdowns, step-by-step checklists, visual architecture screenshots", 40),
                        ("Readable formatting & hooks", "Clean 1-2 line openings, zero fake engagement-bait tricks", 35),
                    ], hours=8),
                ]),
                _p("Phase 3: Genuine Peer Networking & Outreach", "Build durable relationships with peers and hiring/buyer leaders through thoughtful dialogue.", [
                    _m("Comment Strategy & Warm DMs", "Leave insightful 2-sentence observations on target industry builders daily.", [
                        ("High-value commenting", "Adding nuance or counter-examples rather than empty 'Great post!' replies", 35),
                        ("Warm relationship DMs", "Appreciating shared work naturally without pitching cold links", 35),
                    ], hours=7),
                ]),
                _p("Phase 4: Inbound Opportunities & Long-Term Moat", "Convert online reputation smoothly into job offers, consulting, or speaking invites.", [
                    _m("Lead Magnets, Newsletters & Sustainability", "Own your audience via long-form articles or email while pacing output calmly.", [
                        ("Portfolio & case-study assets", "Turning popular posts into deep-dive GitHub/Notion portfolio guides", 35),
                        ("Consistency without burnout", "Batching drafts weekly from daily work notes", 30),
                    ], hours=7),
                ]),
            ],
        ),
    ]
