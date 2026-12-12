#!/usr/bin/env python3
"""Mage-VL OpenAI API: concurrent text + video requests against --max-concurrency >= 2 server."""
import concurrent.futures
import os
import time

import httpx

BASE_URL = os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:7861/v1")
API_KEY = os.environ.get("OPENAI_API_KEY", "not-required")
VIDEO_PATH = os.environ.get("MAGE_VL_VIDEO", "samples/videos/home_security_nvr.mp4")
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


def call_video(name: str, vopt: dict, question: str) -> tuple[str, str, dict | None]:
    r = httpx.post(
        f"{BASE_URL}/chat/completions",
        headers=HEADERS,
        json={
            "model": "mage-vl",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "file", "file": {"file_id": file_id}},
                        {"type": "text", "text": question},
                    ],
                }
            ],
            "max_tokens": 48,
            "temperature": 0,
            "timings": True,
            "video_options": vopt,
        },
        timeout=180.0,
    )
    r.raise_for_status()
    d = r.json()
    return name, d["choices"][0]["message"]["content"], d.get("timings")


def call_text() -> tuple[str, str, dict | None]:
    r = httpx.post(
        f"{BASE_URL}/chat/completions",
        headers=HEADERS,
        json={
            "model": "mage-vl",
            "messages": [{"role": "user", "content": "What is the capital of France? One word."}],
            "max_tokens": 16,
            "temperature": 0,
            "timings": True,
        },
        timeout=120.0,
    )
    r.raise_for_status()
    d = r.json()
    return "text", d["choices"][0]["message"]["content"], d.get("timings")


t0 = time.perf_counter()
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
    futs = [
        pool.submit(
            call_video,
            "video_full_8c",
            {"mode": "codec", "target_canvases": 8, "group_size": 16, "images_per_group": 4},
            "Describe what happens in this video briefly.",
        ),
        pool.submit(
            call_video,
            "video_slice_4c",
            {"mode": "codec", "start_s": 2.0, "end_s": 10.0, "target_canvases": 4, "group_size": 12, "images_per_group": 4},
            "What is the setting of this clip?",
        ),
        pool.submit(call_text),
    ]
    for fut in futs:
        name, txt, tm = fut.result()
        print(f"[{name}] {txt!r} timings={tm}")
print(f"Total concurrent wall: {(time.perf_counter() - t0) * 1000:.1f} ms")
