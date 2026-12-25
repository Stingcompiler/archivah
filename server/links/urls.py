from django.urls import path

from . import api

urlpatterns = [
    path("keys", api.Keys.as_view()),
    path("keys/<uuid:key_id>/revoke", api.RevokeKey.as_view()),
    path("webhooks", api.Endpoints.as_view()),
    path("webhooks/<uuid:endpoint_id>/close", api.CloseEndpoint.as_view()),
    path("webhooks/deliveries/<uuid:delivery_id>/retry", api.RetryDelivery.as_view()),
]
