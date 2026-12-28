"""Stream a recorded video file to the GCS as if it came from the aircraft camera.

The GCS video receiver expects one JPEG-encoded frame per UDP datagram (this is what
the Unity SITL sender does). This tool reads any file OpenCV can open (MP4, WebM, AVI),
resizes each frame so its JPEG fits in a datagram, and sends it at the file's frame rate.

    python tools/play_video_udp.py flight.mp4
    python tools/play_video_udp.py flight.mp4 --port 5000 --width 960 --loop
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402

_MAX_DATAGRAM = 65_000


def _encode(frame, quality: int) -> bytes | None:
    """JPEG-encode, lowering quality until the frame fits in one datagram."""
    for q in range(quality, 29, -10):
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, q])
        if ok and len(buf) <= _MAX_DATAGRAM:
            return buf.tobytes()
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("video", help="path to a video file")
    parser.add_argument("--host", default=config.UDP_BIND_HOST)
    parser.add_argument("--port", type=int, default=config.VIDEO_STREAM_UDP_PORT)
    parser.add_argument("--width", type=int, default=960, help="resize width in pixels")
    parser.add_argument("--quality", type=int, default=80, help="starting JPEG quality")
    parser.add_argument("--loop", action="store_true", help="restart at end of file")
    args = parser.parse_args(argv)

    cap = cv2.VideoCapture(args.video)
    if not cap.isOpened():
        print(f"cannot open {args.video}", file=sys.stderr)
        return 1
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    period = 1.0 / min(max(fps, 1.0), 60.0)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    print(f"streaming {args.video} to udp://{args.host}:{args.port} at {1 / period:.1f} fps")

    sent = skipped = 0
    next_t = time.monotonic()
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                if args.loop:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    continue
                break
            h, w = frame.shape[:2]
            if w > args.width:
                frame = cv2.resize(frame, (args.width, int(h * args.width / w)), cv2.INTER_AREA)
            data = _encode(frame, args.quality)
            if data is None:
                skipped += 1
            else:
                sock.sendto(data, (args.host, args.port))
                sent += 1
            next_t += period
            time.sleep(max(0.0, next_t - time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
    print(f"sent {sent} frames, skipped {skipped} (too large for one datagram)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
