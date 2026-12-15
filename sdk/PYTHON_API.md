# Python API

`pandora_mage_vl` · Text, image and video requests through the Mage-VL SDK (G8.6).

<a id="1-quick-start"></a>

## Quick start

Complete [Install](../README.md#1-install) and [Model Setup](../docs/MODEL_SETUP.md) first. From the repository root, run `source .venv/bin/activate` in the shell, then use Python in that environment:

```python
from pandora_mage_vl import LanguageModel

with LanguageModel.from_pretrained("models") as model:
    result = model.generate(
        [{
            "role": "user",
            "content": [
                {"type": "video", "video": "samples/videos/home_security_nvr.mp4"},
                {"type": "text", "text": "Summarize the visible actions in this video."},
            ],
        }],
        max_new_tokens=64,
        do_sample=False,
        repetition_penalty=1.0,
        video_target_canvas=12,    # Total canvas budget for the video
        video_group_size=20,       # Candidate frames sampled per temporal group
        video_images_per_group=4,  # Canvases assembled per group
    )
    print(result.text)
```

The context manager closes the model and its automatically created default Runtime.

<a id="2-interface-overview"></a>

## API overview

| Entry / complete public signature | Purpose | Return | Example |
| --- | --- | --- | --- |
| `LanguageModel(model_dir, *, runtime=None, max_concurrency=1, async_init=True)` | Construct a local model; equivalent to the preferred factory below. | `LanguageModel` | Quick start above uses the factory. |
| `LanguageModel.from_pretrained(model_dir, *, runtime=None, max_concurrency=1, async_init=True)` | Load a local package with one complete matching target. | `LanguageModel` | [Image](../examples/python/02_image_chat.py), [Async init](../examples/python/01_text_chat.py) |
| `model.generate(messages, *, max_new_tokens=None, do_sample=None, temperature=None, top_p=None, top_k=None, repetition_penalty=None, presence_penalty=None, frequency_penalty=None, seed=None, return_audio=False, past_key_values=None, video_target_canvas=None, video_group_size=None, video_images_per_group=None)` | Run a synchronous independent request or one explicit cache turn. | `GenerationResult` | [Text](../examples/python/01_text_chat.py), [image](../examples/python/02_image_chat.py), [video](../examples/python/04_video_chat.py) |
| `model.generate_stream(messages, *, max_new_tokens=None, do_sample=None, temperature=None, top_p=None, top_k=None, repetition_penalty=None, presence_penalty=None, frequency_penalty=None, seed=None, return_audio=False, past_key_values=None, video_target_canvas=None, video_group_size=None, video_images_per_group=None)` | Reserve one request and return its context-managed Unicode update iterator. Work advances during iteration. | `GenerationStream`, yielding `GenerationUpdate` | [Streaming example](#lifecycle) |
| `model.close()` | Checked synchronous release after streams and caches; repeated successful close is harmless. | `None` | Quick-start `with` calls it automatically. |
| `DynamicCache()` | Create an initially unbound, explicit native KV conversation lease. | `DynamicCache` | [Three-turn cache](../examples/python/05_multi_turn.py) |
| `cache.query()` | Return Plan-A context accounting (`turns`, `logical_history_tokens`, `system_tokens`, `turn_tokens`, `context_capacity`, `context_usable_tokens`, `remaining_tokens`, `valid`). | `dict` | [Context control](../examples/python/05_multi_turn.py) |
| `cache.reset()` | Clear the entire conversation KV cache (including `system`) on this cache's slot immediately without touching NPU compute or other concurrent slots. Also recovers an invalidated (`valid=False`) cache. | `None` | [Context control](../examples/python/05_multi_turn.py) |
| `cache.status()` | Query detailed native KV lease status (`cache_id`, `cached_tokens`, `backend_tokens`, `reused_tokens`, `system_tokens`, `turn_tokens`, etc.) after closing the stream. | `dict` | [Cache status fields](LM_REFERENCE.md#conversation-policy) |
| `cache.close()` | Release the lease before model teardown; idempotent after success. | `None` | Cache example's `with` block |
| `stream.close()` | Wait for serialized work and discard the reserved request; safe on early loop exit. | `None` | [Lifecycle](#lifecycle). |

Properties have no call arguments: `model.capabilities` returns a read-only capability mapping (supporting both `model.capabilities["async_init"]` and `model.capabilities.async_init`); `model.generation_config` is a read-only mapping with the loaded model’s default generation budget; `model.runtime` returns the Runtime supplied at load time, or `None` when the model owns its default settings. `stream.result` returns the final `GenerationResult` only after a terminal update (or confirmed cancellation of a started stream); before then it raises `BusyError`.

```python
print(model.capabilities["inputs"])                 # ('text', 'image', 'video')
print(model.capabilities["outputs"])                # ('text',)
print(model.capabilities["max_concurrency"])        # 1 (or configured K)
print(model.capabilities["async_init"])             # True by default (False when async_init=False)
print(model.capabilities["cache_reset"])            # True
print(model.capabilities["generation_parameters"])
print(dict(model.generation_config))
```

[All Python/C examples](../examples/README.md) are indexed separately. `VideoPacketModel(model_dir, *, runtime=None, max_output_tokens=256, max_output_words=60, do_sample=None, repetition_penalty=None)` is the lower-level timed-packet extension; its methods, parameters and outputs are specified in the separate [packet reference](ADVANCED_VIDEO_API.md).

<a id="3-parameters"></a>

## Parameters

### Loading and generation

The loading rows apply to the constructor and `from_pretrained`; generation rows apply to both `generate` and `generate_stream`. None is accepted only where explicitly stated.

| Parameter | Type | Required / default; omitted or None result | Valid values / range / unit / restriction |
| --- | --- | --- | --- |
| `model_dir` | `str`, `os.PathLike` or `None` | Positional argument required. Explicit `None` resolves `MAGE_VL_MODELS`, then `./models`, then one unique immediate child package. | Local package root containing `models.json`, common resources and one complete target for the detected SoC. [Path rules](../docs/MODEL_SETUP.md). |
| `runtime` | This SDK's `Runtime` or `None` | Optional keyword-only; omitted/None creates a model-owned default Runtime. | CPU `default`, burst, normal priority, device 0. [Runtime values](RUNTIME_API.md). |
| `max_concurrency` | positive `int` excluding `bool` | Optional keyword-only; default **`1`**. | Integer in `[1, 64]`; `<= 0`, `bool`, or non-int raises `InputError`. `1` runs the single-lane path; `>= 2` enables G8.6 `SlotScheduler` with `hot_slots=1` (1 DSP PD hot slot + CPU DDR cold slots via `saveHotSlot`/`loadHotSlot`, avoiding `QnnMem_register 8003` on 32-bit DSP PD platforms such as QCS8550/QCS8625/QCS8275; IQ10-class >4 GB DSP VA platforms may use `hot_slots=max_concurrency`). Exposed in `model.capabilities["max_concurrency"]`. |
| `async_init` | `bool` | Optional keyword-only; default **`True`**. | Must be `bool`; non-bool (e.g. `1`, `"true"`, `None`) raises `InputError`. Encrypted model packages remain `"allow-async-init": false`. When `True`, the SDK overrides `allow-async-init: true` and `groupContext.share_resources: false` strictly in memory (zero disk writes) to accelerate multi-shard QNN HTP initialization. Exposed in `model.capabilities["async_init"]`. |
| `messages` | Nonempty `list` or `tuple` of message mappings | Required; None/empty is invalid. | Each message has exactly `role` and `content`. Optional initial `system`, alternating `user`/`assistant`, final `user`. Only explicit messages are supplied; no implicit history. |
| `role` | `str` | Required in every message. No None. | `system`, `user`, `assistant`. Missing initial `system` uses `You are a helpful assistant.` |
| `content` | `str` or nonempty ordered `list`/`tuple` of item mappings | Required per message; None invalid. | Text must be nonempty after stripping except visual-only final user input. No NUL, invalid UTF-8 or model control markers. |
| Item `type` | `str` | Required per content item. | `text`, `image` (JPEG/PNG auto-bucketed via RGB BICUBIC to `448×448`, `512×384`, `384×512`, `576×320`, or `320×576`), `video` (finite local H.264/H.265 MP4/MOV). `audio` is unsupported. |
| `max_new_tokens` | `int` excluding `bool`, or `None` | Optional; omission or None uses the loaded model’s default token budget (`256`). Demo examples explicitly use `64`. | `1..(context - 2)` (`1..8190` in v2); input, retained KV and output reserve must fit the loaded model context (`8192` in v2). No silent truncation. |
| `do_sample` | `bool` or `None` | Optional; omitted/None = **`False`** (deterministic greedy argmax). | `False` or `True`. Invalid types raise `InputError`. |
| `temperature` | Number or `None` | Optional; omitted/None = **`1.0`**, inactive when `do_sample=False`. | Positive finite value; explicit non-None requires `do_sample=True` (otherwise raises `InputError`). |
| `top_p` | Number or `None` | Optional; omitted/None = **`1.0`**, inactive when `do_sample=False`. | Finite value in `(0, 1]`; explicit non-None requires `do_sample=True`. |
| `top_k` | `int` excluding `bool`, or `None` | Optional; omitted/None = **`0`** (no top-k filtering). | Nonnegative uint32; explicit non-None requires `do_sample=True`. |
| `repetition_penalty` | Number or `None` | Optional; omitted/None = **`1.0`** (neutral). | Positive finite value; applies over the trailing 64-token window of full input + generated tokens (active in greedy and sampling modes). |
| `presence_penalty` | Number or `None` | Optional; omitted/None = **`0.0`** (neutral). | Finite value in `[-2.0, 2.0]`; OpenAI semantics on generated tokens in the trailing window. |
| `frequency_penalty` | Number or `None` | Optional; omitted/None = **`0.0`** (neutral). | Finite value in `[-2.0, 2.0]`; OpenAI semantics on generated tokens in the trailing window. |
| `seed` | `int` excluding `bool`, or `None` | Optional; omitted/None uses Genie's default **`42`**. | Signed 32-bit integer. Reseeds per request for deterministic sampling across single-lane and concurrent runs. Accepted without error in greedy mode. |
| `return_audio` | `bool` | Optional; `False`. | Only `False` supported; `True` raises `UnsupportedFeatureError`. |
| `past_key_values` | This SDK's `DynamicCache` or `None` | Optional; omitted/None means an independent request. | First use (or first use after `cache.reset()`) accepts `[optional system, optional user/assistant history..., user]`; follow-up turns accept one new `user` message. |
| `video_target_canvas` | positive uint32 `int` or `None` | Optional; omitted/None = **`12`**. | Divisible by `video_images_per_group`. New video requests only. |
| `video_group_size` | positive uint32 `int` or `None` | Optional; omitted/None = **`20`**. | Divisible by `video_images_per_group`. New video requests only. |
| `video_images_per_group` | positive uint32 `int` or `None` | Optional; omitted/None = **`4`**. | Canvases per group. New video requests only. |

**SDK defaults vs upstream recommended sampling**:
- **SDK / API unified defaults**: Omitting sampling parameters or passing `None` always resolves to deterministic greedy decoding (`do_sample=False`, `temperature=1.0`, `top_p=1.0`, `top_k=0`, `repetition_penalty=1.0`, `presence_penalty=0.0`, `frequency_penalty=0.0`, `seed=None -> 42`). Each request is independent and never inherits previous requests' sampling parameters or model-package overrides.
- **Upstream recommended sampling (`models.json` `recommended_generation`)**: Per [microsoft/Mage-VL](https://huggingface.co/microsoft/Mage-VL) (`README.md`, `generation_config.json`, and reference `inference.py`), Mage-VL officially recommends deterministic greedy decoding (`do_sample=False`, with no extra `temperature`, `top_p`, `top_k`, or penalty overrides) for both multimodal (image/video) and text-only inputs (no separate multimodal vs text-only presets). The Demo examples explicitly pass `do_sample=False` (and `max_new_tokens=64, repetition_penalty=1.0` in Quick start).

| Mode (`models.json`) | Python SDK | OpenAI HTTP / Web UI | Source |
| --- | --- | --- | --- |
| `default` (multimodal image/video & text-only) | `do_sample=False` | `temperature=0.0` | [microsoft/Mage-VL](https://huggingface.co/microsoft/Mage-VL) (`README.md`, `generation_config.json`, `inference.py`) |

<a id="4-results-and-cleanup"></a>

## Results and cleanup

### `GenerationResult`

| Field / value | Meaning |
| --- | --- |
| `text: str` | Newly generated answer, without replaying the input. |
| `audio: None` | No generated speech/audio. |
| `finish_reason="stop"` | Natural model end-of-sequence. |
| `finish_reason="length"` | Output token budget reached. |
| `finish_reason="cancelled"` | Confirmed cancellation of a started request. |
| `is_complete: bool` | `True` exactly when `finish_reason == "stop"`. |

### Errors

All SDK exceptions inherit from `GenerationError` (`RuntimeError`) and expose a read-only `.category` attribute (`input`, `unsupported`, `busy`, `closed`, `resource`, `authorization`, `backend`, `internal`) matching the C ABI error codes:

| Exception | `.category` | Meaning / handling |
| --- | --- | --- |
| `InputError` (also `ValueError`) | `"input"` | Invalid messages, media, parameter type/range, or context/output budget. |
| `UnsupportedFeatureError` | `"unsupported"` | Unsupported role, media capability or explicit control. |
| `BusyError` | `"busy"` | Active request/cache conflict, concurrent call on the same `DynamicCache`, `cache.reset()` during active generation, or all concurrency slots occupied. |
| `ClosedError` | `"closed"` | Operation on a closed model, stream, or cache. |
| `InferenceError` | `"backend"` / `"resource"` / `"authorization"` / `"internal"` | Native loading, authorization, or execution failure. |

### Lifecycle

```python
with model.generate_stream(messages) as stream:
    for update in stream:
        print(update.delta, end='', flush=True)
    result = stream.result
```

Close streams, then caches, then models, and finally any caller-owned Runtime. Do not close a model while any stream or cache is still open.

### Concurrency (`max_concurrency`)

- `max_concurrency=1` (default): single-lane serialized path, identical behavior to v1.0.0.
- `max_concurrency > 1`: single model instance backed by G8.6 `SlotScheduler` (`hot_slots=1` + CPU DDR cold slots):
  - Multiple threads may call `generate` / `generate_stream` concurrently on stateless requests (interleaved streaming; excess requests wait FIFO).
  - Up to `max_concurrency` `DynamicCache` instances may run multi-turn conversations concurrently without KV cross-talk; concurrent requests targeting the *same* `DynamicCache` raise `BusyError`.
  - Vision encoding runs atomically between LM time slices via `runExclusiveNpu`.
  - Cancellation or error on one lane affects only that lane.
- One native model instance per process is supported; handles are process-local and must not be reused after `fork()`.

<a id="5-advanced-usage"></a>

## Advanced

### Explicit KV cache control (Plan A)

`DynamicCache` exposes two minimal primitives for caller-controlled context management without implicit truncation or summarization:

- **`cache.query()`** returns:
  - `turns` (`int`): committed turn count
  - `logical_history_tokens` (`int`): total committed history tokens in KV
  - `system_tokens` (`int`): token count of the `system` segment
  - `turn_tokens` (`list[int]`): per-turn token counts (including chat template tokens), oldest to newest, satisfying `system_tokens + sum(turn_tokens) == logical_history_tokens`
  - `context_capacity` (`int`), `context_usable_tokens` (`int`), `remaining_tokens` (`int`), `valid` (`bool`)
- **`cache.reset()`** immediately clears the entire conversation KV cache (including `system`) on this cache's slot without touching NPU compute or interrupting other concurrent lanes. After `reset()`, `turns == 0`, `system_tokens == 0`, `turn_tokens == []`, `logical_history_tokens == 0`, `valid == True`, and the next turn starts fresh (allowing a new `system` prompt or trimmed history via `cache_seed_history`). Calling `reset()` while a stream is active on the same cache raises `BusyError` without mutating state. Calling `reset()` on an invalidated (`valid=False`) cache recovers it to an empty valid state.

Self-service oldest-turn trimming pattern (see [examples/python/05_multi_turn.py](../examples/python/05_multi_turn.py)):

```python
def trim_oldest_turns(turns, turn_tokens, drop_fraction=0.5):
    target = sum(turn_tokens) * drop_fraction
    freed, drop = 0, 0
    while drop < len(turns) - 1 and freed < target:
        freed += turn_tokens[drop]
        drop += 1
    return turns[drop:]

info = cache.query()
if info["remaining_tokens"] < 512:
    kept = trim_oldest_turns(history, info["turn_tokens"])
    cache.reset()
    # Pass [{"role": "system", ...}, *kept_messages, new_user_msg] on the next generate(..., past_key_values=cache)
```

### Async initialization (`async_init=True` by default)

`LanguageModel.from_pretrained("models")` enables `async_init=True` by default to accelerate multi-shard QNN HTP context loading in memory without modifying encrypted model files. Pass `async_init=False` to disable it. See [examples/python/01_text_chat.py](../examples/python/01_text_chat.py).

[Shared Runtime API](RUNTIME_API.md) covers hardware settings and explicit close order. [Packet API](ADVANCED_VIDEO_API.md) documents `VideoPacketModel`; [C ABI](../docs/C_ABI.md) documents native integration.


### Unified Video Preprocessing, `video_options`, Token Counting, and KV Snapshots

Powered by `pandora-video` (parallel pixel + bitcost patched FFmpeg decoding), `LanguageModel` supports video file inputs under both `max_concurrency=1` and `max_concurrency>=2`:

### `video_options` (Codec Bitcost Mode)

Pass `video_options={...}` to `generate()`, `generate_stream()`, `preprocess_video()`, or `count_tokens()` (or per content item `{"type": "video", "video": path, "video_options": {...}}`):

| Key | Type | Default | Constraints |
| --- | --- | --- | --- |
| `mode` | `str` | `"codec"` | Must be `"codec"` (`"frames"` raises `UnsupportedFeatureError`) |
| `target_canvases` | `int` | `12` | Positive, divisible by `images_per_group`, `target_canvases * tokens_per_canvas < context_tokens` (up to `32` in v2 `CL=8192`) |
| `group_size` | `int` | `20` | Positive candidate frames per group, divisible by `images_per_group` |
| `images_per_group` | `int` | `4` | Positive canvases per group |
| `start_s` | `float \| None` | `None` | Optional start timestamp in seconds (`>= 0`) |
| `end_s` | `float \| None` | `None` | Optional end timestamp in seconds (`> start_s`) |

Frame-sampling keys from non-codec VLMs (`fps`, `max_frames`, `min_frames`, `sampling`) raise `UnsupportedFeatureError`.

### Open Preprocessing & Token Budgeting Methods

- `model.inspect_video(path) -> dict`: Fast MP4/MOV container probe (`< 20 ms`, zero pixel decoding).
- `model.preprocess_video(path, *, video_options=None, include_frames=False) -> VideoPreprocessResult`: Runs demux + parallel pixel/bitcost decode + codec canvas packing without invoking ViT/LM; returns `visual_units`, `estimated_video_tokens`, `statistics`, and optional RGB8 canvases `(N, H, W, 3)` in the selected aspect-ratio bucket (e.g. `(N, 320, 576, 3)` for 16:9).
- `model.count_tokens(messages, *, video_options=None, past_key_values=None, max_new_tokens=None) -> dict`: Estimates prompt + video visual tokens and context fit without decoding video pixels.

### Persistent KV Snapshots

- `cache.save(dir_path) -> dict`: Atomically persists Genie KV session (`kv.bin`) + metadata (`cache_meta.json`) to a new directory.
- `DynamicCache.load(dir_path, model) -> DynamicCache`: Restores a saved conversation snapshot onto a live model slot (works in both `max_concurrency=1` and `max_concurrency>=2`).

See also: [Video Preprocessing Options (`VIDEO_OPTIONS.md`)](../docs/VIDEO_OPTIONS.md) for full parameter ranges, long-video auto-downsampling behavior, and concurrent `video_affinity` tuning.
