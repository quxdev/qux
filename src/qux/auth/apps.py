from django.apps import AppConfig


class AuthConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "qux.auth"
    label = "qux_auth"
    verbose_name = "QUX Auth"
