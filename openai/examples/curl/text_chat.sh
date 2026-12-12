#!/bin/sh
set -eu

BASE_URL="${OPENAI_BASE_URL:-http://127.0.0.1:7861/v1}"
API_KEY="${OPENAI_API_KEY:-not-required}"

curl -sS "${BASE_URL}/chat/completions" \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer ${API_KEY}" \
  -d '{
    "model": "mage-vl",
    "messages": [
      {"role": "user", "content": "Briefly explain what video understanding means."}
    ],
    "max_tokens": 64,
    "temperature": 0
  }'
echo
