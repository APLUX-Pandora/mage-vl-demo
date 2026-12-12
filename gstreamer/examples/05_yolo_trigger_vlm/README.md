# 05. Single-Process YOLOv5s (`w8a8`) → Mage-VL (`30.0s`) Trigger Example

Powered by the shared Pandora Runtime process-wide QNN Broker, both `pandorayolov5` and `pandoramagevl` run inside **ONE single GStreamer process** sharing a single QNN runtime — zero `shmsink`, zero IPC overhead, single video/RTSP pull, and **0% VLM NPU load while the scene is empty**:

```text
Single OS Process (pandora-runtime v1.2.0 Process-Wide QNN Broker)
  filesrc / rtspsrc -> h264parse -> tee
    ├─ Branch A (YOLO):    qtic2vdec -> pandorayolov5 (w8a8, class-id=0) -> fakesink
    └─ Branch B (Mage-VL): pandoramagevl (window=30.0s, IDLE=0% NPU) -> qtic2vdec -> pandoraoverlay -> RTSP /live
                           ▲
                           └─ in-process vlm.emit("trigger", 0, prompt) on person entry
```

## Run

```bash
# Combine both plugin & SDK library paths (both share the same pandora-runtime v1.2.0 libpandora_runtime.so.5)
source gstreamer/setup_env.sh
export GST_PLUGIN_PATH="${GST_PLUGIN_PATH}:/path/to/yolov5-demo/gstreamer/plugins"
export LD_LIBRARY_PATH="/path/to/yolov5-demo/sdk/lib:${LD_LIBRARY_PATH}"

/usr/bin/python3 gstreamer/examples/05_yolo_trigger_vlm/yolo_trigger_vlm.py \
  --video samples/videos/store_aisle.mp4 \
  --yolo-model /path/to/yolov5-demo/models/yolov5s \
  --vlm-model models \
  --precision w8a8 \
  --window 30.0 \
  --rtsp-port 8554
# Open in VLC: rtsp://<board-ip>:8554/live
```
