"""Stands in for the reading engine in the browser tests: the same answer format, made-up text, no model.

A tall picture is a transfer receipt, a very wide one a certificate, one of 10:7 a letter, and one of 10:9 an invoice.
Any other is a filled registration form.
"""

import base64
import io
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

RECEIPT = "تم التحويل بنجاح\nرقم العملية: 90010012345\nالمبلغ: 77,000.50 SDG\nالتاريخ: 20/12/2026\n"
CERTIFICATE = "شهادة\nالاسم: ليلى عمر الأمين\nالبرنامج: المحاسبة\nسنة التخرج: 2025\nرقم الشهادة: C-77\n"
LETTER = (
    "معهد الأفق للتدريب\nالتاريخ: 01/12/2025\nالموضوع: إفادة حضور\nالسلام عليكم ورحمة الله،\n"
    "نفيدكم بأن الطالبة نهى سالم التجاني مقيدة بالمعهد.\nوتفضلوا بقبول فائق الاحترام،\n"
)
INVOICE = (
    "مكتبة الركن\nفاتورة رقم: 3308\nالتاريخ: 22/11/2025\nالمطلوب من: كلية الأفق\n"
    "الصنف | الكمية | السعر | الإجمالي\nدفاتر | 3 | 200 | 600\nالإجمالي | 600\nسلمها المندوب بشاحنة زرقاء\n"
)
FORM = "استمارة تسجيل\nالاسم: أمل حسن الطيب\nالرقم الوطني: 11900423311\nتاريخ الميلاد: 04/03/2004\nالبرنامج: المحاسبة\n"


def said(shape: float) -> str:
    if shape < 1 / 1.7:
        return RECEIPT
    if shape > 2:
        return CERTIFICATE
    if 1.05 < shape < 1.2:
        return INVOICE
    return LETTER if 1.4 < shape < 1.6 else FORM  # the test camera gives 16:9


class Reader(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        parts = body["messages"][0]["content"]
        data = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
        width, height = Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).size
        text = said(width / height)
        answer = json.dumps({"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *args):
        pass


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Reader).serve_forever()
