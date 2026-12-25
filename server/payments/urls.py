from django.urls import path, re_path

from . import api, public

urlpatterns = [
    path("accounts", api.Accounts.as_view()),
    path("accounts/<uuid:account_id>/active", api.AccountActive.as_view()),
    path("statements", api.Statements.as_view()),
    path("statements/<uuid:import_id>", api.StatementState.as_view()),
    path("statements/<uuid:import_id>/columns", api.StatementColumns.as_view()),
    path("statements/<uuid:import_id>/void", api.VoidStatement.as_view()),
    path("claims", api.Claims.as_view()),
    path("claims/confirm", api.ConfirmMany.as_view()),
    path("claims/<uuid:claim_id>", api.Claim.as_view()),
    re_path(r"^claims/(?P<claim_id>[0-9a-f-]{36})/(?P<action>confirm|reject|reverse)$", api.Decide.as_view()),
    path("transactions", api.Transactions.as_view()),
    path("payers", api.Payers.as_view()),
    path("payers/import", api.ImportPayers.as_view()),
    path("readings", api.Readings.as_view()),
    path("readings/<uuid:reading_id>", api.Reading.as_view()),
    path("reports/claims", api.Report.as_view()),
    path("public/<slug:slug>", public.Page.as_view()),
    path("public/<slug:slug>/payer", public.Check.as_view()),
    path("public/<slug:slug>/pictures", public.Picture.as_view()),
    path("public/<slug:slug>/readings/<uuid:reading_id>", public.PictureReading.as_view()),
    path("public/<slug:slug>/claims", public.Send.as_view()),
]
