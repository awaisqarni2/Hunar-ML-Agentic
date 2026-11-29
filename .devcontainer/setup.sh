#!/usr/bin/env bash
# Runs once, when the codespace is created: installs everything.
# Plain words: backend deps via uv, frontend deps via npm.
set -e
cd "$(dirname "$0")/.."

echo "--- installing uv ---"
pip install -q uv

echo "--- backend deps (uv sync) ---"
cd backend
uv sync --quiet
cd ..

echo "--- frontend deps (npm ci) ---"
cd frontend
npm ci --no-audit --no-fund
cd ..

echo "--- setup done ---"
