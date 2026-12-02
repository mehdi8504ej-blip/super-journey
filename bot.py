# -*- coding: utf-8 -*-
"""
bot.py — ورودی برای سرویس رایگان Render (نوع Web Service با دستور `python bot.py`).
Render روی سرویس وب انتظار یک پورت باز دارد؛ این فایل یک سرور سلامت کوچک روی $PORT بالا می‌آورد
و بعد ربات را اجرا می‌کند. (روی سرویس Worker پولی لازم نیست؛ همان `python main.py` کافی است.)
"""
import asyncio
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


class Health(BaseHTTPRequestHandler):
    def _ok(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        self._ok()
        self.wfile.write(b"shadow-empire ok")

    def do_HEAD(self):
        self._ok()

    def log_message(self, *args):
        pass


def serve_health():
    port = int(os.getenv("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), Health).serve_forever()


if __name__ == "__main__":
    threading.Thread(target=serve_health, daemon=True).start()
    from main import run

    asyncio.run(run())
