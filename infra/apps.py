from django.apps import AppConfig


class InfraConfig(AppConfig):
    name = "infra"

    def ready(self):
        from infra.audit import register_audit_signals

        register_audit_signals(self)
