#!/usr/bin/env bash
# 01_quick_start.sh — Single-stream Mage-VL subtitled RTSP stream on the board.
# Based on gstreamer/basics/05_rtsp_serve.sh with `pandoramagevl` + `pandoraoverlay` inserted.
#
# Usage:
#   source gstreamer/setup_env.sh
#   MODEL=models bash gstreamer/examples/01_quick_start.sh
#   # Then on your PC: vlc rtsp://<board-ip>:8554/live  (or ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/live)
#
# Optional overrides:
#   VIDEO=samples/videos/store_aisle.mp4  WINDOW=15.0  PORT=8554  OUTPUT=rtsp|file|fakesink
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
# shellcheck source=../setup_env.sh
source "${SCRIPT_DIR}/../setup_env.sh"
# shellcheck source=../basics/profile.sh
source "${SCRIPT_DIR}/../basics/profile.sh"

MODEL="$(realpath -m "${MODEL:-${REPO_ROOT}/models}")"
VIDEO="$(realpath "${VIDEO:-${REPO_ROOT}/samples/videos/home_security_nvr.mp4}")"
PROMPT="${PROMPT:-Describe what is happening in this video concisely.}"
WINDOW="${WINDOW:-15.0}"
INTERVAL="${INTERVAL:-15.0}"
PORT="${PORT:-8554}"
OUTPUT="${OUTPUT:-rtsp}"
OUT_MP4="${OUT_MP4:-/tmp/pandoramagevl_subtitled.mp4}"

BOARD_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
BOARD_IP="${BOARD_IP:-127.0.0.1}"

if [ "${OUTPUT}" = "rtsp" ]; then
    echo "================================================================"
    echo "  Mage-VL (pandoramagevl) Subtitled RTSP Stream"
    echo "  Window: ${WINDOW}s | Video: $(basename "${VIDEO}")"
    echo "  Open in VLC / ffplay:"
    echo "    rtsp://${BOARD_IP}:${PORT}/live"
    echo "    ffplay -rtsp_transport tcp rtsp://${BOARD_IP}:${PORT}/live"
    echo "================================================================"
    LAUNCH="( filesrc location=\"${VIDEO}\" ! qtdemux ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au ! identity sync=true ! ${QUEUE} ! pandoramagevl name=vlm model=\"${MODEL}\" max-concurrency=1 trigger-mode=periodic interval-seconds=${INTERVAL} window-seconds=${WINDOW} pre-roll-seconds=1.0 target-canvases=12 images-per-group=2 group-size=60 max-new-tokens=64 prompt=\"${PROMPT}\" ! ${H264_DEC} ! ${HW_CAPS} ! ${QUEUE} ! pandoraoverlay draw-text=true font-size=22 ! ${H264_ENC} $(h264_enc_opts 3000000) ! h264parse config-interval=-1 ! rtph264pay name=pay0 pt=96 config-interval=1 )"
    if command -v gst-rtsp-server >/dev/null; then
        exec gst-rtsp-server -a 0.0.0.0 -p "${PORT}" -m /live "${LAUNCH}"
    fi
    exec /usr/bin/python3 - "${PORT}" "${LAUNCH}" << 'PY'
import signal
import sys
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer

Gst.init(None)
port, launch = sys.argv[1], sys.argv[2]
server = GstRtspServer.RTSPServer()
server.set_address("0.0.0.0")
server.set_service(port)
factory = GstRtspServer.RTSPMediaFactory()
factory.set_launch(launch)
factory.set_shared(True)
server.get_mount_points().add_factory("/live", factory)
server.attach(None)
loop = GLib.MainLoop()
signal.signal(signal.SIGINT, lambda *_: loop.quit())
signal.signal(signal.SIGTERM, lambda *_: loop.quit())
loop.run()
PY
elif [ "${OUTPUT}" = "file" ]; then
    echo "[01_quick_start] Recording subtitled MP4 to ${OUT_MP4} (window=${WINDOW}s) ..."
    exec gst-launch-1.0 -e filesrc location="${VIDEO}" ! qtdemux ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au ! identity sync=true ! ${QUEUE} ! pandoramagevl name=vlm model="${MODEL}" max-concurrency=1 trigger-mode=periodic interval-seconds=${INTERVAL} window-seconds=${WINDOW} pre-roll-seconds=1.0 target-canvases=12 images-per-group=2 group-size=60 max-new-tokens=64 prompt="${PROMPT}" ! ${H264_DEC} ! ${HW_CAPS} ! ${QUEUE} ! pandoraoverlay draw-text=true font-size=22 ! ${H264_ENC} $(h264_enc_opts 3000000) ! h264parse ! mp4mux ! filesink location="${OUT_MP4}"
else
    echo "[01_quick_start] Running headless realtime pipeline to fakesink (window=${WINDOW}s) ..."
    exec gst-launch-1.0 -m filesrc location="${VIDEO}" ! qtdemux ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au ! identity sync=true ! ${QUEUE} ! pandoramagevl name=vlm model="${MODEL}" max-concurrency=1 trigger-mode=periodic interval-seconds=${INTERVAL} window-seconds=${WINDOW} pre-roll-seconds=1.0 target-canvases=12 images-per-group=2 group-size=60 max-new-tokens=64 prompt="${PROMPT}" ! ${H264_DEC} ! ${HW_CAPS} ! ${QUEUE} ! pandoraoverlay draw-text=true font-size=22 ! fakesink sync=true
fi
