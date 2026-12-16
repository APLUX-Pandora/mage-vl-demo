#!/usr/bin/env python3
"""OpenAI-compatible HTTP server & Web UI for Pandora Mage-VL."""
from __future__ import annotations

import argparse
import signal
from pathlib import Path

from pandora_mage_vl import LanguageModel
from pandora_openai import WebConfig, serve

DEMO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = DEMO_ROOT / "samples"

WEB_EXAMPLES = [
    {
        "title": "Text Q&A",
        "text": "Briefly explain what video understanding means.",
    },
    {
        "title": "Image understanding",
        "text": "Describe the visible people and their actions.",
        "media": [str(SAMPLES_DIR / "images" / "sample_frame.png")],
    },
    {
        "title": "Video understanding",
        "text": "Summarize the visible actions in this video.",
        "media": [str(SAMPLES_DIR / "videos" / "home_security_nvr.mp4")],
    },
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Pandora Mage-VL OpenAI server")
    parser.add_argument(
        "--model-dir",
        "--model",
        dest="model_dir",
        default="models",
        help="Path to Mage-VL model directory",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=7861)
    parser.add_argument("--max-concurrency", type=int, default=1)
    parser.add_argument("--async-init", dest="async_init", action="store_true", default=True, help="Enable async Genie model initialization (default)")
    parser.add_argument("--no-async-init", dest="async_init", action="store_false", help="Disable async Genie model initialization")
    parser.add_argument("--video-decode-workers", type=int, default=None)
    parser.add_argument("--max-tokens", type=int, default=0, help="Web UI max output tokens (0 = unlimited)")
    parser.add_argument("--no-web", action="store_true", help="Disable Web UI (API only)")
    parser.add_argument("--api-key-file", default=None)
    parser.add_argument("--storage-dir", default="run")
    args = parser.parse_args()

    if args.max_tokens < 0:
        parser.error("--max-tokens must be >= 0")

    web = None if args.no_web else WebConfig(
        title="Mage-VL",
        description="Multimodal video, image, and text understanding on device NPU.",
        examples=WEB_EXAMPLES,
        max_tokens=None if args.max_tokens == 0 else args.max_tokens,
        temperature=0.0,
    )

    shutting_down = False

    def _handle_shutdown(_signum: int, _frame: object) -> None:
        nonlocal shutting_down
        if shutting_down:
            return
        shutting_down = True
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)

    model: LanguageModel | None = None
    try:
        model = LanguageModel.from_pretrained(
            args.model_dir,
            max_concurrency=args.max_concurrency,
            async_init=args.async_init,
            video_decode_workers=args.video_decode_workers,
        )
        serve(
            model,
            model_id="mage-vl",
            host=args.host,
            port=args.port,
            web=web,
            store_dir=Path(args.storage_dir),
            api_key_file=args.api_key_file,
        )
    except KeyboardInterrupt:
        pass
    finally:
        if model is not None:
            model.close()


if __name__ == "__main__":
    main()
