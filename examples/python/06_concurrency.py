#!/usr/bin/env python3
"""Concurrent text + video chat with isolated DynamicCaches (max_concurrency=4)."""
import concurrent.futures
import os

from pandora_mage_vl import DynamicCache, LanguageModel

MODEL_DIR = os.environ.get("MAGE_VL_MODELS", "models")
VIDEO_PATH = os.environ.get("MAGE_VL_VIDEO", "samples/videos/home_security_nvr.mp4")

with LanguageModel.from_pretrained(MODEL_DIR, max_concurrency=4, async_init=True) as model:
    def run_text_session(name: str, secret: str) -> tuple[str, str, str, int]:
        with DynamicCache() as cache:
            r1 = model.generate(
                [{"role": "user", "content": f"Remember my code is {secret}. Reply only ACK."}],
                past_key_values=cache,
                max_new_tokens=16,
                do_sample=False,
            )
            r2 = model.generate(
                [{"role": "user", "content": "What is my code? Reply only the code."}],
                past_key_values=cache,
                max_new_tokens=16,
                do_sample=False,
            )
            q = cache.query()
            return name, r1.text, r2.text, q["logical_history_tokens"]

    def run_video_session(name: str, opts: dict, prompt: str) -> tuple[str, str, str, int]:
        with DynamicCache() as cache:
            r1 = model.generate(
                [
                    {
                        "role": "user",
                        "content": [
                            {"type": "video", "video": VIDEO_PATH},
                            {"type": "text", "text": prompt},
                        ],
                    }
                ],
                past_key_values=cache,
                video_options=opts,
                do_sample=False,
            )
            r2 = model.generate(
                [{"role": "user", "content": "Is this scene indoors or outdoors? Answer briefly."}],
                past_key_values=cache,
                max_new_tokens=24,
                do_sample=False,
            )
            q = cache.query()
            return name, r1.text, r2.text, q["logical_history_tokens"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futs = [
            pool.submit(run_text_session, "text_slot", "ORCHID-42"),
            pool.submit(
                run_video_session,
                "video_full_8c",
                {"mode": "codec", "target_canvases": 8, "group_size": 16, "images_per_group": 4},
                "Describe what happens in this video briefly.",
            ),
            pool.submit(
                run_video_session,
                "video_slice_4c",
                {"mode": "codec", "start_s": 2.0, "end_s": 10.0, "target_canvases": 4, "group_size": 12, "images_per_group": 4},
                "What is the setting of this clip?",
            ),
        ]
        for fut in futs:
            name, t1, t2, toks = fut.result()
            print(f"[{name}] turn1={t1!r}\n  turn2(cached_tokens={toks})={t2!r}")
