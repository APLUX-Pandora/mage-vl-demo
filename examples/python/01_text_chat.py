#!/usr/bin/env python3
"""Streaming text chat through the Mage-VL Python SDK."""
import argparse
import os

from pandora_mage_vl import LanguageModel

MODEL_DIR = os.environ.get("MAGE_VL_MODELS", "models")
PROMPT = "Briefly explain what video understanding means."


def main() -> None:
    parser = argparse.ArgumentParser(description="Mage-VL streaming text chat")
    parser.add_argument("--model-dir", default=MODEL_DIR, help="Path to Mage-VL model directory")
    parser.add_argument("--prompt", default=PROMPT, help="User prompt")
    parser.add_argument("--async-init", dest="async_init", action="store_true", default=True, help="Enable async model initialization (default)")
    parser.add_argument("--no-async-init", dest="async_init", action="store_false", help="Disable async model initialization")
    args = parser.parse_args()

    with LanguageModel.from_pretrained(args.model_dir, async_init=args.async_init) as model:
        with model.generate_stream(
            [{"role": "user", "content": args.prompt}],
            max_new_tokens=64,
            do_sample=False,
        ) as stream:
            for update in stream:
                if update.delta:
                    print(update.delta, end="", flush=True)
            print()
            print(f"finish_reason={stream.result.finish_reason}")


if __name__ == "__main__":
    main()
