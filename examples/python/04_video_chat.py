#!/usr/bin/env python3
"""Video understanding: inspect_video, preprocess_video, count_tokens, and video_options."""
import os

from pandora_mage_vl import LanguageModel

MODEL_DIR = os.environ.get("MAGE_VL_MODELS", "models")
VIDEO_PATH = os.environ.get("MAGE_VL_VIDEO", "samples/videos/home_security_nvr.mp4")
PROMPT = "Summarize the visible actions in this video."

with LanguageModel.from_pretrained(MODEL_DIR, async_init=True) as model:
    meta = model.inspect_video(VIDEO_PATH)
    print("Container metadata:", meta)

    slice_opts = {
        "mode": "codec",
        "target_canvases": 8,
        "group_size": 16,
        "images_per_group": 4,
        "start_s": 2.0,
        "end_s": 12.0,
    }
    prep = model.preprocess_video(VIDEO_PATH, video_options=slice_opts)
    print(
        f"Preprocessed slice: mode={prep.mode} canvases={prep.visual_units} "
        f"est_tokens={prep.estimated_video_tokens} "
        f"wall_decode_ms={prep.statistics['wall_decode_ms']:.1f}"
    )

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "video", "video": VIDEO_PATH},
                {"type": "text", "text": PROMPT},
            ],
        }
    ]
    plan = model.count_tokens(messages, video_options=slice_opts, max_new_tokens=64)
    print("Token plan (slice):", plan)
    if not plan["fits"]:
        raise RuntimeError("Video prompt does not fit in context window")

    slice_result = model.generate(messages, video_options=slice_opts, max_new_tokens=64, do_sample=False)
    print("Slice answer:", slice_result.text)
    print("Slice timings:", dict(slice_result.statistics))

    full_opts = {
        "mode": "codec",
        "target_canvases": 12,
        "group_size": 20,
        "images_per_group": 4,
    }
    full_result = model.generate(messages, video_options=full_opts, max_new_tokens=64, do_sample=False)
    print("Full video answer:", full_result.text)
