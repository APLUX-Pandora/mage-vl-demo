#!/usr/bin/env python3
"""02_multi_stream_concurrent.py — 2-way concurrent Mage-VL GStreamer pipeline.

Demonstrates:
  - Single pandoramagevl element serving 2 video streams (sink_0/src_0 and sink_1/src_1)
  - Zero NPU load in IDLE state while both streams pass through at full FPS
  - Simultaneous 2-way trigger (GObject action signal on Stream 0 + Unix Socket on Stream 1)
  - Independent English & Chinese per-stream prompts + live token interleaving + dual subtitle overlay

Run (using system python3 with python3-gi):
  source gstreamer/setup_env.sh
  /usr/bin/python3 gstreamer/examples/02_multi_stream_concurrent.py --model models --video0 samples/videos/home_security_nvr.mp4 --video1 samples/videos/retail_store_nvr.mp4
"""
import argparse
import json
import os
import re
import socket
from pathlib import Path
import threading
import time
import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib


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
    ap.add_argument("--model", required=True, help="Path to Mage-VL model directory")
    ap.add_argument("--video0", default="samples/videos/home_security_nvr.mp4", help="Stream 0 H.264 MP4 video")
    ap.add_argument("--video1", default="samples/videos/store_aisle.mp4", help="Stream 1 H.264 MP4 video")
    ap.add_argument("--window", type=float, default=3.5, help="Capture window in seconds")
    ap.add_argument("--max-tokens", type=int, default=48, help="Max generated tokens per trigger")
    ap.add_argument("--video-affinity", default="default", help="CPU affinity list e.g. '0,1,4,5,6' or 'default'")
    args = ap.parse_args()

    Gst.init(None)
    sock_path = f"/tmp/pandoramagevl_concurrent_{os.getpid()}.sock"
    if os.path.exists(sock_path):
        os.unlink(sock_path)

    pipe = Gst.Pipeline.new("pandoramagevl-2way")
    vlm = Gst.ElementFactory.make("pandoramagevl", "vlm")
    assert vlm is not None, "Cannot create pandoramagevl; did you `source gstreamer/setup_env.sh`?"
    vlm.set_property("model", args.model)
    vlm.set_property("max-concurrency", 2)
    vlm.set_property("video-affinity", args.video_affinity)
    vlm.set_property("trigger-mode", "external")
    vlm.set_property("trigger-socket", sock_path)
    vlm.set_property("window-seconds", args.window)
    vlm.set_property("max-new-tokens", args.max_tokens)
    vlm.set_property("cooldown-seconds", 0.5)
    vlm.set_property("attach-meta", True)
    vlm.set_property("target-canvases", 8)
    vlm.set_property("pre-roll-seconds", 1.0)
    pipe.add(vlm)

    for i in range(2):
        src = Gst.ElementFactory.make("filesrc", f"src{i}")
        src.set_property("location", args.video0 if i == 0 else args.video1)
        demux = Gst.ElementFactory.make("qtdemux", f"demux{i}")
        parse = Gst.ElementFactory.make("h264parse", f"parse{i}")
        parse.set_property("config-interval", -1)
        caps = Gst.ElementFactory.make("capsfilter", f"caps{i}")
        caps.set_property("caps", Gst.Caps.from_string("video/x-h264,stream-format=byte-stream,alignment=au"))
        q1 = Gst.ElementFactory.make("queue", f"q1_{i}")
        h264_dec = _load_profile_codec("H264_DEC", Path(__file__).resolve().parents[1] / "basics" / "profile.sh")
        dec = Gst.ElementFactory.make(h264_dec, f"dec{i}")
        q2 = Gst.ElementFactory.make("queue", f"q2_{i}")
        ov = Gst.ElementFactory.make("pandoraoverlay", f"ov{i}")
        ov.set_property("draw-text", True)
        ov.set_property("font-size", 20)
        sink = Gst.ElementFactory.make("fakesink", f"sink{i}")
        sink.set_property("sync", True)
        for e in (src, demux, parse, caps, q1, dec, q2, ov, sink):
            pipe.add(e)
        src.link(demux)
        demux.connect("pad-added", lambda d, p, tgt=parse: p.link(tgt.get_static_pad("sink")) if "video" in (p.get_current_caps().to_string() if p.get_current_caps() else "") and not tgt.get_static_pad("sink").is_linked() else None)
        assert parse.link(caps) and caps.link(q1)
        assert q1.get_static_pad("src").link(vlm.request_pad_simple(f"sink_{i}")) == Gst.PadLinkReturn.OK
        assert vlm.get_static_pad(f"src_{i}").link(dec.get_static_pad("sink")) == Gst.PadLinkReturn.OK
        assert dec.link(q2) and q2.link(ov) and ov.link(sink)

    loop = GLib.MainLoop()
    deltas = []
    done = set()
    t_trig = None

    def on_msg(bus, msg):
        if msg.type == Gst.MessageType.ERROR:
            print("[ERROR]", msg.parse_error(), flush=True)
            loop.quit()
        elif msg.type == Gst.MessageType.EOS:
            loop.quit()
        elif msg.type == Gst.MessageType.ELEMENT:
            st = msg.get_structure()
            if not st:
                return
            name = st.get_name()
            if name == "pandora-vlm-delta":
                sid = st.get_value("stream")
                deltas.append(sid)
                print(f"[S{sid}]", st.get_value("delta"), end="", flush=True)
            elif name == "pandora-vlm-result":
                sid = st.get_value("stream")
                dt = time.monotonic() - t_trig if t_trig else 0.0
                print(f"\n\n=== [RESULT Stream {sid} @ t+{dt:.2f}s] ===", flush=True)
                print("  Text :", st.get_value("text"), flush=True)
                print("  Stats:", st.get_value("statistics"), flush=True)
                done.add(sid)
                if len(done) >= 2:
                    GLib.timeout_add(500, loop.quit)

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_msg)

    def driver():
        nonlocal t_trig
        time.sleep(2.0)
        print(f"[IDLE 2.0s] triggers={vlm.get_property('triggers-accepted')}, completions={vlm.get_property('completions')} (0% NPU load)", flush=True)
        vlm.emit("set-stream-prompt", 0, "Describe what is happening in this video concisely in English.")
        vlm.emit("set-stream-prompt", 1, "请用简洁中文描述商店货架通道中顾客的进出和动作。")
        t_trig = time.monotonic()
        vlm.emit("trigger", 0, "")
        cli = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        cli.connect(sock_path)
        cli.sendall(json.dumps({"stream": 1}, ensure_ascii=False).encode("utf-8") + b"\n")
        cli.close()
        print("[TRIGGER] Fired Stream 0 (GObject signal) + Stream 1 (Unix Socket) simultaneously!\n", flush=True)

    assert pipe.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE
    threading.Thread(target=driver, daemon=True).start()
    GLib.timeout_add_seconds(35, loop.quit)
    loop.run()
    pipe.set_state(Gst.State.NULL)
    if os.path.exists(sock_path):
        os.unlink(sock_path)
    switches = sum(1 for a, b in zip(deltas, deltas[1:]) if a != b)
    print(f"\n[SUMMARY] completed={len(done)}/2, streamed_deltas={len(deltas)}, interleave_switches={switches}")


if __name__ == "__main__":
    main()
