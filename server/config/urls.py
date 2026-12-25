from django.urls import include, path

urlpatterns = [
    path("api/v1/", include(f"{app}.urls")) for app in ("core", "links", "payments", "documents", "accounts")
]
handler404 = "core.errors.not_found"
handler500 = "core.errors.server_error"
