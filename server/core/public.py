"""Endpoints without an account: limits for each address (ARCHITECTURE 7)."""

from rest_framework.throttling import AnonRateThrottle


class PublicReadThrottle(AnonRateThrottle):
    scope = "public_read"


class PublicWriteThrottle(AnonRateThrottle):
    scope = "public_write"
