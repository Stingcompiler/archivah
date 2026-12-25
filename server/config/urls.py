from django.urls import include, path

# payments is last: its public/<slug> would take the other public addresses.
urlpatterns = [
    path("api/v1/", include(f"{app}.urls")) for app in ("core", "links", "documents", "accounts", "payments")
]
handler404 = "core.errors.not_found"
handler500 = "core.errors.server_error"
