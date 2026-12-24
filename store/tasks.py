import logging
import smtplib

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from store.models import Order

logger = logging.getLogger(__name__)


def _send_order_email(task, order, subject, message):
    recipient = order.user.email if order.user_id and order.user else ''
    if not recipient:
        logger.warning(
            'Cannot send order email: order %s has no buyer email address',
            order.order_id,
        )
        return False

    try:
        sent_count = send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException) as exc:
        countdown = min(60 * (2 ** task.request.retries), 900)
        logger.warning(
            'Temporary email failure for order %s; retry %s of %s',
            order.order_id,
            task.request.retries + 1,
            task.max_retries,
            exc_info=True,
        )
        raise task.retry(exc=exc, countdown=countdown)
    except Exception:
        logger.exception('Unexpected email failure for order %s', order.order_id)
        raise

    if sent_count != 1:
        logger.error(
            'Email backend sent %s messages for order %s; expected one',
            sent_count,
            order.order_id,
        )
        return False

    logger.info('Order email sent for order %s to %s', order.order_id, recipient)
    return True


@shared_task(bind=True, max_retries=5)
def send_order_confirmation_email(self, order_pk):
    try:
        order = Order.objects.select_related('user').get(pk=order_pk)
    except Order.DoesNotExist:
        logger.error('Cannot send confirmation: order %s does not exist', order_pk)
        return False

    if not order.is_paid:
        logger.warning(
            'Skipping confirmation for unpaid order %s',
            order.order_id,
        )
        return False

    return _send_order_email(
        self,
        order,
        f'Order confirmation: {order.order_id}',
        (
            f'Hello {order.full_name},\n\n'
            f'Your order {order.order_id} has been confirmed.\n'
            f'Total: {order.total_price}\n'
            f'Status: {order.get_order_status_display()}\n'
        ),
    )


@shared_task(bind=True, max_retries=5)
def send_order_status_notification(self, order_pk, previous_status, new_status):
    try:
        order = Order.objects.select_related('user').get(pk=order_pk)
    except Order.DoesNotExist:
        logger.error('Cannot send status notification: order %s does not exist', order_pk)
        return False

    return _send_order_email(
        self,
        order,
        f'Order status update: {order.order_id}',
        (
            f'Hello {order.full_name},\n\n'
            f'The status of order {order.order_id} changed from '
            f'{previous_status} to {new_status}.\n'
        ),
    )
