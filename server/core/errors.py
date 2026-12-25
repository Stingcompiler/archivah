"""One shape for every error: { code, message_ar, details } (ARCHITECTURE 7)."""

from django.http import JsonResponse
from rest_framework import exceptions
from rest_framework.response import Response

MESSAGES = {
    "not_authenticated": "سجّل الدخول للمتابعة.",
    "authentication_failed": "سجّل الدخول للمتابعة.",
    "permission_denied": "لا تسمح صلاحيتك بهذا الفعل.",
    "not_found": "العنصر غير موجود.",
    "throttled": "محاولات كثيرة. انتظر قليلاً ثم أعد المحاولة.",
    "invalid": "البيانات المرسلة غير صحيحة.",
    "parse_error": "البيانات المرسلة غير صحيحة.",
    "method_not_allowed": "هذا الطلب غير مدعوم.",
    "unsupported_media_type": "نوع المحتوى غير مدعوم.",
    "server_error": "حدث خطأ في الخادم. أعد المحاولة بعد قليل.",
}


class ApiError(exceptions.APIException):
    def __init__(self, code: str, message_ar: str, status: int = 400, details: dict | None = None):
        super().__init__(message_ar, code)
        self.code, self.message_ar, self.status_code, self.details = code, message_ar, status, details or {}


def handler(exc, context):
    from rest_framework.views import exception_handler  # its module loads core.auth, which needs this one

    response = exception_handler(exc, context)
    if response is None:
        return None  # a real fault: Django logs it and answers with server_error
    if isinstance(exc, ApiError):
        code, message, details = exc.code, exc.message_ar, exc.details
    elif isinstance(exc, exceptions.ValidationError):
        code, message, details = "invalid", MESSAGES["invalid"], {"fields": exc.get_codes()}
    else:
        code = (
            exc.get_codes()
            if isinstance(exc, exceptions.APIException)
            else {404: "not_found", 403: "permission_denied"}.get(response.status_code, "invalid")
        )
        message, details = MESSAGES.get(code, MESSAGES["invalid"]), {}
    headers = {k: v for k, v in response.headers.items() if k in ("Retry-After", "WWW-Authenticate", "Allow")}
    return Response({"code": code, "message_ar": message, "details": details}, response.status_code, headers=headers)


def _plain(code: str, status: int):
    return JsonResponse({"code": code, "message_ar": MESSAGES[code], "details": {}}, status=status)


def not_found(request, exception=None):
    return _plain("not_found", 404)


def server_error(request):
    from .watch import count_fault

    count_fault()
    return _plain("server_error", 500)
