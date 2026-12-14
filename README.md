# Mage-VL

<p align="center">
  <a href="https://huggingface.co/APLUX-Pandora/Mage-VL"><img src="https://img.shields.io/badge/Hugging%20Face-MAGE--VL-E3B800?style=for-the-badge&amp;logo=huggingface&amp;logoColor=FFD21E&amp;labelColor=555555" alt="Hugging Face: Mage-VL"></a>
  <a href="https://github.com/APLUX-Pandora/mage-vl-demo"><img src="https://img.shields.io/badge/GitHub-MAGE--VL-000000?style=for-the-badge&amp;logo=github&amp;logoColor=white&amp;labelColor=555555" alt="GitHub: Mage-VL"></a>
</p>

Mage-VL answers questions about text, images, offline videos, and live H.264/H.265 video streams on a device NPU.

Based on [Mage-VL](https://huggingface.co/microsoft/Mage-VL).

**Demo recording**

https://github.com/user-attachments/assets/00519396-9ca5-42f2-b287-c37df4b0c5c3

[Footage and recording credits](docs/recording.md)

<a id="1-create-an-environment-and-install"></a>

## 1. Install

Clone the Demo and enter its root directory:

```bash
git clone https://github.com/APLUX-Pandora/mage-vl-demo.git
cd mage-vl-demo
```

### Prepare the device

Use a compatible Linux device with Aidlux LMS and the required drivers, DSP firmware and BSP/FastRPC support. The SDK includes its QNN runtime libraries; no separate QNN installation or path configuration is required.

Check the activation:

```bash
sudo lms check
```

Continue only when it returns true.

Create the environment with a supported Python that has `venv` available. On Debian-based systems, install `python3-venv` if it is missing.

### Install the Demo and SDK

Use Python 3.10–3.12. Create and activate the Demo environment, then install:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

This installs the SDK, the Web Demo and the Hugging Face CLI. To use only the SDK in your own application, see the [SDK installation](sdk/README.md#install).

<a id="2-download-the-model"></a>

## 2. Get the model

Download the shared files and one device target. The commands below use QCS8550; for another device, use the folder in the [targets table](docs/MODEL_SETUP.md#targets).

For a private model, run `hf auth login` first.

```bash
hf download APLUX-Pandora/Mage-VL --local-dir models --exclude "targets/*" --exclude "media/*" --exclude README.md --exclude .gitattributes
hf download APLUX-Pandora/Mage-VL --local-dir models --include "targets/qcs8550_qnn248/*"
```

<a id="4-start-the-web-demo"></a>

## 3. Run the Web Demo

Three complementary Web Demos are included (see [demo/README.md](demo/README.md)):

1. **OpenAI API & Chat Web UI** (offline text, image, and uploaded video Q&A with `VIDEO_OPTIONS` controls):
   ```bash
   sh openai/start.sh --model-dir models --port 7861
   ```
2. **GStreamer Streaming VLM Web Demo** (real-time 1–4 stream H.264 understanding with 15 s default segments, TDMA staggered Sync Delay, live prompt switching, and subtitled RTSP output for VLC / ffplay):
   ```bash
   bash demo/gstreamer/run.sh --model models --port 8081 --rtsp-port 8554
   ```
3. **GStreamer Live HUD Dashboard Web Demo** (independent 1–8 stream dashboard with real-time per-stream FPS / tok/s / TTFT, dynamic CPU bars, and memory sparklines hardware-composited directly into `1920×1080 @ 25 fps` RTSP):
   ```bash
   bash demo/gstreamer-hud/run.sh --model models --port 8082 --rtsp-port 8554
   ```

<a id="3-try-the-sdk"></a>

## 4. Python Usage

From the Demo root, ask Mage-VL to summarize the bundled security NVR video:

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

- **SDK / HTTP API unified default**: Omitting sampling parameters (or passing `None`) always uses deterministic greedy decoding (`do_sample=False`, `temperature=1.0`, `top_p=1.0`, `top_k=0`, `repetition_penalty=1.0`, `presence_penalty=0.0`, `frequency_penalty=0.0`, `seed=42` when sampling is enabled) with no artificial output-length cap, and never inherits settings from previous requests or the model package.
- **Model recommended sampling (`models.json` `recommended_generation`)**: Per upstream [microsoft/Mage-VL](https://huggingface.co/microsoft/Mage-VL) (`README.md`, `generation_config.json`, and reference `inference.py`), Mage-VL officially recommends deterministic greedy decoding for both multimodal (image/video) and text-only inputs (no separate multimodal vs text-only presets). All Demo examples, the OpenAI Web UI (`openai/serve.py`), and GStreamer plugins/demos explicitly match this preset; pass `do_sample=True` with `temperature`, `top_p`, `top_k`, or penalty parameters to enable stochastic sampling.

| Mode (`models.json`) | Python SDK | OpenAI HTTP / Web UI | Source |
| --- | --- | --- | --- |
| `default` (multimodal image/video & text-only) | `do_sample=False` | `temperature=0.0` | [microsoft/Mage-VL](https://huggingface.co/microsoft/Mage-VL) (`README.md`, `generation_config.json`, `inference.py`) |

More in the [Python API](sdk/PYTHON_API.md) and [examples](examples/README.md).

## 5. OpenAI API

Start the OpenAI-compatible HTTP server and chat Web UI on the board:

```bash
sh openai/start.sh --model-dir models --port 7861
```

Install the OpenAI Python client and call it:

```bash
python -m pip install -r openai/requirements.txt
```

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:7861/v1", api_key="not-needed")
resp = client.chat.completions.create(
    model="mage-vl",
    messages=[{"role": "user", "content": "Briefly describe what Mage-VL can do on device."}],
    max_tokens=64,
    temperature=0,
)
print(resp.choices[0].message.content)
```

See [openai/README.md](openai/README.md) and [openai/HTTP_API.md](openai/HTTP_API.md) for image/video uploads, `video_options`, and concurrency examples.

## 6. GStreamer

Run trigger-driven, multi-stream real-time video understanding with hardware decode and live UTF-8 subtitle rendering (`pandoramagevl` + `pandoraoverlay`):

```bash
source gstreamer/setup_env.sh
MODEL=models bash gstreamer/examples/01_quick_start.sh
```

See the [GStreamer guide](gstreamer/README.md) and [Plugin API](gstreamer/PLUGIN_API.md) for 2–4 stream concurrency, live prompt switching, and single-process YOLOv5s (`w8a8`) triggered examples.

<a id="api-reference"></a>

## Documentation

- [Model setup](docs/MODEL_SETUP.md): device requirements, targets, download and folder layout
- [Python API](sdk/PYTHON_API.md): every public class, method and parameter
- [C ABI](docs/C_ABI.md): native integration
- [Examples](examples/README.md): runnable Python and C examples
- [SDK setup](sdk/README.md): SDK-only installation and native payload
- [Rebuilding and replacing FFmpeg](sdk/ffmpeg/README.md): replace the two bundled FFmpeg variants
- [Runtime API](sdk/RUNTIME_API.md): device and execution settings
- [Video codec parameters](docs/video-codec/README.md): sampling and canvas budgets
- [Packet API](sdk/ADVANCED_VIDEO_API.md): timed video packet integration
- [Conversation reference](sdk/LM_REFERENCE.md): explicit cross-turn cache
- [GStreamer plugin guide](gstreamer/README.md) & [Plugin API](gstreamer/PLUGIN_API.md): trigger-driven multi-stream `pandoramagevl` + `pandoraoverlay`

## License

See [LICENSING.md](LICENSING.md), [NOTICE](NOTICE) and [LICENSES](LICENSES/).
