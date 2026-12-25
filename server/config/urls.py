from django.urls import include, path

urlpatterns = [path("api/v1/", include("core.urls"))]
handler404 = "core.errors.not_found"
handler500 = "core.errors.server_error"
