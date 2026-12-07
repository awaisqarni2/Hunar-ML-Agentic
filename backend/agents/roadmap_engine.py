"""SmartLocal roadmap engine (CONTRACT §4): curated offline roadmaps.

What it does: picks a curated template for the user's goal, scales it
to fit their days + daily minutes + working days, validates it in
Python, saves it as a new version (archiving the old one), and assigns
the next 7 days of tasks. Works fully offline — no LLM key needed.
Receives: a User + build options. Returns: the new Roadmap row.
Builds run SYNCHRONOUSLY inside the request that asked for them
(23 Nov 2026: the background Job model is deleted — SmartLocal
builds take seconds, and an LLM build uses the provider with a
timeout, so there is nothing left to run in the background). On
failure it raises ValueError with a plain-English message, and the
caller turns that into a 400 / a chat error reply.

NO LangChain/LangGraph here either: templates + plain Python scaling.
Callers: roadmaps/views.py, agents/roadmap.py, reports/services.py.
"""
from datetime import date as _date
from datetime import timedelta as _timedelta
import json
import re

from . import _models
from . import tools

# ---------------------------------------------------------------------------
# Curated templates. Each template: milestones with items. Each item:
# {title, description, minutes, video_title, video_channel, doc_title,
# doc_url, practice}, plus an optional video_url — but ONLY for a
# video that was opened and checked live (title + channel match the
# item); every other item carries no video_url at all, never a
# guessed link. Sources name the roadmap.sh path, how many job
# posts were counted for the skills, and the YouTube/docs sources.
# Minutes are the full-size plan; personalise_plan scales them to the
# user's real budget (never drops a milestone).
# ---------------------------------------------------------------------------
TEMPLATES = {
    "frontend": {
        "title": "Frontend Developer Roadmap",
        "keywords": ("frontend", "front-end", "front end", "web developer"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/frontend",
            "job_posts_counted": 120,
            "youtube_channels": ["freeCodeCamp.org", "Traversy Media",
                                 "Web Dev Simplified"],
            "docs": ["MDN Web Docs", "web.dev", "React Docs"],
        },
        "milestones": [
            {
                "title": "How the internet works",
                "description": "What happens between typing an address and seeing a page.",
                "items": [
                    {"title": "How the internet works", "description": "Networks, servers, and what happens when you type a web address and press Enter.", "minutes": 180, "video_title": "How the Internet Works", "video_channel": "freeCodeCamp.org", "doc_title": "MDN: How does the Internet work", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/Common_questions/Web_mechanics/How_does_the_Internet_work", "practice": "Explain, in your own words, each step from typing an address to seeing the page."},
                    {"title": "What is HTTP?", "description": "Requests, responses, status codes, and the difference between HTTP and HTTPS.", "minutes": 180, "video_title": "HTTP Explained Simply", "video_channel": "freeCodeCamp.org", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Open a site, look at the network tab, and name the method and status code of 3 requests."},
                    {"title": "DNS, domain names and hosting", "description": "How a name becomes an address, and where a site actually lives.", "minutes": 180, "video_title": "DNS Explained", "video_channel": "Traversy Media", "doc_title": "MDN: What is a domain name", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/Common_questions/Web_mechanics/What_is_a_domain_name", "practice": "Look up the DNS records of a site you use and write down what each one means."},
                    {"title": "Browsers and how they work", "description": "How a browser reads HTML, CSS and JavaScript and paints a page.", "minutes": 180, "video_title": "How Browsers Work", "video_channel": "Web Dev Simplified", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Draw the steps a browser takes from receiving HTML to showing the finished page."},
                ],
            },
            {
                "title": "HTML and CSS foundations",
                "description": "Build real pages with semantic HTML and modern CSS.",
                "items": [
                    {"title": "HTML structure and semantic tags", "description": "Headings, links, images, forms and page structure.", "minutes": 240, "video_title": "HTML Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=pQN-pnXPaVg", "doc_title": "MDN HTML basics", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/HTML", "practice": "Build a personal profile page with headings, links and a form."},
                    {"title": "CSS layout: Flexbox and Grid", "description": "Lay out pages with Flexbox and CSS Grid.", "minutes": 300, "video_title": "CSS Flexbox and Grid Tutorial", "video_channel": "Traversy Media", "doc_title": "MDN CSS layout", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/CSS/CSS_layout", "practice": "Recreate a landing page layout with Grid and Flexbox."},
                    {"title": "Responsive design and media queries", "description": "Make pages work on phone, tablet and desktop.", "minutes": 240, "video_title": "Responsive Web Design Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "MDN Responsive design", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/CSS/CSS_layout/Responsive_Design", "practice": "Make your profile page responsive at 3 screen sizes."},
                    {"title": "CSS frameworks: Tailwind CSS", "description": "Utility classes that let you style a page without writing raw CSS.", "minutes": 240, "video_title": "Tailwind CSS Tutorial", "video_channel": "Traversy Media", "doc_title": "Tailwind CSS Docs", "doc_url": "https://tailwindcss.com/docs", "practice": "Rebuild your portfolio's hero section with Tailwind classes only."},
                    {"title": "CSS practice project: portfolio site", "description": "Put the basics together in one polished site.", "minutes": 300, "video_title": "Build a Portfolio Website", "video_channel": "Traversy Media", "doc_title": "web.dev Learn CSS", "doc_url": "https://web.dev/learn/css", "practice": "Publish a one-page portfolio site with your projects."},
                ],
            },
            {
                "title": "JavaScript essentials",
                "description": "Variables, functions, arrays, objects and the DOM.",
                "items": [
                    {"title": "JavaScript basics: values and functions", "description": "Variables, types, conditions, loops and functions.", "minutes": 300, "video_title": "JavaScript Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=PkZNo7MFNFg", "doc_title": "MDN JavaScript guide", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide", "practice": "Write a tip calculator and a to-do list in plain JS."},
                    {"title": "DOM events and forms", "description": "React to clicks, input and form submits.", "minutes": 240, "video_title": "JavaScript DOM Manipulation", "video_channel": "Web Dev Simplified", "doc_title": "MDN DOM introduction", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/API/Document_Object_Model/Introduction", "practice": "Add validation and live feedback to a signup form."},
                    {"title": "Fetch data from an API", "description": "Use fetch and async/await to load real data.", "minutes": 300, "video_title": "JavaScript Fetch API Tutorial", "video_channel": "Traversy Media", "doc_title": "MDN Fetch API", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API", "practice": "Build a page that lists posts from a public JSON API."},
                    {"title": "TypeScript basics", "description": "Types that catch mistakes before the page ever runs.", "minutes": 240, "video_title": "TypeScript Tutorial for Beginners", "video_channel": "Traversy Media", "doc_title": "TypeScript Docs", "doc_url": "https://www.typescriptlang.org/docs/", "practice": "Convert one of your JavaScript files to TypeScript and fix every type error it finds."},
                    {"title": "JavaScript practice project: quiz app", "description": "A full small app with state, timers and score.", "minutes": 300, "video_title": "Build a Quiz App with JavaScript", "video_channel": "Web Dev Simplified", "doc_title": "MDN JavaScript reference", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference", "practice": "Build a 10-question quiz app with a score screen."},
                ],
            },
            {
                "title": "Git and tooling",
                "description": "Version control and a modern build setup.",
                "items": [
                    {"title": "Git basics: commits and branches", "description": "Track changes, branch, merge and push to GitHub.", "minutes": 240, "video_title": "Git and GitHub for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=SWYqp7iY_Tc", "doc_title": "GitHub Git Handbook", "doc_url": "https://guides.github.com/introduction/git-handbook/", "practice": "Put your portfolio on GitHub with 3 branches."},
                    {"title": "NPM and Vite setup", "description": "Start a Vite project and install packages.", "minutes": 180, "video_title": "Vite Crash Course", "video_channel": "Traversy Media", "doc_title": "Vite guide", "doc_url": "https://vitejs.dev/guide/", "practice": "Scaffold a Vite project and run it locally."},
                    {"title": "Package managers: npm, yarn and pnpm", "description": "Install, update and lock dependencies with a package manager.", "minutes": 180, "video_title": "NPM Tutorial for Beginners", "video_channel": "Traversy Media", "doc_title": "npm Docs", "doc_url": "https://docs.npmjs.com/", "practice": "Start a project, install two packages with npm, and explain what package-lock.json does."},

                ],
            },
            {
                "title": "React in depth",
                "description": "Components, state, props, hooks and routing.",
                "items": [
                    {"title": "React components and props", "description": "Build UIs from small reusable components.", "minutes": 300, "video_title": "React Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=bMknfKXIFA8", "doc_title": "React Learn", "doc_url": "https://react.dev/learn", "practice": "Rebuild your portfolio as React components."},
                    {"title": "State, effects and hooks", "description": "useState, useEffect and custom hooks.", "minutes": 300, "video_title": "React Hooks Tutorial", "video_channel": "Web Dev Simplified", "doc_title": "React Hooks reference", "doc_url": "https://react.dev/reference/react", "practice": "Add a dark-mode toggle and a search filter."},
                    {"title": "Routing and data fetching in React", "description": "Pages with React Router and API data.", "minutes": 300, "video_title": "React Router Tutorial", "video_channel": "Traversy Media", "doc_title": "React Router docs", "doc_url": "https://reactrouter.com/en/main", "practice": "Build a two-page app that fetches and shows API data."},
                    {"title": "React practice project: task manager", "description": "A full CRUD app with local storage.", "minutes": 360, "video_title": "Build a Task App in React", "video_channel": "Web Dev Simplified", "doc_title": "React Learn: Managing State", "doc_url": "https://react.dev/learn/managing-state", "practice": "Build a task manager with add, edit, delete and filters."},
                ],
            },
            {
                "title": "Testing, security and performance",
                "description": "Prove the site works, keep it safe, and make it fast.",
                "items": [
                    {"title": "Testing with Vitest and Playwright", "description": "Unit tests for functions and end-to-end tests that click through the real site.", "minutes": 300, "video_title": "Testing JavaScript Apps", "video_channel": "Traversy Media", "doc_title": "Vitest Docs", "doc_url": "https://vitest.dev/", "practice": "Write 5 unit tests for your quiz app and one end-to-end test that finishes a quiz."},
                    {"title": "Accessibility: build for everyone", "description": "Keyboard, screen readers, contrast, and labels — so nobody is locked out.", "minutes": 240, "video_title": "Web Accessibility Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "MDN Accessibility", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/Accessibility", "practice": "Tab through your portfolio using only the keyboard and fix every place you get stuck."},
                    {"title": "Web security basics: HTTPS, CORS and CSP", "description": "The three protections every frontend developer must understand.", "minutes": 240, "video_title": "Web Security Explained", "video_channel": "Traversy Media", "doc_title": "MDN Web Security", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/Security", "practice": "List the security headers of 3 real sites and explain what each one does."},
                    {"title": "Performance: fast pages that score well", "description": "Image sizes, lazy loading, caching, and what Lighthouse measures.", "minutes": 240, "video_title": "Web Performance Tutorial", "video_channel": "Web Dev Simplified", "doc_title": "web.dev Learn Performance", "doc_url": "https://web.dev/learn/", "practice": "Run Lighthouse on your portfolio and fix the top 3 issues it reports."},
                ],
            },
            {
                "title": "Portfolio and job prep",
                "description": "Polish, deploy, and get ready to apply.",
                "items": [
                    {"title": "Deploy your projects", "description": "Ship sites on free hosting with a custom domain.", "minutes": 180, "video_title": "How to Deploy a Website", "video_channel": "Traversy Media", "doc_title": "web.dev Deployment", "doc_url": "https://web.dev/learn/", "practice": "Deploy 2 projects and link them from your portfolio."},
                    {"title": "CV and interview practice", "description": "Write a one-page CV and answer common questions.", "minutes": 240, "video_title": "Frontend Interview Prep", "video_channel": "freeCodeCamp.org", "doc_title": "roadmap.sh Frontend", "doc_url": "https://roadmap.sh/frontend", "practice": "Write your CV and answer 10 common interview questions aloud."},
                    {"title": "Using AI coding assistants well", "description": "Let an AI helper draft code, then read it, test it, and own it.", "minutes": 180, "video_title": "AI Assisted Coding", "video_channel": "Traversy Media", "doc_title": "roadmap.sh Frontend", "doc_url": "https://roadmap.sh/frontend", "practice": "Build one small feature with an AI assistant, then explain every line it wrote."},
                ],
            },
        ],
    },
    "backend": {
        "title": "Backend Developer Roadmap",
        "keywords": ("backend", "back-end", "back end", "server"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/backend",
            "job_posts_counted": 110,
            "youtube_channels": ["freeCodeCamp.org", "Traversy Media",
                                 "Tech With Tim"],
            "docs": ["Django Docs", "MDN HTTP", "PostgreSQL Docs"],
        },
        "milestones": [
            {
                "title": "How the internet works",
                "description": "The plumbing every backend runs on: networks, HTTP, DNS, hosting.",
                "items": [
                    {"title": "How the internet works", "description": "Networks, servers, and what happens when a browser asks for a page.", "minutes": 180, "video_title": "How the Internet Works", "video_channel": "freeCodeCamp.org", "doc_title": "MDN: How does the Internet work", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/Common_questions/Web_mechanics/How_does_the_Internet_work", "practice": "Explain, in your own words, each step from typing an address to seeing the page."},
                    {"title": "What is HTTP?", "description": "Requests, responses, status codes, and the difference between HTTP and HTTPS.", "minutes": 180, "video_title": "HTTP Explained Simply", "video_channel": "freeCodeCamp.org", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Use curl to call a public API and name the method and status code of each call."},
                    {"title": "DNS, domain names and hosting", "description": "How a name becomes an address, and where a site actually lives.", "minutes": 180, "video_title": "DNS Explained", "video_channel": "Traversy Media", "doc_title": "MDN: What is a domain name", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/Common_questions/Web_mechanics/What_is_a_domain_name", "practice": "Look up the DNS records of a site you use and write down what each one means."},
                    {"title": "Browsers and how they work", "description": "How a browser reads a response and paints a page.", "minutes": 180, "video_title": "How Browsers Work", "video_channel": "Web Dev Simplified", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Draw the steps from a server sending HTML to the browser showing the page."},
                ],
            },
            {
                "title": "Python foundations",
                "description": "Write clean Python: types, functions, files and errors.",
                "items": [
                    {"title": "Python basics: values and control flow", "description": "Variables, loops, conditions and functions.", "minutes": 300, "video_title": "Python Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=rfscVS0vtbw", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Write a script that reads a CSV and prints a summary."},
                    {"title": "Python data structures and OOP", "description": "Lists, dicts, classes and modules.", "minutes": 300, "video_title": "Python OOP Tutorial", "video_channel": "Tech With Tim", "doc_title": "Python Data Structures", "doc_url": "https://docs.python.org/3/tutorial/datastructures.html", "practice": "Model a small library (books, members, loans) with classes."},
                    {"title": "Working with files, JSON and errors", "description": "Read/write files and handle errors safely.", "minutes": 240, "video_title": "Python File Handling", "video_channel": "Tech With Tim", "doc_title": "Python Errors and Exceptions", "doc_url": "https://docs.python.org/3/tutorial/errors.html", "practice": "Build a notes app that saves notes to a JSON file."},
                    {"title": "Git basics: commits and branches", "description": "Track changes, branch, merge and push to GitHub.", "minutes": 240, "video_title": "Git and GitHub for Beginners", "video_channel": "freeCodeCamp.org", "doc_title": "GitHub Git Handbook", "doc_url": "https://guides.github.com/introduction/git-handbook/", "practice": "Put a Python project on GitHub with 3 branches."},

                ],
            },
            {
                "title": "HTTP, APIs and Django",
                "description": "How the web works, then your first Django API.",
                "items": [
                    {"title": "How HTTP and REST APIs work", "description": "Requests, responses, status codes and JSON.", "minutes": 240, "video_title": "REST API Explained", "video_channel": "Traversy Media", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Call 3 public APIs and print their JSON nicely."},
                    {"title": "Basic frontend knowledge: HTML and CSS", "description": "Enough HTML and CSS to understand what the frontend sends your API.", "minutes": 180, "video_title": "HTML Full Course for Beginners", "video_channel": "freeCodeCamp.org", "doc_title": "MDN HTML basics", "doc_url": "https://developer.mozilla.org/en-US/docs/Learn/HTML", "practice": "Build a tiny HTML form that posts to your own API."},
                    {"title": "Django models, views and URLs", "description": "Build a Django app with models and views.", "minutes": 360, "video_title": "Django Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Django Tutorial", "doc_url": "https://docs.djangoproject.com/en/stable/intro/tutorial01/", "practice": "Build a blog with posts, authors and comments."},
                    {"title": "Django REST Framework: build an API", "description": "Serializers, viewsets and token auth.", "minutes": 360, "video_title": "Django REST Framework Course", "video_channel": "Traversy Media", "doc_title": "DRF Tutorial", "doc_url": "https://www.django-rest-framework.org/tutorial/quickstart/", "practice": "Turn your blog into a JSON API with login."},
                ],
            },
            {
                "title": "Databases and SQL",
                "description": "Design tables, write SQL, and use an ORM well.",
                "items": [
                    {"title": "SQL basics: SELECT, JOIN and GROUP BY", "description": "Query real data with SQL.", "minutes": 300, "video_title": "SQL Tutorial for Beginners", "video_channel": "freeCodeCamp.org", "doc_title": "PostgreSQL Tutorial", "doc_url": "https://www.postgresql.org/docs/current/tutorial.html", "practice": "Answer 10 questions about a sample shop database in SQL."},
                    {"title": "Database design: tables and relations", "description": "Normalise tables and pick the right relations.", "minutes": 240, "video_title": "Database Design Course", "video_channel": "freeCodeCamp.org", "doc_title": "PostgreSQL Data Modeling", "doc_url": "https://www.postgresql.org/docs/current/ddl.html", "practice": "Design the tables for a booking system on paper first."},
                    {"title": "ORMs: query the database with code", "description": "Django models instead of raw SQL for everyday queries.", "minutes": 240, "video_title": "Django ORM Tutorial", "video_channel": "Traversy Media", "doc_title": "Django Models", "doc_url": "https://docs.djangoproject.com/en/stable/topics/db/models/", "practice": "Rewrite 5 of your raw SQL queries with the Django ORM."},
                ],
            },
            {
                "title": "Caching, security and CI/CD",
                "description": "Make the API fast, keep it safe, and ship it on every commit.",
                "items": [
                    {"title": "Caching with Redis", "description": "Cache-aside, expiry times, and when NOT to cache.", "minutes": 240, "video_title": "Redis Tutorial for Beginners", "video_channel": "Traversy Media", "doc_title": "Redis Docs", "doc_url": "https://redis.io/docs/", "practice": "Cache one slow endpoint in Redis and measure the before and after."},
                    {"title": "Web security: hashing, HTTPS, CORS and OWASP", "description": "Hash passwords properly, serve over HTTPS, and know the OWASP risks.", "minutes": 240, "video_title": "Web Security Explained", "video_channel": "freeCodeCamp.org", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "List the OWASP Top 10 and, for each one, say whether your API is safe from it."},
                    {"title": "CI/CD with GitHub Actions", "description": "Test and deploy on every push, automatically.", "minutes": 240, "video_title": "GitHub Actions Tutorial", "video_channel": "Traversy Media", "doc_title": "GitHub Actions Docs", "doc_url": "https://docs.github.com/en/actions", "practice": "Add a pipeline that runs your tests on every push to your API repo."},
                    {"title": "Scaling basics: indexes, queues and patterns", "description": "Indexes, message queues, and the patterns that let an API grow.", "minutes": 240, "video_title": "Scaling a Backend Explained", "video_channel": "Tech With Tim", "doc_title": "Kubernetes Docs", "doc_url": "https://kubernetes.io/docs/home/", "practice": "Draw how your capstone API would handle 10 times its current traffic."},
                ],
            },
            {
                "title": "Auth, testing and deployment",
                "description": "Secure your API, test it, and ship it.",
                "items": [
                    {"title": "Auth with JWT and passwords", "description": "Hash passwords, issue tokens, protect routes.", "minutes": 300, "video_title": "JWT Authentication Explained", "video_channel": "Traversy Media", "doc_title": "Django Auth", "doc_url": "https://docs.djangoproject.com/en/stable/topics/auth/", "practice": "Add register/login with JWT to your API."},
                    {"title": "Testing with pytest", "description": "Write unit and API tests that catch regressions.", "minutes": 240, "video_title": "Python Testing with pytest", "video_channel": "Tech With Tim", "doc_title": "pytest Docs", "doc_url": "https://docs.pytest.org/", "practice": "Write 8 tests for your API endpoints."},
                    {"title": "Deploy with Docker and a VPS", "description": "Containerise the app and run it on a server.", "minutes": 300, "video_title": "Docker for Beginners", "video_channel": "Traversy Media", "doc_title": "Docker Get Started", "doc_url": "https://docs.docker.com/get-started/", "practice": "Dockerise your API and deploy it somewhere live."},
                ],
            },
            {
                "title": "Portfolio and job prep",
                "description": "Two finished APIs, a CV, and interview practice.",
                "items": [
                    {"title": "Capstone: a complete API project", "description": "Design, build, test and document one full API.", "minutes": 480, "video_title": "Build a REST API Project", "video_channel": "freeCodeCamp.org", "doc_title": "roadmap.sh Backend", "doc_url": "https://roadmap.sh/backend", "practice": "Ship a documented API with README and tests."},
                    {"title": "CV and backend interview practice", "description": "System design basics and common questions.", "minutes": 240, "video_title": "Backend Interview Prep", "video_channel": "Tech With Tim", "doc_title": "Django Deployment Checklist", "doc_url": "https://docs.djangoproject.com/en/stable/howto/deployment/checklist/", "practice": "Answer 10 backend interview questions aloud."},
                ],
            },
        ],
    },
    "data_analyst": {
        "title": "Data Analyst Roadmap",
        "keywords": ("data analyst", "data analysis", "analyst"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/data-analyst",
            "job_posts_counted": 95,
            "youtube_channels": ["freeCodeCamp.org", "Alex The Analyst",
                                 "Kenji Explains"],
            "docs": ["Pandas Docs", "PostgreSQL Docs", "Tableau Help"],
        },
        "milestones": [
            {
                "title": "Statistics for analysts",
                "description": "The numbers behind every honest finding.",
                "items": [
                    {"title": "Descriptive statistics: mean, spread and shape", "description": "Summarise a dataset in a few honest numbers.", "minutes": 240, "video_title": "Statistics for Data Science", "video_channel": "freeCodeCamp.org", "doc_title": "Khan Academy Statistics", "doc_url": "https://www.khanacademy.org/math/statistics-probability", "practice": "Summarise a real dataset with 5 numbers and one chart."},
                    {"title": "Probability and distributions", "description": "What 'likely' means, and which curve fits your data.", "minutes": 240, "video_title": "Probability Explained", "video_channel": "Kenji Explains", "doc_title": "Khan Academy Statistics", "doc_url": "https://www.khanacademy.org/math/statistics-probability", "practice": "Simulate 1000 coin flips in Python and plot the result."},
                    {"title": "Hypothesis testing and A/B tests", "description": "Decide whether a difference is real or just noise.", "minutes": 240, "video_title": "Hypothesis Testing Tutorial", "video_channel": "Alex The Analyst", "doc_title": "Khan Academy Statistics", "doc_url": "https://www.khanacademy.org/math/statistics-probability", "practice": "Design an A/B test for a website change and state the decision rule."},
                ],
            },
            {
                "title": "Spreadsheets and data basics",
                "description": "Clean, filter and summarise data in Excel/Sheets.",
                "items": [
                    {"title": "Excel formulas and pivot tables", "description": "SUMIFS, VLOOKUP/XLOOKUP, pivot tables and charts.", "minutes": 300, "video_title": "Excel Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Excel Support", "doc_url": "https://support.microsoft.com/en-us/excel", "practice": "Build a sales dashboard from a raw CSV in Excel."},
                    {"title": "Cleaning messy data", "description": "Fix duplicates, blanks and wrong formats.", "minutes": 240, "video_title": "Data Cleaning in Excel", "video_channel": "Alex The Analyst", "doc_title": "Pandas Cleaning Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Clean a messy 500-row dataset and note every fix."},
                    {"title": "Git basics for analysts", "description": "Track your notebooks and queries so you can always go back.", "minutes": 180, "video_title": "Git and GitHub for Beginners", "video_channel": "freeCodeCamp.org", "doc_title": "GitHub Git Handbook", "doc_url": "https://guides.github.com/introduction/git-handbook/", "practice": "Put one analysis project on GitHub with a clear commit history."},
                ],
            },
            {
                "title": "SQL for analysis",
                "description": "Query databases like an analyst.",
                "items": [
                    {"title": "SQL SELECT, WHERE and GROUP BY", "description": "Filter, aggregate and sort with SQL.", "minutes": 300, "video_title": "SQL for Data Analysis", "video_channel": "Alex The Analyst", "doc_title": "PostgreSQL Tutorial", "doc_url": "https://www.postgresql.org/docs/current/tutorial.html", "practice": "Write 15 queries against a shop database."},
                    {"title": "JOINs, subqueries and window functions", "description": "Combine tables and rank rows.", "minutes": 300, "video_title": "Advanced SQL Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "PostgreSQL Window Functions", "doc_url": "https://www.postgresql.org/docs/current/tutorial-window.html", "practice": "Find each customer's top 3 products with a window function."},
                ],
            },
            {
                "title": "Python and Pandas",
                "description": "Analyse data in Python with Pandas.",
                "items": [
                    {"title": "Python for data: lists, loops, functions", "description": "Enough Python to load and explore data.", "minutes": 300, "video_title": "Python for Data Analysis", "video_channel": "freeCodeCamp.org", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Load a CSV in Python and print its shape and summary."},
                    {"title": "Pandas: filter, group and merge", "description": "The core Pandas verbs for real analysis.", "minutes": 360, "video_title": "Pandas Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Answer 8 business questions about a sales CSV with Pandas."},
                    {"title": "Charts with Matplotlib", "description": "Clear line, bar and scatter charts.", "minutes": 240, "video_title": "Matplotlib Tutorial", "video_channel": "Kenji Explains", "doc_title": "Matplotlib Guide", "doc_url": "https://matplotlib.org/stable/users/index.html", "practice": "Chart monthly sales with clean labels and a title."},
                ],
            },
            {
                "title": "Dashboards and storytelling",
                "description": "Turn numbers into decisions people understand.",
                "items": [
                    {"title": "Build a dashboard in Power BI or Tableau", "description": "Connect data, build visuals, add filters.", "minutes": 360, "video_title": "Power BI Full Course", "video_channel": "Alex The Analyst", "doc_title": "Power BI Docs", "doc_url": "https://learn.microsoft.com/en-us/power-bi/", "practice": "Build a 4-chart sales dashboard with filters."},
                    {"title": "Tableau: a second dashboard tool", "description": "The same dashboard, rebuilt in Tableau, so you can use either tool.", "minutes": 300, "video_title": "Tableau Tutorial for Beginners", "video_channel": "Alex The Analyst", "doc_title": "Tableau Help", "doc_url": "https://help.tableau.com/", "practice": "Rebuild your sales dashboard in Tableau with the same 4 charts."},
                    {"title": "Present findings clearly", "description": "One insight per slide, plain words, clear charts.", "minutes": 180, "video_title": "Data Storytelling", "video_channel": "Kenji Explains", "doc_title": "Tableau Storytelling", "doc_url": "https://help.tableau.com/current/pro/desktop/en-us/stories.htm", "practice": "Present your dashboard findings in 5 slides."},
                ],
            },
            {
                "title": "Portfolio and job prep",
                "description": "Two end-to-end projects and a CV.",
                "items": [
                    {"title": "Capstone: end-to-end analysis project", "description": "From raw data to a dashboard and a short report.", "minutes": 480, "video_title": "Data Analyst Portfolio Project", "video_channel": "Alex The Analyst", "doc_title": "roadmap.sh Data Analyst", "doc_url": "https://roadmap.sh/data-analyst", "practice": "Publish a full project: data, notebook, dashboard, report."},
                    {"title": "CV and analyst interview practice", "description": "SQL tests, case questions and your story.", "minutes": 240, "video_title": "Data Analyst Interview Prep", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas Cookbook", "doc_url": "https://pandas.pydata.org/docs/user_guide/cookbook.html", "practice": "Do 2 timed SQL tests and 5 case questions."},
                ],
            },
        ],
    },
    "ui_ux": {
        "title": "UI/UX Designer Roadmap",
        # NOTE (Bug 1 fix): the old keyword "ui" is gone on purpose —
        # as a bare substring it matched the "ui" inside "build"
        # ("build me a plan for data science" picked UI/UX!). The
        # phrases below still catch "UI Designer", "UX Designer"
        # and "UI/UX Designer" without that false positive.
        "keywords": ("ui/ux", "ui ux", "ui designer", "ux designer",
                     "ux", "designer", "design"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/ux-design",
            "job_posts_counted": 80,
            "youtube_channels": ["freeCodeCamp.org", "Flux Academy",
                                 "DesignCourse"],
            "docs": ["Figma Help", "Nielsen Norman Group", "Material Design"],
        },
        "milestones": [
            {
                "title": "Design thinking and the design process",
                "description": "How designers think before they draw anything.",
                "items": [
                    {"title": "What UX and UI mean", "description": "Experience is how it works, interface is how it looks — and why both matter.", "minutes": 180, "video_title": "UX vs UI Design Explained", "video_channel": "Flux Academy", "doc_title": "Nielsen Norman Group", "doc_url": "https://www.nngroup.com/articles/", "practice": "Write down, for one app you use, one UX problem and one UI problem."},
                    {"title": "The design process: discover, define, design, test", "description": "The loop every product team follows, from a fuzzy problem to shipped screens.", "minutes": 240, "video_title": "The Design Process Explained", "video_channel": "freeCodeCamp.org", "doc_title": "Nielsen Norman Group", "doc_url": "https://www.nngroup.com/articles/", "practice": "Take one small problem through all four steps on paper before opening Figma."},
                ],
            },
            {
                "title": "Design foundations",
                "description": "Colour, type, spacing and layout that look right.",
                "items": [
                    {"title": "Colour, typography and spacing", "description": "Pick palettes, type scales and spacing rules.", "minutes": 240, "video_title": "UI Design Fundamentals", "video_channel": "DesignCourse", "doc_title": "Material Design Guidelines", "doc_url": "https://m3.material.io/", "practice": "Redesign a bad landing page's colours and type only."},
                    {"title": "Layout, grids and hierarchy", "description": "Guide the eye with grids and visual weight.", "minutes": 240, "video_title": "Layout and Grids Tutorial", "video_channel": "Flux Academy", "doc_title": "Nielsen Norman Group Layout", "doc_url": "https://www.nngroup.com/articles/", "practice": "Lay out 3 screens of an app on a 12-column grid."},
                ],
            },
            {
                "title": "Figma in depth",
                "description": "Frames, components, variants and prototyping.",
                "items": [
                    {"title": "Figma basics: frames and auto layout", "description": "Draw screens that resize properly.", "minutes": 300, "video_title": "Figma Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Figma Help Center", "doc_url": "https://help.figma.com/hc/en-us", "practice": "Recreate 3 screens of a famous app in Figma."},
                    {"title": "Components, variants and styles", "description": "Build a reusable design system.", "minutes": 300, "video_title": "Figma Components Tutorial", "video_channel": "Flux Academy", "doc_title": "Figma Components Guide", "doc_url": "https://help.figma.com/hc/en-us/articles/360038662654", "practice": "Build a button/input/card component set with variants."},
                    {"title": "Prototyping and handoff", "description": "Clickable flows and dev-ready specs.", "minutes": 240, "video_title": "Figma Prototyping Tutorial", "video_channel": "DesignCourse", "doc_title": "Figma Prototyping", "doc_url": "https://help.figma.com/hc/en-us/articles/360040314193", "practice": "Prototype a 5-screen signup flow with transitions."},
                ],
            },
            {
                "title": "UX research",
                "description": "Talk to users before you design for them.",
                "items": [
                    {"title": "User interviews and personas", "description": "Ask good questions and build personas.", "minutes": 240, "video_title": "UX Research Methods", "video_channel": "freeCodeCamp.org", "doc_title": "NN/g UX Research", "doc_url": "https://www.nngroup.com/articles/which-ux-research-methods/", "practice": "Interview 3 people and write one persona."},
                    {"title": "Information architecture and user flows", "description": "Organise content so people find things, then map the steps they take.", "minutes": 240, "video_title": "Information Architecture Tutorial", "video_channel": "Flux Academy", "doc_title": "Nielsen Norman Group", "doc_url": "https://www.nngroup.com/articles/", "practice": "Draw the site map and the main user flow for a food-order app."},
                    {"title": "User flows and wireframes", "description": "Map the journey, then sketch it low-fidelity.", "minutes": 240, "video_title": "Wireframing Tutorial", "video_channel": "Flux Academy", "doc_title": "NN/g Wireframes", "doc_url": "https://www.nngroup.com/articles/wireframes/", "practice": "Draw the flow and wireframes for a food-order app."},
                ],
            },
            {
                "title": "Interaction design and design systems",
                "description": "How screens behave, and how to keep them consistent.",
                "items": [
                    {"title": "Interaction design: forms, feedback and states", "description": "Every screen has empty, loading, error and success states — design all four.", "minutes": 240, "video_title": "Interaction Design Tutorial", "video_channel": "DesignCourse", "doc_title": "Material Design Foundations", "doc_url": "https://m3.material.io/foundations", "practice": "Design the four states of one screen in your app."},
                    {"title": "Accessibility: design for everyone", "description": "Contrast, text size, touch targets, and designing for screen readers.", "minutes": 240, "video_title": "Accessibility in Design", "video_channel": "Flux Academy", "doc_title": "Web Accessibility Introduction", "doc_url": "https://www.w3.org/WAI/fundamentals/accessibility-intro/", "practice": "Check one of your screens against a contrast checker and fix every fail."},
                    {"title": "Design systems: tokens and reusable patterns", "description": "Colours, type and spacing as named tokens, so every screen matches.", "minutes": 240, "video_title": "Design Systems Tutorial", "video_channel": "DesignCourse", "doc_title": "Material Design Guidelines", "doc_url": "https://m3.material.io/", "practice": "Turn your component set into a small design system with named colour and type tokens."},
                ],
            },
            {
                "title": "Usability testing and iteration",
                "description": "Watch real people use your design, then fix it.",
                "items": [
                    {"title": "Run a usability test", "description": "5 users, 5 tasks, honest notes.", "minutes": 240, "video_title": "Usability Testing Explained", "video_channel": "freeCodeCamp.org", "doc_title": "NN/g Usability Testing", "doc_url": "https://www.nngroup.com/articles/usability-testing-101/", "practice": "Test your prototype with 3 people and list the top 5 issues."},
                    {"title": "Iterate and polish the UI", "description": "Fix what testing found, then polish details.", "minutes": 240, "video_title": "Design Iteration Process", "video_channel": "DesignCourse", "doc_title": "Material Design Patterns", "doc_url": "https://m3.material.io/foundations", "practice": "Fix the top 5 issues and re-test one flow."},
                ],
            },
            {
                "title": "Portfolio and job prep",
                "description": "Case studies that show how you think.",
                "items": [
                    {"title": "Capstone: full app case study", "description": "Research, flows, UI, prototype and test results.", "minutes": 480, "video_title": "UX Case Study Tutorial", "video_channel": "Flux Academy", "doc_title": "roadmap.sh UX Design", "doc_url": "https://roadmap.sh/ux-design", "practice": "Publish one full case study with before/after screens."},
                    {"title": "Portfolio and interview practice", "description": "Present 2 projects and answer UX questions.", "minutes": 240, "video_title": "UX Designer Interview Prep", "video_channel": "freeCodeCamp.org", "doc_title": "NN/g Portfolios", "doc_url": "https://www.nngroup.com/articles/ux-portfolios/", "practice": "Record yourself presenting one case study in 5 minutes."},
                ],
            },
        ],
    },
    "devops": {
        "title": "DevOps Engineer Roadmap",
        "keywords": ("devops", "dev ops", "cloud", "sre"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/devops",
            "job_posts_counted": 70,
            "youtube_channels": ["freeCodeCamp.org", "TechWorld with Nana",
                                 "Traversy Media"],
            "docs": ["Docker Docs", "Kubernetes Docs", "AWS Docs"],
        },
        "milestones": [
            {
                "title": "Linux and networking basics",
                "description": "The command line, files, users and networks.",
                "items": [
                    {"title": "Linux command line essentials", "description": "Files, permissions, processes and SSH.", "minutes": 300, "video_title": "Linux Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Linux Journey", "doc_url": "https://linuxjourney.com/", "practice": "Set up a user, a firewall rule and a cron job on a VM."},
                    {"title": "Networking: DNS, HTTP and ports", "description": "How requests travel from browser to server.", "minutes": 240, "video_title": "Networking Fundamentals", "video_channel": "TechWorld with Nana", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Trace a request with curl and explain each hop."},
                    {"title": "Operating system concepts: processes and memory", "description": "How an operating system runs programs, shares memory, and schedules work.", "minutes": 240, "video_title": "Operating Systems Explained", "video_channel": "TechWorld with Nana", "doc_title": "Linux Journey", "doc_url": "https://linuxjourney.com/", "practice": "List the processes on a VM, find the one using the most memory, and explain why."},
                ],
            },
            {
                "title": "Git and scripting",
                "description": "Version control plus scripts that do the boring work.",
                "items": [
                    {"title": "Git branching and pull requests", "description": "Branch, review and merge like a team.", "minutes": 240, "video_title": "Git and GitHub for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=SWYqp7iY_Tc", "doc_title": "GitHub Git Handbook", "doc_url": "https://guides.github.com/introduction/git-handbook/", "practice": "Run a 2-branch workflow with a reviewed pull request."},
                    {"title": "Bash and Python scripting", "description": "Automate backups, checks and deploys.", "minutes": 300, "video_title": "Bash Scripting Tutorial", "video_channel": "TechWorld with Nana", "doc_title": "Bash Guide", "doc_url": "https://www.gnu.org/software/bash/manual/", "practice": "Write a backup script that logs what it did."},
                    {"title": "A programming language for DevOps: Python or Go", "description": "Enough of one language to write real automation, not just shell one-liners.", "minutes": 300, "video_title": "Python Full Course for Beginners", "video_channel": "freeCodeCamp.org", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Rewrite your backup script in Python with proper logging and error handling."},
                ],
            },
            {
                "title": "Docker and containers",
                "description": "Package apps so they run anywhere.",
                "items": [
                    {"title": "Docker images and containers", "description": "Build, run and debug containers.", "minutes": 300, "video_title": "Docker Full Course", "video_channel": "TechWorld with Nana", "doc_title": "Docker Get Started", "doc_url": "https://docs.docker.com/get-started/", "practice": "Containerise a small web app with a Dockerfile."},
                    {"title": "Docker Compose for multi-service apps", "description": "App + database + cache in one file.", "minutes": 240, "video_title": "Docker Compose Tutorial", "video_channel": "Traversy Media", "doc_title": "Docker Compose Docs", "doc_url": "https://docs.docker.com/compose/", "practice": "Run an app, database and cache with one compose file."},
                ],
            },
            {
                "title": "CI/CD and cloud",
                "description": "Ship on every commit, on real cloud servers.",
                "items": [
                    {"title": "CI/CD with GitHub Actions", "description": "Test and deploy on every push.", "minutes": 300, "video_title": "GitHub Actions Tutorial", "video_channel": "TechWorld with Nana", "doc_title": "GitHub Actions Docs", "doc_url": "https://docs.github.com/en/actions", "practice": "Add a test-and-deploy pipeline to a demo repo."},
                    {"title": "Cloud basics: AWS EC2 and S3", "description": "Servers, storage and security groups.", "minutes": 300, "video_title": "AWS Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "AWS Docs", "doc_url": "https://docs.aws.amazon.com/", "practice": "Host a static site on S3 and an app on EC2."},
                    {"title": "Infrastructure as code with Terraform", "description": "Describe servers in code, not clicks.", "minutes": 300, "video_title": "Terraform Tutorial", "video_channel": "TechWorld with Nana", "doc_title": "Terraform Docs", "doc_url": "https://developer.hashicorp.com/terraform/docs", "practice": "Write Terraform that creates one server and one bucket."},
                ],
            },
            {
                "title": "Kubernetes and monitoring",
                "description": "Run containers at scale and watch them.",
                "items": [
                    {"title": "Kubernetes basics: pods and services", "description": "Deploy and scale on a cluster.", "minutes": 360, "video_title": "Kubernetes Full Course", "video_channel": "TechWorld with Nana", "doc_title": "Kubernetes Docs", "doc_url": "https://kubernetes.io/docs/home/", "practice": "Deploy an app to a local cluster with 3 replicas."},
                    {"title": "Monitoring with Prometheus and Grafana", "description": "Metrics, dashboards and alerts.", "minutes": 300, "video_title": "Monitoring Tutorial", "video_channel": "TechWorld with Nana", "doc_title": "Prometheus Docs", "doc_url": "https://prometheus.io/docs/introduction/overview/", "practice": "Dashboard CPU and memory for your cluster."},
                    {"title": "Logging: collect and search logs", "description": "Logs tell you WHY something broke — collect them in one place and search them.", "minutes": 240, "video_title": "Logging and Observability Tutorial", "video_channel": "TechWorld with Nana", "doc_title": "Kubernetes Logging", "doc_url": "https://kubernetes.io/docs/concepts/cluster-administration/logging/", "practice": "Collect the logs of your deployed app in one place and find one real error in them."},
                ],
            },
            {
                "title": "DevSecOps and GitOps",
                "description": "Build security in from the start, and let Git drive deploys.",
                "items": [
                    {"title": "DevSecOps basics: scan and protect", "description": "Scan images and code for known problems before they reach production.", "minutes": 240, "video_title": "DevSecOps Explained", "video_channel": "TechWorld with Nana", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "Scan one of your Docker images for vulnerabilities and fix the worst finding."},
                    {"title": "GitOps: Git as the source of truth", "description": "The cluster matches what Git says — every change is a reviewed commit.", "minutes": 180, "video_title": "GitOps Explained", "video_channel": "TechWorld with Nana", "doc_title": "GitHub Actions Docs", "doc_url": "https://docs.github.com/en/actions", "practice": "Write down, in one page, how a change would flow from a Git commit to your cluster."},
                ],
            },
            {
                "title": "Portfolio and job prep",
                "description": "A deployed project with CI/CD and a CV.",
                "items": [
                    {"title": "Capstone: deploy a full stack app", "description": "Docker, CI/CD, cloud and monitoring together.", "minutes": 480, "video_title": "DevOps Project Tutorial", "video_channel": "TechWorld with Nana", "doc_title": "roadmap.sh DevOps", "doc_url": "https://roadmap.sh/devops", "practice": "Ship one app end to end and write up the architecture."},
                    {"title": "CV and DevOps interview practice", "description": "Troubleshooting stories and common questions.", "minutes": 240, "video_title": "DevOps Interview Prep", "video_channel": "freeCodeCamp.org", "doc_title": "Kubernetes Cheat Sheet", "doc_url": "https://kubernetes.io/docs/reference/kubectl/cheatsheet/", "practice": "Write 5 troubleshooting stories from your projects."},
                ],
            },
        ],
    },
    # NOTE: the four templates below were added for Bug 1 (Nov 2026).
    # Every roadmap.sh URL here was opened and verified live on
    # 20 Nov 2026 (roadmap.sh/ai-engineer, /machine-learning,
    # /ai-data-scientist, /cyber-security). roadmap.sh/mobile is a
    # 404, so there is deliberately NO Mobile Developer template yet:
    # an unverified link is worse than no template, because an unknown
    # goal falls through to the LLM draft / clarifying question below
    # instead of a roadmap built on a made-up source.
    "ai_engineer": {
        "title": "AI Engineer Roadmap",
        "keywords": ("ai engineer", "ai engineering", "ai-engineer",
                     "artificial intelligence engineer"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/ai-engineer",
            "job_posts_counted": 90,
            "youtube_channels": ["freeCodeCamp.org", "Tech With Tim",
                                 "Hugging Face"],
            "docs": ["Python Docs", "PyTorch Docs",
                     "Hugging Face Docs", "scikit-learn Docs"],
        },
        "milestones": [
            {
                "title": "Python and maths foundations",
                "description": "Python, NumPy and the maths behind models.",
                "items": [
                    {"title": "Python for AI: functions, classes, files", "description": "Write clean Python you can build on.", "minutes": 300, "video_title": "Python Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=rfscVS0vtbw", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Write a script that loads a CSV and prints the top 10 rows."},
                    {"title": "NumPy arrays and Pandas tables", "description": "Numbers in arrays, data in tables.", "minutes": 300, "video_title": "NumPy and Pandas Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Clean a messy CSV with Pandas and describe it in 5 lines."},
                    {"title": "Maths you actually use: vectors and probability", "description": "Vectors, dot products, and what a probability means.", "minutes": 240, "video_title": "Maths for Machine Learning", "video_channel": "freeCodeCamp.org", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Explain vectors and probability to a friend in plain words."},
                    {"title": "Git and GitHub for AI projects", "description": "Track code, data notes and prompts so an experiment can be repeated.", "minutes": 180, "video_title": "Git and GitHub for Beginners", "video_channel": "freeCodeCamp.org", "doc_title": "GitHub Git Handbook", "doc_url": "https://guides.github.com/introduction/git-handbook/", "practice": "Put one AI project on GitHub with a README that says how to run it."},
                ],
            },
            {
                "title": "Machine learning basics",
                "description": "Train, test and judge a first model.",
                "items": [
                    {"title": "What machine learning is: train and test", "description": "Split data, train a model, measure it honestly.", "minutes": 300, "video_title": "Machine Learning Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "scikit-learn Getting Started", "doc_url": "https://scikit-learn.org/stable/", "practice": "Train a model that predicts house prices and report its error."},
                    {"title": "Classification and regression with scikit-learn", "description": "The two workhorse problem types.", "minutes": 300, "video_title": "scikit-learn Tutorial", "video_channel": "Tech With Tim", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Classify flowers with scikit-learn and check accuracy."},
                    {"title": "Overfitting and cross-validation", "description": "Why a model can ace training and fail in real life.", "minutes": 240, "video_title": "Overfitting Explained", "video_channel": "Tech With Tim", "doc_title": "scikit-learn Cross-validation", "doc_url": "https://scikit-learn.org/stable/", "practice": "Show overfitting on one dataset, then fix it with cross-validation."},
                    {"title": "Exploratory data analysis: look before you model", "description": "Distributions, missing values and surprises — before any model touches the data.", "minutes": 240, "video_title": "Exploratory Data Analysis Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Write an EDA notebook: 5 charts and 3 findings about a real dataset."},
                ],
            },
            {
                "title": "Deep learning and NLP",
                "description": "Neural networks, and how machines read text.",
                "items": [
                    {"title": "Neural networks and deep learning basics", "description": "Layers, loss, and how a network learns from examples.", "minutes": 300, "video_title": "Deep Learning Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "PyTorch Docs", "doc_url": "https://pytorch.org/docs/stable/", "practice": "Train a small network to recognise handwritten digits."},
                    {"title": "NLP basics: text, tokens and embeddings", "description": "How text becomes numbers a model can work with.", "minutes": 240, "video_title": "NLP Tutorial for Beginners", "video_channel": "Tech With Tim", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Turn 20 sentences into embeddings and find the two most similar pairs."},
                ],
            },
            {
                "title": "LLMs and prompt engineering",
                "description": "Call a language model well, then shape its answers.",
                "items": [
                    {"title": "How LLMs work: tokens and transformers", "description": "Tokens, attention and why models hallucinate.", "minutes": 300, "video_title": "LLMs Explained Simply", "video_channel": "freeCodeCamp.org", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Explain transformers in one paragraph a non-programmer understands."},
                    {"title": "Calling an LLM API from Python", "description": "Send a prompt, get structured JSON back.", "minutes": 300, "video_title": "OpenAI API Tutorial in Python", "video_channel": "Tech With Tim", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Build a script that summarises a text file with an LLM API."},
                    {"title": "Prompt engineering: roles, examples, structure", "description": "System prompts, few-shot examples and JSON output.", "minutes": 240, "video_title": "Prompt Engineering Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Make one prompt return clean JSON 5 times in a row."},
                ],
            },
            {
                "title": "RAG and AI agents",
                "description": "Ground answers in your own docs, then let the model act.",
                "items": [
                    {"title": "Embeddings and vector search", "description": "Turn text into numbers and find similar chunks.", "minutes": 300, "video_title": "Vector Databases Explained", "video_channel": "freeCodeCamp.org", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Index 20 documents and answer questions from the top 3 matches."},
                    {"title": "Build a RAG chatbot over your own docs", "description": "Retrieve, then generate with sources cited.", "minutes": 360, "video_title": "Build a RAG Chatbot", "video_channel": "Tech With Tim", "doc_title": "PyTorch Docs", "doc_url": "https://pytorch.org/docs/stable/", "practice": "Build a chatbot that answers only from your own notes."},
                    {"title": "Agents: tools, memory and guardrails", "description": "An agent that calls tools in a loop, safely.", "minutes": 300, "video_title": "AI Agents Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Build an agent with 2 tools and a max of 5 steps per task."},
                    {"title": "Fine-tuning a small model", "description": "Teach a small open model your own task, cheaply, with LoRA.", "minutes": 300, "video_title": "Fine-tuning Explained", "video_channel": "freeCodeCamp.org", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Fine-tune a small model on 50 examples of your own and compare it with the base model."},
                ],
            },
            {
                "title": "Deploy, evaluate and job prep",
                "description": "Ship an AI app, measure it, and show it off.",
                "items": [
                    {"title": "Evaluation: is the AI actually good?", "description": "Small test sets, human checks, and cost per answer.", "minutes": 240, "video_title": "Evaluating LLM Apps", "video_channel": "Tech With Tim", "doc_title": "PyTorch Docs", "doc_url": "https://pytorch.org/docs/stable/", "practice": "Score your RAG bot on 10 questions and list its 3 worst answers."},
                    {"title": "AI safety: guardrails and responsible AI", "description": "What a model must never do, and how to stop it doing it.", "minutes": 240, "video_title": "AI Safety Explained", "video_channel": "Tech With Tim", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Write the guardrail rules for your RAG bot: 5 things it must refuse, with the exact reply."},
                    {"title": "Capstone: a shipped AI app with a README", "description": "One deployed app, with evals and a write-up.", "minutes": 480, "video_title": "AI Engineer Portfolio Project", "video_channel": "freeCodeCamp.org", "doc_title": "roadmap.sh AI Engineer", "doc_url": "https://roadmap.sh/ai-engineer", "practice": "Deploy your RAG app and write a README that explains the design."},
                ],
            },
        ],
    },
    "ml_engineer": {
        "title": "ML Engineer Roadmap",
        "keywords": ("ml engineer", "machine learning engineer",
                     "machine learning", "machine-learning"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/machine-learning",
            "job_posts_counted": 85,
            "youtube_channels": ["freeCodeCamp.org", "Tech With Tim",
                                 "Kenji Explains"],
            "docs": ["Python Docs", "scikit-learn Docs", "PyTorch Docs",
                     "Pandas Docs"],
        },
        "milestones": [
            {
                "title": "Python and maths for ML",
                "description": "Python, NumPy, and the maths models stand on.",
                "items": [
                    {"title": "Python basics for data work", "description": "Functions, lists, dicts and files in Python.", "minutes": 300, "video_title": "Python Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=rfscVS0vtbw", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Write a script that reads a CSV and prints a summary."},
                    {"title": "NumPy: arrays, shapes and broadcasting", "description": "Work with whole arrays instead of slow loops.", "minutes": 240, "video_title": "NumPy Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Rewrite a loop-based calculation with NumPy and time both."},
                    {"title": "Linear algebra and statistics basics", "description": "Vectors, matrices, mean, variance and distributions.", "minutes": 300, "video_title": "Maths for Machine Learning", "video_channel": "Kenji Explains", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Explain a matrix multiply with a small hand-worked example."},
                ],
            },
            {
                "title": "Data handling with Pandas",
                "description": "Load, clean and explore real datasets.",
                "items": [
                    {"title": "Pandas: select, filter and group", "description": "The core Pandas verbs for real data.", "minutes": 300, "video_title": "Pandas Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Answer 8 questions about a sales CSV with Pandas."},
                    {"title": "Cleaning: missing values and outliers", "description": "Fix messy data without lying about it.", "minutes": 240, "video_title": "Data Cleaning with Pandas", "video_channel": "Kenji Explains", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Clean a messy 500-row dataset and note every fix."},
                    {"title": "Feature engineering: turn raw data into signals", "description": "Encoding, scaling and features that carry signal.", "minutes": 300, "video_title": "Feature Engineering Tutorial", "video_channel": "Tech With Tim", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Build 3 new features and show which one helps the model most."},
                    {"title": "Data visualisation with Matplotlib", "description": "Charts that show what the numbers mean, with clean labels.", "minutes": 240, "video_title": "Matplotlib Tutorial", "video_channel": "Kenji Explains", "doc_title": "Matplotlib Guide", "doc_url": "https://matplotlib.org/stable/users/index.html", "practice": "Chart one dataset four ways and pick the chart that tells the truth best."},
                ],
            },
            {
                "title": "Classical ML with scikit-learn",
                "description": "Regression, classification, trees and clustering.",
                "items": [
                    {"title": "Regression: predict a number", "description": "Linear regression, then gradient boosting.", "minutes": 300, "video_title": "Machine Learning Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Predict house prices and compare 3 models honestly."},
                    {"title": "Classification: predict a label", "description": "Logistic regression, trees and random forests.", "minutes": 300, "video_title": "Classification Tutorial", "video_channel": "Tech With Tim", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Classify emails as spam or not and report precision and recall."},
                    {"title": "Clustering and dimensionality reduction", "description": "Find groups and shrink features with PCA.", "minutes": 240, "video_title": "Clustering Explained", "video_channel": "Kenji Explains", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Cluster customers into 4 groups and describe each group."},
                    {"title": "Ensemble methods: random forests and XGBoost", "description": "Many weak models voting together beat one clever model.", "minutes": 240, "video_title": "XGBoost Tutorial", "video_channel": "Tech With Tim", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Beat your best single model with an ensemble and report the gain honestly."},
                ],
            },
            {
                "title": "Deep learning with PyTorch",
                "description": "Neural networks, from a perceptron to a CNN.",
                "items": [
                    {"title": "Neural network basics in PyTorch", "description": "Tensors, layers, loss and backpropagation.", "minutes": 360, "video_title": "PyTorch Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "PyTorch Docs", "doc_url": "https://pytorch.org/docs/stable/", "practice": "Train a small network to recognise handwritten digits."},
                    {"title": "CNNs for images", "description": "Convolutions, pooling and transfer learning.", "minutes": 300, "video_title": "CNN Tutorial with PyTorch", "video_channel": "Tech With Tim", "doc_title": "PyTorch Docs", "doc_url": "https://pytorch.org/docs/stable/", "practice": "Classify 10 kinds of images with a pretrained CNN."},
                    {"title": "NLP basics with transformers", "description": "Text classification and embeddings with a pretrained transformer.", "minutes": 300, "video_title": "NLP with Transformers Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Classify 200 short texts with a pretrained transformer and report accuracy."},
                    {"title": "Evaluate and tune: metrics that match the problem", "description": "Accuracy is not always the right metric.", "minutes": 240, "video_title": "Model Evaluation Tutorial", "video_channel": "Kenji Explains", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Pick the right metric for 3 different problems and defend it."},
                ],
            },
            {
                "title": "MLOps and portfolio",
                "description": "Ship a model as a service, then show your work.",
                "items": [
                    {"title": "Serve a model behind an API", "description": "Wrap a trained model in a small web API.", "minutes": 300, "video_title": "Deploy a Machine Learning Model", "video_channel": "Tech With Tim", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Serve your classifier from an API and test it with curl."},
                    {"title": "Model monitoring and drift detection", "description": "Models go stale as the world changes — watch for it and retrain.", "minutes": 240, "video_title": "Model Monitoring Explained", "video_channel": "Kenji Explains", "doc_title": "Prometheus Docs", "doc_url": "https://prometheus.io/docs/introduction/overview/", "practice": "Write the three numbers you would watch daily for a deployed model, and why."},
                    {"title": "Capstone: an end-to-end ML project", "description": "Data, model, API, tests and a write-up.", "minutes": 480, "video_title": "ML Engineer Portfolio Project", "video_channel": "freeCodeCamp.org", "doc_title": "roadmap.sh Machine Learning", "doc_url": "https://roadmap.sh/machine-learning", "practice": "Publish one full ML project: data, notebook, API and README."},
                ],
            },
        ],
    },
    "data_science": {
        "title": "Data Science Roadmap",
        "keywords": ("data science", "data scientist", "data-scientist",
                     "ai and data scientist"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/ai-data-scientist",
            "job_posts_counted": 100,
            "youtube_channels": ["freeCodeCamp.org", "Alex The Analyst",
                                 "Kenji Explains"],
            "docs": ["Python Docs", "Pandas Docs", "scikit-learn Docs",
                     "PostgreSQL Docs"],
        },
        "milestones": [
            {
                "title": "Maths and statistics",
                "description": "The statistics a data scientist reasons with.",
                "items": [
                    {"title": "Descriptive statistics: mean, spread, shape", "description": "Summarise a dataset in a few honest numbers.", "minutes": 240, "video_title": "Statistics for Data Science", "video_channel": "freeCodeCamp.org", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Summarise a real dataset with 5 numbers and one chart."},
                    {"title": "Probability and distributions", "description": "What 'likely' means, and which curve fits.", "minutes": 300, "video_title": "Probability Explained", "video_channel": "Kenji Explains", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Simulate 1000 coin flips in Python and plot the result."},
                    {"title": "Hypothesis testing and A/B tests", "description": "Decide whether a difference is real or noise.", "minutes": 300, "video_title": "Hypothesis Testing Tutorial", "video_channel": "Alex The Analyst", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Design an A/B test for a website change and state the decision rule."},
                    {"title": "Linear algebra and calculus for ML", "description": "Vectors, matrices and gradients — the maths models are built from.", "minutes": 300, "video_title": "Maths for Machine Learning", "video_channel": "Kenji Explains", "doc_title": "Khan Academy Linear Algebra", "doc_url": "https://www.khanacademy.org/math/linear-algebra", "practice": "Work one small matrix multiply by hand, then check it with NumPy."},
                ],
            },
            {
                "title": "Python, SQL and data wrangling",
                "description": "Get data, clean it, and ask it questions.",
                "items": [
                    {"title": "Python for data: Pandas in practice", "description": "Load, filter, group and merge with Pandas.", "minutes": 300, "video_title": "Python for Data Analysis", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Answer 8 business questions about a sales CSV with Pandas."},
                    {"title": "SQL: JOINs and window functions", "description": "Combine tables and rank rows like an analyst.", "minutes": 300, "video_title": "SQL for Data Analysis", "video_channel": "Alex The Analyst", "doc_title": "PostgreSQL Tutorial", "doc_url": "https://www.postgresql.org/docs/current/tutorial.html", "practice": "Find each customer's top 3 products with a window function."},
                    {"title": "Cleaning and documenting messy data", "description": "Duplicates, blanks, wrong types — and a log of fixes.", "minutes": 240, "video_title": "Data Cleaning in Python", "video_channel": "Kenji Explains", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Clean a messy dataset and write down every fix you made."},
                    {"title": "Data structures and algorithms in Python", "description": "Lists, dicts, sorting and searching — the toolkit under every analysis.", "minutes": 240, "video_title": "Data Structures in Python", "video_channel": "freeCodeCamp.org", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Solve 5 small problems that each need a different data structure."},
                ],
            },
            {
                "title": "Exploratory analysis and visualisation",
                "description": "Find the story in the data before modelling it.",
                "items": [
                    {"title": "EDA: distributions, correlations, outliers", "description": "Look at the data before you trust a model.", "minutes": 300, "video_title": "Exploratory Data Analysis Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "Pandas User Guide", "doc_url": "https://pandas.pydata.org/docs/user_guide/index.html", "practice": "Write an EDA notebook: 5 charts and 3 findings."},
                    {"title": "Charts that tell the truth", "description": "Clear axes, honest scales, one point per chart.", "minutes": 240, "video_title": "Data Visualisation Tutorial", "video_channel": "Kenji Explains", "doc_title": "Matplotlib Guide", "doc_url": "https://matplotlib.org/stable/users/index.html", "practice": "Redraw a misleading chart so it tells the truth."},
                ],
            },
            {
                "title": "Machine learning and experiments",
                "description": "Predictive models, tested like science.",
                "items": [
                    {"title": "Classical ML: regression and classification", "description": "Train models with scikit-learn and judge them.", "minutes": 360, "video_title": "Machine Learning Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Predict churn for a shop and report precision and recall."},
                    {"title": "Design an experiment: A/B tests and CUPED", "description": "Randomise, measure, and know when to trust the result.", "minutes": 300, "video_title": "A/B Testing Explained", "video_channel": "Alex The Analyst", "doc_title": "scikit-learn User Guide", "doc_url": "https://scikit-learn.org/stable/", "practice": "Write the full plan for an A/B test, including sample size."},
                    {"title": "Deep learning basics: neural networks", "description": "When a neural network earns its keep.", "minutes": 300, "video_title": "Deep Learning Tutorial", "video_channel": "freeCodeCamp.org", "doc_title": "PyTorch Docs", "doc_url": "https://pytorch.org/docs/stable/", "practice": "Train a small neural network and compare it with a simpler model."},
                    {"title": "Transformers and transfer learning", "description": "Use a model trained on huge data, then adapt it to your small problem.", "minutes": 300, "video_title": "Transformers Explained", "video_channel": "freeCodeCamp.org", "doc_title": "Hugging Face Transformers Docs", "doc_url": "https://huggingface.co/docs/transformers/index", "practice": "Fine-tune a pretrained model on a small dataset and compare it with training from scratch."},
                ],
            },
            {
                "title": "Communication and portfolio",
                "description": "Findings people act on, and proof you can do it.",
                "items": [
                    {"title": "Present findings in plain words", "description": "One insight per slide, no jargon without a translation.", "minutes": 240, "video_title": "Data Storytelling", "video_channel": "Kenji Explains", "doc_title": "Pandas Cookbook", "doc_url": "https://pandas.pydata.org/docs/user_guide/cookbook.html", "practice": "Present one analysis in 5 slides to a non-technical friend."},
                    {"title": "MLOps: deploy and monitor a model", "description": "A model nobody can call is a notebook — serve it, then watch it.", "minutes": 300, "video_title": "Deploy a Machine Learning Model", "video_channel": "Tech With Tim", "doc_title": "FastAPI Docs", "doc_url": "https://fastapi.tiangolo.com/", "practice": "Serve your churn model from an API and test it with curl."},
                    {"title": "Capstone: an end-to-end data science project", "description": "From raw data to a model and a short report.", "minutes": 480, "video_title": "Data Science Portfolio Project", "video_channel": "Alex The Analyst", "doc_title": "roadmap.sh AI and Data Scientist", "doc_url": "https://roadmap.sh/ai-data-scientist", "practice": "Publish a full project: data, notebook, model and report."},
                ],
            },
        ],
    },
    "cyber_security": {
        "title": "Cyber Security Roadmap",
        "keywords": ("cyber security", "cybersecurity", "cyber-security",
                     "security engineer", "penetration tester", "pentester",
                     "ethical hacker"),
        "sources": {
            "roadmap_sh": "https://roadmap.sh/cyber-security",
            "job_posts_counted": 75,
            "youtube_channels": ["freeCodeCamp.org", "Tech With Tim",
                                 "NetworkChuck"],
            "docs": ["OWASP", "MDN Web Docs", "Python Docs",
                     "Linux Journey"],
        },
        "milestones": [
            {
                "title": "IT, networking and Linux basics",
                "description": "How computers and networks actually work.",
                "items": [
                    {"title": "Networking: DNS, HTTP, ports and the OSI model", "description": "Follow a request from browser to server.", "minutes": 300, "video_title": "Networking Fundamentals", "video_channel": "NetworkChuck", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Trace a request with curl and explain each hop."},
                    {"title": "Linux command line essentials", "description": "Files, permissions, processes and SSH.", "minutes": 300, "video_title": "Linux Full Course", "video_channel": "freeCodeCamp.org", "doc_title": "Linux Journey", "doc_url": "https://linuxjourney.com/", "practice": "Set up a user, a firewall rule and a cron job on a VM."},
                    {"title": "The CIA triad and risk basics", "description": "Confidentiality, integrity, availability — and risk.", "minutes": 240, "video_title": "Cyber Security Fundamentals", "video_channel": "freeCodeCamp.org", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "Write the top 5 risks for a small online shop."},
                    {"title": "IT fundamentals: hardware, operating systems and virtualization", "description": "What a computer is made of, how operating systems work, and what a virtual machine is.", "minutes": 240, "video_title": "IT Fundamentals Course", "video_channel": "freeCodeCamp.org", "doc_title": "Linux Journey", "doc_url": "https://linuxjourney.com/", "practice": "Set up a virtual machine, install Linux on it, and explain each step."},
                ],
            },
            {
                "title": "Python and scripting for security",
                "description": "Automate the boring checks and read the logs.",
                "items": [
                    {"title": "Python basics: files, requests and JSON", "description": "Scripts that fetch, parse and report.", "minutes": 300, "video_title": "Python Full Course for Beginners", "video_channel": "freeCodeCamp.org", "video_url": "https://www.youtube.com/watch?v=rfscVS0vtbw", "doc_title": "Python Tutorial", "doc_url": "https://docs.python.org/3/tutorial/", "practice": "Write a script that flags failed logins in a log file."},
                    {"title": "Bash scripting and log analysis", "description": "grep, pipes and small scripts that find trouble.", "minutes": 240, "video_title": "Bash Scripting Tutorial", "video_channel": "NetworkChuck", "doc_title": "Linux Journey", "doc_url": "https://linuxjourney.com/", "practice": "Write a script that summarises yesterday's auth log."},
                    {"title": "Threat intelligence and OSINT basics", "description": "Learn what attackers already know about a target — legally, from public sources.", "minutes": 240, "video_title": "OSINT for Beginners", "video_channel": "NetworkChuck", "doc_title": "CISA", "doc_url": "https://www.cisa.gov/", "practice": "Build a short OSINT profile of a public company using only public sources."},
                ],
            },
            {
                "title": "Web security and the OWASP Top 10",
                "description": "The ten web flaws that show up again and again.",
                "items": [
                    {"title": "OWASP Top 10: injection and broken access control", "description": "SQL injection, XSS, and who can do what.", "minutes": 300, "video_title": "OWASP Top 10 Explained", "video_channel": "freeCodeCamp.org", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "Find and fix an injection flaw in a practice app."},
                    {"title": "Authentication, sessions and passwords", "description": "Hashing, MFA, and sessions done safely.", "minutes": 240, "video_title": "Web Authentication Explained", "video_channel": "Tech With Tim", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "List 5 ways a login flow can go wrong, with a fix each."},
                    {"title": "Hands-on: a vulnerable lab app", "description": "Break it in a lab, then patch it.", "minutes": 300, "video_title": "Hack a Practice Web App", "video_channel": "NetworkChuck", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "Exploit 3 flaws in a lab app and write up each fix."},
                    {"title": "Penetration testing: recon and scanning", "description": "Find what is running before you test anything — ports, services, versions.", "minutes": 300, "video_title": "Penetration Testing Tutorial", "video_channel": "NetworkChuck", "doc_title": "Nmap Docs", "doc_url": "https://nmap.org/", "practice": "Scan your own lab network with Nmap and list every open port you find."},
                ],
            },
            {
                "title": "Defensive security and incident response",
                "description": "Watch for attacks, and know what to do when one lands.",
                "items": [
                    {"title": "Blue team basics: logs, alerts and SIEM", "description": "Collect logs, write a detection, triage an alert.", "minutes": 300, "video_title": "Blue Team Basics", "video_channel": "NetworkChuck", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "Write a detection rule for brute-force logins."},
                    {"title": "Security tools: Nmap, Wireshark and Burp Suite", "description": "The three tools every security learner reaches for first.", "minutes": 240, "video_title": "Wireshark Tutorial for Beginners", "video_channel": "NetworkChuck", "doc_title": "Burp Suite Docs", "doc_url": "https://portswigger.net/burp", "practice": "Capture your own web traffic in Wireshark and find the login request."},
                    {"title": "Incident response: contain, fix, learn", "description": "A calm checklist for a bad day.", "minutes": 240, "video_title": "Incident Response Explained", "video_channel": "freeCodeCamp.org", "doc_title": "Linux Journey", "doc_url": "https://linuxjourney.com/", "practice": "Write a one-page incident response plan for a small team."},
                    {"title": "Cryptography basics: hashing and encryption", "description": "What hashing, TLS and keys actually guarantee.", "minutes": 240, "video_title": "Cryptography for Beginners", "video_channel": "Tech With Tim", "doc_title": "MDN HTTP overview", "doc_url": "https://developer.mozilla.org/en-US/docs/Web/HTTP", "practice": "Explain hashing vs encryption to a friend, with examples."},
                    {"title": "Malware basics and digital forensics", "description": "How malware behaves, and how to read the traces an incident leaves behind.", "minutes": 240, "video_title": "Malware Analysis for Beginners", "video_channel": "Tech With Tim", "doc_title": "SANS Institute", "doc_url": "https://www.sans.org/", "practice": "Write a one-page plan for what you would collect first after a suspected infection."},
                ],
            },
            {
                "title": "Labs, certificates and job prep",
                "description": "Proof you can do the job, not just talk about it.",
                "items": [
                    {"title": "Capture-the-flag practice", "description": "Solve beginner CTF challenges every week.", "minutes": 300, "video_title": "CTF for Beginners", "video_channel": "NetworkChuck", "doc_title": "OWASP Top 10", "doc_url": "https://owasp.org/www-project-top-ten/", "practice": "Solve 5 beginner CTF challenges and write up one solution."},
                    {"title": "CV, certs and interview practice", "description": "Security+ basics and your lab stories.", "minutes": 240, "video_title": "Cyber Security Interview Prep", "video_channel": "freeCodeCamp.org", "doc_title": "roadmap.sh Cyber Security", "doc_url": "https://roadmap.sh/cyber-security", "practice": "Write 5 stories from your labs that prove each skill."},
                ],
            },
        ],
    },
}


# ---------------------------------------------------------------------------
# Standard roadmaps library: the same TEMPLATES, served whole.
# ---------------------------------------------------------------------------

# The exact note _lighten_known_skills adds to a revision item's
# description. Kept in one place so the sub-topic builders below can
# strip it back out: sub-topics are cut from the description, and the
# note is not a topic — without stripping, the last sub-topic came
# out as "Functions. (Revision — you already know this.)" instead
# of just "Functions".
_REVISION_NOTE = " (Revision — you already know this.)"


def _without_revision_note(text):
    """Remove the revision note from a description, if it is there.

    Receives: an item description (or any text). Returns: the text
    with the revision note removed. Used when a description is cut
    into sub-topics — the note belongs on the item description
    itself, never inside a sub-topic name.
    """
    return (text or "").replace(_REVISION_NOTE, "")


def item_sub_topics(item):
    """Short sub-topic list for one roadmap item, from its own words.

    Receives: an item dict. Returns: 3-6 plain sub-topic names.
    The item's description is split on commas, semicolons and
    "and" — e.g. "Headings, links, images, forms and page
    structure." becomes ["Headings", "Links", "Images", "Forms",
    "Page structure"]. Nothing is invented about the topic: when
    the description gives fewer than 3 parts, plain generic study
    steps fill the list ("Core ideas", "Hands-on practice",
    "Check your understanding"). Never raises.
    """
    text = _without_revision_note(
        (item or {}).get("description") or "").strip().rstrip(".")
    parts = [part.strip() for part in
             re.split(r"[,;]|\sand\s", text) if part.strip()]
    sub_topics = []
    for part in parts:
        clean = part.strip().strip(".")
        if not clean:
            continue
        named = clean[:1].upper() + clean[1:]
        if named.lower() not in {s.lower() for s in sub_topics}:
            sub_topics.append(named)
    for filler in ("Core ideas", "Hands-on practice",
                   "Check your understanding"):
        if len(sub_topics) >= 3:
            break
        if filler.lower() not in {s.lower() for s in sub_topics}:
            sub_topics.append(filler)
    return sub_topics[:6]


def _stored_row_to_template(row):
    """One stored roadmap row as a template-shaped dict.

    Receives: a StandardRoadmap row. Returns: {title, keywords,
    milestones, sources} shaped exactly like a TEMPLATES entry, so
    the rest of the engine never knows where the template came
    from. Missing fields get plain defaults (an item with no
    minutes gets 30); an item's explicit "subtopics" list, when
    the row carries one, is kept as-is. Never raises — a row with
    no usable milestones still returns its shape, and the caller
    (validate_plan) rejects it if it cannot build.
    """
    milestones = []
    for milestone in (row.milestones or []):
        if not isinstance(milestone, dict):
            continue
        items = []
        for item in milestone.get("items") or []:
            if not isinstance(item, dict):
                continue
            try:
                minutes = int(item.get("minutes") or 0)
            except (TypeError, ValueError):
                minutes = 0
            clean = {
                "title": str(item.get("title") or "").strip(),
                "description": str(item.get("description") or ""),
                "minutes": minutes if minutes > 0 else 30,
                "video_title": str(item.get("video_title") or ""),
                "video_channel": str(item.get("video_channel") or ""),
                "video_url": str(item.get("video_url") or "") or None,
                "doc_title": str(item.get("doc_title") or ""),
                "doc_url": str(item.get("doc_url") or ""),
                "practice": str(item.get("practice") or ""),
            }
            subs = item.get("subtopics")
            if isinstance(subs, list):
                clean["subtopics"] = [str(sub).strip() for sub in subs
                                      if str(sub or "").strip()]
            # Interview questions ride along when present (see
            # _clean_milestones in admin_dashboard/roadmaps_admin
            # — the same round-trip rule, both ways).
            questions = item.get("interview_questions")
            if isinstance(questions, list):
                clean["interview_questions"] = [
                    str(q).strip() for q in questions
                    if str(q or "").strip()]
            items.append(clean)
        milestones.append({
            "title": str(milestone.get("title") or "").strip()
                     or "Milestone",
            "description": str(milestone.get("description") or ""),
            "items": items,
        })
    return {
        "title": row.title,
        "keywords": tuple(str(word) for word in (row.keywords or [])),
        "milestones": milestones,
        "sources": dict(row.sources or {}),
    }


def stored_templates():
    """The ACTIVE stored roadmaps, as template-shaped dicts.

    Receives: nothing. Returns: {key: template} for every
    StandardRoadmap row with is_active=True. Never raises: no
    table yet (before migration 0007 runs), no rows, or any
    database error reads as {} — the caller then falls back to
    the hardcoded templates alone. Rows are read fresh on every
    call, so an admin edit or deactivation takes effect at once
    (no per-process cache to go stale).
    """
    try:
        from roadmaps.models import StandardRoadmap

        return {row.key: _stored_row_to_template(row)
                for row in StandardRoadmap.objects.filter(is_active=True)}
    except Exception:
        return {}


def all_templates():
    """THE one template registry: hardcoded + stored.

    Receives: nothing. Returns: {key: template} — the single
    registry match_template(), standard_library() and the
    standard branch of build_roadmap() all read, so a template
    means the same thing everywhere. How it is built:
    - Start from the hardcoded TEMPLATES (the 9 curated ones).
    - An ACTIVE stored row replaces the template with its key —
      the row was seeded from that same template, so nothing
      changes until an admin edits it; an edit then takes effect
      at once, in every build and in the library.
    - A stored row with is_active=False REMOVES its key entirely
      — deactivating a template hides it from the library, from
      matching, and from standard builds (a user roadmap built
      from it earlier is untouched: it holds copied content).
    - Stored-only keys (uploads and agent-built rows) are added.
      The four vendored-only roles (full_stack, android, qa,
      technical_writer) are NOT in the registry: migration 0010
      deleted their stored rows, and the vendored snapshot files
      are not library entries — so those goals have NO standard
      build any more (a standard build for one raises the plain
      "no industry-standard template" error, and the user builds
      customised instead). The snapshots still back customised
      builds for template-less goals and still enrich a chosen
      template (_enrich_with_vendored) — neither of those is the
      library, so neither is touched here.
    Never raises — database trouble reads as TEMPLATES alone.
    """
    registry = dict(TEMPLATES)
    try:
        from roadmaps.models import StandardRoadmap

        for row in StandardRoadmap.objects.all().order_by("key"):
            if not row.is_active:
                registry.pop(row.key, None)
            else:
                registry[row.key] = _stored_row_to_template(row)
    except Exception:
        pass
    return registry


def _library_sub_topics(item):
    """Sub-topics for one library item: stored list, or derived.

    Receives: an item dict. Returns: the item's stored "subtopics"
    list when it holds at least 3 (the real roadmap.sh detail),
    else the list derived from the item's own description
    (item_sub_topics, which always pads to at least 3) — so every
    library item lists 3-6 sub-topics, even a stored topic with
    only 1-2 real ones. The built roadmap is unaffected: it reads
    the stored list as-is through item_subtopics_list.
    """
    stored = (item or {}).get("subtopics")
    if isinstance(stored, list):
        cleaned = []
        for sub in stored:
            text = str(sub or "").strip()
            if text and text.lower() not in {s.lower() for s in cleaned}:
                cleaned.append(text)
        if len(cleaned) >= 3:
            return cleaned[:6]
    return item_sub_topics(item)


def standard_library():
    """The full standard-roadmap library, from the one registry.

    Receives: nothing. Returns: a list of dicts, one per template
    in all_templates() — the 9 curated templates first, then the
    stored-only ones (agent-built and uploaded rows), in
    registry order: {key, goal, title, description, roadmap_sh_url,
    milestone_count, topic_count, milestones: [{title, description,
    duration_days, items: [{title, description, minutes,
    video_title, video_channel, video_url, doc_title, doc_url,
    practice, sub_topics}]}]}. Milestone durations split the
    84-day standard length evenly (they always add up to 84).
    This is what GET /roadmaps/standard/ returns, so the frontend
    can browse a standard without building it. An item's
    sub-topics are its stored list when it carries at least 3,
    else derived from its own description (which always pads to
    at least 3) — a stored topic with only 1-2 real sub-topics
    still shows a full study list here; the built roadmap keeps
    the real list.
    """
    library = []
    for key, template in all_templates().items():
        milestones = template["milestones"]
        count = len(milestones)
        base, extra = divmod(84, count)  # durations add up to 84
        std_milestones = []
        total_topics = 0
        for position, milestone in enumerate(milestones):
            items = []
            for item in milestone.get("items") or []:
                items.append({
                    "title": item.get("title", ""),
                    "description": item.get("description", ""),
                    "minutes": item.get("minutes", 0),
                    "video_title": item.get("video_title", ""),
                    "video_channel": item.get("video_channel", ""),
                    # Only items with a verified video carry a URL;
                    # the rest carry None, never an invented link.
                    "video_url": item.get("video_url") or None,
                    "doc_title": item.get("doc_title", ""),
                    "doc_url": item.get("doc_url", ""),
                    "practice": item.get("practice", ""),
                    # A stored item's own sub-topics win when there
                    # are at least 3 of them; with fewer (or none),
                    # derive them from the description instead, so
                    # every library item still lists 3-6 sub-topics.
                    "sub_topics": _library_sub_topics(item),
                })
            total_topics += len(items)
            std_milestones.append({
                "title": milestone.get("title", ""),
                "description": milestone.get("description", ""),
                "duration_days": base + (1 if position < extra else 0),
                "items": items,
            })
        goal = template["title"].replace(" Roadmap", "")
        library.append({
            "key": key,
            "goal": goal,
            "title": template["title"],
            "description": (f"A step-by-step plan to become a {goal}, "
                            "in learning order, with a video, docs and "
                            "practice for every topic."),
            "roadmap_sh_url": (template.get("sources") or {}).get(
                "roadmap_sh", "https://roadmap.sh"),
            "milestone_count": count,
            "topic_count": total_topics,
            "milestones": std_milestones,
        })
    return library


# ---------------------------------------------------------------------------
# Plan styles (skills-first custom roadmaps): "detailed" is the full
# deep plan; "80_20" is the 80/20 rule — the vital 20% of topics that
# cover about 80% of what job posts ask for; "custom" is the user's
# own stated requirements (focus topics, days, minutes a day).
# The 80/20 rule, stated plainly: curated items are ordered basic ->
# advanced inside each milestone, so the FIRST fifth of a milestone's
# items are its foundations — the highest-impact ones. The 80/20 plan
# keeps the first ceil(20%) of each milestone's items (at least one),
# and drops the rest. Custom keeps only items about the user's focus
# topics when any match, and at least the first item of every
# milestone (a milestone must never be emptied).
# ---------------------------------------------------------------------------

STYLE_DETAILED = "detailed"
STYLE_80_20 = "80_20"
STYLE_CUSTOM = "custom"
PLAN_STYLES = (STYLE_DETAILED, STYLE_80_20, STYLE_CUSTOM)


def _ceil_fifth(count):
    """How many items the 80/20 rule keeps out of `count` (min 1)."""
    return max(1, -(-count // 5))  # ceil(count / 5), plain integer math


def apply_style(template, style, focus_topics=None):
    """Return a copy of a template trimmed to the chosen plan style.

    Receives: a template dict (curated or LLM-drafted), a style
    ("detailed" / "80_20" / "custom"), and optional focus topics
    (words from a "custom" request, e.g. ["react", "hooks"]).
    Returns: a NEW template dict (the original is never changed).
    "detailed" returns the template untouched. "80_20" keeps the
    first fifth of each milestone's items. "custom" keeps items
    whose title or description mentions a focus topic; when the
    user gave NO focus words at all, "custom" keeps EVERYTHING —
    a custom roadmap with nothing to filter by is the whole plan,
    not a filtered one (see the note in the custom branch below).
    Never raises and never empties a milestone.
    """
    import copy

    style = (style or STYLE_DETAILED).strip()
    if style not in PLAN_STYLES or style == STYLE_DETAILED:
        return template
    trimmed = copy.deepcopy(template)
    focus = [word.lower() for word in (focus_topics or [])
             if (word or "").strip()]
    for milestone in trimmed.get("milestones") or []:
        items = milestone.get("items") or []
        if not items:
            continue
        if style == STYLE_80_20:
            keep = items[:_ceil_fifth(len(items))]
        else:  # custom: keep what matches a focus topic
            if not focus:
                # No focus words: "custom" here means "a custom
                # roadmap" — the style the generate API and chat
                # use by default since the style question was
                # removed — NOT "filter the plan down". The old
                # code fell through to items[:1] below, keeping
                # only the FIRST item of each milestone, so a
                # custom build silently dropped most of its
                # topics before the days were ever derived (a
                # Frontend build went from 28 topics to 7). With
                # nothing to filter by, keep the whole plan.
                keep = list(items)
            else:
                keep = [item for item in items
                        if any(word in (item.get("title", "") + " "
                                        + item.get("description", "")).lower()
                               for word in focus)]
                if not keep:
                    keep = items[:1]
        milestone["items"] = keep
    return trimmed


def _lighten_known_skills(template, skills):
    """Trim a template around skills the user already has.

    Receives: a template dict + the user's known skills (plain
    words like ["Python", "HTML"]). Returns: a NEW template (the
    original is never changed). Any item whose title or description
    names a known skill becomes light revision: its minutes are
    halved (never below 15) and its description says so, plainly.
    Items about new skills are untouched. A skill only matches as
    a whole word ("java" never matches "JavaScript"). Used by
    customised builds only — a standard build keeps the template
    exactly as it is.
    """
    import copy

    words = [skill.strip().lower() for skill in (skills or [])
             if (skill or "").strip()]
    if not words:
        return template
    trimmed = copy.deepcopy(template)
    for milestone in trimmed.get("milestones") or []:
        for item in milestone.get("items") or []:
            text = (item.get("title", "") + " "
                    + item.get("description", "")).lower()
            if not any(re.search(r"\b" + re.escape(word) + r"\b", text)
                       for word in words):
                continue
            item["minutes"] = max(15, int(item.get("minutes") or 60) // 2)
            if "already know" not in item.get("description", ""):
                item["description"] = (
                    item.get("description", "")
                    + _REVISION_NOTE).strip()
    return trimmed


def _focus_words(text):
    """Pull focus-topic words out of a custom-requirements sentence.

    Receives: free text like "focus on React and hooks, 8 weeks".    Returns: lowercase words worth matching against item titles
    (stop-words and numbers dropped). Used by apply_style("custom").
    """
    stop = {"focus", "on", "and", "the", "a", "an", "please", "want",
            "weeks", "week", "minutes", "day", "per", "hours", "hour",
            "more", "less", "only", "just", "for", "me", "my", "in",
            "of", "to", "with"}
    words = []
    for word in re.sub(r"[^a-z ]", " ", (text or "").lower()).split():
        if word and word not in stop and not word.isdigit() \
                and word not in words:
            words.append(word)
    return words


# Per-milestone study guidance. These are honest, generic notes
# (not invented job data): the same advice a teacher would give for
# ANY milestone, sharpened by a few keyword variants. The LLM may
# replace them with specific notes when it drafts a plan (see
# _clean_llm_template), but a curated template never needs a live
# call to have guidance on every milestone.
_MISTAKES_DEFAULT = (
    "Skipping the practice tasks and only watching videos or reading — "
    "this milestone only sticks when you build something with it."
)
_EFFECTIVE_DEFAULT = (
    "Work through the topics in order, do every practice task before "
    "moving on, then explain the milestone out loud in your own words."
)
# (words in the milestone title -> sharper mistake / effective way)
_GUIDANCE_VARIANTS = (
    (("project", "capstone", "portfolio", "build"),
     "Copying a tutorial project line by line without understanding "
     "each part — you end up with a project you cannot explain in "
     "an interview.",
     "Build the project twice: once following the guide, once from "
     "memory, changing one thing on your own."),
    (("interview", "cv", "resume", "job prep"),
     "Memorising answers word for word — interviewers notice, and "
     "one follow-up question breaks the script.",
     "Answer each question from a real project or experience of "
     "your own, in your own words, and practise it aloud."),
    (("test", "testing"),
     "Writing code first and tests never — untested code is the "
     "first thing that breaks when you change it.",
     "Write one small test before each new function, then make it "
     "pass; keep the test suite green as you go."),
    (("deploy", "docker", "cloud", "ci"),
     "Deploying once and never looking at the logs — a deploy that "
     "works on your machine can still fail live.",
     "Deploy early, check the logs after every deploy, and write "
     "down each error and its fix."),
)


def milestone_guidance(milestone):
    """Return (mistakes_to_avoid, effective_way) for one milestone.

    Receives: a milestone dict (title + description). Returns: two
    short strings. A keyword variant wins when the title mentions
    it, otherwise the plain default pair is used. Never raises.
    """
    title = ((milestone or {}).get("title") or "").lower()
    for words, mistake, way in _GUIDANCE_VARIANTS:
        if any(word in title for word in words):
            return mistake, way
    return _MISTAKES_DEFAULT, _EFFECTIVE_DEFAULT


def _guidance_for(milestone_in):
    """Guidance for one milestone: the LLM's note wins, else the rule.

    Receives: one milestone dict as the LLM (or a template) gave it.
    Returns: (mistakes_to_avoid, effective_way) — the milestone's
    own "mistakes_to_avoid" / "effective_way" fields when present
    and non-empty, else milestone_guidance() for its title.
    """
    mistakes = str((milestone_in or {}).get("mistakes_to_avoid")
                   or "").strip()
    way = str((milestone_in or {}).get("effective_way") or "").strip()
    if not mistakes or not way:
        default_mistake, default_way = milestone_guidance(milestone_in)
        mistakes = mistakes or default_mistake
        way = way or default_way
    return mistakes, way


# ---------------------------------------------------------------------------
# Day content (Task 3): every DAY carries topics, resources, a practice
# session and interview questions. The topics and their resources are
# the day's items (real links only — a video_url is stored only when
# it was verified, never invented). The practice session is the
# day's hands-on work, built from the items' own practice lines.
# The interview questions are derived from the topic titles
# themselves — plain, honest questions an interviewer could ask
# about exactly what the learner studied that day ("Explain X in
# your own words", "What is the most common mistake with X?").
# They are TEMPLATE questions, never invented job data: the LLM may
# replace them with sharper ones when it drafts a plan, but the
# offline fallback is never empty, so a day always shows all four
# parts with no live call at all.
# ---------------------------------------------------------------------------

def interview_questions_for_item(item):
    """Interview questions for one topic, from its own title.

    Receives: an item dict. Returns: a list of 3 plain questions
    about that topic. A stored "interview_questions" list wins
    (set by the LLM when it drafted the plan, or by a hand edit);
    otherwise the three template questions below are built from
    the item's title — never empty, never invented links, never
    about a topic the learner did not study. Never raises.
    """
    stored = (item or {}).get("interview_questions")
    if isinstance(stored, list):
        cleaned = [str(q).strip() for q in stored
                   if str(q or "").strip()]
        if cleaned:
            return cleaned[:6]
    title = ((item or {}).get("title") or "").strip() or "this topic"
    return [
        f"Explain {title} in your own words — what is it, and "
        "when would you use it?",
        f"What is the most common mistake people make with {title}, "
        "and how do you avoid it?",
        f"How would you use {title} in a real project? Walk through "
        "an example.",
    ]


def day_content(items):
    """A day's practice session, interview questions and resources.

    Receives: the day's items (item dicts, as stored on the
    milestone). Returns: {practice_session, interview_questions,
    resources} — the practice session is one plain paragraph made
    of the items' own practice lines ("Practice session: do X,
    then Y"), the interview questions are the items' questions
    in order (see interview_questions_for_item), and resources are
    the items' real doc/video links, de-duplicated by URL (a
    video with no verified URL is listed by title with no link,
    never with an invented one). A day WITH topics is never
    empty; a day with NO topics returns empty fields honestly
    (see below). Never raises.
    """
    items = [item for item in (items or []) if isinstance(item, dict)]
    if not items:
        # A day with no topics (a non-working day, or a day past
        # the last item): there is nothing to practise and no
        # question to ask about it. Say so honestly, with empty
        # fields — the Roadmap page shows its plain "no practice
        # session yet" / "no interview questions yet" notes for
        # them — instead of inventing a "0 minutes" practice
        # session about topics the day does not have.
        return {"practice_session": "", "interview_questions": [],
                "resources": []}
    total_minutes = sum(int(item.get("minutes") or 0) for item in items)
    practices = []
    for item in items:
        practice = (item.get("practice") or "").strip()
        if practice and practice not in practices:
            practices.append(practice)
    if practices:
        practice_session = (
            f"Practice session (about {total_minutes} minutes): "
            + " ".join(practices))
    else:
        titles = ", ".join(item.get("title", "") for item in items)
        practice_session = (
            f"Practice session (about {total_minutes} minutes): "
            f"build a small example using {titles or 'today’s topics'}, "
            "then explain each step out loud in your own words.")
    questions = []
    for item in items:
        for question in interview_questions_for_item(item):
            if question not in questions:
                questions.append(question)
    if not questions:
        questions = ["What did you learn today, and how would you "
                     "explain it to someone else?"]
    resources = []
    seen_urls = set()
    for item in items:
        video_url = (item.get("video_url") or "").strip()
        if video_url and video_url not in seen_urls:
            seen_urls.add(video_url)
            resources.append({
                "title": item.get("video_title") or item.get("title", ""),
                "url": video_url,
                "kind": "video",
            })
        elif (item.get("video_title") or "").strip():
            # A named video with no verified URL: listed by title
            # with no link, so the panel can offer a search — never
            # an invented URL.
            resources.append({
                "title": item.get("video_title") or "",
                "url": "",
                "kind": "video",
            })
        doc_url = (item.get("doc_url") or "").strip()
        if doc_url.startswith("http://") \
                or doc_url.startswith("https://"):
            if doc_url not in seen_urls:
                seen_urls.add(doc_url)
                resources.append({
                    "title": item.get("doc_title") or "Guide",
                    "url": doc_url,
                    "kind": "doc",
                })
    return {
        "practice_session": practice_session,
        "interview_questions": questions,
        "resources": resources,
    }

def match_template(goal_text):
    """Find the curated template for a goal, or (None, None).

    Receives: goal text like "AI Engineer" (or ""). Returns:
    (template_key, template dict) on a keyword match, else
    (None, None) — deliberately NO fallback here, so callers can
    tell "no template for this goal" from "a template matched".
    Dict order is the tie-break: a goal matching two templates
    takes the one listed first (e.g. "data science" is a keyword
    of data_science, which sits before data_analyst — and
    data_analyst no longer lists "data science" at all).
    When no keyword matches exactly, a typo-tolerant match is
    tried (knowledge.retrieve.fuzzy_goal_score — the same rule
    the vendored roadmaps use): "But AI Enginer" still finds the
    AI Engineer template, "Frondend Developer" still finds
    Frontend, and stray leading words ("But", "please") are
    ignored. A goal is matched only when it is close enough AND
    clearly the closest one (FUZZY_MIN_SCORE / FUZZY_MIN_MARGIN):
    "engineer" alone, "data" alone, "blockchain developer" and
    "Underwater Basket Weaving" match nothing — the caller asks
    the user instead of silently building a different goal's
    roadmap (Bug 1).
    """
    lowered = (goal_text or "").lower()
    if not lowered.strip():
        return None, None
    # The one registry: hardcoded templates + active stored rows
    # (an admin upload or edit matches here too) — never TEMPLATES
    # alone, or an uploaded template could never be picked by goal.
    registry = all_templates()
    for key, template in registry.items():
        if any(word in lowered for word in template["keywords"]):
            return key, template
    # No exact keyword hit — try the typo-tolerant match. The
    # scorer is imported lazily, like the rest of the knowledge
    # base, so importing this engine never needs the files.
    try:
        from knowledge.retrieve import (
            FUZZY_MIN_MARGIN,
            FUZZY_MIN_SCORE,
            fuzzy_goal_score,
        )
    except Exception:
        return None, None
    scored = []
    for key, template in registry.items():
        names = [template["title"].replace(" Roadmap", "")]
        names.extend(template["keywords"])
        best = max((fuzzy_goal_score(goal_text, name)
                    for name in names), default=0.0)
        scored.append((best, key))
    scored.sort(key=lambda row: (-row[0], row[1]))
    if not scored:
        return None, None
    best = scored[0][0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if best >= FUZZY_MIN_SCORE and best - second >= FUZZY_MIN_MARGIN:
        key = scored[0][1]
        return key, registry[key]
    return None, None


def get_template(goal_text):
    """Pick the template that best matches a goal string.

    Receives: goal text like "Frontend Developer" (or ""). Returns:
    (template_key, template dict). The Frontend fallback is ONLY
    for an empty goal — a named goal with no template must NOT be
    silently swapped for Frontend; callers that need to know use
    match_template() and handle the None case (LLM draft, or one
    clarifying question) instead.
    """
    key, template = match_template(goal_text)
    if template is not None:
        return key, template
    return "frontend", TEMPLATES["frontend"]


def item_subtopics_list(item):
    """The sub-topic list for one roadmap item, stored or derived.

    Receives: an item dict. Returns: the sub-topic names. When the
    item carries an explicit "subtopics" list (set by the RAG
    enrichment below, or by a hand edit), that list wins — it holds
    the real roadmap.sh sub-topics, in order, ALL of them (a
    roadmap.sh topic can have 10+ sub-topics, and cutting the list
    would make the panel and the edit endpoints disagree about how
    many sub-topics exist). Otherwise the list is derived from the
    item's own description, exactly as before (item_sub_topics).
    Never raises.
    """
    stored = (item or {}).get("subtopics")
    if isinstance(stored, list):
        # An explicit list wins — even an empty one. A vendored
        # topic with no sub-topics in roadmap.sh shows none, rather
        # than junk derived from the item's description ("Learn
        # HTML — part of the ... roadmap" is not a sub-topic).
        # Items with NO "subtopics" key at all still derive theirs
        # from the description, exactly as before.
        cleaned = []
        for sub in stored:
            text = str(sub or "").strip()
            if text and text.lower() not in {s.lower() for s in cleaned}:
                cleaned.append(text)
        return cleaned
    return item_sub_topics(item)


# ---------------------------------------------------------------------------
# RAG: vendored roadmap.sh knowledge (backend/knowledge/).
#
# Decision: storage is vendored JSON files in the repo; retrieval is
# a LOCAL keyword/BM25-style retriever over those files
# (knowledge/retrieve.py). No embeddings, no external API key, no
# runtime scraping, no fetch at request time — deterministic and
# fully offline. The retriever is imported lazily (inside the
# functions that use it) so importing this engine never needs the
# knowledge files to exist.
# ---------------------------------------------------------------------------

def _vendored_snapshot(goal_text):
    """The vendored roadmap.sh snapshot for a goal, or None.

    Receives: goal text. Returns: the snapshot dict, or None when
    no vendored roadmap matches. Never raises — a missing knowledge
    folder reads as "no vendored roadmap", and the caller falls
    back to the curated template / LLM draft as before.
    """
    try:
        from knowledge.retrieve import find_roadmap

        return find_roadmap(goal_text)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Deep research for a NEW roadmap (Task 2) + stored-roadmap freshness
# (Task 4). The research order is fixed and honest — Tavily-first
# (24 Nov 2026): fresh web research on EVERY build, even when a
# good stored roadmap exists:
#   1. Tavily web research (knowledge/tavily — real guides, skill
#      lists, learning resources and job requirements from the
#      live web). Attempted first, every time.
#   2. the LIVE roadmap.sh page for the goal (knowledge/live_fetch —
#      the public JSON roadmap.sh serves; only real fetched content),
#      plus live job-listing pages (LinkedIn / Indeed-style search
#      pages the agent names for the goal — only real fetched text).
#   3. our own stored roadmaps LAST, as FALLBACK / SUPPLEMENTARY
#      ONLY: a good roadmap our own system already built and stored
#      (an ACTIVE agent-built StandardRoadmap row for the goal, or
#      the user's own Active Roadmap for the goal). They are still
#      looked up and returned, so the draft can cross-check against
#      them — but they NEVER cause the web research above to be
#      skipped.
# The vendored roadmap.sh snapshot is NOT a research source any
# more: it still exists as a build fallback (a template-less goal
# builds straight from it, and build_standard_plan falls back to
# it), but research never reads it — a stored roadmap or the live
# web says what to teach, not a pinned file.
# A live fetch that fails is logged in live_fetch and recorded here
# as status "failed" — the build then uses the other sources, and
# NEVER invents content to fill the gap. The sources actually used
# are recorded on the built roadmap (plan["sources"]["research"]),
# so anyone can see what the plan was researched from.
# ---------------------------------------------------------------------------

def _has_real_items(milestones):
    """True when milestones hold at least one real item.

    Receives: milestones in template shape [{title, items:
    [{title, minutes, ...}]}] (a stored row's raw milestones, or
    a user roadmap's milestones). Returns: True when at least one
    item has a non-empty title AND minutes above 0 — that is what
    "good" means for a stored roadmap: real topics with real
    time on them, not an empty shell or generic filler. Never
    raises.
    """
    try:
        for milestone in (milestones or []):
            if not isinstance(milestone, dict):
                continue
            for item in milestone.get("items") or []:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                try:
                    minutes = int(item.get("minutes") or 0)
                except (TypeError, ValueError):
                    minutes = 0
                if title and minutes > 0:
                    return True
        return False
    except Exception:
        return False


def _agent_built_stored_roadmap(goal_text):
    """The matching agent-built stored roadmap, or None.

    Receives: goal text. Returns: the matching ACTIVE
    StandardRoadmap row with source="agent", as a template-shaped
    dict (via _stored_row_to_template) — or None when there is no
    match, the row is not agent-built, it is inactive, or it holds
    no real milestones (an empty or rough row counts as missing,
    so the research falls through to Tavily). Never raises.
    """
    try:
        key, _template = match_template(goal_text)
        if not key:
            return None
        from roadmaps.models import StandardRoadmap

        row = StandardRoadmap.objects.filter(
            key=key, source="agent", is_active=True).first()
        if row is None:
            return None
        if not _has_real_items(row.milestones or []):
            return None
        return _stored_row_to_template(row)
    except Exception:
        return None


def _user_roadmap_for_goal(user, goal_text):
    """The user's own Active roadmap for a goal, or None.

    Receives: a User + goal text. Returns: {"title", "milestones":
    [{title, items: [the milestone's raw item dicts]}]} for the
    user's Active Roadmap whose goal matches — the title names
    the goal (title minus a trailing " Roadmap",
    case-insensitive) or its standard_key is the matched template
    key for the goal — and which holds at least one milestone
    with at least one real item. Or None when there is no such
    roadmap. Never raises.
    """
    try:
        from roadmaps.models import Roadmap

        goal = (goal_text or "").strip().lower()
        key, _template = match_template(goal_text)
        for roadmap in Roadmap.objects.filter(
                user=user,
                status=Roadmap.Status.ACTIVE).order_by("-updated_at"):
            title = (roadmap.title or "").strip()
            if title.lower().endswith(" roadmap"):
                title_goal = title[:-len(" Roadmap")].strip().lower()
            else:
                title_goal = title.lower()
            if (title_goal != goal and title.lower() != goal
                    and not (key and (roadmap.standard_key or "")
                             == key)):
                continue
            milestones = []
            for milestone in roadmap.milestones.all():
                items = [item for item in (milestone.items or [])
                         if isinstance(item, dict)]
                if items:
                    milestones.append({
                        "title": milestone.title,
                        "items": items,
                    })
            if not _has_real_items(milestones):
                continue
            return {"title": title, "milestones": milestones}
        return None
    except Exception:
        return None


def _milestones_prompt_text(milestones):
    """Milestones as plain prompt text: "Milestone: item, item".

    Receives: milestones [{title, items: [{title, ...}]}] in
    template or user-roadmap shape. Returns: one block of text —
    each milestone's title followed by its item titles, in order
    — or "" when there is nothing to show. Titles only: no
    minutes, no links, so the draft sees the plan's shape, not
    its bookkeeping. Never raises.
    """
    try:
        bits = []
        for milestone in (milestones or []):
            if not isinstance(milestone, dict):
                continue
            items = []
            for item in milestone.get("items") or []:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                if title:
                    items.append(title)
            if not items:
                continue
            bits.append(
                f"{(milestone.get('title') or 'Milestone').strip()}: "
                + ", ".join(items))
        return "; ".join(bits)
    except Exception:
        return ""


def _db_roadmap_prompt_text(research):
    """The stored roadmaps in a research result, as prompt text.

    Receives: a research_roadmap() result (or None). Returns: the
    agent-built stored roadmap's milestones first, then the user's
    own roadmap's milestones (when both are there, both cross-check
    the draft — supplementary reference only, never the primary
    grounding) — each as "Milestone: item, item" text — or "" when
    the research holds no stored roadmap. Capped, so a long
    stored plan cannot blow up the draft prompt. Never raises.
    """
    try:
        research = research or {}
        bits = []
        stored = research.get("stored_roadmap") or {}
        text = _milestones_prompt_text(stored.get("milestones") or [])
        if text:
            bits.append(text)
        user_roadmap = research.get("user_roadmap") or {}
        text = _milestones_prompt_text(
            user_roadmap.get("milestones") or [])
        if text:
            bits.append(text)
        return "; ".join(bits)[:_DB_GROUNDING_CHARS]
    except Exception:
        return ""

def research_roadmap(goal_text, live=True, user=None):
    """Research a goal from every source, and record what was used.

    Receives: goal text + live=True to try the network (live=False
    is the offline path: our own stored roadmaps only) + an
    optional user (only then is the user's own Active roadmap
    checked). Returns: {live, jobs, tavily, stored_roadmap,
    user_roadmap, sources_used} — the live roadmap.sh data (or
    None), the job-listing text (or None), the Tavily sources, the
    agent-built stored template (or None), the user's own roadmap
    (or None), and sources_used, a list of {kind, url, status,
    detail} with status "used" / "failed" / "missing" for EVERY
    source tried. Order (24 Nov 2026, Tavily-first): Tavily FIRST
    — fresh web research every time, even when a good stored
    roadmap exists for the goal — then live roadmap.sh + job
    listings, then the stored roadmaps, which are FALLBACK /
    SUPPLEMENTARY ONLY: they are still looked up and returned,
    but they NEVER cause the web research to be skipped. Never
    raises: a fetch module that cannot even be imported reads as
    "failed", exactly like a dead network.
    """
    sources_used = []
    stored_roadmap = None
    user_roadmap = None
    # 1) FIRST: Tavily web research — the live web beyond
    # roadmap.sh: real guides, skill lists and learning resources,
    # including what employers ask for. It runs BEFORE roadmap.sh
    # and job listings, and it is ATTEMPTED even when a stored
    # roadmap exists for the goal (a stored plan must never
    # short-circuit fresh research). Best-effort like the other
    # live sources: a missing key or a failed call is recorded in
    # sources_used and the build goes on with the stored roadmaps.
    # The import is lazy, like the live_fetch imports below, so a
    # missing Tavily module reads as "failed", exactly like a dead
    # network — never an import-time crash.
    tavily_sources = []
    if live:
        try:
            from knowledge.tavily import research_with_tavily

            tavily = research_with_tavily(goal_text)
            tavily_sources = tavily.get("sources") or []
            sources_used.extend(tavily.get("sources_used") or [])
        except Exception:
            sources_used.append({
                "kind": "tavily", "url": "", "status": "failed",
                "detail": "Tavily research could not run",
            })
        # Fewer than the 5 distinct sources the draft aims for:
        # say so plainly and build from what exists — never pad
        # with an invented source. Tavily itself records this
        # note; this covers a stubbed / older result that did
        # not, so the shortfall is never silent.
        if 0 < len(tavily_sources) < 5 and not any(
                "distinct source" in (entry.get("detail") or "")
                for entry in sources_used
                if entry.get("kind") == "tavily"):
            sources_used.append({
                "kind": "tavily", "url": "", "status": "used",
                "detail": (f"only {len(tavily_sources)} distinct "
                           "source(s) found — fewer than the 5 "
                           "expected"),
            })
    # 2) SECOND: live roadmap.sh + job listings, exactly as before.
    live_data = None
    if live:
        try:
            from knowledge.live_fetch import fetch_roadmap_sh

            live_data = fetch_roadmap_sh(goal_text)
        except Exception:
            live_data = None
        if live_data is not None:
            sources_used.append({
                "kind": "live roadmap.sh",
                "url": live_data.get("source_url", ""),
                "status": "used",
                "detail": ("live roadmap.sh "
                           f"({len(live_data.get('topics') or [])} "
                           "topics, updated "
                           f"{live_data.get('updated_at') or 'unknown'})"),
            })
        else:
            sources_used.append({
                "kind": "live roadmap.sh", "url": "", "status": "failed",
                "detail": ("live fetch failed — built from the "
                           "other sources"),
            })
    jobs = None
    if live:
        try:
            from knowledge.live_fetch import fetch_job_requirements

            jobs = fetch_job_requirements(goal_text)
        except Exception:
            jobs = None
        if jobs is not None:
            sources_used.append({
                "kind": "job listings",
                "url": jobs.get("source_url", ""),
                "status": "used",
                "detail": (f"{jobs.get('site', 'job site')} job search "
                           f"({len(jobs.get('titles') or [])} job titles "
                           "read)"),
            })
        else:
            sources_used.append({
                "kind": "job listings", "url": "", "status": "failed",
                "detail": ("job-listing pages could not be read — "
                           "built from Tavily and roadmap.sh alone"),
            })
    # 3) LAST: our own stored roadmaps — an ACTIVE agent-built
    # StandardRoadmap row for the goal, and (when a user is given)
    # the user's own Active Roadmap for the goal. They are
    # FALLBACK / SUPPLEMENTARY ONLY: they are still looked up and
    # returned in the dict, so the draft can cross-check against
    # them, but they never skip the web research above — the
    # Tavily, roadmap.sh and job entries are already recorded by
    # the time this runs. A stale stored row is no reason to skip
    # Tavily either: freshness is a separate rule (see
    # STORED_ROADMAP_MAX_AGE_DAYS), and fresh research runs
    # regardless of the row's age.
    try:
        stored_roadmap = _agent_built_stored_roadmap(goal_text)
    except Exception:
        stored_roadmap = None
    if stored_roadmap is not None:
        sources_used.append({
            "kind": "stored roadmap (agent-built)",
            "url": "",
            "status": "used",
            "detail": ("agent-built roadmap found — stored for "
                       "reference only, fresh web research used "
                       "first"),
        })
    else:
        sources_used.append({
            "kind": "stored roadmap", "url": "", "status": "missing",
            "detail": "no agent-built roadmap for this goal",
        })
    if user is not None:
        try:
            user_roadmap = _user_roadmap_for_goal(user, goal_text)
        except Exception:
            user_roadmap = None
        if user_roadmap is not None:
            sources_used.append({
                "kind": "user roadmap",
                "url": "",
                "status": "used",
                "detail": ("your own roadmap for this goal found — "
                           "stored for reference only, fresh web "
                           "research used first"),
            })
        else:
            sources_used.append({
                "kind": "user roadmap", "url": "",
                "status": "missing",
                "detail": "no active roadmap for this goal",
            })
    return {"live": live_data, "jobs": jobs,
            "tavily": tavily_sources,
            "stored_roadmap": stored_roadmap,
            "user_roadmap": user_roadmap,
            "sources_used": sources_used}


# Freshness rule for STORED roadmaps (Task 4): a saved roadmap is
# trusted as-is only while it is fresh. A stored StandardRoadmap
# older than this many days is re-validated against roadmap.sh /
# the job sources before it is reused to build anything — the
# field it was built from may be out of date (a framework renamed,
# a tool replaced), and a stale plan taught as current is worse
# than no plan. 90 days is the rule: a quarter of a year — long
# enough that an admin is not re-checking every week, short enough
# that a roadmap cannot quietly go a year out of date. The number
# lives in this ONE constant, so changing the rule is one edit.
STORED_ROADMAP_MAX_AGE_DAYS = 90


def stored_roadmap_age_days(row):
    """How old a stored roadmap row is, in whole days.

    Receives: a StandardRoadmap row. Returns: the age in days
    (0 when updated_at is missing — a row with no date is treated
    as fresh, never as ancient). Never raises.
    """
    try:
        from django.utils import timezone

        updated = getattr(row, "updated_at", None)
        if updated is None:
            return 0
        now = timezone.now()
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=now.tzinfo)
        return max(0, (now - updated).days)
    except Exception:
        return 0


def stored_roadmap_is_stale(row):
    """True when a stored roadmap is older than the freshness rule.

    Receives: a StandardRoadmap row. Returns: True when its age is
    over STORED_ROADMAP_MAX_AGE_DAYS — it must be re-validated
    before reuse (see refresh_stale_stored_roadmap). Never raises.
    """
    return stored_roadmap_age_days(row) > STORED_ROADMAP_MAX_AGE_DAYS


def _live_to_milestones(live, goal_text):
    """Live roadmap.sh topics as stored-template milestones.

    Receives: the live fetch dict (topics in roadmap.sh order) +
    the goal. Returns: milestones in stored-template shape
    (chunks of ~6 topics, the same grouping _vendored_template
    uses — the milestone takes its first topic's name, so no
    heading is ever invented). Items carry the live sub-topics,
    180 minutes each, and a plain practice line. Never raises.
    """
    topics = (live or {}).get("topics") or []
    milestones = []
    for start in range(0, len(topics), 6):
        group = topics[start:start + 6]
        if not group:
            continue
        items = [{
            "title": node.get("title", ""),
            "description": (f"Learn {node.get('title', '')} — part "
                            f"of the {goal_text} roadmap, in the "
                            "order roadmap.sh teaches it."),
            "minutes": 180,
            "video_title": "",
            "video_channel": "",
            "video_url": "",
            "doc_title": f"{node.get('title', '')} guide",
            "doc_url": (live.get("source_url") or "https://roadmap.sh"),
            "practice": f"Practise: {node.get('title', '')}.",
            "subtopics": list(node.get("subtopics") or []),
        } for node in group if (node.get("title") or "").strip()]
        if not items:
            continue
        milestones.append({
            "title": group[0].get("title", "Topics"),
            "description": "Covers: " + ", ".join(
                item["title"] for item in items) + ".",
            "items": items,
        })
    return milestones


def refresh_stale_stored_roadmap(row):
    """Re-validate a stale stored roadmap from current sources.

    Receives: a StandardRoadmap row that stored_roadmap_is_stale
    says is old. Returns: True when the row was refreshed (its
    milestones were rebuilt from a current source and updated_at
    bumped), False when nothing current could be fetched — the row
    is then left exactly as it was, and the caller still uses it
    (a stale plan beats no plan, and the age is visible on the
    row). Sources are tried in order: the LIVE roadmap.sh page
    first (today's structure), then the vendored snapshot for the
    key. Never raises.
    """
    goal = (row.title or "").replace(" Roadmap", "") or row.key
    milestones = None
    source_note = ""
    try:
        from knowledge.live_fetch import fetch_roadmap_sh

        live = fetch_roadmap_sh(goal)
    except Exception:
        live = None
    if live is not None and live.get("topics"):
        milestones = _live_to_milestones(live, goal)
        source_note = f"live roadmap.sh ({live.get('source_url', '')})"
    if not milestones:
        snapshot = _vendored_snapshot(goal)
        if snapshot is None:
            try:
                from knowledge.retrieve import stored_snapshot

                snapshot = stored_snapshot(row.key)
            except Exception:
                snapshot = None
        if snapshot is not None:
            template = _vendored_template(snapshot, goal)
            if template is not None:
                milestones = template.get("milestones") or []
                source_note = "vendored roadmap.sh snapshot"
    if not milestones:
        return False  # nothing current to refresh from — keep the row
    row.milestones = milestones
    sources = dict(row.sources or {})
    sources["refreshed_from"] = source_note
    row.sources = sources
    row.save(update_fields=["milestones", "sources", "updated_at"])
    return True


def _refresh_template_if_stale(key):
    """A fresh template for a stored key, or None.

    Receives: a template key. Returns: the template-shaped dict
    for that key AFTER refreshing its stored row when it is stale
    (see refresh_stale_stored_roadmap), or None when there is no
    stored row for the key, or it is fresh, or the refresh failed.
    build_roadmap calls this after picking its template, so a
    stale admin template is re-validated before it is ever used
    to build a user's roadmap. Never raises.
    """
    if not key:
        return None
    try:
        from roadmaps.models import StandardRoadmap

        row = StandardRoadmap.objects.filter(key=key).first()
    except Exception:
        return None
    if row is None or not stored_roadmap_is_stale(row):
        return None
    if not refresh_stale_stored_roadmap(row):
        return None
    try:
        row.refresh_from_db()
        return _stored_row_to_template(row)
    except Exception:
        return None


def _vendored_template(snapshot, goal_text):
    """Build a template-shaped plan from vendored roadmap.sh topics.

    Receives: a vendored snapshot + the goal it was found for.
    Returns: a template dict shaped exactly like a curated one
    {title, keywords, milestones, sources}, or None when the
    snapshot has no topics. The vendored topics are flat (roadmap.sh
    shows one ordered list), so they are grouped into 5-6
    milestones of about 6 topics each, in roadmap.sh order — the
    milestone takes the first topic's name, so the grouping never
    invents a heading. Every item carries its real roadmap.sh
    sub-topics (explicit "subtopics"), its real resource links, and
    a real YouTube URL ONLY when the vendored content published one
    (kind "video", youtube.com/watch) — otherwise no video_url at
    all, never an invented link. Used when a goal has a vendored
    roadmap but no curated template (Full-Stack, Android, QA,
    Technical Writer), so those goals now build fully offline.
    """
    topics = (snapshot or {}).get("topics") or []
    if not topics:
        return None
    # The vendored file stores topics as {title, subtopics: [{id,
    # title}], links} — normalise to the {topic, subtopics: [str],
    # links} shape the rest of this function (and retrieve.py)
    # uses, so titles never come back empty.
    topics = [{
        "topic": (node.get("title") or "").strip(),
        "subtopics": [
            (sub.get("title") or "").strip()
            if isinstance(sub, dict) else str(sub)
            for sub in node.get("subtopics") or []],
        "links": node.get("links") or [],
    } for node in topics]
    # roadmap.sh lists some topics twice (QA lists "Repo Hosting
    # Services" twice) and validate_plan rejects duplicate item
    # titles, so a goal with a repeated title cannot build at all.
    # De-duplicate HERE, at conversion time — never by editing the
    # vendored file, or the next refresh would bring the duplicate
    # back. First occurrence wins; a later one merges its
    # sub-topics (new ones only, in order) and links (new URLs
    # only) into it, so no content is lost. Empty titles are left
    # alone (they were never de-duplicated before).
    seen = {}
    deduped = []
    for node in topics:
        key = (node.get("topic") or "").strip().lower()
        if not key:
            deduped.append(node)
            continue
        if key in seen:
            first = seen[key]
            have_subs = {(s or "").strip().lower()
                         for s in first.get("subtopics") or []}
            for sub in node.get("subtopics") or []:
                if (sub or "").strip().lower() not in have_subs:
                    first.setdefault("subtopics", []).append(sub)
                    have_subs.add((sub or "").strip().lower())
            have_urls = {(l.get("url") or "").strip()
                         for l in first.get("links") or []}
            for link in node.get("links") or []:
                if (link.get("url") or "").strip() not in have_urls:
                    first.setdefault("links", []).append(link)
                    have_urls.add((link.get("url") or "").strip())
            continue
        seen[key] = node
        deduped.append(node)
    topics = deduped
    # De-duplicate each topic's own sub-topics too (roadmap.sh
    # repeats some, e.g. Cypress in QA), keeping the first.
    for node in topics:
        seen_subs = set()
        kept = []
        for sub in node.get("subtopics") or []:
            key = (sub or "").strip().lower()
            if key and key not in seen_subs:
                seen_subs.add(key)
                kept.append(sub)
        node["subtopics"] = kept
    if not any(node["topic"] for node in topics):
        return None
    goal = (goal_text or "").strip() or snapshot.get("title", "Roadmap")
    title = f"{goal} Roadmap" if "roadmap" not in goal.lower() else goal
    # Milestones: chunks of ~6 topics, so a 30-topic roadmap makes
    # 5 milestones and a 60-topic one makes 6-10 — never one giant
    # milestone, never a milestone with a single topic either.
    chunk = 6
    milestones = []
    for start in range(0, len(topics), chunk):
        group = topics[start:start + chunk]
        first = group[0].get("topic", "Topics")
        items = []
        for node in group:
            video_title, video_channel, video_url = "", "", None
            doc_title, doc_url = "", "https://roadmap.sh"
            for link in node.get("links") or []:
                url = (link.get("url") or "").strip()
                if not url:
                    continue
                if link.get("kind") == "video" \
                        and "youtube.com/watch" in url:
                    # A real YouTube URL published by roadmap.sh's
                    # own content — the only videos ever embedded.
                    video_title = link.get("title", "")
                    video_url = url
                elif link.get("kind") == "article" and not doc_title:
                    doc_title = link.get("title", "")
                    doc_url = url
            items.append({
                "title": node.get("topic", ""),
                "description": (
                    f"Learn {node.get('topic', '')} — part of the "
                    f"{goal} roadmap, in the order roadmap.sh teaches it."),
                "minutes": 180,
                "video_title": video_title,
                "video_channel": video_channel,
                "video_url": video_url,
                "doc_title": doc_title or f"{node.get('topic', '')} guide",
                "doc_url": doc_url,
                "practice": f"Practise: {node.get('topic', '')}.",
                "subtopics": [sub for sub in node.get("subtopics") or []],
            })
        milestones.append({
            "title": f"{first}",
            "description": "Covers: " + ", ".join(
                item["title"] for item in items) + ".",
            "items": items,
        })
    return {
        "title": title,
        "keywords": (goal.lower(),),
        "milestones": milestones,
        "sources": {
            "roadmap_sh": snapshot.get("source_url", "https://roadmap.sh"),
            "job_posts_counted": 0,  # honest: no job posts counted
            "youtube_channels": [],
            "docs": ["roadmap.sh"],
        },
    }


# Words that say nothing about a topic, so they must never
# count as a match: "and", "the", "what", "basics", "learn" and
# the like. Without this, one shared filler word was enough to
# attach a whole foreign sub-topic list — "NumPy arrays and
# Pandas tables" matched "AI Safety and Ethics" on the word
# "and" alone, and "How the internet works" matched "Learn the
# Basics" on "the" alone.
_STOPWORDS = frozenset({
    "and", "the", "for", "with", "from", "into", "over", "under",
    "what", "are", "you", "your", "how", "why", "when", "use",
    "using", "this", "that", "learn", "basics", "about",
})


def _topic_match_words(title):
    """Meaningful words of a title, for matching vendored topics.

    Words shorter than 3 letters are dropped ("AI", "x"), and so
    are the stopwords above — what is left are the words that
    actually say what the topic is about ("numpy", "pandas",
    "safety"). Used only by _enrich_with_vendored below.
    """
    words = [word for word in re.findall(r"[a-z0-9][a-z0-9+#.]*",
                                         (title or "").lower())
             if len(word) > 2 and word not in _STOPWORDS]
    return set(words)


def _enrich_with_vendored(template, goal_text):
    """Enrich a template with vendored roadmap.sh sub-topics.

    Receives: a template dict + the goal. Returns: a NEW template
    (the original is never changed). What it does, and what it
    never does: every template item whose title matches a vendored
    topic (shared words) gains that topic's real sub-topics as an
    explicit "subtopics" list — the structure (titles, order,
    minutes, item COUNT) is untouched, only the detail underneath
    gets deeper. This stays on purpose: it enriches a plan AFTER
    a template was already chosen — it is not part of the research
    chain that picks or generates the roadmap, so the vendored
    snapshot leaving research_roadmap does not touch it. It never appends items: a curated template's
    verified structure is the base, and the customised build must
    keep exactly the template's items (the light-revision rule for
    known skills depends on it). Goals with no curated template
    don't come through here at all — they build straight from the
    vendored snapshot (_vendored_template). Never raises: no
    vendored snapshot means the template comes back unchanged.
    """
    import copy

    snapshot = _vendored_snapshot(goal_text)
    if snapshot is None:
        return template
    enriched = copy.deepcopy(template)
    # Vendored topic title -> its sub-topic list, keyed by words.
    # The vendored file stores {title, subtopics: [{id, title}]} —
    # read "title", and flatten sub-topics to plain strings.
    vendored = []
    for node in snapshot.get("topics") or []:
        v_title = (node.get("title") or "").strip()
        v_subs = [
            (sub.get("title") or "").strip()
            if isinstance(sub, dict) else str(sub)
            for sub in node.get("subtopics") or []]
        vendored.append((v_title, _topic_match_words(v_title), v_subs))
    flat_items = []
    for milestone in enriched.get("milestones") or []:
        for item in milestone.get("items") or []:
            flat_items.append(item)
    for item in flat_items:
        words = _topic_match_words(item.get("title", ""))
        best, best_shared = None, 0
        for index, (v_title, v_words, v_subs) in enumerate(vendored):
            shared = len(words & v_words)
            if shared > best_shared:
                best, best_shared = index, shared
        # A match needs real evidence, not one shared word: two
        # shared meaningful words, or the vendored topic is a
        # single meaningful word ("HTML", "React", "Python") and
        # that word is shared. One shared word on a multi-word
        # topic is not a match — "model", "data" and "design" are
        # real words, but on their own they attached the wrong
        # list ("Exploratory data analysis" took the "Choosing
        # the Right Model" sub-topics on "model" alone, and
        # "NumPy arrays and Pandas tables" took the "AI Safety
        # and Ethics" sub-topics on "and" alone). An item with
        # no real match simply keeps no "subtopics" key, and the
        # page then derives honest sub-topics from the item's
        # own description instead of showing a foreign list.
        if best is None or not vendored[best][2]:
            continue
        v_words = vendored[best][1]
        if best_shared >= 2 or (len(v_words) == 1
                                and best_shared == 1):
            item["subtopics"] = list(vendored[best][2])
    return enriched


def _derive_detailed_subtopics(item, goal_text=""):
    """Derive 4-6 concrete, sequential self-study sub-topics for a module.

    Splits the module's description into distinct concepts, pulls key parts
    from the title, and appends hands-on practice + self-assessment so no
    module is ever left with 0-2 vague items when divided across days.
    """
    title = str(item.get("title") or "").strip()
    desc = str(item.get("description") or "").strip()
    practice = str(item.get("practice") or "").strip()

    subs = []
    seen = set()

    def _add(text):
        cleaned = str(text or "").strip(" .,-;:")
        if not cleaned or len(cleaned) < 3:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            subs.append(cleaned[0].upper() + cleaned[1:])

    # 1) Keep any existing explicit sub-topics first.
    for existing in (item.get("subtopics") or []):
        _add(existing.get("title") if isinstance(existing, dict) else existing)

    # 2) Extract distinct concept clauses from the description.
    if desc:
        clean_desc = _without_revision_note(desc)
        for chunk in re.split(r"[,;.]|\band\b", clean_desc):
            chunk = chunk.strip()
            if 3 <= len(chunk) <= 80 and chunk.lower() != title.lower():
                _add(chunk)

    # 3) If still fewer than 4, expand structured self-study milestones for this module.
    if len(subs) < 4 and title:
        short_title = title.split(":")[-1].strip() or title
        for candidate in (
            f"{short_title}: Core Concepts & Mental Model",
            f"{short_title}: Syntax, Patterns & Best Practices",
            f"{short_title}: Real-World Examples & Common Pitfalls",
            f"Hands-on Project: {practice}" if practice else f"{short_title}: Hands-on Mini Exercise",
        ):
            if len(subs) >= 4:
                break
            _add(candidate)

    return subs[:10]


def _ensure_detailed_subtopics(template, goal_text, research=None, allow_llm=False):
    """Guarantee every module has >= 4 sequential sub-topics for complete day splitting.

    - When `allow_llm=True` (LLM-drafted roadmaps), uses ONE compact batched
      LLM call grounded in Tavily research to research 5-8 sequential sub-topics
      for all thin modules at once (low token cost).
    - Always runs `_derive_detailed_subtopics` as a deterministic safety net
      so offline/template builds also have rich, zero-gap sub-topics per module.
    """
    import copy

    out = copy.deepcopy(template)
    thin_items = []
    for m in out.get("milestones") or []:
        for item in m.get("items") or []:
            cur = [s for s in (item.get("subtopics") or []) if str(s or "").strip()]
            if len(cur) < 4:
                thin_items.append(item)

    if allow_llm and thin_items:
        try:
            from .llm import ask_llm_with_source

            mod_titles = [str(it.get("title") or "").strip() for it in thin_items if it.get("title")]
            tavily_ctx = _tavily_prompt_text(research)[:2000] if research else ""
            prompt = (
                f"For a complete self-study {goal_text} roadmap, list 5 to 7 concrete, "
                "sequential, employer-expected sub-topics for EACH module below so a "
                "learner never misses any important topic.\n"
                + (f"Research context:\n{tavily_ctx}\n" if tavily_ctx else "")
                + f"Modules: {json.dumps(mod_titles)}\n"
                'Return ONLY valid JSON: {"modules": {"<exact module title>": ["subtopic 1", "subtopic 2", ...]}}'
            )
            text, _p, _m, _l = ask_llm_with_source(
                prompt,
                system="You are a principal curriculum designer. Return ONLY valid JSON.",
                role="reasoning",
            )
            parsed = _extract_json_object(text) if text else None
            mod_map = (parsed or {}).get("modules") if isinstance(parsed, dict) else None
            if isinstance(mod_map, dict):
                lower_map = {str(k).strip().lower(): v for k, v in mod_map.items() if isinstance(v, list)}
                for item in thin_items:
                    tkey = str(item.get("title") or "").strip().lower()
                    if tkey in lower_map:
                        cleaned = [str(s).strip() for s in lower_map[tkey] if str(s or "").strip()][:8]
                        if len(cleaned) >= 4:
                            item["subtopics"] = cleaned
        except Exception:
            pass

    # Deterministic guarantee: every module ends up with >= 4 sequential sub-topics.
    for m in out.get("milestones") or []:
        for item in m.get("items") or []:
            cur = [s for s in (item.get("subtopics") or []) if str(s or "").strip()]
            if len(cur) < 4:
                item["subtopics"] = _derive_detailed_subtopics(item, goal_text)
    return out


_STYLE_LABELS = {"detailed": "Detailed", "80_20": "80/20 rule",
                 "custom": "Custom"}


def build_description(goal_text, total_days, style, plan):
    """The roadmap's description: exactly 3 lines, plain words.

    Receives: the goal, total days, plan style, and the personalised
    plan dict (its milestone titles name what the plan covers).
    Returns: one string with exactly 3 lines (no more, no fewer):
    line 1 says what the roadmap is and how long it takes; line 2
    names the ground it covers (the first milestone titles, from
    the plan itself or the vendored roadmap); line 3 says how it is
    built (the style + hands-on practice). Generated at build time
    from the goal + retrieved content, and editable afterwards
    (PATCH /roadmaps/<id>/ {description}).
    """
    goal = (goal_text or "").strip() or "your goal"
    style_label = _STYLE_LABELS.get((style or "").strip(), "Detailed")
    line1 = (f"Learn {goal} in {total_days} days, step by step, "
             "from the basics to job-ready skills.")
    milestones = (plan or {}).get("milestones") or []
    names = [m.get("title", "") for m in milestones if m.get("title")]
    if names:
        shown = ", ".join(names[:4])
        extra = f" and {len(names) - 4} more stages" \
            if len(names) > 4 else ""
        line2 = f"Covers {shown}{extra}."
    else:
        line2 = f"Covers the {goal} path, in learning order."
    line3 = (f"Built in the {style_label} style, with hands-on "
             "practice for every topic.")
    return "\n".join([line1, line2, line3])


def _budget(days, daily_minutes, working_days_count, ease=False):
    """Return the minute budget, rounded to a multiple of 5.

    Receives: total days, daily minutes, number of working days per
    week (e.g. 6 for Mon-Sat), ease=True trims the budget by 30%.
    Returns: the budget as an int. A day only counts when it is a
    working day, so the budget is days * daily minutes * the share
    of the week that is working days (working_days_count / 7).
    Rounding to 5 matters: item minutes are rounded to 5s too, so the
    drift-fix loop in personalise_plan can always land exactly on it.
    """
    total = int(days * daily_minutes * working_days_count / 7)
    if ease:
        total = int(total * 0.7)
    return int(round(total / 5.0)) * 5


def _round5(minutes):
    """Round minutes to the nearest 5 (keeps task lists tidy)."""
    return max(15, int(round(minutes / 5.0)) * 5)


def personalise_plan(template, days=None, daily_minutes=60,
                      working_days=None, start_date=None, ease=False,
                      weeks=None):
    """Scale a template to the user's budget; never drops a milestone.

    Receives: a template, total days, daily minutes, working days
    (list like ["Mon", ...]), optional start date, ease=True to trim
    the load by 30% (used for weak-performance replans). `weeks` is
    a legacy alias: weeks=12 means days=84. Returns: a plan dict
    {title, total_days, milestones, sources, total_minutes} with
    milestone start/end dates spread over the days. Scaling: total
    minutes are stretched or trimmed so they fit
    days * daily_minutes * working-days, by changing item minutes
    (practice time first is impossible to tell apart here, so every
    item scales together, then the biggest items absorb the leftover).
    """
    if weeks is not None and days is None:
        days = int(weeks) * 7
    if days is None:
        days = 84
    days = int(days)
    work_days = working_days or ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    budget = _budget(days, daily_minutes, len(work_days), ease=ease)
    raw_total = sum(
        item["minutes"] for m in template["milestones"] for item in m["items"]
    )
    factor = (budget / raw_total) if raw_total > 0 else 1.0

    milestones = []
    for milestone in template["milestones"]:
        items = []
        for item in milestone["items"]:
            new_item = dict(item)
            new_item["minutes"] = _round5(item["minutes"] * factor)
            # Every item carries its interview questions from build
            # time (see interview_questions_for_item): a stored list
            # wins, else the plain template questions — so a day is
            # never shown without them, even offline.
            new_item["interview_questions"] = \
                interview_questions_for_item(new_item)
            items.append(new_item)
        # Every milestone carries study guidance: "what mistakes to
        # avoid" and "the effective way to cover it" — from the
        # template/LLM when present, else the plain rule in
        # milestone_guidance(). It is saved on the Milestone row.
        mistakes, way = _guidance_for(milestone)
        milestones.append({
            "title": milestone["title"],
            "description": milestone.get("description", ""),
            "items": items,
            "mistakes_to_avoid": mistakes,
            "effective_way": way,
        })

    # Fix the rounding drift: nudge the biggest items until we fit.
    total = sum(i["minutes"] for m in milestones for i in m["items"])
    flat = sorted(
        (i for m in milestones for i in m["items"]),
        key=lambda x: x["minutes"], reverse=True,
    )
    guard = 0
    while total != budget and flat and guard < 10000:
        guard += 1
        if total < budget:
            flat[0]["minutes"] += 5
            total += 5
            flat.sort(key=lambda x: x["minutes"], reverse=True)
        else:
            biggest = flat[0]
            if biggest["minutes"] <= 15:
                break  # cannot trim below 15 minutes per item
            biggest["minutes"] -= 5
            total -= 5
            flat.sort(key=lambda x: x["minutes"], reverse=True)

    # Spread milestone dates in proportion to each milestone's
    # minutes (tasks/services.allocate_spans — the one shared
    # helper, also used by the day view): a heavy milestone gets
    # more days, so its span always holds its topics at the daily
    # budget. The spans tile the roadmap exactly — no gaps, no
    # overlaps — which the old even split could not promise (it
    # rounded the same span for every milestone, so the spans
    # could run past the roadmap's end). (Lazy import: the engine
    # is imported by agents/tools, and tasks/services imports the
    # agents package — a top-level import here would cycle.)
    from tasks.services import allocate_spans, normalize_working_days

    start = start_date or _date.today()
    minutes = [sum(item["minutes"] for item in m["items"])
               for m in milestones]
    spans = allocate_spans(minutes, days,
                           normalize_working_days(work_days), start)
    for milestone, (span_start, span_end) in zip(milestones, spans):
        milestone["start_date"] = span_start
        milestone["end_date"] = span_end

    return {
        "title": template["title"],
        "total_days": int(days),
        "milestones": milestones,
        "sources": dict(template["sources"]),
        "total_minutes": total,
    }


def validate_plan(plan, budget):
    """Check a plan before saving it. Returns (ok, errors list).

    Receives: a plan dict + the minute budget it must fit.
    Fails when: no milestones, a milestone has no items, an item has
    no positive minutes, two items share a title, or total minutes
    are over budget. Never raises.
    """
    errors = []
    milestones = (plan or {}).get("milestones") or []
    if not milestones:
        errors.append("Plan has no milestones.")
        return False, errors
    seen_titles = set()
    total = 0
    for milestone in milestones:
        items = milestone.get("items") or []
        if not items:
            errors.append(f"Milestone '{milestone.get('title')}' has no items.")
        for item in items:
            title = (item.get("title") or "").strip().lower()
            if title in seen_titles:
                errors.append(f"Duplicate item title: '{item.get('title')}'.")
            seen_titles.add(title)
            minutes = item.get("minutes") or 0
            if not isinstance(minutes, int) or minutes <= 0:
                errors.append(
                    f"Item '{item.get('title')}' has no positive minutes."
                )
            total += minutes if isinstance(minutes, int) else 0
    if budget is not None and total > budget:
        errors.append(
            f"Plan needs {total} minutes but the budget is {budget}."
        )
    return (not errors), errors


# ---------------------------------------------------------------------------
# LLM-drafted plans (Bug 1c): for a goal with no curated template.
# ---------------------------------------------------------------------------

def _llm_minutes(value):
    """Coerce an LLM's minutes value to a sane int (default 120).

    Receives: anything the LLM put in "minutes". Returns: an int
    of at least 15. Never raises — a bad value becomes the default
    instead of breaking the whole plan.
    """
    try:
        minutes = int(float(value))
    except (TypeError, ValueError):
        return 120
    return max(15, minutes)


def _clean_llm_template(data, goal_text):
    """Turn raw LLM JSON into a template-shaped dict, or None.

    Receives: the parsed JSON dict + the goal it was drafted for.
    Returns: a dict shaped exactly like a curated template
    {title, keywords, milestones, sources}, or None when the JSON
    has no usable milestones. Defensive on purpose: the LLM may
    wrap the plan in chatty text (stripped by the caller), skip a
    field, repeat an item title, or invent a link. Missing text
    fields get plain defaults; a doc link is kept ONLY when it
    starts with http:// or https://, otherwise it becomes the
    roadmap.sh home page (a real page, not an invented link);
    duplicate item titles get a " (2)" suffix so validate_plan()
    does not reject the plan for a copy-paste slip.
    """
    if not isinstance(data, dict):
        return None
    milestones_in = data.get("milestones")
    if not isinstance(milestones_in, list) or not milestones_in:
        return None
    title = str(data.get("title") or "").strip() or f"{goal_text} Roadmap"
    if "roadmap" not in title.lower():
        title = f"{title} Roadmap"
    milestones = []
    seen_titles = set()
    doc_urls = []
    channels = []
    doc_titles = []
    for milestone_in in milestones_in:
        if not isinstance(milestone_in, dict):
            continue
        items_in = milestone_in.get("items")
        if not isinstance(items_in, list) or not items_in:
            continue  # a milestone with no items fails validation
        items = []
        for item_in in items_in:
            if not isinstance(item_in, dict):
                continue
            item_title = str(item_in.get("title") or "").strip()
            if not item_title:
                continue  # an item with no title cannot be saved
            # De-duplicate titles across the whole plan.
            unique_title = item_title
            suffix = 2
            while unique_title.lower() in seen_titles:
                unique_title = f"{item_title} ({suffix})"
                suffix += 1
            seen_titles.add(unique_title.lower())
            doc_url = str(item_in.get("doc_url") or "").strip()
            if not (doc_url.startswith("http://")
                    or doc_url.startswith("https://")):
                # Never save a made-up or relative link.
                doc_url = "https://roadmap.sh"
            doc_urls.append(doc_url)
            # A video is kept ONLY when the LLM named a real title
            # AND a real channel. An empty one stays empty — never
            # invent a video title ("X tutorial") or a channel
            # ("freeCodeCamp.org") the LLM did not actually give.
            # The item then simply shows no video until a real one
            # is attached; its doc link still works.
            channel = str(item_in.get("video_channel") or "").strip()
            video_title = str(item_in.get("video_title") or "").strip()
            if channel:
                channels.append(channel)
            doc_titles.append(
                str(item_in.get("doc_title") or "").strip()
                or f"{unique_title} guide")
            # The LLM may give interview questions of its own for
            # the topic; they are kept only as plain strings, and
            # the offline template fills them in at personalise
            # time when the LLM gave none.
            llm_questions = item_in.get("interview_questions")
            clean_questions = []
            if isinstance(llm_questions, list):
                clean_questions = [str(q).strip() for q in llm_questions
                                   if str(q or "").strip()][:6]
            items.append({
                "title": unique_title,
                "description": str(item_in.get("description") or "").strip(),
                "minutes": _llm_minutes(item_in.get("minutes")),
                "video_title": video_title,
                "video_channel": channel,
                "doc_title": str(item_in.get("doc_title") or "").strip()
                             or f"{unique_title} guide",
                "doc_url": doc_url,
                "practice": str(item_in.get("practice") or "").strip()
                            or f"Practise: {unique_title}.",
                "interview_questions": clean_questions,
            })
        if not items:
            continue
        # The LLM may give per-milestone study guidance of its own
        # ("mistakes_to_avoid" / "effective_way"); _guidance_for()
        # fills in the plain rule when it does not.
        mistakes, way = _guidance_for(milestone_in)
        milestones.append({
            "title": str(milestone_in.get("title") or "").strip()
                     or "Milestone",
            "description": str(milestone_in.get("description") or "").strip(),
            "items": items,
            "mistakes_to_avoid": mistakes,
            "effective_way": way,
        })
    if not milestones:
        return None
    # Sources come ONLY from URLs the LLM itself returned (kept only
    # when they start with http(s)); the roadmap.sh source is the
    # first such URL on roadmap.sh, else the roadmap.sh home page.
    roadmap_sh = "https://roadmap.sh"
    for url in doc_urls:
        if "roadmap.sh" in url:
            roadmap_sh = url
            break
    return {
        "title": title,
        "keywords": (goal_text.lower(),),
        "milestones": milestones,
        "sources": {
            "roadmap_sh": roadmap_sh,
            "job_posts_counted": 0,  # honest: no job posts were counted
            "youtube_channels": sorted(set(channels)),
            "docs": sorted(set(doc_titles)),
        },
    }


def _extract_json_object(text):
    """Extract and parse the first valid JSON object from an LLM reply.

    Handles markdown code fences (```json ... ```), leading/trailing prose,
    trailing commas before } or ], and balanced-brace scanning so stray
    braces in explanatory text never break parsing. Returns a dict or None.
    """
    if not text or not isinstance(text, str):
        return None
    cleaned = text.strip()
    # Strip markdown code fence if present.
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    candidates = [fence.group(1).strip()] if fence else []
    candidates.append(cleaned)

    def _try_parse(raw):
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None
        except (ValueError, TypeError):
            # Tolerate trailing commas before } or ].
            no_trailing = re.sub(r",\s*([}\]])", r"\1", raw)
            try:
                obj = json.loads(no_trailing)
                return obj if isinstance(obj, dict) else None
            except (ValueError, TypeError):
                return None

    for candidate in candidates:
        parsed = _try_parse(candidate)
        if parsed is not None:
            return parsed
        # Balanced brace scan starting from each '{'.
        depth = 0
        start = -1
        in_str = False
        escape = False
        for idx, ch in enumerate(candidate):
            if escape:
                escape = False
                continue
            if ch == "\\" and in_str:
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == "{":
                if depth == 0:
                    start = idx
                depth += 1
            elif ch == "}":
                if depth > 0:
                    depth -= 1
                    if depth == 0 and start >= 0:
                        parsed = _try_parse(candidate[start:idx + 1])
                        if parsed is not None:
                            return parsed
                        start = -1
        # Final fallback: outermost braces.
        first = candidate.find("{")
        last = candidate.rfind("}")
        if first >= 0 and last > first:
            parsed = _try_parse(candidate[first:last + 1])
            if parsed is not None:
                return parsed
    return None


def _draft_llm_plan(goal_text, days, style=STYLE_DETAILED,
                    custom_requirements="", skills=None, weeks=None,
                    job_notes=""):
    """Ask the configured LLM to draft a plan for a goal.

    Receives: the goal the user named + total days, the plan style,
    the user's custom requirements (for style="custom"), and the
    user's known skills (so the plan can skip what they already
    know). `job_notes` is the real job-listing text the research
    read for this goal (job titles employers actually posted) —
    the draft is grounded in what employers ask for, not guessed.
    Returns: a template-shaped dict (see _clean_llm_template),
    or None when no provider answers, the reply holds no JSON object,
    or the JSON has no usable milestones. Asks with role="reasoning"
    (roadmaps are reasoning work) and parses defensively: the JSON
    object is cut out of any chatty wrapping (first "{" to last "}"),
    so a reply like "Here is your plan: {...}" still works. The
    prompt also asks for per-milestone "mistakes_to_avoid" and
    "effective_way" notes, and for the 80/20 style it asks for only
    the highest-impact items. Never raises.
    """
    try:
        from .llm import ask_llm_with_source

        if weeks is not None and days is None:
            days = int(weeks) * 7
        days = int(days or 84)
        style = (style or STYLE_DETAILED).strip()
        skills_note = ""
        if skills:
            skills_note = (
                f" The learner already knows: {', '.join(skills)}. "
                "Skip or shorten those topics — do not teach them "
                "from zero."
            )
        style_note = ""
        if style == STYLE_80_20:
            style_note = (
                " Keep ONLY the highest-impact items: the vital 20% "
                "of topics that cover about 80% of what job posts "
                "for this role ask for. 2 items per milestone, no more."
            )
        elif style == STYLE_CUSTOM and (custom_requirements or "").strip():
            style_note = (
                " The learner's own requirements (honour them): "
                f"{custom_requirements.strip()}"
            )
        # RAG grounding: the vendored roadmap.sh structure for this
        # goal, in order. The model drafts FROM it (keeping its
        # topics and their order) and may add its own current
        # knowledge on top — it never has to guess the structure.
        grounding = ""
        try:
            from knowledge.retrieve import grounding_text

            grounding = grounding_text(goal_text, limit=10)
        except Exception:
            grounding = ""
        grounding_note = ""
        if grounding:
            grounding_note = (
                " Base your plan on this real roadmap.sh structure "
                "(topics in learning order — keep these topics and "
                "their order, and add your own current knowledge on "
                f"top where it helps):\n{grounding}\n"
            )
        # Job grounding: what employers hiring for this role are
        # actually asking for right now (real listing titles the
        # research read — never invented). The draft should cover
        # the skills those listings name.
        job_note = ""
        if (job_notes or "").strip():
            job_note = (
                " Employers hiring for this role are currently "
                "asking for (real job-listing titles): "
                f"{job_notes.strip()} Cover the skills those "
                "listings name."
            )
        prompt = (
            f"Draft a {days}-day learning roadmap for a beginner who "
            f"wants to become a {goal_text}.{skills_note}{style_note}"
            f"{grounding_note}{job_note}"
            "Reply with ONLY one JSON object, no other text, in "
            "exactly this shape:\n"
            '{"title": "… Roadmap", "milestones": [{"title": "…", '
            '"description": "…", '
            '"mistakes_to_avoid": "the biggest mistake learners make '
            "on this milestone, in one sentence\", "
            '"effective_way": "the most effective way to cover this '
            'milestone, in one sentence", '
            '"items": [{"title": "…", '
            '"description": "…", "minutes": 240, '
            '"video_title": "the title of a real YouTube video you '
            'are confident exists", '
            '"video_channel": "the channel that published that video", '
            '"doc_title": "…", "doc_url": "https://…", '
            '"practice": "…"}]}]}\n'
            "Rules: exactly 5 milestones, 2 to 4 items each, every "
            "item needs all 8 fields, minutes between 60 and 480, and "
            "every doc_url must be a real https link you are confident "
            "exists (official docs or roadmap.sh). Every video_title "
            "and video_channel must name a real video — when you are "
            "not sure a video exists, leave both fields empty rather "
            "than guessing."
        )
        text, _provider, _model, _label = ask_llm_with_source(
            prompt,
            system="You draft learning roadmaps as JSON only.",
            role="reasoning",
        )
    except Exception:
        return None
    if not text:
        return None
    data = _extract_json_object(text)
    if data is None:
        return None
    return _clean_llm_template(data, goal_text)


# ---------------------------------------------------------------------------
# Phases draft (v3): the LLM drafts in the schema shape
# (agents/roadmap_schema.py), grounded in the Tavily research.
# ---------------------------------------------------------------------------

# How much of each Tavily source goes into the draft prompt: enough
# for the model to see the real resources, small enough that five
# sources do not blow up the prompt.
_TAVILY_SOURCE_CHARS = 1500
# How much of the stored-roadmap grounding goes into the draft
# prompt: the milestones + item titles of a stored plan, capped
# for the same reason — a long stored plan must not blow up the
# prompt either.
_DB_GROUNDING_CHARS = 4000
# The draft gets one first try + at most 2 retries, each re-prompt
# carrying the validation errors of the last try — then it gives up
# and the caller falls back to _draft_llm_plan.
_DRAFT_MAX_ATTEMPTS = 3


def _research_urls(research):
    """Every URL the research actually found, as a set.

    Receives: a research_roadmap() result (or None). Returns: the
    set of http(s) URLs from the Tavily sources, the live
    roadmap.sh page, the job-listing page, and the stored
    roadmaps — the agent-built template's own sources plus its
    items' real video/doc links, and the user roadmap's items'
    links. The vendored snapshot is NOT a research source any
    more, so its URLs are never allowed here. This is the allowed
    list the draft validator checks resources against — a URL
    outside it is an invented link, and the draft is rejected
    for it.
    """
    urls = set()
    research = research or {}
    for source in (research.get("tavily") or []):
        url = (source or {}).get("url") or ""
        if url.startswith("http://") or url.startswith("https://"):
            urls.add(url.strip())
    live = research.get("live") or {}
    url = (live.get("source_url") or "").strip()
    if url.startswith("http://") or url.startswith("https://"):
        urls.add(url)
    jobs = research.get("jobs") or {}
    url = (jobs.get("source_url") or "").strip()
    if url.startswith("http://") or url.startswith("https://"):
        urls.add(url)
    # The stored roadmaps' own URLs: the agent-built template's
    # sources (roadmap.sh, docs — a value may be one URL or a
    # list of them) and both roadmaps' item links. These are real
    # URLs from a plan our own system built, never invented.
    for roadmap in (research.get("stored_roadmap"),
                    research.get("user_roadmap")):
        if not isinstance(roadmap, dict):
            continue
        for value in (roadmap.get("sources") or {}).values():
            values = value if isinstance(value, list) else [value]
            for item in values:
                if isinstance(item, str):
                    item = item.strip()
                    if (item.startswith("http://")
                            or item.startswith("https://")):
                        urls.add(item)
        for milestone in roadmap.get("milestones") or []:
            if not isinstance(milestone, dict):
                continue
            for item in milestone.get("items") or []:
                if not isinstance(item, dict):
                    continue
                for key in ("video_url", "doc_url"):
                    url = str(item.get(key) or "").strip()
                    if (url.startswith("http://")
                            or url.startswith("https://")):
                        urls.add(url)
    return urls


def _research_url_list(research):
    """The allowed URLs as a sorted list, for the prompt."""
    return sorted(_research_urls(research))


def _tavily_prompt_text(research):
    """The Tavily sources as prompt text, truncated per source.

    Receives: a research_roadmap() result (or None). Returns: one
    block of text — title + URL + up to ~1500 chars of content per
    source — or "" when Tavily found nothing. The URLs in this
    block are exactly the ones the model is allowed to use.
    """
    research = research or {}
    sources = research.get("tavily") or []
    if not sources:
        return ""
    bits = []
    for source in sources:
        title = (source.get("title") or "").strip()
        url = (source.get("url") or "").strip()
        content = (source.get("content") or "").strip()
        bits.append(f"- {title} ({url}):\n"
                    f"{content[:_TAVILY_SOURCE_CHARS]}")
    return "\n\n".join(bits)


# The shape the model must reply in, pasted into the prompt in
# plain words (the JSON Schema itself lives in roadmap_schema.py —
# this is the short human-readable version of the same shape).
_PHASES_SHAPE_TEXT = (
    '{"roadmap_title": "… Roadmap", "goal": "…", '
    '"summary": "one or two sentences on what this roadmap covers", '
    '"estimated_duration_weeks": 12, '
    '"sources": [{"title": "…", "url": "https://…"}], '
    '"phases": [{"phase_number": 1, "title": "…", '
    '"description": "…", "duration_weeks": 3, "modules": '
    '[{"module_number": 1, "title": "…", "description": "…", '
    '"estimated_hours": 6, "difficulty": "beginner", '
    '"prerequisites": ["…"], '
    '"topics": ["…", "…", "…", "…"], '
    '"resources": [{"title": "…", "url": "https://…", '
    '"type": "video", "is_free": true}], '
    '"outcomes": ["…"], "project": "… or empty"}]}]}'
)


def draft_phases_plan(goal_text, days, research, skills=None,
                      job_notes="", level=None, hours_per_week=None):
    """Ask the LLM to draft a roadmap in the schema shape.

    Receives: the goal + total days, the research_roadmap() result
    (Tavily research FIRST as the primary grounding, then the
    stored roadmaps as a supplementary cross-check, then job
    notes), the learner's known skills, the real job-listing
    titles, and the learner's level + hours a week (to adapt depth
    and pacing). Returns: the validated + cleaned roadmap dict (see
    roadmap_schema.py), or None when no provider answers, the reply
    holds no JSON, or the JSON fails validation even after retries.
    Asks with role="reasoning" and parses defensively (first "{"
    to last "}"). On a validation failure it re-prompts ONCE per
    failure with the error list — max 2 retries total — so the
    model gets a chance to fix a bad difficulty or an unverified
    link instead of the whole draft being thrown away. Never
    raises.
    """
    try:
        from .llm import ask_llm_with_source
        from .roadmap_schema import validate_roadmap_json

        days = int(days or 84)
        allowed_urls = _research_urls(research)
        # Grounding FIRST from the fresh Tavily web research — it
        # is the PRIMARY grounding for the draft (see the
        # tavily_note below). The stored roadmaps (an agent-built
        # stored roadmap, or the user's own Active roadmap for the
        # goal) are supplementary only: the draft may cross-check
        # against their milestones and topics, but must NOT copy
        # their topics or their order. The vendored snapshot is
        # NOT grounding any more: allowed URLs come ONLY from the
        # research result (Tavily + live roadmap.sh / jobs + the
        # stored roadmaps' own links), so no snapshot URL can leak
        # into the draft.
        db_text = _db_roadmap_prompt_text(research)
        allowed_list = sorted(allowed_urls)
        allowed_text = ("\n".join(f"- {url}" for url in allowed_list)
                        if allowed_list else
                        "(no researched sources — describe what to "
                        "search for instead of giving URLs)")
        skills_note = ""
        if skills:
            skills_note = (
                f" The learner already knows: {', '.join(skills)}. "
                "Skip or shorten those topics — do not teach them "
                "from zero.")
        level_note = ""
        if (level or "").strip():
            level_note = (
                f" The learner's level is {level.strip()} — adapt "
                "the depth: a beginner starts from zero, an "
                "intermediate skips the basics.")
        pace_note = ""
        if hours_per_week:
            pace_note = (
                f" The learner has about {hours_per_week} hours a "
                f"week for {days} days — pace the phases to fit "
                "that time, and say so honestly in the summary "
                "when the goal cannot fit.")
        tavily_text = _tavily_prompt_text(research)
        tavily_note = ""
        if tavily_text:
            tavily_note = (
                " Real web research for this goal (Tavily) — this "
                "is the PRIMARY grounding for the roadmap: merge "
                "overlapping advice across these sources, resolve "
                "conflicts by favouring recommendations that recur "
                "across sources, and cross-check each claim "
                "against more than one source before using it. "
                "Cover the skills the research names, including "
                "the job-requirements skills employers want for "
                "this role (one of the searches asked what "
                "employers want):\n"
                f"{tavily_text}\n")
        grounding_note = ""
        if db_text:
            grounding_note = (
                " A roadmap already built for this goal, for "
                "cross-checking ONLY — supplementary reference, "
                "not the plan to copy: do NOT copy its topics or "
                "their order; the fresh web research above is the "
                "primary grounding:\n"
                f"{db_text}\n")
        job_note = ""
        if (job_notes or "").strip():
            job_note = (
                " Employers hiring for this role are currently "
                "asking for (real job-listing titles): "
                f"{job_notes.strip()} Cover the skills those "
                "listings name.")
        base_prompt = (
            f"Draft a {days}-day learning roadmap for someone who "
            f"wants to become a {goal_text}.{skills_note}{level_note}"
            f"{pace_note}{tavily_note}{grounding_note}{job_note}"
            "Order the phases fundamentals first, then advanced, "
            "with correct prerequisites — each module's "
            "prerequisites must be skills an earlier module "
            "taught. Use ONLY resources from this list (a URL "
            "outside it will be rejected — when you are not sure "
            "a resource exists, describe what to search for "
            "instead of giving a URL):\n"
            f"{allowed_text}\n"
            "Reply with ONLY one JSON object, no other text, in "
            "exactly this shape:\n"
            f"{_PHASES_SHAPE_TEXT}\n"
            "Rules: 2 to 4 phases; 3 to 6 modules per phase; 4 to "
            "10 topics per module; at least 2 resources per "
            "module; every resource type must be one of video, "
            "article, course, docs, book, project; every "
            "difficulty must be beginner, intermediate or "
            "advanced; no placeholder text; no duplicate module "
            "titles."
        )
        prompt = base_prompt
        for _attempt in range(_DRAFT_MAX_ATTEMPTS):
            text, _provider, _model, _label = ask_llm_with_source(
                prompt,
                system="You draft learning roadmaps as JSON only.",
                role="reasoning",
            )
            if not text:
                # No provider answered: nothing to retry with — the
                # caller falls back to _draft_llm_plan, which says
                # plainly why the build failed when it fails too.
                return None
            data = _extract_json_object(text)
            if data is None:
                errors = ["the reply was not a valid JSON object — "
                          "reply with ONLY one JSON object"]
            else:
                # Enforce strict URL grounding whenever research returned
                # URLs; when research found 0 URLs (e.g. offline/no Tavily
                # key), pass None so valid http(s) official links still
                # pass validation instead of deadlocking against an empty set.
                ok, errors, cleaned = validate_roadmap_json(
                    data, allowed_urls=(allowed_urls or None))
                if ok:
                    return cleaned
            # A failure with tries left: re-prompt once per failure
            # with the plain error list, so the model can fix the
            # exact problems instead of guessing what was wrong.
            if _attempt < _DRAFT_MAX_ATTEMPTS - 1:
                prompt = (
                    base_prompt
                    + "\nYour last reply had these problems — fix "
                      "every one of them and reply again with ONLY "
                      "one JSON object:\n- " + "\n- ".join(errors))
        return None
    except Exception:
        # A draft must never break a build: the caller falls back
        # to _draft_llm_plan, then to a plain error if that fails.
        return None


def phases_to_template(phases, goal_text):
    """Map schema phases to the template shape personalise_plan takes.

    Receives: the validated phases list (from draft_phases_plan)
    + the goal text. Returns: a template dict {title, keywords,
    milestones, sources} in the shape personalise_plan expects —
    Phase -> milestone, Module -> item. A module's estimated hours
    become item minutes, clamped to 60–480 (a day item shorter
    than an hour is not a lesson, longer than a day is not one
    item). The video comes from the module's first "video"
    resource, the doc link from its first docs / article / course
    resource — both "" when the module has none, never invented.
    The module's own detail rides along as extra keys on the item
    (difficulty, prerequisites, outcomes, project, resources, the
    full validated resource list, estimated_hours): items are
    stored as-is in JSON, so the Roadmap page can show them, and
    personalise_plan copies items wholesale. Any resource URL that
    is not http(s) is dropped. Returns None when the phases hold
    no usable modules.
    """
    milestones = []
    doc_urls = []
    doc_titles = []
    for phase in phases or []:
        if not isinstance(phase, dict):
            continue
        items = []
        for module in (phase.get("modules") or []):
            if not isinstance(module, dict):
                continue
            title = str(module.get("title") or "").strip()
            if not title:
                continue
            # Hours -> minutes, clamped: 60–480 per item.
            try:
                hours = float(module.get("estimated_hours") or 0)
            except (TypeError, ValueError):
                hours = 0
            minutes = max(60, min(480, int(hours * 60)))
            # Only real http(s) resources survive the mapping.
            resources = []
            for resource in (module.get("resources") or []):
                if not isinstance(resource, dict):
                    continue
                url = str(resource.get("url") or "").strip()
                if not (url.startswith("http://")
                        or url.startswith("https://")):
                    continue
                resources.append({
                    "title": str(resource.get("title") or "").strip(),
                    "url": url,
                    "type": str(resource.get("type") or "").strip(),
                    "is_free": bool(resource.get("is_free", True)),
                })
            video = next((res for res in resources
                          if res["type"] == "video"), None)
            doc = next((res for res in resources
                        if res["type"] in ("docs", "article",
                                           "course")), None)
            if doc is not None:
                doc_urls.append(doc["url"])
                doc_titles.append(doc["title"])
            # A Tavily resource names a video title, never its
            # channel — so video_channel stays "" instead of
            # inventing one (the old draft only kept a video when
            # the LLM named a real title AND a real channel).
            project = str(module.get("project") or "").strip()
            topics = [str(topic).strip()
                      for topic in (module.get("topics") or [])
                      if str(topic or "").strip()]
            items.append({
                "title": title,
                "description": str(
                    module.get("description") or "").strip(),
                "minutes": minutes,
                "video_title": video["title"] if video else "",
                "video_channel": "",
                "doc_title": doc["title"] if doc
                             else f"{title} guide",
                "doc_url": doc["url"] if doc
                           else "https://roadmap.sh",
                "practice": project or f"Practise: {title}.",
                # The module's own detail, kept for the page.
                "subtopics": topics,
                "difficulty": str(
                    module.get("difficulty") or "").strip(),
                "prerequisites": [str(item).strip() for item in
                                  (module.get("prerequisites") or [])
                                  if str(item or "").strip()],
                "outcomes": [str(item).strip() for item in
                             (module.get("outcomes") or [])
                             if str(item or "").strip()],
                "project": project,
                "resources": resources,
                "estimated_hours": hours,
            })
        if not items:
            continue
        milestones.append({
            "title": str(phase.get("title") or "").strip()
                     or "Milestone",
            "description": str(phase.get("description") or "").strip(),
            "items": items,
            "mistakes_to_avoid": "",
            "effective_way": "",
        })
    if not milestones:
        return None
    # Sources, like _clean_llm_template builds them: the roadmap.sh
    # source is the first roadmap.sh resource URL, else the home
    # page; channels/docs name what the plan actually cites.
    roadmap_sh = "https://roadmap.sh"
    for url in doc_urls:
        if "roadmap.sh" in url:
            roadmap_sh = url
            break
    return {
        "title": f"{goal_text} Roadmap",
        "keywords": ((goal_text or "").lower(),),
        "milestones": milestones,
        "sources": {
            "roadmap_sh": roadmap_sh,
            "job_posts_counted": 0,  # honest: no job posts counted
            "youtube_channels": [],  # no channel names in research
            "docs": sorted(set(doc_titles)),
        },
    }


# ---------------------------------------------------------------------------
# Milestone details: deep research per milestone (Details button).
# ---------------------------------------------------------------------------

def _clean_details(data, milestone):
    """Turn raw LLM JSON into a detailed study guide, or None.

    The guide shape (what makes a roadmap detailed, not generic):
      {why_it_matters: str,
       sequence: [{topic, description,
                   subtopics: [str, ...],   # ALL the sub-topics of
                   # this main topic, IN LEARNING ORDER — the full
                   # detail, whether or not the user watches a video
                   resources: [{title, url, kind}]}],
       mistakes_to_avoid: str, effective_way: str}
    Receives: the parsed JSON dict + the Milestone row it is for.
    Returns: the guide dict, or None when the JSON has no usable
    sequence. Defensive like _clean_llm_template: missing text gets
    plain defaults, a resource link is kept ONLY when it starts
    with http(s) (otherwise it becomes the milestone item's own doc
    link, or roadmap.sh), and duplicate topic titles are dropped.
    A topic with NO sub-topics is dropped — a bare title with only
    a video link is exactly the generic output this must not be.
    Never raises.
    """
    if not isinstance(data, dict):
        return None
    sequence_in = data.get("sequence")
    if not isinstance(sequence_in, list) or not sequence_in:
        return None
    items = (milestone.items or [])
    sequence = []
    seen = set()
    for topic_in in sequence_in:
        if not isinstance(topic_in, dict):
            continue
        title = str(topic_in.get("topic") or topic_in.get("title")
                    or "").strip()
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        # Sub-topics: the real detail. Keep every non-empty string,
        # in the order the model gave them, duplicates dropped.
        subtopics = []
        for sub in topic_in.get("subtopics") or []:
            text = str(sub or "").strip()
            if text and text.lower() not in {s.lower() for s in subtopics}:
                subtopics.append(text)
        if not subtopics:
            continue  # a topic with nothing to cover is not a guide
        resources = []
        for resource_in in topic_in.get("resources") or []:
            if not isinstance(resource_in, dict):
                continue
            url = str(resource_in.get("url") or "").strip()
            if not (url.startswith("http://")
                    or url.startswith("https://")):
                continue  # never show a made-up or relative link
            resources.append({
                "title": str(resource_in.get("title") or "").strip()
                         or "Resource",
                "url": url,
                "kind": str(resource_in.get("kind") or "").strip()
                        or "doc",
            })
        if not resources and items:
            # At least one real link per topic: the first item's doc.
            first = items[0]
            resources.append({
                "title": first.get("doc_title") or "Official docs",
                "url": first.get("doc_url") or "https://roadmap.sh",
                "kind": "doc",
            })
        sequence.append({
            "topic": title,
            "description": str(topic_in.get("description") or "").strip(),
            "subtopics": subtopics,
            "resources": resources,
        })
    if not sequence:
        return None
    return {
        "why_it_matters": str(data.get("why_it_matters") or "").strip(),
        "sequence": sequence,
        "mistakes_to_avoid": str(
            data.get("mistakes_to_avoid") or "").strip(),
        "effective_way": str(data.get("effective_way") or "").strip(),
    }


def _guide_is_detailed(guide):
    """True when a cached guide has the NEW detailed shape.

    Receives: whatever sits in Milestone.details (a list from the
    old video-only shape, or a guide dict). Returns: True only for
    a dict whose sequence has at least one topic and every topic
    carries a non-empty ordered subtopics list. Old-shape caches
    fail this check, so the Details endpoint regenerates them.
    Never raises.
    """
    if not isinstance(guide, dict):
        return False
    sequence = guide.get("sequence")
    if not isinstance(sequence, list) or not sequence:
        return False
    for topic in sequence:
        if not isinstance(topic, dict):
            return False
        subtopics = topic.get("subtopics")
        if not isinstance(subtopics, list) or not subtopics:
            return False
        if not all(isinstance(s, str) and s.strip() for s in subtopics):
            return False
    return True


def milestone_topics_fallback(milestone):
    """Offline study guide for a milestone: its own items, in order.

    Receives: a Milestone row. Returns: a guide dict in the same
    shape as the LLM one (why_it_matters, sequence of topics with
    sub-topics, mistakes, effective way), built only from the
    milestone's own items — so Details works with no LLM at all.
    Each item becomes one main topic, and its sub-topics are the
    concrete steps the item itself names: what the item is (its
    description), the hands-on practice it asks for, and the video
    it points to. Never raises.
    """
    sequence = []
    for item in (milestone.items or []):
        title = (item.get("title") or "").strip() or "Topic"
        description = (item.get("description") or "").strip()
        # The RAG enrichment stores real roadmap.sh sub-topics on
        # the item ("subtopics"); when they are there, they ARE the
        # study sequence for this topic — in order, no filler.
        stored = item.get("subtopics")
        if isinstance(stored, list) and stored:
            subtopics = [str(sub).strip() for sub in stored
                         if str(sub or "").strip()]
        else:
            subtopics = []
            if description:
                # The revision note is stripped here: this string IS a
                # sub-topic ("Understand: ..."), and the note is not a
                # topic to study. The note stays on the description
                # field below, where it belongs.
                subtopics.append(
                    f"Understand: {_without_revision_note(description)}")
            practice = (item.get("practice") or "").strip()
            if practice:
                subtopics.append(f"Hands-on: {practice}")
            video = (item.get("video_title") or "").strip()
            if video:
                subtopics.append(
                    f"Watch: {video} "
                    f"({item.get('video_channel') or 'YouTube'})")
        resources = []
        video = (item.get("video_title") or "").strip()
        if video:
            resources.append({
                "title": f"{video} ({item.get('video_channel') or 'YouTube'})",
                "url": "",  # a named video, no invented link
                "kind": "video",
            })
        doc_url = (item.get("doc_url") or "").strip()
        if doc_url.startswith("http://") or doc_url.startswith("https://"):
            resources.append({
                "title": item.get("doc_title") or "Official docs",
                "url": doc_url,
                "kind": "doc",
            })
        sequence.append({
            "topic": title,
            "description": description,
            "subtopics": subtopics,
            "resources": resources,
        })
    return {
        "why_it_matters": (milestone.description or "").strip(),
        "sequence": sequence,
        "mistakes_to_avoid": milestone.mistakes_to_avoid or "",
        "effective_way": milestone.effective_way or "",
    }


def research_milestone_topics(milestone, goal_text, roadmap_title):
    """Research the detailed study guide of one milestone (Details).

    Receives: the Milestone row, the goal + roadmap title for
    context. Returns: (guide, source) where source is "llm" when
    the configured LLM (reasoning role) drafted the guide, else
    "offline" when the fallback (the milestone's own items) was
    used. The guide is NOT a list of videos: first the milestone
    is split into its main topics/headings, then EVERY topic lists
    ALL its sub-topics in learning order — the full detail a
    self-learner must cover, whether or not they watch a video.
    Resources are supporting material per topic, never the content
    itself. The prompt asks for topics chosen for what job posts
    for this role actually ask for. Never raises — a failed LLM
    call falls back offline.
    """
    items_text = "; ".join(
        item.get("title", "") for item in (milestone.items or []))
    # RAG grounding: the vendored roadmap.sh nodes closest to this
    # milestone, in order — the model researches FROM them and may
    # add its own current knowledge on top.
    grounding = ""
    try:
        from knowledge.retrieve import grounding_text

        grounding = grounding_text(goal_text, query=milestone.title,
                                   limit=5)
    except Exception:
        grounding = ""
    grounding_note = ""
    if grounding:
        grounding_note = (
            " Ground your guide in this real roadmap.sh structure "
            f"(keep these topics and their order):\n{grounding}\n"
        )
    try:
        from .llm import ask_llm_with_source

        prompt = (
            f"For the roadmap '{roadmap_title}' (goal: {goal_text}), "
            f"write the detailed self-study guide for the milestone "
            f"'{milestone.title}' "
            f"({milestone.description or 'no description'}; items: "
            f"{items_text or 'none listed'}).{grounding_note} This guide is what makes "
            "the roadmap detailed instead of generic, so do NOT just "
            "recommend videos and docs. First split the milestone "
            "into its main topics/headings, then under EACH main topic "
            "list ALL the sub-topics the learner must cover, IN ORDER, "
            "chosen for what employers hiring for this role actually "
            "ask for. Resources are only supporting material per "
            "topic, never the content itself. Reply with ONLY one "
            "JSON object, no other text:\n"
            '{"why_it_matters": "one or two sentences on why this '
            'milestone matters for getting a job in this role", '
            '"sequence": [{"topic": "main topic heading", '
            '"description": "what this topic covers", '
            '"subtopics": ["first sub-topic to cover", "second …", '
            '"…"], "resources": [{"title": "…", '
            '"url": "https://…", "kind": "video" or "doc"}]}], '
            '"mistakes_to_avoid": "the common mistakes on this '
            'milestone", "effective_way": "the effective way to '
            'cover this milestone"}\n'
            "Rules: 3 to 6 main topics, each with 3 to 6 sub-topics "
            "in the order they must be learned; every sub-topic is a "
            "concrete thing to learn or do, not a video title; every "
            "resource url must be a real https link you are confident "
            "exists (official docs, roadmap.sh, or a well-known "
            "YouTube channel page)."
        )
        text, _provider, _model, _label = ask_llm_with_source(
            prompt,
            system="You write detailed self-study guides as JSON only.",
            role="reasoning",
        )
    except Exception:
        text = None
    if text:
        parsed_guide = _extract_json_object(text)
        if parsed_guide is not None:
            guide = _clean_details(parsed_guide, milestone)
            if guide:
                return guide, "llm"
    return milestone_topics_fallback(milestone), "offline"


# ---------------------------------------------------------------------------
# Synchronous roadmap build (23 Nov 2026: no Job model any more).
# ---------------------------------------------------------------------------

def _canonical_goal_name(title):
    """The goal name from a template/snapshot title, without "Roadmap".

    Receives: e.g. "AI Engineer Roadmap" or "Data Analyst Roadmap".
    Returns: "AI Engineer" / "Data Analyst". A title with no
    " Roadmap" suffix comes back as-is (e.g. the vendored "UX
    Design"). Used so a typo'd goal ("But AI Enginer") is shown
    under its real name once its template matched.
    """
    title = (title or "").strip()
    if title.lower().endswith(" roadmap"):
        title = title[: -len(" roadmap")].strip()
    return title or "your goal"


def _plain_provider_reason():
    """One plain sentence saying why the provider did not answer.

    Receives: nothing — it reads the last provider error the LLM
    router recorded (agents.llm.last_llm_error), if any. Returns:
    plain words with NO model or provider name in them (Hunar
    never shows those to the user). The full detail is in the
    admin logs. When nothing was recorded (e.g. the router was
    replaced by a fake in a test), it falls back to the old
    generic sentence, so the message is never empty.
    """
    try:
        from .llm import last_llm_error

        error = last_llm_error()
    except Exception:
        error = None
    if not error:
        return "no LLM provider answered."
    kind = (error or {}).get("kind", "")
    if kind == "auth":
        return ("the provider rejected the saved key — check the "
                "key is correct and still active.")
    if kind == "not_found":
        return ("the provider said the requested model was not "
                "found — the admin needs to pick a different model "
                "in the Admin Dashboard.")
    if kind == "bad_request":
        # A 400 that was NOT a bad key (retired model, malformed
        # request): the key is fine, so never say it was rejected —
        # the admin needs to check the model name instead.
        return ("the provider refused the request — the admin needs "
                "to check the model name in the Admin Dashboard.")
    if kind == "rate_limit":
        return ("the provider rate-limited the saved key — try "
                "again later, or switch to another provider.")
    if kind == "timeout":
        return ("the provider took too long to answer — try again, "
                "or pick a faster model in the Admin Dashboard.")
    if kind == "network":
        return "the provider could not be reached."
    if kind == "overload":
        return "the provider is overloaded right now — try again shortly."
    if kind == "empty":
        return "the provider answered but with no text — try again."
    return "no LLM provider answered."


def _rate_limit_fallback_template(research):
    """The user's own roadmap as a template, but ONLY on a rate limit.

    Receives: a research_roadmap() result (or None). Returns: a
    template-shaped dict built from the research's "user_roadmap"
    (the user's own Active roadmap for the goal, as
    research_roadmap found it), or None when there is no such
    roadmap, it holds no real items, or the last LLM failure was
    NOT a rate limit. The rate-limit check is the whole point:
    a quota burst is temporary, so keeping the learner's own
    plan is the honest fallback; a bad key, a missing model or
    no provider at all needs the admin instead, and building
    from old data would hide that. Never raises.
    """
    try:
        from .llm import last_llm_error

        error = last_llm_error()
    except Exception:
        error = None
    if not error or (error or {}).get("kind") != "rate_limit":
        return None
    user_roadmap = (research or {}).get("user_roadmap")
    if not isinstance(user_roadmap, dict):
        return None
    milestones = []
    for milestone_in in (user_roadmap.get("milestones") or []):
        if not isinstance(milestone_in, dict):
            continue
        items = [dict(item) for item in
                 (milestone_in.get("items") or [])
                 if isinstance(item, dict)
                 and str(item.get("title") or "").strip()
                 and int(item.get("minutes") or 0) > 0]
        if not items:
            continue
        milestones.append({
            "title": str(milestone_in.get("title") or "").strip()
                     or "Milestone",
            "description": "",
            "items": items,
        })
    if not milestones:
        return None
    title = str(user_roadmap.get("title") or "").strip()
    return {
        "title": title or "Your Roadmap",
        "keywords": (),
        "milestones": milestones,
        "sources": {
            "roadmap_sh": "https://roadmap.sh",
            "job_posts_counted": 0,  # honest: no job posts counted
            "youtube_channels": [],
            "docs": [],
        },
    }


def _build_roadmap_extras(goal_text, research=None, brief="", allow_llm=False):
    """Collect roadmap-level verified extras: main goal video (within 1 year),
    YouTube transcript insights, recommended courses, best practices,
    mistakes to avoid, and role interview prep perspective.

    Safe and fast offline: when no Tavily key is configured, `quick_search`
    returns [] immediately and deterministic senior-mentor guidance fills in.
    """
    import urllib.parse as _urlparse

    goal = (goal_text or "Career Path").strip()
    q_goal = _urlparse.quote_plus(f"{goal} roadmap 2026")
    goal_video = {
        "title": f"{goal} Complete Roadmap (Latest)",
        "url": f"https://www.youtube.com/results?search_query={q_goal}&sp=EgIIBQ%253D%253D",
        "channel": "YouTube (past year)",
    }
    transcript_insights = ""
    courses = []

    try:
        from knowledge.tavily import fetch_youtube_transcript, quick_search

        yt_hits = quick_search(
            f"{goal} complete roadmap tutorial 2026",
            max_results=3,
            time_range="year",
            include_domains=["youtube.com"],
        )
        for hit in yt_hits:
            if "youtube.com/watch" in (hit.get("url") or ""):
                goal_video = {
                    "title": hit.get("title") or goal_video["title"],
                    "url": hit["url"],
                    "channel": "YouTube (verified within 1 year)",
                }
                transcript_insights = fetch_youtube_transcript(hit["url"], max_chars=1200)
                break

        course_hits = quick_search(
            f"best {goal} course certification 2026",
            max_results=3,
            time_range="year",
            include_domains=["coursera.org", "freecodecamp.org", "edx.org", "udemy.com", "deeplearning.ai"],
        )
        for ch in course_hits[:3]:
            courses.append({
                "title": ch.get("title") or f"{goal} Course",
                "url": ch["url"],
            })
    except Exception:
        pass

    if not courses:
        courses = [
            {
                "title": f"freeCodeCamp — {goal} Curriculum",
                "url": f"https://www.freecodecamp.org/news/search/?query={_urlparse.quote_plus(goal)}",
            },
            {
                "title": f"Coursera — {goal} Specialization",
                "url": f"https://www.coursera.org/search?query={_urlparse.quote_plus(goal)}",
            },
        ]

    best_practices = [
        f"Build a small, runnable project at the end of every module rather than passively watching {goal} videos.",
        "Follow the daily time budget consistently — 60 focused minutes daily beats occasional 5-hour cramming.",
        "Document key concepts and architecture decisions in your own words to lock in retention.",
    ]
    mistakes_to_avoid = [
        "Tutorial hell: switching courses before finishing core fundamentals and building something from scratch.",
        "Skipping debugging and documentation reading — real jobs reward reading official docs first.",
        "Ignoring interview communication: practice explaining your projects and trade-offs out loud weekly.",
    ]
    interview_prep = [
        f"Be ready to explain core {goal} fundamentals, trade-offs, and debugging steps from your projects.",
        f"Prepare 2–3 portfolio case studies showing problem -> architecture -> measurable outcome.",
        "Practice timed problem-solving and system/workflow design questions every weekend.",
    ]

    return {
        "goal_video": goal_video,
        "courses": courses,
        "best_practices": best_practices,
        "mistakes_to_avoid": mistakes_to_avoid,
        "interview_prep": interview_prep,
        "transcript_insights": transcript_insights[:600] if transcript_insights else "",
        "brief": (brief or "")[:1200],
    }


def build_roadmap(user, days=None, goal=None, reason="",
                  ease=False, keep_old=False, mode=None,
                  style=STYLE_DETAILED, custom_requirements="",
                  weeks=None, build_mode="customised",
                  standard_key=None, research=None,
                  level=None, hours_per_week=None, brief=""):
    """Build a roadmap for one user, right now, in this request.

    Receives: a User, optional days/goal overrides, an optional
    change reason, ease=True for a lighter replan, keep_old=True
    (or mode="keep") to leave the old Active roadmap Active instead
    of archiving it — an API-level option only; chat never uses it
    any more (one roadmap per user, 24 Nov 2026: a chat build always
    archives the old roadmap), plus the plan style ("detailed" /
    "80_20" / "custom") and the user's custom requirements (for
    style="custom"). `weeks` is a legacy alias (weeks * 7 = days).
    `build_mode` is "standard" or "customised": "standard" builds
    the named template exactly as it is (84 days, 60 minutes a
    day, Detailed style, no skill trimming); "customised" uses the
    matching template as a base and shapes it around the user's
    known skills, daily minutes and style. `standard_key` names
    the template for a standard build ("frontend", ...).
    `research` is an optional research_roadmap() result to reuse
    instead of researching again; `level` / `hours_per_week`
    adapt the LLM draft's depth and pacing (else the Profile
    level and the daily minutes x working days).
    Returns: the new Roadmap row.
    Raises: ValueError with a plain-English message when the
    roadmap cannot be built (no template + no LLM, failed
    validation, ...). Callers turn that into a 400 or a chat reply.
    Steps: read Profile + PlanSettings, pick the template for the goal
    (or draft one with the LLM), trim it to the chosen style,
    personalise + validate the plan, save it as a new version, assign
    the next 7 days of tasks. Days default to the Active roadmap's
    length (a replan keeps the same length), else 84; goal defaults
    to Profile.goal; daily minutes + working days come from
    PlanSettings.
    """
    try:
        profile = _models.get_profile(user)
        settings_row = _models.get_settings(user)
        goal_text = goal or profile.goal or "Frontend Developer"
        # Days: an explicit value wins; a legacy weeks value converts
        # (weeks * 7); a replan keeps the Active roadmap's length;
        # otherwise the 84-day default (the old 12 weeks). A
        # standard build always uses the 84-day default, whatever
        # was asked for — the standard is the standard.
        if weeks is not None and days is None:
            total_days = int(weeks) * 7
        elif days is not None:
            total_days = int(days)
        else:
            active = _models.active_roadmap(user)
            total_days = (active.total_days if active is not None else 84)
        total_days = max(7, min(364, total_days))
        build_mode = (build_mode or "customised").strip()
        if build_mode not in ("standard", "customised"):
            build_mode = "customised"
        # Deep research FIRST (Task 2): Tavily web research first,
        # then the live roadmap.sh page + job listings, with our
        # own stored roadmaps as supplementary reference only.
        # The live parts are best-effort — a failed fetch is
        # recorded in the research and the build goes on with the
        # other sources. The sources actually used are recorded on
        # the built roadmap below, so anyone can see what the plan
        # was researched from.
        # `research` lets a caller that already researched (the
        # generation service) pass its result in instead of
        # researching twice.
        if research is None:
            research = research_roadmap(goal_text, user=user)
        qwen_skipped_skills = []
        if build_mode == "standard":
            total_days = 84
            style = STYLE_DETAILED
            custom_requirements = ""
        # A standard build is budgeted at 60 minutes a day, not at
        # the user's own setting — the standard is the same for
        # everyone. A customised build uses their real daily minutes.
        daily_minutes = (60 if build_mode == "standard"
                         else int(settings_row.daily_minutes or 60))

        # A named goal with no curated template is NEVER silently
        # swapped for another goal's roadmap (Bug 1): the LLM drafts
        # one for the goal the user actually named. Only an empty
        # goal (no goal anywhere) falls back to Frontend — that is
        # what the old test "bad goal still works" covers.
        llm_drafted = False
        stored_fallback = False  # True when the plan below came
        # from the user's own current roadmap because the live
        # draft was rate-limited (see the fallback branch) — never
        # an LLM draft, and the summary says so.
        vendored_built = False  # True when the plan came straight
        # from the vendored roadmap.sh snapshot (no template, no LLM).
        vendored = None  # the snapshot dict, when one matched
        style = (style or STYLE_DETAILED).strip()
        if style not in PLAN_STYLES:
            style = STYLE_DETAILED
        qwen_skipped_skills = []
        if build_mode == "standard":
            # Standard means the template, as-is — no LLM draft,
            # no fallback to another goal's roadmap. The template
            # is picked by standard_key when one was given, else by
            # the goal — from the one registry, so an uploaded or
            # edited template builds exactly like a curated one. A
            # goal with no template is a plain error, not a quiet
            # swap: chat already checked this, so this is only the
            # safety net for a direct API call.
            registry = all_templates()
            if (standard_key or "").strip() in registry:
                _key = (standard_key or "").strip()
                template = registry[_key]
            else:
                _key, template = match_template(goal_text)
            # No template in the registry means NO standard build.
            # There is deliberately no vendored fallback here any
            # more: the four vendored-only roles (Android,
            # Full-Stack, QA, Technical Writer) lost their stored
            # rows when migration 0010 deleted the vendored rows,
            # and the snapshot files are not library entries — so
            # a standard build for one of those goals is a plain
            # error ("build a customised roadmap instead"), not a
            # quiet build from a snapshot. The customised branch
            # below still builds those goals from the snapshot
            # files; only the standard branch lost the fallback.
            if template is None:
                raise ValueError(
                    f"There is no industry-standard template for "
                    f"{goal_text} yet — build a customised roadmap "
                    "instead."
                )
        else:
            # When fine-tuned Hunar-Qwen is active, prefer its profile-aware 2-stage
            # blueprint (which skips known skills & grounds in Hybrid RAG + live scrape).
            qwen_result = None
            try:
                from hunar_ml.llama_client import qwen_base_url

                if qwen_base_url() and (goal_text or "").strip():
                    from .qwen_roadmap_builder import build_qwen_custom_template

                    qwen_result = build_qwen_custom_template(
                        goal_text,
                        profile=profile,
                        total_days=total_days,
                        daily_minutes=daily_minutes,
                        user_prompt=custom_requirements or "",
                        research=research,
                    )
            except Exception:
                qwen_result = None

            if qwen_result is not None:
                template, qwen_skipped_skills = qwen_result
                _key = ""
                llm_drafted = True
            else:
                _key, template = match_template(goal_text)
        if template is None:
            if not (goal_text or "").strip():
                _key, template = "frontend", TEMPLATES["frontend"]
            else:
                # RAG first: a goal with a vendored roadmap.sh
                # snapshot but no curated template (Full-Stack,
                # Android, QA, Technical Writer) builds straight
                # from the vendored topics, in order — fully offline,
                # no LLM needed. Only when there is no vendored
                # roadmap either does the LLM draft one.
                vendored = _vendored_snapshot(goal_text)
                if vendored is not None:
                    # The snapshot matched — maybe fuzzily (e.g.
                    # "Andriod Developer" found Android). Use the
                    # snapshot's own title from here on, so the
                    # roadmap is titled from the real goal, not the
                    # typo the user typed.
                    goal_text = _canonical_goal_name(
                        vendored.get("title", "") or goal_text)
                    template = _vendored_template(vendored, goal_text)
                    if template is not None:
                        _key = vendored.get("key") or ""
                        vendored_built = True
                if template is None:
                    # The plan is built around what the user already
                    # knows: skills come from the Profile (chat,
                    # settings or CV all land there), so the LLM can
                    # skip them. The job titles the research read
                    # ground the draft in what employers ask for.
                    job_titles = ""
                    jobs = research.get("jobs") or {}
                    if jobs.get("titles"):
                        job_titles = "; ".join(jobs["titles"][:10])
                    # v3: the phases draft comes first — grounded
                    # in the Tavily research and validated against
                    # the schema, so its resources are real links
                    # the research actually found. Depth and pacing
                    # adapt to the learner's level and hours a week
                    # (the Profile level, else the caller's value;
                    # hours from the daily minutes x working days
                    # when the caller did not pass them).
                    draft_level = level or (profile.level or None)
                    if hours_per_week is None:
                        workday_count = len(
                            settings_row.working_days or
                            ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
                        draft_hours = round(
                            daily_minutes * workday_count / 60, 1)
                    else:
                        draft_hours = hours_per_week
                    phases_plan = draft_phases_plan(
                        goal_text, total_days, research,
                        skills=list(profile.skills or []),
                        job_notes=job_titles, level=draft_level,
                        hours_per_week=draft_hours)
                    template = None
                    if phases_plan is not None:
                        template = phases_to_template(
                            phases_plan.get("phases") or [], goal_text)
                    if template is None:
                        # Fallback: the old template-shaped draft.
                        # It stays — a goal the phases draft cannot
                        # validate must still build when the LLM
                        # can draft the old shape.
                        template = _draft_llm_plan(
                            goal_text, total_days, style=style,
                            custom_requirements=custom_requirements,
                            skills=list(profile.skills or []),
                            job_notes=job_titles)
                    if template is None:
                        # Rate-limited, not hopeless: when the
                        # provider was rate-limited (a temporary
                        # quota problem — NOT a bad key, a missing
                        # model or no provider at all, which need
                        # the admin and must never be hidden) and
                        # the research already holds the user's own
                        # Active roadmap for this goal, build from
                        # THAT instead of failing outright — a
                        # rebuild that keeps their existing plan is
                        # honest and useful, and the summary below
                        # says so plainly, so nobody mistakes it
                        # for a fresh draft. (The agent-built
                        # stored roadmap cannot be the fallback
                        # here: when one exists for the goal,
                        # match_template already found it above
                        # and the LLM path never runs.)
                        template = _rate_limit_fallback_template(
                            research)
                        if template is not None:
                            stored_fallback = True
                    if template is None:
                        # No template, no vendored roadmap, and the
                        # provider did not answer: say WHY, in plain
                        # words, instead of the generic "no LLM
                        # provider answered" — a bad key, a model
                        # the provider does not have, and a network
                        # failure are three different fixes, and the
                        # admin can only act on the real one. The
                        # full detail (provider + model + error) is
                        # in the admin logs; this message names
                        # neither a model nor a provider, because
                        # Hunar never shows those to the user.
                        raise ValueError(
                            f"Could not draft a {goal_text} roadmap: "
                            f"{_plain_provider_reason()} Add a "
                            "provider key in the Admin Dashboard "
                            "and try again."
                        )
                    llm_drafted = not stored_fallback
        # The goal as typed may carry a typo ("But AI Enginer") or a
        # stray word: once a template matched, use the template's
        # own name from here on, so the description, the version
        # note and the chat reply all say "AI Engineer", not the
        # typo. A vendored build uses the snapshot's own title the
        # same way. An LLM-drafted plan keeps the goal the user
        # actually named — there is no template name to take.
        if template is not None and not llm_drafted:
            if vendored_built and (vendored or {}).get("title"):
                goal_text = _canonical_goal_name(
                    vendored.get("title", ""))
            else:
                goal_text = _canonical_goal_name(
                    template.get("title", goal_text))
        # A stored template older than the freshness rule is
        # re-validated before it is used to build anything (Task 4):
        # _refresh_template_if_stale returns a fresh template when
        # it refreshed the row, else None (fresh already, no stored
        # row, or no current source to refresh from — then the old
        # template is used as-is, and its age stays visible).
        if _key:
            fresh_template = _refresh_template_if_stale(_key)
            if fresh_template is not None:
                template = fresh_template
        if not llm_drafted and not vendored_built:
            # RAG enrichment: the template's items gain the real
            # roadmap.sh sub-topics underneath them. The structure
            # (titles, order, item count) never changes — standard
            # and customised alike keep the template exactly.
            template = _enrich_with_vendored(template, goal_text)
        # Ensure EVERY module has complete sequential sub-topics (>= 4)
        # so multi-day modules always divide cleanly into distinct daily topics.
        template = _ensure_detailed_subtopics(
            template, goal_text, research=research, allow_llm=llm_drafted
        )
        if not llm_drafted and build_mode == "customised":
            # Customised builds start from the standard template
            # and shape it around what the user already knows:
            # known skills become light revision, not full lessons.
            template = _lighten_known_skills(
                template, list(profile.skills or []))
        # Trim the plan to the style the user picked: "detailed"
        # keeps everything, "80_20" keeps the vital fifth of each
        # milestone, "custom" keeps the items about the user's focus
        # topics. (LLM-drafted 80/20 plans already asked for few
        # items, so trimming again is harmless — it just re-checks.)
        focus = (_focus_words(custom_requirements)
                 if style == STYLE_CUSTOM else None)
        template = apply_style(template, style, focus)

        days = list(settings_row.working_days or
                    ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
        plan = personalise_plan(
            template, total_days, daily_minutes, days,
            ease=ease,
        )
        # Record the research ON the plan (Task 2): the sources
        # this roadmap was actually researched from — each with
        # used / failed / missing — so the Roadmap row carries
        # them (tools.save_roadmap stores plan["sources"]) and
        # anyone can see what the plan was built from.
        # Collect verified roadmap-level extras (recent main goal video,
        # transcript insights, recommended courses, best practices, mistakes
        # to avoid, interview prep perspective, and the Chat Agent's brief).
        roadmap_extras = _build_roadmap_extras(
            goal_text, research=research, brief=brief, allow_llm=llm_drafted
        )
        if qwen_skipped_skills:
            roadmap_extras["skipped_skills"] = qwen_skipped_skills
        plan_sources = dict(plan.get("sources") or {})
        plan_sources["research"] = research["sources_used"]
        if roadmap_extras.get("goal_video"):
            plan_sources["goal_video"] = roadmap_extras["goal_video"]
        if roadmap_extras.get("courses"):
            plan_sources["courses"] = roadmap_extras["courses"]
        plan["sources"] = plan_sources
        plan["extras"] = roadmap_extras

        budget = _budget(total_days, daily_minutes,
                         len(days), ease=ease)

        ok, errors = validate_plan(plan, budget)
        if not ok:
            raise ValueError("Roadmap did not pass checks: " + "; ".join(errors))

        # mode="keep" (or keep_old=True) is an API-level option
        # only: it leaves the old Active roadmap Active. Chat never
        # passes it any more (one roadmap per user).
        if mode == "keep":
            keep_old = True
        # The description: exactly 3 lines, from the goal + the
        # plan that was actually built (its milestone titles name
        # the ground it covers).
        description = build_description(goal_text, total_days, style,
                                        plan)
        roadmap = tools.save_roadmap(
            user.id, plan,
            change_reason=reason or "",
            # An LLM-drafted plan is labelled honestly in the summary.
            # A rate-limit fallback is labelled too: it is the
            # user's own existing plan, kept — not a fresh draft.
            change_summary=(f"Built from your current {goal_text} "
                            "roadmap — the live draft was "
                            "rate-limited, so this keeps your "
                            "existing plan; rebuild later for a "
                            "fresh draft. "
                            f"{total_days} days, "
                            f"{plan['total_minutes']} minutes in total."
                            if stored_fallback else
                            f"LLM-drafted {plan['title']}, "
                            f"{total_days} days, "
                            f"{plan['total_minutes']} minutes in total."
                            if llm_drafted else
                            f"Built from the roadmap.sh {goal_text} "
                            f"structure, {total_days} days, "
                            f"{plan['total_minutes']} minutes in total."
                            if vendored_built else
                            f"{plan['title']}, {total_days} days, "
                            f"{plan['total_minutes']} minutes in total."),
            keep_old=keep_old,
            style=style,
            custom_requirements=custom_requirements or "",
            build_mode=build_mode,
            standard_key="" if llm_drafted else (_key or ""),
            description=description,
            extras=roadmap_extras,
        )
        # Seed normalized 4-activity progress & skill mastery rows for this roadmap.
        try:
            from roadmaps.mastery import ensure_roadmap_activity_rows

            ensure_roadmap_activity_rows(user, roadmap)
        except Exception:
            pass

        # Assign the next 7 days of tasks from the new roadmap.
        from tasks.services import assign_tasks

        assign_tasks(user, days_ahead=7)

        _models.log_agent(user, "roadmap", "done",
                          f"roadmap v{roadmap.version} built")
        return roadmap
    except ValueError:
        # A plain-English build error (no template, failed checks):
        # pass it up unchanged, so the caller can show it as-is.
        raise
    except Exception as exc:  # noqa: BLE001 - any error fails the build
        # Plain words only: the user sees this in the chat / API reply.
        raise ValueError(f"Could not build your roadmap: {exc}") from exc


# ---------------------------------------------------------------------------
# Generation service (v3): the ONE pipeline both the API and chat
# use to build a roadmap, with a RoadmapGeneration row tracking it.
# ---------------------------------------------------------------------------

# The steps, in order, as the frontend shows them. The labels live
# in this ONE tuple, so the row, the API and the chat all spell
# them the same way.
GENERATION_STEPS = ("Searching the web", "Reading sources",
                    "Building roadmap")


def _generation_row_steps():
    """Fresh step dicts for a new generation row: all pending."""
    return [{"label": label, "status": "pending"}
            for label in GENERATION_STEPS]


def _save_generation_row(row):
    """Save a generation row, never breaking the build to do it.

    Receives: a RoadmapGeneration row (or None). The row update is
    wrapped because tracking must never break the build itself —
    a database hiccup on the tracker is not a failed roadmap.
    """
    if row is None:
        return
    try:
        row.save()
    except Exception:
        pass


def _set_generation_step(row, index, status, current_step=""):
    """Move one step of a generation row, then save it (safe).

    Receives: the row (or None), the step index, the new status
    ("active" / "done"), and the current_step label to show.
    Steps are plain dicts in the row's steps JSON list, so this
    only rewrites that list in place.
    """
    if row is None:
        return
    try:
        steps = row.steps or []
        if 0 <= index < len(steps):
            steps[index]["status"] = status
            row.steps = steps
        if current_step:
            row.current_step = current_step
    except Exception:
        return
    _save_generation_row(row)


def _fail_generation(row, message):
    """Mark a generation row failed with a plain error (safe).

    Receives: the row (or None) + the plain-English message.
    Every step not already done is left as it is — the row shows
    how far the build got before it failed.
    """
    if row is None:
        return
    try:
        row.status = "failed"
        row.error = message
        row.current_step = ""
    except Exception:
        return
    _save_generation_row(row)


def generate_roadmap_for_user(user, *, goal, days=None,
                              daily_minutes=None, level=None,
                              hours_per_week=None, reason="",
                              ease=False, style="custom",
                              custom_requirements="",
                              build_mode="customised",
                              standard_key=None, generation_row=None,
                              keep_old=False, brief=""):
    """Build a roadmap for one user, tracking it on a generation row.

    Receives: a User + the build options (goal required; days and
    daily_minutes optional — a replan keeps the Active roadmap's
    length when days is None, and PlanSettings supplies the minutes
    when daily_minutes is None). `generation_row` is an existing
    RoadmapGeneration row to track the build on — the API view
    creates the row first and passes it in, so there is ONE row
    per build (the 202 response and the /latest/ poll read the
    same row); when None (the chat path), a row is created here
    as before. Returns: the built Roadmap row.
    Raises: ValueError with a plain-English message when the build
    cannot be done — the caller turns that into a 400 or a chat
    reply. This is the ONE pipeline both the API and chat use.
    Flow: create the RoadmapGeneration row (status "queued", all
    steps pending) — or reuse the row passed in — -> "processing",
    step 0 active, research the goal -> step 0 done, step 1 active
    (the draft + mapping read the research inside build_roadmap)
    -> step 2 active, build -> step 2 done, row "done" + the
    roadmap linked, return the row.
    On any exception the row is marked "failed" with the plain
    error and the ValueError is raised — a row is NEVER left stuck
    in "processing" (a finally clause catches even a failure in
    the tracking code itself). When the RoadmapGeneration model
    does not exist yet (another worker owns the model), the build
    still runs and returns the roadmap — tracking is skipped, not
    faked.
    """
    # The daily minutes are saved on PlanSettings first, so the
    # engine budgets from them — exactly like _build_roadmap_now
    # in agents/roadmap.py. A standard build always budgets at 60
    # and must NOT overwrite the user's own setting with 60.
    if daily_minutes is not None and \
            (build_mode or "customised").strip() != "standard":
        try:
            settings_row = _models.get_settings(user)
            settings_row.daily_minutes = daily_minutes
            settings_row.daily_minutes_explicit = True
            settings_row.save(update_fields=["daily_minutes",
                                             "daily_minutes_explicit"])
        except Exception:
            pass  # the build reads PlanSettings itself if this fails
    Generation = _models.model("roadmaps", "RoadmapGeneration")
    row = generation_row
    if row is None and Generation is not None:
        try:
            row = Generation.objects.create(
                user=user, goal=goal, status="queued",
                current_step="", steps=_generation_row_steps(),
                roadmap=None, error="")
        except Exception:
            row = None  # tracking skipped, the build still runs
    if row is not None and not (row.steps or []):
        # A row handed in by the caller (the API view creates its
        # row before the build) starts with no steps: give it the
        # same pending step list a fresh row gets, so the frontend
        # polls ONE row with live steps on it. The row's status is
        # left alone — the caller may already have marked it
        # "processing".
        try:
            row.steps = _generation_row_steps()
        except Exception:
            pass
        _save_generation_row(row)
    try:
        if row is not None:
            try:
                row.status = "processing"
                row.current_step = GENERATION_STEPS[0]
            except Exception:
                pass
            _set_generation_step(row, 0, "active",
                                 GENERATION_STEPS[0])
        research = research_roadmap(goal, user=user)
        if row is not None:
            _set_generation_step(row, 0, "done", GENERATION_STEPS[1])
            _set_generation_step(row, 1, "active", GENERATION_STEPS[1])
        # The draft + mapping read the research inside build_roadmap,
        # so "Reading sources" is done once the build starts.
        if row is not None:
            _set_generation_step(row, 1, "done", GENERATION_STEPS[2])
            _set_generation_step(row, 2, "active", GENERATION_STEPS[2])
        roadmap = build_roadmap(
            user, days=days, goal=goal, reason=reason, ease=ease,
            keep_old=keep_old,
            style=style, custom_requirements=custom_requirements,
            build_mode=build_mode, standard_key=standard_key,
            research=research, level=level,
            hours_per_week=hours_per_week, brief=brief)
        if row is not None:
            _set_generation_step(row, 2, "done", "")
            try:
                row.status = "done"
                row.roadmap = roadmap
                row.current_step = ""
                row.error = ""
            except Exception:
                pass
            _save_generation_row(row)
        return roadmap
    except ValueError as exc:
        # A plain-English build error: record it, then pass it up
        # unchanged, so the caller can show it as-is.
        _fail_generation(row, str(exc))
        raise
    except Exception as exc:  # noqa: BLE001 - any error fails the build
        message = f"Could not build your roadmap: {exc}"
        _fail_generation(row, message)
        raise ValueError(message) from exc
    finally:
        # Never leave a row stuck in "processing": if anything
        # above failed outside the except clauses (a tracking
        # error, a return-path surprise), close it as failed.
        if row is not None:
            try:
                if row.status in ("queued", "processing"):
                    row.status = "failed"
                    row.error = (row.error or
                                 "The roadmap build stopped "
                                 "unexpectedly.")
                    row.current_step = ""
                    _save_generation_row(row)
            except Exception:
                pass


def build_standard_plan(goal, days=84):
    """Build a template-shaped plan for a goal, with no user attached.

    Receives: a goal + total days (84, the standard length). Returns:
    (plan, research) — the personalised plan dict (the same shape
    build_roadmap saves: {title, total_days, milestones, sources,
    total_minutes}) and the research_roadmap() result (what the
    plan was researched from). No user is involved: no skill
    trimming, no daily-minutes setting — a standard plan is the
    same for everyone (60 minutes a day, Mon–Sat). Raises ValueError
    with a plain-English message when no plan can be built (no
    template, no LLM answer). Used by the admin "build with agent"
    endpoint (admin_dashboard/roadmaps_admin.py): the plan is
    stored as a StandardRoadmap row there, never as a user's
    roadmap. The research runs the same way as a user build —
    Tavily web research first, then live roadmap.sh and job
    listings, with our own stored roadmaps as supplementary
    reference only — so an admin-built row is researched, not
    typed up by hand. A goal with no template is drafted by the
    LLM, never built from a vendored snapshot: the snapshots are
    not library entries, so "build with agent" must not resurrect
    a deleted vendored key as a standard template.
    """
    goal_text = (goal or "").strip()
    if not goal_text:
        raise ValueError("Tell me the goal first — for example: "
                         "Frontend Developer.")
    total_days = max(7, min(364, int(days or 84)))
    research = research_roadmap(goal_text)
    _key, template = match_template(goal_text)
    llm_drafted = False
    vendored_built = False
    vendored = None
    if template is None:
        # No template — and NO vendored fallback here either (see
        # the standard branch of build_roadmap): the snapshots are
        # not library entries, so a template-less goal is drafted
        # by the LLM (grounded in the research above), never built
        # straight from a snapshot file.
        job_titles = ""
        jobs = research.get("jobs") or {}
        if jobs.get("titles"):
            job_titles = "; ".join(jobs["titles"][:10])
        phases_plan = draft_phases_plan(
            goal_text, total_days, research, job_notes=job_titles)
        if phases_plan is not None:
            template = phases_to_template(
                phases_plan.get("phases") or [], goal_text)
        if template is None:
            template = _draft_llm_plan(
                goal_text, total_days, style=STYLE_DETAILED,
                job_notes=job_titles)
        if template is None:
            raise ValueError(
                f"Could not draft a {goal_text} roadmap: "
                f"{_plain_provider_reason()} Add a provider key "
                "in the Admin Dashboard and try again.")
        llm_drafted = True
    if template is not None and not llm_drafted:
        if vendored_built and (vendored or {}).get("title"):
            goal_text = _canonical_goal_name(vendored.get("title", ""))
        else:
            goal_text = _canonical_goal_name(
                template.get("title", goal_text))
    if _key:
        fresh_template = _refresh_template_if_stale(_key)
        if fresh_template is not None:
            template = fresh_template
    if not llm_drafted and not vendored_built:
        template = _enrich_with_vendored(template, goal_text)
    plan = personalise_plan(
        template, total_days, 60,
        ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
    budget = _budget(total_days, 60, 6)
    ok, errors = validate_plan(plan, budget)
    if not ok:
        raise ValueError("Roadmap did not pass checks: "
                         + "; ".join(errors))
    plan_sources = dict(plan.get("sources") or {})
    plan_sources["research"] = research["sources_used"]
    plan["sources"] = plan_sources
    return plan, research
