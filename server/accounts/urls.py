from django.urls import path

from . import api

urlpatterns = [
    path("public/signup", api.SignUp.as_view()),
    path("credit", api.Credit.as_view()),
    path("credit/topups", api.TopUps.as_view()),
    path("documents/<uuid:document_id>/purge", api.Purge.as_view()),
]
