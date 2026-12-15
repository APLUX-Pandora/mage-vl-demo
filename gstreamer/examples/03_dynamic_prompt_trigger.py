#!/usr/bin/env python3
"""03_dynamic_prompt_trigger.py — Live prompt switching & manual trigger without pipeline restart.

Demonstrates updating prompts on a running pandoramagevl pipeline using both:
  1. `vlm.emit("set-stream-prompt", 0, new_prompt)` + `vlm.emit("trigger", 0, "")`
  2. Per-trigger prompt override via Unix Domain Socket JSON: `{"stream": 0, "prompt": "..."}`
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
    ap.add_argument("--model", required=True)
    ap.add_argument("--video", required=True)
    args = ap.parse_args()

    Gst.init(None)
    sock_path = f"/tmp/pandoramagevl_dyn_{os.getpid()}.sock"
    if os.path.exists(sock_path):
        os.unlink(sock_path)

    pipe = Gst.Pipeline.new("pandoramagevl-dynamic")
    src = Gst.ElementFactory.make("filesrc", "src")
    src.set_property("location", args.video)
    demux = Gst.ElementFactory.make("qtdemux", "demux")
    vlm = Gst.ElementFactory.make("pandoramagevl", "vlm")
    vlm.set_property("model", args.model)
    vlm.set_property("max-concurrency", 1)
    vlm.set_property("trigger-mode", "external")
    vlm.set_property("trigger-socket", sock_path)
    vlm.set_property("window-seconds", 3.0)
    vlm.set_property("pre-roll-seconds", 0.5)
    vlm.set_property("max-new-tokens", 32)
    vlm.set_property("cooldown-seconds", 0.5)
    parse = Gst.ElementFactory.make("h264parse", "parse")
    parse.set_property("config-interval", -1)
    caps = Gst.ElementFactory.make("capsfilter", "caps")
    caps.set_property("caps", Gst.Caps.from_string("video/x-h264,stream-format=byte-stream,alignment=au"))
    q1 = Gst.ElementFactory.make("queue", "q1")
    h264_dec = _load_profile_codec("H264_DEC", Path(__file__).resolve().parents[1] / "basics" / "profile.sh")
    dec = Gst.ElementFactory.make(h264_dec, "dec")
    q2 = Gst.ElementFactory.make("queue", "q2")
    ov = Gst.ElementFactory.make("pandoraoverlay", "ov")
    sink = Gst.ElementFactory.make("fakesink", "sink")
    sink.set_property("sync", True)
    for e in (src, demux, parse, caps, q1, vlm, dec, q2, ov, sink):
        pipe.add(e)
    src.link(demux)
    demux.connect("pad-added", lambda d, p: p.link(parse.get_static_pad("sink")) if "video" in (p.get_current_caps().to_string() if p.get_current_caps() else "") and not parse.get_static_pad("sink").is_linked() else None)
    assert parse.link(caps) and caps.link(q1)
    assert q1.get_static_pad("src").link(vlm.request_pad_simple("sink_0")) == Gst.PadLinkReturn.OK
    assert vlm.get_static_pad("src_0").link(dec.get_static_pad("sink")) == Gst.PadLinkReturn.OK
    assert dec.link(q2) and q2.link(ov) and ov.link(sink)

    loop = GLib.MainLoop()
    turn1_done = threading.Event()
    results = []

    def on_msg(bus, msg):
        if msg.type in (Gst.MessageType.ERROR, Gst.MessageType.EOS):
            loop.quit()
        elif msg.type == Gst.MessageType.ELEMENT:
            st = msg.get_structure()
            if st and st.get_name() == "pandora-vlm-result":
                print(f"\n[Turn {len(results)+1}] prompt={st.get_value('prompt')!r}", flush=True)
                print(f"  answer={st.get_value('text')!r}", flush=True)
                results.append(st.get_value("text"))
                if len(results) == 1:
                    turn1_done.set()
                elif len(results) >= 2:
                    GLib.timeout_add(300, loop.quit)

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_msg)

    def driver():
        time.sleep(1.5)
        vlm.emit("set-stream-prompt", 0, "Describe the room and people briefly in English.")
        vlm.emit("trigger", 0, "")
        if turn1_done.wait(timeout=18.0):
            time.sleep(0.6)
            # Live switch to a Chinese question via Unix Socket without restarting pipeline
            cli = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            cli.connect(sock_path)
            payload = {"stream": 0, "prompt": "这是室内还是室外场景？请用一句话简短回答。"}
            cli.sendall(json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n")
            cli.close()

    assert pipe.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE
    threading.Thread(target=driver, daemon=True).start()
    GLib.timeout_add_seconds(30, loop.quit)
    loop.run()
    pipe.set_state(Gst.State.NULL)
    if os.path.exists(sock_path):
        os.unlink(sock_path)
    print(f"\nCompleted {len(results)} dynamic prompt turns without pipeline restart.")


if __name__ == "__main__":
    main()
