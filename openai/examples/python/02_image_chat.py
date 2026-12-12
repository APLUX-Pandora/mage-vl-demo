#!/usr/bin/env python3
"""Mage-VL OpenAI API: single-image chat."""
import base64
import os
from pathlib import Path

from openai import OpenAI

BASE_URL = os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:7861/v1")
API_KEY = os.environ.get("OPENAI_API_KEY", "not-required")
IMAGE_PATH = os.environ.get("MAGE_VL_IMAGE", "samples/images/sample_frame.png")
PROMPT = "Describe the visible people and their actions."

b64 = base64.b64encode(Path(IMAGE_PATH).read_bytes()).decode("ascii")
client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
resp = client.chat.completions.create(
    model="mage-vl",
    messages=[
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": PROMPT},
            ],
        }
    ],
    max_tokens=64,
    temperature=0,
)
print(resp.choices[0].message.content)
