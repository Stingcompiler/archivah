from django.urls import path

from . import api, members, notes  # noqa: F401  (notes registers its sync operations)

urlpatterns = [
    path("health", api.Health.as_view()),
    path("session", api.Session.as_view()),
    path("devices", api.Devices.as_view()),
    path("devices/<uuid:device_id>/revoke", api.RevokeDevice.as_view()),
    path("sync/push", api.Push.as_view()),
    path("sync/pull", api.Pull.as_view()),
    path("uploads", api.Uploads.as_view()),
    path("uploads/<uuid:upload_id>", api.UploadState.as_view()),
    path("uploads/<uuid:upload_id>/parts/<int:number>", api.UploadPartView.as_view()),
    path("uploads/<uuid:upload_id>/complete", api.UploadComplete.as_view()),
    path("files/<uuid:file_id>/link", api.FileLink.as_view()),
    path("files/raw/<str:token>", api.FileRaw.as_view()),
    path("members", members.Members.as_view()),
    path("members/<uuid:member_id>", members.MemberChange.as_view()),
    path("invitations/<uuid:invitation_id>/cancel", members.CancelInvitation.as_view()),
    path("public/invitations/accept", members.Accept.as_view()),
    path("settings", members.Settings.as_view()),
]
