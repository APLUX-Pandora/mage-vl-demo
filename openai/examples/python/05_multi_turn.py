#!/usr/bin/env python3
"""Mage-VL OpenAI API: multi-turn conversation, context query, and KV cache reset."""
import os

import httpx

BASE_URL = os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:7861/v1")
API_KEY = os.environ.get("OPENAI_API_KEY", "not-required")
HEADERS = {"Authorization": f"Bearer {API_KEY}"}

conv = httpx.post(f"{BASE_URL}/conversations", headers=HEADERS, json={}, timeout=30.0)
conv.raise_for_status()
cid = conv.json()["id"]
print("Created conversation:", cid)

try:
    r1 = httpx.post(
        f"{BASE_URL}/responses",
        headers=HEADERS,
        json={
            "model": "mage-vl",
            "conversation": cid,
            "input": "My name is Alice and my secret word is ORCHID. Reply only ACK.",
            "max_output_tokens": 24,
            "temperature": 0,
            "timings": True,
        },
        timeout=120.0,
    )
    r1.raise_for_status()
    print("Turn 1:", r1.json()["output"][0]["content"][0]["text"])

    r2 = httpx.post(
        f"{BASE_URL}/responses",
        headers=HEADERS,
        json={
            "model": "mage-vl",
            "conversation": cid,
            "input": "What is my secret word? Reply only the word.",
            "max_output_tokens": 24,
            "temperature": 0,
            "timings": True,
        },
        timeout=120.0,
    )
    r2.raise_for_status()
    print("Turn 2 (cached):", r2.json()["output"][0]["content"][0]["text"])

    ctx = httpx.get(f"{BASE_URL}/edge_extension/conversations/{cid}/context", headers=HEADERS, timeout=30.0)
    ctx.raise_for_status()
    print("Context before reset:", ctx.json())

    rst = httpx.post(f"{BASE_URL}/edge_extension/conversations/{cid}/reset", headers=HEADERS, json={}, timeout=30.0)
    rst.raise_for_status()
    print("Reset status:", rst.json())
finally:
    httpx.delete(f"{BASE_URL}/conversations/{cid}", headers=HEADERS, timeout=30.0)
