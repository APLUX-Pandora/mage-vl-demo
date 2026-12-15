# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/01_text_chat.py](python/01_text_chat.py) | Streaming text chat (`async_init=True` by default; pass `--no-async-init` to disable). |
| [python/02_image_chat.py](python/02_image_chat.py) | Single-image understanding using `samples/images/sample_frame.png`. |
| [python/04_video_chat.py](python/04_video_chat.py) | Video understanding with `inspect_video()`, `preprocess_video()`, `count_tokens()`, and `video_options` slicing/budgets. |
| [python/05_multi_turn.py](python/05_multi_turn.py) | Multi-turn `DynamicCache` conversation with `cache.query()`, oldest-turn trimming, `cache.reset()`, and re-seeding. |
| [python/06_concurrency.py](python/06_concurrency.py) | Single-instance `max_concurrency=4` concurrent text and video sessions with isolated `DynamicCache` instances. |
| [c/image_chat.c](c/image_chat.c) | Single-image C ABI request from a raw RGB image file. |
| [c/cache_chat.c](c/cache_chat.c) | Three-turn C ABI cache reuse (`mage_vl_cache_t`). |

Matching OpenAI-compatible HTTP client examples with the same names live in [../openai/examples/python/](../openai/examples/python/) plus [../openai/examples/curl/text_chat.sh](../openai/examples/curl/text_chat.sh).

## Before you run

Complete [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Run every command from the Demo root in the activated environment. Stop the Web Demo first; examples and the Web Demo share the NPU.

## Python examples

### 01_text_chat.py

Stream a text reply through `LanguageModel.generate_stream()`. Asynchronous QNN HTP context initialization is enabled by default (`--async-init`); pass `--no-async-init` to disable it.

```bash
python examples/python/01_text_chat.py
```

| Option | Default | Purpose |
| --- | --- | --- |
| `--model-dir` | `models` (or `MAGE_VL_MODELS`) | Path to the downloaded model directory |
| `--prompt` | `"Briefly explain what video understanding means."` | Prompt text |
| `--async-init` / `--no-async-init` | `true` | Enable (default) or disable in-memory async model initialization |

Output:

```text
Video understanding is the ability of a computer system to analyze and interpret the visual content, actions, and events occurring over time in a video.
finish_reason=stop
```

### 02_image_chat.py

Describe `samples/images/sample_frame.png` in a single-image request.

```bash
python examples/python/02_image_chat.py
```

Output:

```text
The image shows people in an indoor area standing and moving near the counter and doorway.
```

### 04_video_chat.py

Inspect container metadata (`inspect_video()`), preview Mage-VL codec bitcost preprocessing (`preprocess_video(..., include_frames=True)`), verify the token budget (`count_tokens()`), and run video Q&A on both a `[start_s, end_s]` slice and the full clip using `video_options`.

```bash
python examples/python/04_video_chat.py
```

Output (excerpt):

```text
Container metadata: {'width': 1280, 'height': 720, ...}
Preprocessed slice: mode=codec canvases=8 est_tokens=...
Token plan (slice): {'fits': True, ...}
Slice answer: ...
Full video answer: ...
```

### 05_multi_turn.py

Reuse a `DynamicCache` across multiple turns, inspect `system_tokens` and per-turn `turn_tokens` via `cache.query()`, trim the oldest turns, call `cache.reset()`, and re-seed the kept turns.

```bash
python examples/python/05_multi_turn.py
```

Output (excerpt):

```text
cache_reset=True
--- Phase 1: cached multi-turn conversation ---
turn 1: reply='ACK' ...
cached recall (secret word): 'ORCHID'
--- Phase 2: trim oldest turns, reset KV, and re-seed kept history ---
after reset: turns=0 system_tokens=0 ...
ask trimmed fact (city): 'UNKNOWN'
ask kept fact (lucky number): '7391'
```

### 06_concurrency.py

Run concurrent text and video multi-turn sessions on one shared `LanguageModel(..., max_concurrency=4, async_init=True)` instance with isolated `DynamicCache` objects.

```bash
python examples/python/06_concurrency.py
```

Output (excerpt):

```text
[text_slot] turn1='ACK'
  turn2(cached_tokens=...)='ORCHID-42'
[video_full_8c] turn1=...
  turn2(cached_tokens=...)=...
[video_slice_4c] turn1=...
  turn2(cached_tokens=...)=...
```

## C example

### image_chat.c

Build against the headers and prebuilt library in `sdk/`:

Prepare a 576x320 raw RGB image from the bundled sample frame:

```bash
python -c 'from pathlib import Path; from PIL import Image; Path("image-576x320.rgb").write_bytes(Image.open("samples/images/sample_frame.png").convert("RGB").resize((576, 320)).tobytes())'
```

```bash
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -Wall -Wextra -Werror -I sdk/include examples/c/image_chat.c -L sdk/lib -L"$runtime_dir" \
  -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed -Wl,-rpath,"$runtime_dir" \
  -lmage_vl -Wl,-rpath,'$ORIGIN/sdk/lib' -o image_chat
./image_chat models image-576x320.rgb
```

Output (excerpt):

```text
The image depicts an indoor space with people visible in the scene.
```

### cache_chat.c

Reuse a cache lease across three built-in requests with a 64-token greedy budget per turn. Release the cache lease before closing the model.

```bash
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -Wall -Wextra -Werror -I sdk/include examples/c/cache_chat.c -L sdk/lib -L"$runtime_dir" \
  -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed -Wl,-rpath,"$runtime_dir" \
  -lmage_vl -Wl,-rpath,'$ORIGIN/sdk/lib' -o cache_chat
./cache_chat models
```

Output (excerpt):

```text
ACK
KV: turn=1 retained=37 reused=0 actual=37
Alice
KV: turn=2 retained=58 reused=37 actual=58
ORCHID
KV: turn=3 retained=82 reused=58 actual=82
```

See [C ABI](../docs/C_ABI.md) for ownership and error handling.
