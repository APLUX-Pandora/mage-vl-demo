#!/usr/bin/env python3
"""Single-image understanding through the Mage-VL Python SDK."""
import os

from pandora_mage_vl import LanguageModel

MODEL_DIR = os.environ.get("MAGE_VL_MODELS", "models")
IMAGE_PATH = os.environ.get("MAGE_VL_IMAGE", "samples/images/sample_frame.png")
PROMPT = "Describe the visible people and their actions."

with LanguageModel.from_pretrained(MODEL_DIR) as model:
    result = model.generate(
        [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": IMAGE_PATH},
                    {"type": "text", "text": PROMPT},
                ],
            }
        ],
        max_new_tokens=64,
        do_sample=False,
    )
    print(result.text)
