#!/usr/bin/env python3
"""Mage-VL OpenAI API: upload MP4 via /v1/files and chat with video_options (full & time slice)."""
import os

import httpx
from openai import OpenAI

BASE_URL = os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:7861/v1")
API_KEY = os.environ.get("OPENAI_API_KEY", "not-required")
VIDEO_PATH = os.environ.get("MAGE_VL_VIDEO", "samples/videos/home_security_nvr.mp4")
PROMPT = "Summarize the visible actions in this video."
HEADERS = {"Authorization": f"Bearer {API_KEY}"}

with open(VIDEO_PATH, "rb") as f:
    up = httpx.post(
        f"{BASE_URL}/files",
        headers=HEADERS,
        files={"file": (os.path.basename(VIDEO_PATH), f, "video/mp4")},
        data={"purpose": "user_data"},
        timeout=120.0,
    )
up.raise_for_status()
file_id = up.json()["id"]
print("Uploaded file_id:", file_id)

client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
resp = client.chat.completions.create(
    model="mage-vl",
    messages=[
        {
            "role": "user",
            "content": [
                {"type": "file", "file": {"file_id": file_id}},
                {"type": "text", "text": PROMPT},
            ],
        }
    ],
    max_tokens=64,
    temperature=0,
    extra_body={
        "timings": True,
        "video_options": {
            "mode": "codec",
            "target_canvases": 12,
            "group_size": 20,
            "images_per_group": 4,
        },
    },
)
print("Full video reply:", resp.choices[0].message.content)
print("Usage:", resp.usage)
print("Timings:", getattr(resp, "timings", None))

slice_resp = httpx.post(
    f"{BASE_URL}/responses",
    headers=HEADERS,
    json={
        "model": "mage-vl",
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_video", "file_id": file_id},
                    {"type": "input_text", "text": PROMPT},
                ],
            }
        ],
        "max_output_tokens": 64,
        "temperature": 0,
        "timings": True,
        "video_options": {
            "mode": "codec",
            "start_s": 2.0,
            "end_s": 12.0,
            "target_canvases": 8,
            "group_size": 16,
            "images_per_group": 4,
        },
    },
    timeout=180.0,
)
slice_resp.raise_for_status()
data = slice_resp.json()
print("Slice reply:", data["output"][0]["content"][0]["text"])
print("Slice timings:", data.get("timings"))
