from django.urls import path

from . import api

urlpatterns = [
    path("templates", api.Templates.as_view()),
    path("templates/<uuid:template_id>", api.Template.as_view()),
    path("templates/<uuid:template_id>/close", api.CloseTemplate.as_view()),
    path("batches", api.Batches.as_view()),
    path("batches/<uuid:batch_id>", api.OneBatch.as_view()),
    path("batches/<uuid:batch_id>/complete", api.CompleteBatch.as_view()),
    path("batches/<uuid:batch_id>/export", api.ExportBatch.as_view()),
    path("batches/<uuid:batch_id>/lease", api.Lease.as_view()),
    path("batches/<uuid:batch_id>/release", api.Release.as_view()),
    path("documents", api.Documents.as_view()),
    path("documents/<uuid:document_id>", api.OneDocument.as_view()),
    path("documents/<uuid:document_id>/open", api.OpenDocument.as_view()),
    path("documents/<uuid:document_id>/export", api.ExportDocument.as_view()),
    path("documents/<uuid:document_id>/type", api.DocumentType.as_view()),
    path("documents/<uuid:document_id>/file", api.FileIt.as_view()),
    path("inbox", api.Inbox.as_view()),
    path("subjects", api.Subjects.as_view()),
    path("subjects/<uuid:subject_id>", api.OneSubject.as_view()),
    path("waiting", api.Waiting.as_view()),
    path("records", api.Archive.as_view()),
    path("records/<uuid:record_id>/reference", api.Reference.as_view()),
    path("records/<uuid:record_id>/tokens", api.Tokens.as_view()),
    path("tokens/<uuid:token_id>/revoke", api.RevokeToken.as_view()),
    path("public/verify", api.Verify.as_view()),
]
