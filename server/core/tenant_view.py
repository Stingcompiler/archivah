"""The base of every endpoint that touches tenant data."""

from rest_framework.views import APIView

from .auth import Actor, HasRole
from .errors import ApiError
from .models import has_feature
from .tenancy import enter_tenant, leave_tenant


class TenantView(APIView):
    """Its queries see one tenant only (R9)."""

    permission_classes = [HasRole]
    feature = None  # the unit this endpoint belongs to (D10)

    def dispatch(self, request, *args, **kwargs):
        token = enter_tenant(None)
        try:
            return super().dispatch(request, *args, **kwargs)
        finally:
            leave_tenant(token)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        enter_tenant(request.auth.tenant.id)
        if self.feature and not has_feature(request.auth.tenant.id, self.feature):
            raise ApiError("feature_off", "هذه الوحدة غير مفعّلة لمؤسستك.", 403)

    @property
    def actor(self) -> Actor:
        return self.request.auth
