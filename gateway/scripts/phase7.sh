#!/usr/bin/env bash
# Phase 7: run the gateway in front of a real local model (Ollama) and measure it.
# Needs: Ollama (https://ollama.com, or `brew install ollama`) and Python 3.11+.
# Downloads the model once (llama3.2:1b, about 1.3 GB). Results: bench/phase7-results.md
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL="${MODEL:-llama3.2:1b}"

command -v ollama >/dev/null || { echo "Ollama not found. Install it from https://ollama.com (or: brew install ollama)." >&2; exit 1; }

if ! curl -sf http://127.0.0.1:11434/api/version >/dev/null; then
  echo "== starting ollama"
  ollama serve >/tmp/phase7-ollama.log 2>&1 &
  for _ in $(seq 1 30); do curl -sf http://127.0.0.1:11434/api/version >/dev/null && break; sleep 1; done
fi
echo "== ollama $(curl -s http://127.0.0.1:11434/api/version)"
echo "== pulling $MODEL (first run only)"
ollama pull "$MODEL"

echo "== python environment"
[[ -d .venv ]] || python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -e '.[dev]'

echo "== config pointing at localhost"
sed -e 's#http://mock-primary:8001#http://127.0.0.1:8001#' \
    -e 's#http://mock-backup:8002#http://127.0.0.1:8002#' \
    -e 's#http://ollama:11434#http://127.0.0.1:11434#' \
    -e "s#upstream_model: \"llama3.2:1b\"#upstream_model: \"$MODEL\"#" \
    config.example.yaml > .phase7-config.yaml

pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; rm -f .phase7-config.yaml; }
trap cleanup EXIT
MOCK_NAME=primary uvicorn llm_gateway.mock_provider:app --port 8001 --log-level warning & pids+=($!)
MOCK_NAME=backup uvicorn llm_gateway.mock_provider:app --port 8002 --log-level warning & pids+=($!)
GATEWAY_CONFIG=.phase7-config.yaml uvicorn llm_gateway.app:app_from_env --factory --port 8080 --log-level warning & pids+=($!)
for _ in $(seq 1 30); do curl -sf http://127.0.0.1:8080/livez >/dev/null && break; sleep 1; done

echo "== one call through the gateway to the real model"
curl -s -D- http://127.0.0.1:8080/v1/chat/completions \
  -H 'Authorization: Bearer demo-payments-token' -H 'content-type: application/json' \
  -d '{"model":"local-llama","max_tokens":40,"messages":[{"role":"user","content":"Say hello in five words."}]}' \
  | grep -iE '^HTTP|x-gateway-provider|"content"' || true
echo

echo "== benchmark (sequential, 10 requests per side)"
python bench/real_model.py --direct http://127.0.0.1:11434 --upstream-model "$MODEL" \
  --gateway http://127.0.0.1:8080 --token demo-payments-token --model local-llama -n 10 \
  | tee bench/phase7-results.md
echo "== saved to gateway/bench/phase7-results.md"
