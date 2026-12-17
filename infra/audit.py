"""Change records for the application's Django models."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging

from django.db import models, transaction
from django.db.models.signals import pre_save, post_save, pre_delete, post_delete

logger = logging.getLogger("audit")
actor = ContextVar("audit_actor", default={"source": "system", "user_id": None})
PRIVATE_FIELDS = {
    "infra.patient": {"first_name", "last_name", "CPR_number"}, # Don't want to log patient info
    "infra.treatmentappointment": {"note"},
}


class JsonLogFormatter(logging.Formatter):
    """Format each audit event as one JSON line."""

    def format(self, record):
        entry = {
            "timestamp": datetime.fromtimestamp(
                record.created, timezone.utc
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
        }
        if hasattr(record, "audit_event"):
            entry.update(record.audit_event) # type: ignore
        else:
            entry["message"] = record.getMessage()
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


def _stored_values(model, pk, using):
    return model._base_manager.using(using).filter(pk=pk).values().first()


def _record_change(model, pk, before, after, using):
    before, after = before or {}, after or {}
    fields = sorted(
        field
        for field in before.keys() | after.keys()
        if field != "updated_at" and before.get(field) != after.get(field)
    )
    if not fields:
        return
    private = PRIVATE_FIELDS.get(model._meta.label_lower, set())
    changes = {
        field: {
            "before": (
                "[redacted]"
                if field in private and field in before
                else before.get(field)
            ),
            "after": (
                "[redacted]"
                if field in private and field in after
                else after.get(field)
            ),
        }
        for field in fields
    }
    event = {
        "action": "create" if not before else ("delete" if not after else "update"),
        "model": model._meta.label_lower,
        "record_id": pk,
        "database": using,
        "actor": actor.get().copy(),
        "changes": changes,
    }
    # Capture the event and actor now; only write when the transaction commits.
    transaction.on_commit(
        lambda: logger.info("Model changed", extra={"audit_event": event}),
        using=using,
    )


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        # QuerySet.update bypasses model signals, including bulk deactivation.
        with transaction.atomic(using=self.db):
            before = {row.pk: _snapshot(row) for row in self.select_for_update()}
            count = super().update(**kwargs)
            for row in self.model._base_manager.using(self.db).filter(pk__in=before):
                _record_change(
                    self.model, row.pk, before[row.pk], _snapshot(row), self.db
                )
            return count


def _snapshot(instance):
    return {
        field.attname: getattr(instance, field.attname)
        for field in instance._meta.concrete_fields
    }


def _before_save(sender, instance, using, raw=False, **kwargs):
    if not raw:
        instance._audit_before = (
            _stored_values(sender, instance.pk, using)
            if instance.pk is not None
            else None
        )


def _after_save(sender, instance, using, raw=False, **kwargs):
    if not raw:
        _record_change(
            sender,
            instance.pk,
            getattr(instance, "_audit_before", None),
            _stored_values(sender, instance.pk, using),
            using,
        )


def _before_delete(sender, instance, **kwargs):
    instance._audit_before_delete = _snapshot(instance)


def _after_delete(sender, instance, using, **kwargs):
    _record_change(sender, instance.pk, instance._audit_before_delete, None, using)


def register_audit_signals(app_config):
    for model in app_config.get_models():
        for signal, receiver in (
            (pre_save, _before_save),
            (post_save, _after_save),
            (pre_delete, _before_delete),
            (post_delete, _after_delete),
        ):
            signal.connect(
                receiver,
                sender=model,
                weak=False,
                dispatch_uid=f"audit.{model._meta.label_lower}.{receiver.__name__}",
            )


class AuditContextMiddleware:
    """Attribute changes to the authenticated user without logging request bodies."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        token = actor.set(
            {
                "source": "request",
                "user_id": user.pk if user.is_authenticated else None,
                "username": user.get_username() if user.is_authenticated else None,
                "method": request.method,
                "path": request.path,
            }
        )
        try:
            return self.get_response(request)
        finally:
            actor.reset(token)
