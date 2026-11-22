"""
viewer_server.py - streams the live Adobe preview to phones/tablets.

How it works:
  Premiere/After Effects plugin -> shared memory -> this program -> Wi-Fi -> phone browser

Install once:   pip install numpy opencv-python "qrcode[pil]"
Run:            python viewer_server.py
A QR code opens on your PC. Scan it with your phone camera (same Wi-Fi).
No app is needed on the phone, it opens in the normal browser.

No internet is needed, only the same local network.
Windows only (reads shared memory "AdobeLivePreview").
"""
import io
import mmap
import random
import socket
import struct
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import qrcode

import cv2
import numpy as np

PORT = 8080
NAME = "AdobeLivePreview"
MAX_W, MAX_H = 1920, 1080
HEADER = 32
TOTAL = HEADER + MAX_W * MAX_H * 4

STREAM_MAX_WIDTH = 1280   # lower (e.g. 960) if the video is laggy on weak Wi-Fi
JPEG_QUALITY = 70         # lower (e.g. 55) for smoother video, higher for sharper
TARGET_FPS = 30

PIN = "%04d" % random.randint(0, 9999)   # new PIN every time the program starts

latest = {"jpg": None, "n": 0}
cond = threading.Condition()

PAGE = """<!doctype html><html><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Adobe Live Preview</title>
<style>html,body{margin:0;height:100%;background:#000}
img{width:100%;height:100%;object-fit:contain}</style></head>
<body><img src="/stream?pin=__PIN__"></body></html>"""


def reader():
    mm = None
    last_seq = -1
    last_time = 0.0
    while True:
        if mm is None:
            try:
                mm = mmap.mmap(-1, TOTAL, tagname=NAME, access=mmap.ACCESS_READ)
            except Exception:
                time.sleep(0.3)
                continue

        magic, w, h, seq = struct.unpack_from("<IIII", mm, 0)
        if magic != 0x4C495645 or w == 0 or h == 0 or seq == last_seq or seq % 2 == 1:
            time.sleep(0.002)
            continue
        if time.time() - last_time < 1.0 / TARGET_FPS:
            time.sleep(0.002)
            continue

        buf = np.frombuffer(mm, dtype=np.uint8, count=w * h * 4, offset=HEADER).copy()
        if struct.unpack_from("<IIII", mm, 0)[3] != seq:
            continue  # frame changed while copying, try again

        last_seq = seq
        last_time = time.time()
        frame = np.ascontiguousarray(buf.reshape((h, w, 4))[:, :, :3])
        if w > STREAM_MAX_WIDTH:
            nh = int(h * STREAM_MAX_WIDTH / w)
            frame = cv2.resize(frame, (STREAM_MAX_WIDTH, nh), interpolation=cv2.INTER_LINEAR)
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if ok:
            with cond:
                latest["jpg"] = jpg.tobytes()
                latest["n"] += 1
                cond.notify_all()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        pin = parse_qs(url.query).get("pin", [""])[0]
        local = self.client_address[0] in ("127.0.0.1", "::1")

        # QR pages are only available on the PC itself
        if url.path == "/qr" and local:
            addr = f"http://{local_ip()}:{PORT}/?pin={PIN}"
            html = (f"<body style='background:#111;color:#fff;font-family:sans-serif;"
                    f"text-align:center'><h2>Scan with your phone camera</h2>"
                    f"<img src='/qrimg' width=320><p>or type: {addr}</p>"
                    f"<p>PIN: <b>{PIN}</b></p></body>")
            return self._send(200, "text/html", html.encode())
        if url.path == "/qrimg" and local:
            buf = io.BytesIO()
            qrcode.make(f"http://{local_ip()}:{PORT}/?pin={PIN}").save(buf, format="PNG")
            return self._send(200, "image/png", buf.getvalue())

        if pin != PIN:
            return self._send(403, "text/plain", b"Wrong or missing PIN. Scan the QR code on the PC.")

        if url.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            seen = -1
            try:
                while True:
                    with cond:
                        cond.wait_for(lambda: latest["n"] != seen, timeout=5)
                        jpg, seen = latest["jpg"], latest["n"]
                    if jpg is None:
                        continue
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(b"Content-Length: %d\r\n\r\n" % len(jpg))
                    self.wfile.write(jpg)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
        else:
            self._send(200, "text/html", PAGE.replace("__PIN__", PIN).encode())


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))   # no data is sent; just finds your Wi-Fi address
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return socket.gethostbyname(socket.gethostname())


if __name__ == "__main__":
    threading.Thread(target=reader, daemon=True).start()
    print("=" * 56)
    print(" A QR code is opening on this PC.")
    print(" Scan it with your phone camera (same Wi-Fi).")
    print(f" Or open: http://{local_ip()}:{PORT}/?pin={PIN}")
    print(" Press Ctrl+C here to stop.")
    print("=" * 56)
    threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{PORT}/qr")).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
