import logging
from functools import partial

from celery.exceptions import OperationalError
from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from store.models import Order

logger = logging.getLogger(__name__)


def _enqueue_task(task, order_id, *args):
    try:
        task.delay(order_id, *args)
    except (OperationalError, OSError):
        logger.exception(
            'Could not enqueue %s for order %s',
            task.name,
            order_id,
        )


@receiver(pre_save, sender=Order)
def capture_previous_order_state(sender, instance, using, raw=False, **kwargs):
    if raw or not instance.pk:
        instance._previous_order_state = None
        instance._order_update_fields = None
        return

    instance._previous_order_state = (
        sender.objects.using(using)
        .filter(pk=instance.pk)
        .values('order_status', 'is_paid')
        .first()
    )
    update_fields = kwargs.get('update_fields')
    instance._order_update_fields = (
        set(update_fields) if update_fields is not None else None
    )


@receiver(post_save, sender=Order)
def enqueue_order_notifications(sender, instance, using, created, raw=False, **kwargs):
    if raw:
        return

    previous_state = getattr(instance, '_previous_order_state', None)
    update_fields = getattr(instance, '_order_update_fields', None)

    from store.tasks import (
        send_order_confirmation_email,
        send_order_status_notification,
    )

    paid_was_saved = update_fields is None or 'is_paid' in update_fields
    was_paid = previous_state['is_paid'] if previous_state else False
    if paid_was_saved and instance.is_paid and (created or not was_paid):
        transaction.on_commit(
            partial(
                _enqueue_task,
                send_order_confirmation_email,
                instance.pk,
            ),
            using=using,
        )

    status_was_saved = update_fields is None or 'order_status' in update_fields
    if (
        not created
        and previous_state
        and status_was_saved
        and previous_state['order_status'] != instance.order_status
    ):
        transaction.on_commit(
            partial(
                _enqueue_task,
                send_order_status_notification,
                instance.pk,
                previous_state['order_status'],
                instance.order_status,
            ),
            using=using,
        )
