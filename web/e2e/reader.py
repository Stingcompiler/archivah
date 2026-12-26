"""Stands in for the reading engine in the browser tests: the same answer format, made-up text, no model.

A tall picture is a transfer receipt and a very wide one a certificate. Any other is a filled registration form.
"""

import base64
import io
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

RECEIPT = "تم التحويل بنجاح\nرقم العملية: 90010012345\nالمبلغ: 77,000.50 SDG\nالتاريخ: 20/12/2026\n"
CERTIFICATE = "شهادة\nالاسم: ليلى عمر الأمين\nالبرنامج: المحاسبة\nسنة التخرج: 2025\nرقم الشهادة: C-77\n"
FORM = "استمارة تسجيل\nالاسم: أمل حسن الطيب\nالرقم الوطني: 11900423311\nتاريخ الميلاد: 04/03/2004\nالبرنامج: المحاسبة\n"


class Reader(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        parts = body["messages"][0]["content"]
        data = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
        width, height = Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).size
        text = RECEIPT if height > 1.7 * width else CERTIFICATE if width > 2 * height else FORM
        answer = json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Reader).serve_forever()
