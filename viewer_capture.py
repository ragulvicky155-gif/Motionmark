"""
viewer_capture.py - NO PLUGIN NEEDED.
Captures part of your screen (the Premiere/After Effects preview) and streams it
to your phone/tablet browser over Wi-Fi. Works on Mac and Windows.

Needs viewer_server.py in the SAME folder.

Install once:   pip3 install numpy opencv-python "qrcode[pil]" mss
Run:            python3 viewer_capture.py

1) A screenshot appears. Drag a box over the Program Monitor / Composition panel, press ENTER.
   (Tip: in Premiere hover the Program Monitor and press the ` key to maximize it first.)
2) A QR code opens. Scan it with your phone camera (same Wi-Fi).

Mac: the first time, allow "Screen Recording" for Terminal in
System Settings > Privacy & Security > Screen Recording, then run again.
"""
import threading
import time
import webbrowser
from http.server import ThreadingHTTPServer

import cv2
import mss
import numpy as np

import viewer_server as vs


def pick_region():
    """Let the user drag a box over the area to stream. Returns an mss region."""
    with mss.mss() as sct:
        mon = sct.monitors[1]                      # main screen
        shot = np.ascontiguousarray(np.array(sct.grab(mon))[:, :, :3])
    px_per_point = shot.shape[1] / mon["width"]    # >1 on Retina screens
    view_scale = min(1.0, 1200 / shot.shape[1])
    small = cv2.resize(shot, None, fx=view_scale, fy=view_scale)
    x, y, w, h = cv2.selectROI(
        "Drag a box over the preview, then press ENTER", small, False)
    cv2.destroyAllWindows()
    if w == 0 or h == 0:
        return mon                                  # nothing chosen: whole screen
    to_points = 1.0 / (view_scale * px_per_point)
    return {"left": mon["left"] + int(x * to_points),
            "top": mon["top"] + int(y * to_points),
            "width": max(2, int(w * to_points)),
            "height": max(2, int(h * to_points))}


def capture_loop(region):
    try:
        _capture(region)
    except Exception as e:
        print("\nCAPTURE ERROR:", repr(e))
        print("Take a photo/screenshot of this text and send it to Claude.")


def _capture(region):
    first = True
    with mss.mss() as sct:
        while True:
            t0 = time.time()
            img = np.ascontiguousarray(np.array(sct.grab(region))[:, :, :3])
            h, w = img.shape[:2]
            if w > vs.STREAM_MAX_WIDTH:
                img = cv2.resize(img, (vs.STREAM_MAX_WIDTH, int(h * vs.STREAM_MAX_WIDTH / w)))
            ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, vs.JPEG_QUALITY])
            if ok:
                if first:
                    print("Screen capture is working. Video is ready.")
                    first = False
                with vs.cond:
                    vs.latest["jpg"] = jpg.tobytes()
                    vs.latest["n"] += 1
                    vs.cond.notify_all()
            time.sleep(max(0.0, 1.0 / vs.TARGET_FPS - (time.time() - t0)))


if __name__ == "__main__":
    region = pick_region()
    threading.Thread(target=capture_loop, args=(region,), daemon=True).start()
    print("=" * 56)
    print(" A QR code is opening on this computer.")
    print(" Scan it with your phone camera (same Wi-Fi).")
    print(f" Or open: http://{vs.local_ip()}:{vs.PORT}/?pin={vs.PIN}")
    print(" Press Ctrl+C here to stop.")
    print("=" * 56)
    threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{vs.PORT}/qr")).start()
    ThreadingHTTPServer(("0.0.0.0", vs.PORT), vs.Handler).serve_forever()
