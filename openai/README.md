# Pandora Mage-VL OpenAI-Compatible Server

Serves `pandora_mage_vl.LanguageModel` over the shared `pandora-openai` server (`/v1/chat/completions`, `/v1/responses`, `/v1/files`, `/v1/conversations`, `/v1/models`, and Web UI with offline Markdown rendering and built-in text, image, and video examples).

## Quick Start

From the Demo root in the activated environment:

```bash
sh openai/start.sh --model-dir models --port 7861 --max-concurrency 4   # async_init is enabled by default; pass --no-async-init to disable
```

In a second terminal:

```bash
sh openai/examples/curl/text_chat.sh
```

Or with the OpenAI Python client:

```bash
python -m pip install -r openai/requirements.txt
python openai/examples/python/01_text_chat.py
```

## Sampling Defaults & Recommended Parameters

- **HTTP API unified default**: When sampling fields (`temperature`, `top_p`, `top_k`, `repetition_penalty`, `presence_penalty`, `frequency_penalty`, `seed`) are omitted, the server delegates to the SDK's unified greedy default (`do_sample=False`, neutral `temperature=1.0`, `top_p=1.0`, `top_k=0`, `repetition_penalty=1.0`, `presence_penalty=0.0`, `frequency_penalty=0.0`, `seed=42`). Omitting `max_tokens` generates until EOS or remaining context capacity.
- **Mage-VL official recommendation & Web UI default (`models.json` `recommended_generation`)**: Per upstream [microsoft/Mage-VL](https://huggingface.co/microsoft/Mage-VL) (`README.md`, `generation_config.json`, and reference `inference.py`), Mage-VL recommends deterministic greedy decoding (`do_sample=False` / `temperature=0.0`, with no extra sampling or penalty overrides) for both multimodal (image/video) and text-only inputs (no separate multimodal vs text-only presets). The Web UI (`openai/serve.py`) and all `openai/examples/` explicitly pass `temperature=0.0` / `temperature=0` to match the upstream recommendation; pass a positive `temperature` (optionally with `top_p`, `top_k`, or penalties) to enable stochastic sampling.

| Mode (`models.json`) | Python SDK | OpenAI HTTP / Web UI | Source |
| --- | --- | --- | --- |
| `default` (multimodal image/video & text-only) | `do_sample=False` | `temperature=0.0` | [microsoft/Mage-VL](https://huggingface.co/microsoft/Mage-VL) (`README.md`, `generation_config.json`, `inference.py`) |

## Video Inputs & `video_options`

Mage-VL uses Codec Bitcost preprocessing (`mode: "codec"`). Supported `video_options` keys (passed via `extra_body={"video_options": ...}` in OpenAI Python SDK or `video_options` in REST JSON):

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `mode` | string | `"codec"` | Must be `"codec"` (Mage-VL bitcost canvas packing) |
| `target_canvases` | int | `12` | Total visual canvases (`<= 32` in `CL=8192`, divisible by `images_per_group`; auto-bucketed `576×320` for 16:9) |
| `group_size` | int | `20` | Candidate frames per time group (divisible by `images_per_group`) |
| `images_per_group` | int | `4` | Canvases emitted per time group |
| `start_s` | float | `null` | Optional clip start timestamp (seconds, `>= 0`) |
| `end_s` | float | `null` | Optional clip end timestamp (seconds, `> start_s`) |

Passing frame-sampling options (`fps`, `max_frames`, `min_frames`, `sampling`, or `mode: "frames"`) returns HTTP `400` (`unsupported_feature`).

## Examples

Each Python example matches the [SDK example](../examples/README.md) of the same name and runs against a live server (`OPENAI_BASE_URL=http://127.0.0.1:7861/v1`):

| Example | What it does |
| --- | --- |
| [python/01_text_chat.py](examples/python/01_text_chat.py) | Streaming text chat via `/v1/chat/completions`. |
| [python/02_image_chat.py](examples/python/02_image_chat.py) | Single-image chat using `samples/images/sample_frame.png`. |
| [python/04_video_chat.py](examples/python/04_video_chat.py) | Upload MP4 via `/v1/files`, full-video & `[start_s, end_s]` slice Q&A with `video_options` and `timings.video_preprocess_ms`. |
| [python/05_multi_turn.py](examples/python/05_multi_turn.py) | Multi-turn conversation via `/v1/conversations`, context query, and `/v1/edge_extension/conversations/{id}/reset`. |
| [python/06_concurrency.py](examples/python/06_concurrency.py) | Concurrent text and video requests against a `--max-concurrency >= 2` server. |
| [curl/text_chat.sh](examples/curl/text_chat.sh) | Text chat with `curl`. |

SDK C examples (`examples/c/image_chat.c`, `examples/c/cache_chat.c`) and local pixel inspection (`inspect_video`, `preprocess_video`) are native/local SDK features with no HTTP counterpart.

See [HTTP_API.md](HTTP_API.md) and [Video Preprocessing Options](../docs/VIDEO_OPTIONS.md) for the full wire contract and parameter ranges.
