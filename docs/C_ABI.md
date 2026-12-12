# C ABI

`sdk/include/mage_vl.h` · `sdk/lib/libmage_vl.so` · Native text, image and packet inference.

## Build and link

From the Demo root, compile against the shipped header and library; the library carries its QNN runtime:

Install the SDK and its bundled Runtime wheel in the active environment as described in [SDK installation](../sdk/README.md#install).

```bash
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -I sdk/include your_app.c -L sdk/lib -L"$runtime_dir" \
  -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed -Wl,-rpath,"$runtime_dir" \
  -lmage_vl -Wl,-rpath,'$ORIGIN/sdk/lib' -o your_app
```

Use the matching headers and library. For custom hardware settings, include [pandora_runtime.h](../sdk/include/pandora_runtime.h) and use the configuration and status layouts it declares. See [Runtime](../sdk/RUNTIME_API.md).

Use Linux AArch64. Keep `libmage_vl.so`, `libmage_ffmpeg_pixel.so`, `libmage_ffmpeg_bitcost.so` and the `qnn248/` directory together in the same directory. For a deployment without Python, extract `libpandora_runtime.so.5` from the bundled wheel and make it available to the system loader. The device requires native LMS and a compatible BSP, drivers, FastRPC and DSP firmware. If your application demuxes containers, link the demux library it uses. See [device requirements](MODEL_SETUP.md#device-requirements).

## Lifecycle

```text
initialize options → create (or create_with_config) → configure / submit → advance and drain / poll → reset or destroy
```

### Packet scheduling and shutdown

1. Initialize model options and create the model.
2. Open stream, enqueue contiguous windows ahead of their packets. The client chooses intervals; SDK chooses sampling/keyframe adjustment and model tensors.
3. Feed original packets in decode order. On WOULD_BLOCK do not unref/replace the packet: next/drain, retire finished plans and retry the same bytes. Bound no-progress retries and report incompatible resource budgets rather than dropping data.
4. Advance next and drain both queues. Use per-segment incremental UTF8 decoding or write raw bytes. Plan further windows when slots become available. Do not feed a future interval before its plan exists.
5. At real source EOF call finish_input; advance/drain until all expected windows finish and queues empty. Zero from next is insufficient as a completion condition.
6. On stop, stop new input, wait for active calls, optionally serialized abort/reset, then destroy. Release packet/container/output resources on every path. Never destroy from a signal handler or another thread while native work is active.

If creation fails with an empty owner slot, the slot stays empty. Copy the diagnostic and correct the cause before retrying. On checked cleanup failure the owner remains available for cleanup. Abort runs between native calls.

## Functions

| Function | Parameters and return / error |
| --- | --- |
| `int32_t mage_vl_prepare_process(void)` | Returns UNSUPPORTED; use create_status/create_error to inspect initialization errors. |
| `int32_t mage_vl_default_options(mage_vl_options *options)` | Non-NULL writable output; initializes every field, size and ABI. 0 or -1 for NULL. |
| `mage_vl_engine *mage_vl_create(const char *model_dir, const mage_vl_options *options)` | Nonempty models.json package-root path (relative to cwd if relative) and initialized options; returned owned pointer or NULL. No automatic discovery in C. On NULL read create_status/create_error on the same thread. Partial construction unwinds native owners. |
| `void mage_vl_destroy(mage_vl_engine *engine)` | Releases all model/context/decoder/queue resources. NULL is allowed; reusing/destroying an already freed non-NULL pointer is invalid. Wait for all users/calls first. |
| `int32_t mage_vl_create_status(void)` | Last prepare/create status for this thread; 0 or negative. |
| `const char *mage_vl_create_error(void)` | Borrowed thread-local NUL-terminated diagnostic; copy before another prepare/create on that thread or thread exit. Do not free. |
| `const char *mage_vl_last_error(const mage_vl_engine *engine)` | Borrowed diagnostic, or static invalid-handle text for NULL. Copy before another call changes the error or before destroy. Do not free. |
| `int32_t mage_vl_get_info(const mage_vl_engine *engine, mage_vl_info *info)` | Initialized writable output; 0 or negative. |
| `int32_t mage_vl_get_stats(const mage_vl_engine *engine, mage_vl_stats *stats)` | Initialized writable output; 0 or negative. |
| `int32_t mage_vl_open_stream(mage_vl_engine *engine, const mage_vl_stream_info *stream)` | Requires EMPTY, validates metadata; copies extradata/keyframe arrays. 0 or negative. |
| `int32_t mage_vl_enqueue_segment(mage_vl_engine *engine, const mage_vl_segment *segment)` | Requires OPEN, valid contiguous future window and copied question. 0, -7 queue full (not consumed), or another negative error. |
| `int32_t mage_vl_feed_packet(mage_vl_engine *engine, const mage_vl_packet *packet)` | Requires OPEN; consumes/copies the full original packet or none. 0, -7 backpressure, or another negative error. |
| `int32_t mage_vl_finish_input(mage_vl_engine *engine)` | Flushes EOF once, idempotent in EOF; invalid when unopened. 0 or negative. |
| `int32_t mage_vl_next(mage_vl_engine *engine)` | Synchronously advances model work/generation; number of new text/event items, 0 when no new item, or negative. May block for prefill; zero alone is not completion. |
| `int32_t mage_vl_read_text(mage_vl_engine *engine, uint8_t *dst, size_t capacity, mage_vl_text_info *info)` | Copies up to capacity bytes from one segment; count excludes NUL (no terminator added), 0 if empty/capacity zero, or negative. capacity <= INT32_MAX; dst may be NULL only for zero capacity. Sets segment_id when text is returned. Short read retains suffix; chunks can split UTF-8. |
| `int32_t mage_vl_read_event(mage_vl_engine *engine, mage_vl_event *event)` | Copies one event: 1, empty: 0, error: negative. No model work. |
| `int32_t mage_vl_abort(mage_vl_engine *engine, uint64_t segment_id)` | Serialized cancellation of pending unfinished window. Retains generated text and keeps later windows and decoder continuity. Drain the output and call next as needed until the CANCELLED event arrives. 0 or negative; not a concurrent interrupt. |
| `int32_t mage_vl_reset(mage_vl_engine *engine)` | Clears decoder/stream/KV/plans/text/events/stats while retaining loaded models; returns EMPTY. 0 or negative. |

| Function | Purpose | Returns |
| --- | --- | --- |
| `mage_vl_create_with_runtime` | Load a model into an empty owned output slot with an optional Runtime (defaults: `async_init=false`, `max_concurrency=1`). | `0` or a negative status. |
| `mage_vl_create_with_config` | Load a model with optional JSON configuration `{"async_init": false, "max_concurrency": 1}` and optional Runtime. | `0` or a negative status. |
| `mage_vl_query_config` | Read loaded configuration JSON (`async_init`, `max_concurrency`, `context_capacity`, `context_usable_tokens`, `cache_reset`, `default_system_prompt`). | `0` or a negative status. |
| `mage_vl_destroy_owned` | Release the model and clear the owner slot on success. Refuses with `BUSY` while any cache or concurrent request is active. | `0` or a negative status. |
| `mage_vl_configure_request` | Configure one independent request (`max_concurrency == 1`). | `0` or a negative status. |
| `mage_vl_get_default_max_new_tokens` | Read the loaded model’s default generation token budget. | `0` on success, with a writable uint32 output. |
| `mage_vl_start_image_rgb` | Start image input with tightly packed default-bucket RGB8 (`576×320` for v2, `512×288` for v1). | `0` or a negative status. |
| `mage_vl_start_image_rgb_wh` | Start image input with tightly packed RGB8 in any of the 5 supported canvas buckets (`448×448`, `512×384`, `384×512`, `576×320`, `320×576`). | `0` or a negative status. |
| `mage_vl_open_timed_stream` | Open a stream with a presentation timestamp for each frame. | `0` or a negative status. |
| `mage_vl_enqueue_window` | Queue a contiguous time interval before feeding its packets. | `0` or a negative status. |
| `mage_vl_next_at` | Advance a timed stream to the requested playback position. | Number of new output items or a negative status. |
| `mage_vl_configure_packet_generation` | Configure generation for an idle packet model. | `0` or a negative status. |
| `mage_vl_request_submit_text` | Thread-safe concurrent text request submission (`max_concurrency >= 2`, `cache_id == 0` for stateless or pinned cache ID). | `0` or a negative status. |
| `mage_vl_request_submit_image_rgb` | Thread-safe concurrent default-bucket RGB8 image request submission (`max_concurrency >= 2`; ViT runs via `runExclusiveNpu`). | `0` or a negative status. |
| `mage_vl_request_submit_image_rgb_wh` | Thread-safe concurrent multi-bucket RGB8 image request submission (`width×height` in the 5 supported canvas buckets; `max_concurrency >= 2`). | `0` or a negative status. |
| `mage_vl_live_begin` / `push_packet` / `finish` / `abort` / `destroy` / `free_string` | Live H.264/H.265 compressed packet streaming session with incremental ViT + G8.8+ KV prefill (used by `pandoramagevl`). | `0` or a negative status. |
| `mage_vl_request_poll` | Wait up to `timeout_ms` for streamed UTF-8 bytes or terminal `stop_reason` on a concurrent request handle. | `0` or a negative status. |
| `mage_vl_request_cancel` | Cancel an in-flight concurrent request without affecting other concurrent lanes. | `0` or a negative status. |
| `mage_vl_request_last_error` | Read diagnostic string for a concurrent request handle. | Borrowed NUL-terminated string. |
| `mage_vl_request_destroy` | Wait for cancellation/completion and release a concurrent request handle (`NULL` allowed). | `0` or a negative status. |

### Options and public structures

Options field defaults/ranges (initialized by `mage_vl_default_options`):

The default packet creation option is 256 output tokens. Web and example applications explicitly pass their own budgets; a 64-token application preset does not change this default.

| Field | C type | Default / contract |
| --- | --- | --- |
| `struct_size`, `abi_version` | uint32 | sizeof struct, 1; initialized by default_options |
| `max_output_tokens` | uint32 | 256, positive and <context_tokens (8192 in v2) |
| `max_output_words` | uint32 | 60, positive whitespace word cap |
| `max_queued_segments` | uint32 | 2, at least 2 |
| `max_pending_bytes` | uint64 | 256 MiB, positive and enough for one segment's required media/model buffers |
| `max_output_queue_bytes` | uint64 | 64 KiB, at least 4096; drain output before producing more |
| `reserved0`, `reserved[8]` | uint32 / uint64 array | Zero |

#### Optional JSON config (`mage_vl_create_with_config`)

Pass `NULL` or `"{}"` for defaults. Unknown keys or wrong JSON types return `MAGE_VL_ERR_ARGUMENT` (`-1`):

| JSON key | Type | Default | Contract |
| --- | --- | --- | --- |
| `async_init` | boolean | `false` | Optional in-memory async initialization for multi-shard QNN HTP contexts. Encrypted model packages keep `"allow-async-init": false`; setting `true` overrides `allow-async-init: true` and `groupContext.share_resources: false` strictly in memory (zero disk writes). Non-boolean values (e.g. `1`, `"true"`, `null`) return `MAGE_VL_ERR_ARGUMENT`. |
| `max_concurrency` | integer | `1` | Simultaneous session slots in `[1, 64]`. `1` runs the single-lane serialized path. Values `>= 2` open G8.6 `SlotScheduler` with `hot_slots=1` (1 DSP PD hot slot + CPU DDR cold slots via `saveHotSlot`/`loadHotSlot`, avoiding `QnnMem_register 8003` on 32-bit DSP PD SoCs such as QCS8550/QCS8625/QCS8275). Non-integer, boolean, or out-of-range values return `MAGE_VL_ERR_ARGUMENT`. |

All following structures have a leading uint32 struct_size and trailing reserved fields as declared in the header. Zero them; the following table documents the meaningful fields without duplicating their memory layout:

| Structure | Fields and contract |
| --- | --- |
| `mage_vl_stream_info` | uint32 codec=H264(1); int32 width/height, fps_num/den, time_base_num/den; int64 stream_start_pts/frame_count; const uint8_t* extradata + size_t extradata_size; const int64_t* keyframe_indices + size_t keyframe_count; int32 color_primaries/transfer/matrix/full_range/sample_aspect_num/den. Preserve original codec framing and rational timestamps. Positive dimensions/rates/count, finite stream and nonempty extradata/keyframes required. Keys sorted/unique start at 0 and lie below frame_count. Colors use H264/ISO values (2 unspecified), full_range=-1/0/1. |
| `mage_vl_packet` | uint32 flags (0 or MAGE_VL_PACKET_KEY=1); const uint8_t* data + size_t size (1..INT32_MAX); int64 pts/dts/duration in original stream time base; preserve decode order. MAGE_VL_NO_TIMESTAMP=INT64_MIN is the sentinel; finite metadata-known input in this profile requires valid packet timestamps. |
| `mage_vl_segment` | uint32 group_frames; uint64 id (unique until reset, not MAGE_VL_NO_SEGMENT=UINT64_MAX); int64 first_frame/frame_count; uint32 sampled_frames_per_group/canvases_per_group; const char* question_utf8. First window begins at 0, intervals contiguous/nonoverlapping/in-bounds, positive frame_count multiple of group_frames, samples in [1,group_frames], positive configurable canvases. Enqueue before any of its frames decode. Nonempty UTF8 question is copied; do not include NUL except the terminator. Context and memory budgets constrain valid combinations. |
| `mage_vl_info` | uint32 abi_version/context_tokens/embedding_elements/visual_tokens_per_canvas/prefill_alignment_tokens (1/8192/2560/180/128 in v2; 1/4096/2560/144/128 in v1); queued_segments/stream_state; uint64 active_segment_id (or NO_SEGMENT); uint32 generation_active/input_finished. Queued count includes a finished window until next retires it. |
| `mage_vl_stats` | uint64 accepted_packets/decoded_pixel_frames/decoded_bitcost_frames/sampled_frames/canvases/vision_calls/prefill_calls/prompt_tokens/generated_tokens/emitted_text_bytes/completed_segments; double pixel_decode_ms/bitcost_decode_ms/codec_host_ms/vision_host_ms/vision_invoke_ms/prompt_embedding_ms/prefill_ms/decode_ms. Aggregates since reset, not network/browser timing. |
| `mage_vl_event` | uint32 type; uint64 segment_id; uint32 stop_reason; uint64 prompt_tokens/generated_tokens/emitted_words. Types: SEGMENT_READY=1, SUMMARY_STARTED=2, SUMMARY_FINISHED=3, SEGMENT_CANCELLED=4. Stop: NONE=0, EOS=1, TOKEN_LIMIT=2, WORD_LIMIT=3, CANCELLED=4. |
| `mage_vl_text_info` | uint64 segment_id for the bytes copied by read_text. |
| `mage_vl_cache_info` | `struct_size`, `valid`, `cache_id`, `cached_tokens`, `backend_tokens`, `turns`, `reused_tokens`, `last_prompt_tokens`, `last_generated_tokens`, `system_tokens`, `context_capacity`, `context_usable_tokens`, `remaining_tokens`, `turn_tokens_count`, `turn_tokens[MAGE_VL_MAX_CACHE_TURNS]`. Satisfies `system_tokens + sum(turn_tokens[0..turn_tokens_count-1]) == cached_tokens` and `remaining_tokens == context_usable_tokens - cached_tokens`. |

Stream states: EMPTY=0, OPEN=1, EOF=2, FAILED=3. All structs/enums and exact field widths/order are authoritative in [mage_vl.h](../sdk/include/mage_vl.h). Output structures retain the header's struct_size and reserved fields; initialize them before reads. Read_text/read_event never run inference. Their queues are independent: a finished event can arrive while text still needs draining.

### Generic VLM requests and G8.6 sampling

`int32_t mage_vl_configure_request(mage_vl_engine *engine, const char *request_json)` (and `mage_vl_request_submit_*` for `max_concurrency >= 2`) accepts a UTF-8 NUL-terminated JSON object with `messages` (role/content string dictionaries) and optional LM generation parameters:

- `max_new_tokens`: positive integer in `[1, context - 2]`; omitted/null uses the loaded model's default (`256`).
- `do_sample`: boolean; omitted/null defaults to `false` (deterministic argmax greedy decoding via Genie's sampler).
- `temperature`: finite number `> 0` (neutral `1.0`); explicit value requires `do_sample: true`.
- `top_p`: finite number in `(0, 1]` (neutral `1.0`); explicit value requires `do_sample: true`.
- `top_k`: uint32 integer `>= 0` (neutral `0`); explicit value requires `do_sample: true`.
- `repetition_penalty`: finite number `> 0` (neutral `1.0`); applies to the 64-token trailing window of full `penalty_context` + generated tokens (active in both greedy and sampling modes).
- `presence_penalty` / `frequency_penalty`: finite number in `[-2.0, 2.0]` (neutral `0.0`); apply to generated tokens in the trailing window.
- `seed`: optional int32 integer (defaults to Genie's `42` when omitted); reseeds RNG per request so identical inputs and seeds match across single-lane and concurrent runs. Allowed without error in greedy mode.

Sampling is executed exclusively by Genie (`applySampler` + `setPenaltyContext`) on both single-lane (`max_concurrency == 1`) and concurrent (`max_concurrency >= 2`) paths.

### Ordinary image input

`int32_t mage_vl_start_image_rgb(mage_vl_engine *engine, const uint8_t *rgb, size_t bytes)` starts an ordinary image request after reset/configure_request (`max_concurrency == 1`). Under `max_concurrency >= 2`, call `mage_vl_request_submit_image_rgb`, which runs ViT via `SlotScheduler::runExclusiveNpu` and schedules LM generation concurrently. `rgb` must contain exactly `512*288*3` bytes of interleaved RGB8, row-major, tightly packed.

### Text requests and native cache leases (Plan A KV control)

The model ABI remains 1. Set the Runtime configuration and status ABI fields to `PANDORA_RUNTIME_ABI_VERSION` from [pandora_runtime.h](../sdk/include/pandora_runtime.h).

| Function | Contract |
| --- | --- |
| `mage_vl_cache_begin(model, &id)` | Bind a model/process-local cache lease (`*id` initialized to `0`). Up to `max_concurrency` leases may coexist; exceeding available slots returns `BUSY`. |
| `mage_vl_configure_cached_request(model, id, json)` | Configure the first request (optionally seeded with historical `[system, user, assistant, ..., user]` messages) or one new user follow-up under `max_concurrency == 1`. |
| `mage_vl_start_text(model)` | Start a configured text request under `max_concurrency == 1`. |
| `mage_vl_cache_get_info(model, id, &info)` | Initialize `info.struct_size = sizeof(info)`. Returns `valid`, `cached_tokens`, `backend_tokens`, `turns`, `reused_tokens`, `system_tokens`, `context_capacity`, `context_usable_tokens`, `remaining_tokens`, `turn_tokens_count`, and `turn_tokens[]`. |
| `mage_vl_cache_reset(model, id)` | Clear the entire conversation KV cache (including `system`) on this cache's slot without touching NPU compute or other concurrent slots. Zeroes `turns`, `cached_tokens`, `backend_tokens`, `system_tokens`, `turn_tokens_count` and restores `valid = 1` (including recovery from an invalidated `valid == 0` cache). Returns `BUSY` without modifying state if a request is active on `id`. |
| `mage_vl_cache_release(model, id)` | Release the cache lease and clear its slot. Close/stop active generation first. |

Natural EOS commits a reusable turn. Length stops, cancellation or execution failures invalidate the cache (`valid = 0`); call `mage_vl_cache_reset` to recover the same lease to an empty valid state, or `mage_vl_cache_release` to free the slot.

### Codec file request configuration

The same configure_request/configure_cached_request JSON can include `video_codec` when `input_kind="video"`. It contains positive uint32 `target_canvas`, `group_size`, `images_per_group`, a strictly increasing `frame_times` array in seconds starting at zero, and `duration` strictly beyond the last timestamp. See the [codec README](video-codec/README.md) for defaults 12/20/4 and integer/budget rules.

Timestamp-driven packet windows use `mage_vl_time_window`, `mage_vl_open_timed_stream`, `mage_vl_enqueue_window`, and `mage_vl_next_at` in [mage_vl.h](../sdk/include/mage_vl.h).

## Error codes

| Code | Meaning | What the caller should do |
| --- | --- | --- |
| `0` | Success, or no items for a read or advance call | Follow the return contract for the function. |
| `-1` | Invalid argument | Check inputs, JSON option types, and initialized `struct_size`. |
| `-2` | Model error | Check the diagnostic, model directory and target. |
| `-3` | Decode error | Check the input stream and reset or close the failed request. |
| `-4` | NPU error | Copy the diagnostic and check the device/runtime prerequisites. |
| `-5` | Invalid state | Check the call order and process ownership. |
| `-6` | Native engine error | Copy the diagnostic, then close the failed request. |
| `-7` | Backpressure | Drain and advance before retrying the same input. |
| `-8` | Unsupported operation or option | Use capabilities offered by this SDK. |
| `-9` | Context budget exceeded | Reduce input size or the output token budget. |
| `-10` | Busy | Complete or close the active request or cache before retrying. |
| `-11` | Authorization failure | Check the device activation and matching authorized model package. |

## Threads and ownership

Opaque `mage_vl_engine*` is owned by the caller after successful create. Only one engine handle per process is supported. When `max_concurrency == 1`, serialize every operation on the engine handle. When `max_concurrency >= 2`, `mage_vl_request_submit_*`, `mage_vl_request_poll`, `mage_vl_request_cancel`, `mage_vl_request_destroy`, `mage_vl_cache_*`, and `mage_vl_query_config` are thread-safe across lanes; each `mage_vl_request*` handle and each `cache_id` must still have at most one active generation at a time. Always destroy active request handles and release all cache leases before calling `mage_vl_destroy_owned`.

## Example

Build and run [the C image example](../examples/README.md#c-integration) from [examples/c/image_chat.c](../examples/c/image_chat.c), or [examples/c/cache_chat.c](../examples/c/cache_chat.c) for native conversation state.


### Unified Video Preprocessing, Token Counting, Concurrent Video & KV Snapshots

The following thread-safe C ABI entries are powered by `pandora-video` and Genie G8.6:

- `mage_vl_inspect_video(engine, video_path, &out_json)` — Probes container metadata without decoding pixels; free with `mage_vl_free_string`.
- `mage_vl_preprocess_video(engine, video_path, video_options_json, include_frames, &out_meta_json, &out_rgb_frames, &out_rgb_bytes)` — Runs parallel pixel+bitcost codec preprocessing; free string with `mage_vl_free_string` and RGB buffer with `mage_vl_free_buffer`.
- `mage_vl_count_tokens(engine, cache_id, request_json, video_path, video_options_json, &out_json)` — Counts prompt + video visual tokens without decoding pixels.
- `mage_vl_request_submit_video(engine, cache_id, request_json, video_path, video_options_json, &out_req)` — Thread-safe video inference supporting both `max_concurrency=1` and `max_concurrency>=2` (bounded `video_decode_workers` CPU pool → per-canvas NPU ViT → `SlotScheduler` LM).
- `mage_vl_request_stats(req, &out_json)` — Returns per-request timings (`video_preprocess_ms`, `vision_ms`, `prefill_ms`, `decode_ms`, `ttft_ms`, token counts, throughput).
- `mage_vl_cache_save(engine, cache_id, dir_path, &out_json)` / `mage_vl_cache_load(engine, dir_path, &out_cache_id, &out_json)` — Persists and restores Genie KV session snapshots.
