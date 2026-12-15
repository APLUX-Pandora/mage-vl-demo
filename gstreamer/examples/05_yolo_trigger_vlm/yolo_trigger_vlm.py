#!/usr/bin/env python3
"""05_yolo_trigger_vlm/yolo_trigger_vlm.py — Single-process YOLOv5s (w8a8) -> Mage-VL (30.0s) trigger pipeline.

Powered by pandora-runtime v1.2.0 process-wide QNN Broker (zero shmsink, zero IPC, single camera pull):
  - Empty scene -> VLM sleeps in IDLE (0% NPU load)
  - Person enters (confirmed by real pandorayolov5 w8a8) -> immediately triggers pandoramagevl in-process
  - Person leaves (>= absent-reset-seconds) -> resets to ABSENT so the next entry wakes VLM again
  - Optional --rtsp-port 8554 serves subtitled (+ boxed) RTSP at rtsp://<board-ip>:8554/live for VLC/ffplay
"""
import argparse
import json
import os
import re
import signal
from pathlib import Path
import threading
import time
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import Gst, GstRtspServer, GstVideo, GLib


def _is_h264_idr(data: bytes) -> bool:
    i = 0
    n = len(data)
    while i < n - 4:
        pos = data.find(bytes([0, 0, 1]), i)
        if pos < 0 or pos + 3 >= n:
            break
        if (data[pos + 3] & 0x1F) == 5:
            return True
        i = pos + 3
    return False


class LiveRtspMount(GstRtspServer.RTSPMediaFactory):
    def __init__(self, encoder):
        super().__init__()
        self._encoder = encoder
        self._lock = threading.Lock()
        self._clients = []
        self._last_idr = None
        self.set_shared(True)
        self.set_launch(
            "( appsrc name=rtsp_src is-live=true format=time do-timestamp=true "
            "caps=video/x-h264,stream-format=byte-stream,alignment=au "
            "! h264parse config-interval=-1 ! rtph264pay name=pay0 pt=96 config-interval=1 )"
        )

    def do_configure(self, media):
        src = media.get_element().get_child_by_name("rtsp_src")
        if src is None:
            return
        entry = [src, False]
        with self._lock:
            self._clients.append(entry)
            cached = self._last_idr
        ev = GstVideo.video_event_new_upstream_force_key_unit(Gst.CLOCK_TIME_NONE, True, 0)
        self._encoder.get_static_pad("src").send_event(ev)
        if cached is not None:
            b = Gst.Buffer.new_allocate(None, len(cached), None)
            b.fill(0, cached)
            b.pts = Gst.CLOCK_TIME_NONE
            b.dts = Gst.CLOCK_TIME_NONE
            b.duration = Gst.SECOND // 25
            entry[1] = True
            src.emit("push-buffer", b)
        media.connect("unprepared", lambda _m: self._remove(entry))

    def _remove(self, entry):
        with self._lock:
            if entry in self._clients:
                self._clients.remove(entry)

    def push(self, gst_buf):
        ok, mi = gst_buf.map(Gst.MapFlags.READ)
        if not ok:
            return
        try:
            payload = bytes(mi.data)
        finally:
            gst_buf.unmap(mi)
        is_idr = (not bool(gst_buf.has_flags(Gst.BufferFlags.DELTA_UNIT))) or _is_h264_idr(payload)
        with self._lock:
            if is_idr:
                self._last_idr = payload
            if not self._clients:
                return
            clients = list(self._clients)
        for entry in clients:
            src, got = entry
            if not got:
                if not is_idr:
                    continue
                entry[1] = True
            b = Gst.Buffer.new_allocate(None, len(payload), None)
            b.fill(0, payload)
            b.pts = Gst.CLOCK_TIME_NONE
            b.dts = Gst.CLOCK_TIME_NONE
            b.duration = Gst.SECOND // 25
            if not is_idr:
                b.set_flags(Gst.BufferFlags.DELTA_UNIT)
            src.emit("push-buffer", b)


def _load_profile_codec(key: str, profile_path: Path) -> str:
    val = os.environ.get(key)
    if val:
        return val
    candidates = []
    if profile_path.is_file():
        for line in profile_path.read_text(encoding="utf-8").splitlines():
            m = re.match(r'^\s*:\s*"\$\{' + re.escape(key) + r':=([^}]+)\}"', line)
            if m and m.group(1) not in candidates:
                candidates.append(m.group(1))
    for cand in candidates:
        if Gst.ElementFactory.find(cand) is not None:
            return cand
    if candidates:
        return candidates[0]
    raise RuntimeError(f"Set {key} in environment or {profile_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default="samples/videos/store_aisle.mp4", help="Local H.264 MP4 or rtsp:// URL")
    ap.add_argument("--yolo-model", required=True, help="Path to YOLOv5 model dir (e.g. models/yolov5s)")
    ap.add_argument("--vlm-model", required=True, help="Path to Mage-VL model dir")
    ap.add_argument("--precision", default="w8a8", help="YOLOv5 precision (default: w8a8)")
    ap.add_argument("--class-id", type=int, default=0, help="Target COCO class id (0 = person)")
    ap.add_argument("--score-threshold", type=float, default=0.45)
    ap.add_argument("--analysis-fps", type=float, default=5.0)
    ap.add_argument("--window", type=float, default=30.0, help="VLM capture window after YOLO trigger (seconds)")
    ap.add_argument("--pre-roll", type=float, default=1.0)
    ap.add_argument("--max-tokens", type=int, default=64)
    ap.add_argument("--prompt", default="Summarize all the customers entering the store aisle and their actions over this 30-second clip concisely.")
    ap.add_argument("--min-confirm", type=int, default=2, help="Consecutive positive YOLO frames before triggering")
    ap.add_argument("--absent-reset-seconds", type=float, default=2.0, help="Empty duration before returning to ABSENT")
    ap.add_argument("--rtsp-port", type=int, default=0, help="If >0, serve subtitled RTSP on rtsp://<board>:<port>/live")
    ap.add_argument("--timeout", type=int, default=90)
    args = ap.parse_args()

    Gst.init(None)
    pipe = Gst.Pipeline.new("single-proc-yolo-pandoramagevl")

    parse = Gst.ElementFactory.make("h264parse", "parse")
    parse.set_property("config-interval", -1)
    caps_h = Gst.ElementFactory.make("capsfilter", "caps_h")
    caps_h.set_property("caps", Gst.Caps.from_string("video/x-h264,stream-format=byte-stream,alignment=au"))
    pace = Gst.ElementFactory.make("identity", "pace")
    pace.set_property("sync", not args.video.startswith("rtsp://"))
    for e in (parse, caps_h, pace):
        pipe.add(e)
    assert parse.link(caps_h) and caps_h.link(pace)

    if args.video.startswith("rtsp://"):
        src = Gst.ElementFactory.make("rtspsrc", "src")
        src.set_property("location", args.video)
        src.set_property("latency", 200)
        depay = Gst.ElementFactory.make("rtph264depay", "depay")
        pipe.add(src); pipe.add(depay)
        assert depay.link(parse)
        def on_pad(_d, pad):
            if "video" in (pad.get_current_caps().to_string() if pad.get_current_caps() else ""):
                sp = depay.get_static_pad("sink")
                if not sp.is_linked():
                    pad.link(sp)
        src.connect("pad-added", on_pad)
    else:
        src = Gst.ElementFactory.make("filesrc", "src")
        src.set_property("location", args.video)
        demux = Gst.ElementFactory.make("qtdemux", "demux")
        pipe.add(src); pipe.add(demux)
        assert src.link(demux)
        def on_pad(_d, pad):
            if "video" in (pad.get_current_caps().to_string() if pad.get_current_caps() else ""):
                sp = parse.get_static_pad("sink")
                if not sp.is_linked():
                    pad.link(sp)
        demux.connect("pad-added", on_pad)

    yolo = Gst.ElementFactory.make("pandorayolov5", "yolo")
    assert yolo is not None, "pandorayolov5 not found; include yolov5-demo/gstreamer/plugins in GST_PLUGIN_PATH"
    yolo.set_property("model", args.yolo_model)
    yolo.set_property("precision", args.precision)
    yolo.set_property("class-id", args.class_id)
    yolo.set_property("score-threshold", args.score_threshold)
    yolo.set_property("analysis-fps", args.analysis_fps)
    yolo.set_property("attach-meta", True)
    yolo.set_property("post-messages", True)

    vlm = Gst.ElementFactory.make("pandoramagevl", "vlm")
    assert vlm is not None, "pandoramagevl not found; source gstreamer/setup_env.sh"
    vlm.set_property("model", args.vlm_model)
    vlm.set_property("max-concurrency", 1)
    vlm.set_property("trigger-mode", "external")
    vlm.set_property("window-seconds", args.window)
    vlm.set_property("pre-roll-seconds", args.pre_roll)
    vlm.set_property("max-new-tokens", args.max_tokens)
    vlm.set_property("cooldown-seconds", 1.0)
    vlm.set_property("text-ttl-seconds", 10.0)
    vlm.set_property("attach-meta", True)
    vlm.set_property("post-messages", True)
    tc = 12
    ipg = 1 if args.window >= 20.0 else (2 if args.window >= 10.0 else 4)
    groups = max(1, tc // ipg)
    gs = max(12, min(60, int(round((args.window * 25.0) / groups))))
    vlm.set_property("target-canvases", tc)
    vlm.set_property("images-per-group", ipg)
    vlm.set_property("group-size", gs)

    ov = Gst.ElementFactory.make("pandoraoverlay", "ov")
    ov.set_property("draw-boxes", True)
    ov.set_property("draw-text", True)
    ov.set_property("font-size", 22)

    profile_sh = Path(__file__).resolve().parents[2] / "basics" / "profile.sh"
    h264_dec = _load_profile_codec("H264_DEC", profile_sh)
    h264_enc = _load_profile_codec("H264_ENC", profile_sh)

    # Single-process H.264 tee:
    #   Branch A -> H264_DEC -> pandorayolov5 (w8a8, person detection) -> fakesink
    #   Branch B -> pandoramagevl (compressed-domain 30s VLM) -> H264_DEC -> pandoraoverlay -> sink/RTSP
    tee = Gst.ElementFactory.make("tee", "t")
    q_yolo = Gst.ElementFactory.make("queue", "q_yolo")
    q_yolo.set_property("max-size-buffers", 2)
    dec_y = Gst.ElementFactory.make(h264_dec, "dec_y")
    q_nv12_y = Gst.ElementFactory.make("queue", "q_nv12_y")
    q_nv12_y.set_property("max-size-buffers", 2)
    ysink_fake = Gst.ElementFactory.make("fakesink", "ysink_fake")
    ysink_fake.set_property("sync", False)

    q_vlm = Gst.ElementFactory.make("queue", "q_vlm")
    q_vlm.set_property("max-size-buffers", 2)
    dec_v = Gst.ElementFactory.make(h264_dec, "dec_v")
    q_ov = Gst.ElementFactory.make("queue", "q_ov")
    q_ov.set_property("max-size-buffers", 2)

    for e in (tee, q_yolo, dec_y, q_nv12_y, yolo, ysink_fake, q_vlm, vlm, dec_v, q_ov, ov):
        pipe.add(e)

    assert pace.link(tee)
    assert tee.link(q_yolo) and q_yolo.link(dec_y) and dec_y.link(q_nv12_y)
    assert q_nv12_y.get_static_pad("src").link(yolo.request_pad_simple("sink_0")) == Gst.PadLinkReturn.OK
    assert yolo.get_static_pad("src_0").link(ysink_fake.get_static_pad("sink")) == Gst.PadLinkReturn.OK

    assert tee.link(q_vlm)
    assert q_vlm.get_static_pad("src").link(vlm.request_pad_simple("sink_0")) == Gst.PadLinkReturn.OK
    assert vlm.get_static_pad("src_0").link(dec_v.get_static_pad("sink")) == Gst.PadLinkReturn.OK
    assert dec_v.link(q_ov) and q_ov.link(ov)

    frames = 0
    def on_frame(_pad, _info):
        nonlocal frames
        frames += 1
        return Gst.PadProbeReturn.OK
    ov.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, on_frame)

    if args.rtsp_port > 0:
        q_enc = Gst.ElementFactory.make("queue", "q_enc")
        enc = Gst.ElementFactory.make(h264_enc, "enc")
        if h264_enc == "qtic2venc":
            enc.set_property("control-rate", 2)
            enc.set_property("target-bitrate", 3000000)
            enc.set_property("idr-interval", 1)
        elif h264_enc == "v4l2h264enc":
            try:
                enc.set_property("extra-controls", Gst.Structure.new_from_string("controls,video_bitrate=3000000"))
            except Exception:
                pass
        p_out = Gst.ElementFactory.make("h264parse", "p_out")
        p_out.set_property("config-interval", -1)
        c_out = Gst.ElementFactory.make("capsfilter", "c_out")
        c_out.set_property("caps", Gst.Caps.from_string("video/x-h264,stream-format=byte-stream,alignment=au"))
        asink = Gst.ElementFactory.make("appsink", "asink")
        asink.set_property("emit-signals", True)
        asink.set_property("sync", False)
        asink.set_property("max-buffers", 2)
        asink.set_property("drop", True)
        srv = GstRtspServer.RTSPServer.new()
        srv.set_address("0.0.0.0")
        srv.set_service(str(args.rtsp_port))
        mount = LiveRtspMount(enc)
        srv.get_mount_points().add_factory("/live", mount)
        srv.attach(None)
        asink.connect("new-sample", lambda s: (mount.push(s.emit("pull-sample").get_buffer()), Gst.FlowReturn.OK)[1])
        for e in (q_enc, enc, p_out, c_out, asink):
            pipe.add(e)
        assert ov.link(q_enc) and q_enc.link(enc) and enc.link(p_out) and p_out.link(c_out) and c_out.link(asink)
        print(f"[SINGLE-PROC] Subtitled RTSP ready at rtsp://0.0.0.0:{args.rtsp_port}/live", flush=True)
    else:
        sink = Gst.ElementFactory.make("fakesink", "sink")
        sink.set_property("sync", False)
        pipe.add(sink)
        assert ov.link(sink)

    loop = GLib.MainLoop()
    t0 = time.monotonic()
    present = False
    pos_streak = 0
    empty_since = None
    yolo_batches = 0
    triggers_sent = 0
    results = []

    def on_msg(_bus, msg):
        nonlocal present, pos_streak, empty_since, yolo_batches, triggers_sent
        if msg.type == Gst.MessageType.ERROR:
            print("[ERROR]", msg.parse_error(), flush=True)
            loop.quit()
        elif msg.type == Gst.MessageType.EOS:
            print(f"[EOS] yolo_batches={yolo_batches}, triggers_sent={triggers_sent}, results={len(results)}", flush=True)
            GLib.timeout_add(1500, loop.quit)
        elif msg.type == Gst.MessageType.ELEMENT:
            st = msg.get_structure()
            if not st:
                return
            name = st.get_name()
            if name == "pandora-detections":
                yolo_batches += 1
                cnt = int(st.get_value("count") or 0)
                now = time.monotonic()
                dt = now - t0
                if cnt > 0:
                    pos_streak += 1
                    empty_since = None
                    if not present and pos_streak >= args.min_confirm:
                        present = True
                        triggers_sent += 1
                        ok = vlm.emit("trigger", 0, args.prompt)
                        print(f"[YOLO t={dt:5.1f}s] PERSON DETECTED (count={cnt}) -> IN-PROCESS TRIGGER #{triggers_sent} (accepted={ok})", flush=True)
                else:
                    pos_streak = 0
                    if present:
                        if empty_since is None:
                            empty_since = now
                        elif (now - empty_since) >= args.absent_reset_seconds:
                            present = False
                            empty_since = None
                            print(f"[YOLO t={dt:5.1f}s] SCENE EMPTY ({args.absent_reset_seconds:.1f}s) -> VLM SLEEP (IDLE 0% NPU)", flush=True)
                    elif yolo_batches == 1 or yolo_batches % 15 == 0:
                        print(f"[YOLO t={dt:5.1f}s] ABSENT (0 persons) -> VLM sleeping (IDLE 0% NPU)", flush=True)
            elif name == "pandora-vlm-result":
                dt = time.monotonic() - t0
                seq = st.get_value("seq")
                text = st.get_value("text")
                raw = json.loads(st.get_value("statistics") or "{}")
                inner = raw.get("statistics", raw)
                results.append((seq, text, inner))
                print(
                    f"\n[VLM t={dt:5.1f}s] === RESULT #{seq} (window={args.window}s, ttft={inner.get('finish_ttft_ms', 0):.1f}ms) ===\n"
                    f"  {text}\n",
                    flush=True,
                )

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_msg)
    signal.signal(signal.SIGINT, lambda *_: GLib.idle_add(loop.quit))
    signal.signal(signal.SIGTERM, lambda *_: GLib.idle_add(loop.quit))

    assert pipe.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE
    print(f"[SINGLE-PROC] YOLOv5s ({args.precision}) + Mage-VL (pandoramagevl, window={args.window}s) PLAYING in ONE process!", flush=True)
    GLib.timeout_add_seconds(args.timeout, loop.quit)
    loop.run()
    acc = vlm.get_property("triggers-accepted")
    drp = vlm.get_property("triggers-dropped")
    cmp = vlm.get_property("completions")
    pipe.set_state(Gst.State.NULL)
    print(f"[SUMMARY] frames={frames}, yolo_batches={yolo_batches}, triggers_accepted={acc}, dropped={drp}, completions={cmp}", flush=True)


if __name__ == "__main__":
    main()
