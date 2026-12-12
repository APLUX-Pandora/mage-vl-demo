# Video Preprocessing Options (`video_options`)

`pandora_mage_vl` uses the native C++ `pandora-video` library together with Mage-VL's dual-thread parallel `pixel + bitcost` codec decoders to select high-information macroblocks directly from H.264/H.265 bitstreams and pack them into compact visual canvases.

The same `video_options` schema is accepted by:

- Python SDK: `model.generate(..., video_options={...})`, `model.generate_stream(...)`, `model.preprocess_video(path, video_options={...})`, `model.count_tokens(messages, video_options={...})`, and per-video content items `{"type": "video", "video": path, "video_options": {...}}`.
- OpenAI HTTP API (`pandora-openai >= 0.8.0`): `POST /v1/chat/completions` and `POST /v1/responses`.
- Web UI: Video Preprocessing controls (rendered automatically from `capabilities.video_preprocessing`).

---

## 1. Parameters & Defaults (`mode = "codec"`)

| Key | Type | Default | Valid Range | Meaning |
| --- | --- | --- | --- | --- |
| `mode` | `str` | `"codec"` | `"codec"` | Mage-VL codec bitcost canvas packing mode. |
| `target_canvases` | `int` | `12` | `1 .. 32` | Total visual canvases packed across `[start_s, end_s]`. Each canvas uses `180–196` visual tokens across the 5 aspect-ratio buckets (`180` for 16:9 `576×320` → `12 × 180 = 2,160` tokens). |
| `group_size` | `int` | `20` | `4 .. 60` | Number of consecutive source frames grouped together for codec motion/bitcost scoring. |
| `images_per_group` | `int` | `4` | `1 .. 8` | Number of canvases allocated per temporal group. |
| `start_s` | `float \| None` | `None` | `>= 0.0` | Optional start timestamp in seconds (`None` = `0.0`). |
| `end_s` | `float \| None` | `None` | `> start_s` | Optional end timestamp in seconds (`None` = full video duration). |

> **Strict validation**: Passing unsupported frame-sampling keys (such as `fps`, `sampling`, `max_frames`, `min_frames`, or `mode="frames"`) raises `UnsupportedFeatureError` (HTTP `400`). Out-of-range values or wrong types raise `InputError` (HTTP `400`).

---

## 2. How Short Videos vs. Long Videos Are Handled (Context Budget Protection)

Regardless of whether the input video is 10 seconds or 10 minutes long:

- Mage-VL plans temporal groups evenly across `[start_s, end_s]` and **caps total output strictly at `target_canvases` (default `12`)**.
- At `180–196` visual tokens per canvas (`180` for 16:9 `576×320`), default `target_canvases=12` consumes **`2,160–2,352` visual tokens**, safely leaving **`> 5,800` tokens** inside `CL=8192` for system prompt, multi-turn history, and generation.
- To analyze a specific segment of a long video in higher temporal detail, slice with `start_s` / `end_s`, e.g. `{"mode": "codec", "target_canvases": 12, "start_s": 60.0, "end_s": 75.0}`.
- Call `model.count_tokens(messages, video_options=...)` to inspect exact token usage before running inference.

---

## 3. CPU Affinity Tuning for Concurrent Video (`pandora-runtime >= 1.1.0`)

Because Mage-VL runs parallel `pixel + bitcost` codec decoders per stream, concurrent requests (`max_concurrency >= 2`) benefit significantly from dedicating non-NPU big/medium cores to `video_affinity` on 8-core SoCs:

```python
from pandora_mage_vl import CpuOptions, LanguageModel, Runtime

# Example for 8-core QCS8625 (default model cores [2,3,7]): isolate video decode onto [0,1,4,5,6]
rt = Runtime(cpu=CpuOptions(affinity="default", video_affinity=[0, 1, 4, 5, 6]))
with LanguageModel.from_pretrained("models", runtime=rt, max_concurrency=2) as model:
    ...
```

- **8-core SoCs**: Isolate `video_affinity` onto non-NPU big/medium cores (for example `[0, 1, 4, 5, 6]`) to reduce CPU contention during concurrent video preprocessing.
- **6-core SoCs**: Keep the default `video_affinity` setting; avoid pinning video decoding exclusively to efficiency cores.
