#!/usr/bin/env python3
"""04_read_results.py — Read streaming `pandora-vlm-delta` and `pandora-vlm-result` Bus messages."""
import argparse
import json
import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst, GLib


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--video", required=True)
    args = ap.parse_args()

    Gst.init(None)
    desc = "filesrc location={video} ! qtdemux ! h264parse config-interval=-1 ! video/x-h264,stream-format=byte-stream,alignment=au ! pandoramagevl name=vlm model={model} trigger-mode=periodic interval-seconds=5.0 window-seconds=3.0 max-new-tokens=48 ! fakesink sync=true".format(video=args.video, model=args.model)
    pipe = Gst.parse_launch(desc)
    loop = GLib.MainLoop()

    def on_msg(bus, msg):
        if msg.type == Gst.MessageType.ERROR:
            print("[ERROR]", msg.parse_error())
            loop.quit()
        elif msg.type == Gst.MessageType.EOS:
            loop.quit()
        elif msg.type == Gst.MessageType.ELEMENT:
            st = msg.get_structure()
            if not st:
                return
            name = st.get_name()
            if name == "pandora-vlm-delta":
                print(st.get_value("delta"), end="", flush=True)
            elif name == "pandora-vlm-result":
                stats = json.loads(st.get_value("statistics") or "{}")
                print(f"\n[FINAL stream={st.get_value('stream')} seq={st.get_value('seq')}]: {st.get_value('text')}")
                print(f"[STATS]: {json.dumps(stats, ensure_ascii=False)}")
                loop.quit()

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_msg)
    pipe.set_state(Gst.State.PLAYING)
    GLib.timeout_add_seconds(25, loop.quit)
    loop.run()
    pipe.set_state(Gst.State.NULL)


if __name__ == "__main__":
    main()
