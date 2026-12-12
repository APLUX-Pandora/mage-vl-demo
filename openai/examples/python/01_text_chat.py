#!/usr/bin/env python3
"""Mage-VL OpenAI API: streaming text chat."""
import os

from openai import OpenAI

BASE_URL = os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:7861/v1")
API_KEY = os.environ.get("OPENAI_API_KEY", "not-required")
PROMPT = "Briefly explain what video understanding means."

client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
stream = client.chat.completions.create(
    model="mage-vl",
    messages=[{"role": "user", "content": PROMPT}],
    max_tokens=64,
    temperature=0,
    stream=True,
)
for chunk in stream:
    if chunk.choices and chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)
print()
