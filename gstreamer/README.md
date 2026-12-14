# Mage-VL GStreamer Plugin (`pandoramagevl`)

Trigger-driven, asynchronous, multi-stream VLM GStreamer element powered by `pandora-genie` G8.8 incremental KV prefill and `pandora-gstreamer` v1.4.0.

## Key Capabilities

- **Zero-blocking passthrough & 0% NPU load in `IDLE`**: Video streams pass through at full camera frame rate (30–50 fps). When untriggered, `pandoramagevl` performs **zero** ViT and **zero** LLM work.
- **Streaming Incremental ViT + G8.8 KV Prefill**: Upon trigger, frames/packets arriving during `[T0 - pre_roll, T0 + window_seconds]` are encoded and prefilled incrementally in the background so post-window TTFT drops to **~130–270 ms** instead of waiting seconds after the window closes.
- **Multi-Stream Concurrency (`max-concurrency >= 2`)**: A single `pandoramagevl` instance shares one NPU model across multiple streams (`sink_%u` / `src_%u`) with independent prompts and interleaved token streaming.
- **Live UTF-8 Subtitle Rendering (`pandoraoverlay` v1.4.0)**: Renders multi-line Chinese/English subtitles and colored state badges (`IDLE` / `CAPTURING` / `GENERATING` / `DONE`) directly onto NV12 frames via cached Pango/Cairo.
- **Live Dynamic Control**: Switch per-stream prompts (`set-stream-prompt`) or trigger via GObject signal, Unix Domain Socket JSON (`trigger-socket`), custom `GstEvent`, periodic timer, or upstream ROI meta without restarting the pipeline.

## Pipeline Topology

```text
filesrc / rtspsrc -> h264parse -> pandoramagevl (H.264/H.265 AU passthrough, in-memory bitcost)
                                       │ (pushes live pandora-vlm-text event downstream)
                                       ▼
                                   qtic2vdec (NV12 GBM) -> pandoraoverlay (subtitles) -> sink / qtic2venc
```

- **Why `pandoramagevl` sits BEFORE `qtic2vdec`**: Mage-VL is a codec-domain VLM that extracts macroblock bitcost directly from compressed H.264/H.265 packets. Placing `pandoramagevl` right after `h264parse` avoids disk IO and avoids re-encoding, while pushing live UTF-8 subtitles downstream across `qtic2vdec` into `pandoraoverlay`.

## Quick Start

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandoramagevl
gst-inspect-1.0 pandoraoverlay

MODEL=models bash gstreamer/examples/01_quick_start.sh
# Then open in VLC or ffplay on your PC:
#   vlc rtsp://<board-ip>:8554/live
#   ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/live
```

## Examples

The Python GStreamer examples (`02`–`06`) require the system `python3-gi` (`PyGObject`) package. Run them with `/usr/bin/python3` after `source gstreamer/setup_env.sh` (works whether or not `.venv` is activated).

| Example | Description |
| --- | --- |
| [`examples/01_quick_start.sh`](examples/01_quick_start.sh) | Single-stream periodic trigger with live `pandoraoverlay` subtitle rendering (`OUTPUT=fakesink` or `OUTPUT=file`) |
| [`examples/02_multi_stream_concurrent.py`](examples/02_multi_stream_concurrent.py) | 2-way concurrent streams (`sink_0` English + `sink_1` Chinese) triggered simultaneously via signal & Unix Socket |
| [`examples/03_dynamic_prompt_trigger.py`](examples/03_dynamic_prompt_trigger.py) | Live prompt switching (`set-stream-prompt` + per-trigger JSON override) without pipeline restart |
| [`examples/04_read_results.py`](examples/04_read_results.py) | Reading `pandora-vlm-delta` streaming tokens and `pandora-vlm-result` JSON stats from `GstBus` |
| [`examples/05_yolo_trigger_vlm/`](examples/05_yolo_trigger_vlm/README.md) | Single-process `YOLO -> VLM` orchestration over the process-level QNN Broker (`h264parse -> tee` to `pandorayolov5` + `pandoramagevl`, with debounced person-entry/exit trigger and `IDLE` 0% NPU sleep) |
| [`examples/06_multi_stream_hud_rtsp.py`](examples/06_multi_stream_hud_rtsp.py) | Standalone 1–8 stream (default 4, default `en`, switchable `zh`) hardware-composited `1920×1080 @ 25 fps` NVR dashboard over RTSP (`rtsp://<board-ip>:8554/overview`) with live subtitles, per-stream tok/s & TTFT, dynamic N-core CPU bars, memory sparklines, and optional lossless `--record out.mp4` |

### Running Examples 02–04 (Python GStreamer)

```bash
source gstreamer/setup_env.sh

# 02: 2-way concurrent streams (English + Chinese)
/usr/bin/python3 gstreamer/examples/02_multi_stream_concurrent.py --model models --video0 samples/videos/home_security_nvr.mp4 --video1 samples/videos/retail_store_nvr.mp4

# 03: live prompt switching & manual/socket trigger
/usr/bin/python3 gstreamer/examples/03_dynamic_prompt_trigger.py --model models --video samples/videos/home_security_nvr.mp4

# 04: read streaming pandora-vlm-delta and pandora-vlm-result messages
/usr/bin/python3 gstreamer/examples/04_read_results.py --model models --video samples/videos/home_security_nvr.mp4
```

### Running Example 06 (Multi-Stream Live HUD RTSP)

```bash
source gstreamer/setup_env.sh
# Default: 4 bundled NVR clips, English HUD, TDMA staggered Sync Delay, 1920x1080@25fps RTSP
/usr/bin/python3 gstreamer/examples/06_multi_stream_hud_rtsp.py

# Or 2 streams with Chinese HUD + direct lossless MP4 recording:
/usr/bin/python3 gstreamer/examples/06_multi_stream_hud_rtsp.py --streams 2 --lang zh --record demo_hud.mp4

# Open on your PC:
#   vlc rtsp://<board-ip>:8554/overview
#   ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/overview
```

## API Reference

See [`PLUGIN_API.md`](PLUGIN_API.md) for the complete property table, action signals, Unix Socket protocol, Bus messages, and real-hardware benchmarks.

## Web Demos (`demo/gstreamer/` & `demo/gstreamer-hud/`)

- **Bare Subtitled RTSP Control Panel (`demo/gstreamer/`)**: Serves subtitled `/overview` and `/zoom` RTSP streams for VLC/ffplay with live prompt editing, manual/periodic/YOLO trigger, and segment history:
  ```bash
  bash demo/gstreamer/run.sh --model models --port 8081 --rtsp-port 8554
  ```
- **Live HUD Dashboard Web Demo (`demo/gstreamer-hud/`)**: Independent Web control panel (default 4 streams, live `EN / 中文` switch) that hardware-composites video + subtitles + real-time performance telemetry HUD directly into `rtsp://<board-ip>:8554/overview`:
  ```bash
  bash demo/gstreamer-hud/run.sh --model models --port 8082 --rtsp-port 8554
  ```

## Sample Videos (`samples/videos/`)

Four bundled 1280×720@25fps H.264 clips are included and shared across CLI examples and the Web Demos:
- `samples/videos/home_security_nvr.mp4` — 720p Smart Home & Building NVR CCTV (60 s: delivery, front door, living room intruder, server room)
- `samples/videos/retail_store_nvr.mp4` — 720p Smart Retail NVR (43 s: convenience-store coolers, POS card checkout, bag handoff)
- `samples/videos/store_aisle.mp4` — Retail store aisle from empty scene to customers entering and browsing shelves (45 s)
- `samples/videos/person_intermittent.mp4` — Intermittent person-entry clip for `YOLO -> VLM` trigger demonstrations (65 s)

## GStreamer Basics

For board hardware video pipelines without AI (`qtic2vdec`, `qtic2venc`, `qtivcomposer`, `gst-rtsp-server`), see [`basics/README.md`](basics/README.md).
