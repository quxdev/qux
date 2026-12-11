from django.contrib import admin
from django.http import HttpRequest

from .models import MagicLinkRequest


@admin.register(MagicLinkRequest)
class MagicLinkRequestAdmin(admin.ModelAdmin):
    list_display = (
        "email",
        "dtm_created",
        "requested_from_ip",
        "consumed_at",
        "consumed_from_ip",
        "user",
    )
    list_filter = (("consumed_at", admin.EmptyFieldListFilter),)
    search_fields = ("email", "requested_from_ip", "consumed_from_ip")
    date_hierarchy = "dtm_created"
    readonly_fields = (
        "email",
        "dtm_created",
        "requested_from_ip",
        "requested_from_user_agent",
        "consumed_at",
        "consumed_from_ip",
        "user",
    )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False
