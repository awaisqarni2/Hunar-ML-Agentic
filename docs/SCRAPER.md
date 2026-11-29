# Scraper

The scraper uses no API keys. It respects robots.txt on a best-effort basis, uses random delays and backoff, caches pages in SQLite with TTL by volatility, and returns {ok, data, source_urls, fetched_at, error} without raising into the agent.

Scraping can break when sites change and may conflict with site terms; this project uses it for education and keeps cached evidence for offline demos.
