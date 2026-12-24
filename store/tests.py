from unittest.mock import patch

from django.contrib.messages import get_messages
from django.core import mail
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User
from store.models import Cart, CartItem, Category, Order, OrderItem, Product
from store.tasks import (
    send_order_confirmation_email,
    send_order_status_notification,
)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class StockAndOrderStatusTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='buyer', email='buyer@example.com', password='secret123')
        self.category = Category.objects.create(name='Electronics', slug='electronics')
        self.product = Product.objects.create(
            category=self.category,
            title='Phone',
            price=99.99,
            stock=1,
            owner=self.user,
        )
        self.cart = Cart.objects.create(user=self.user)
        CartItem.objects.create(cart=self.cart, product=self.product, quantity=2)

    def test_checkout_rejects_insufficient_stock(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse('checkout_initiate'),
            {'full_name': 'Test Buyer', 'address': '123 Main St', 'payment_method': 'cod'},
            follow=True,
        )

        self.assertRedirects(response, reverse('cart'))
        self.assertFalse(Order.objects.exists())
        messages = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any('short on stock' in message.lower() for message in messages))

    def test_paid_order_deducts_stock_once_and_updates_status(self):
        self.client.force_login(self.user)
        self.product.stock = 3
        self.product.save(update_fields=['stock'])

        order = Order.objects.create(
            user=self.user,
            full_name='Test Buyer',
            address='123 Main St',
            total_price=199.98,
            payment_method='stripe',
            stripe_session_id='dev_test_session',
        )
        OrderItem.objects.create(order=order, product=self.product, quantity=2, price=99.99)

        response = self.client.get(reverse('payment_status'), {'session_id': 'dev_test_session'})

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertTrue(order.is_paid)
        self.assertEqual(order.order_status, 'processing')
        self.assertEqual(self.product.stock, 1)

        response = self.client.get(reverse('payment_status'), {'session_id': 'dev_test_session'})
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 1)

    def test_paid_transition_queues_confirmation_only_after_commit(self):
        order = Order.objects.create(
            user=self.user,
            full_name='Test Buyer',
            address='123 Main St',
            total_price=99.99,
        )

        with patch('store.tasks.send_order_confirmation_email.delay') as delay:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                order.is_paid = True
                order.save(update_fields=['is_paid'])
                delay.assert_not_called()

            self.assertEqual(len(callbacks), 1)
            callbacks[0]()
            delay.assert_called_once_with(order.pk)

    def test_rolled_back_paid_transition_does_not_queue_confirmation(self):
        with patch('store.tasks.send_order_confirmation_email.delay') as delay:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with self.assertRaisesRegex(RuntimeError, 'rollback'):
                    with transaction.atomic():
                        order = Order.objects.create(
                            user=self.user,
                            full_name='Test Buyer',
                            address='123 Main St',
                            total_price=99.99,
                        )
                        order.is_paid = True
                        order.save(update_fields=['is_paid'])
                        raise RuntimeError('rollback')

            self.assertEqual(callbacks, [])
            delay.assert_not_called()

    def test_unchanged_order_status_does_not_queue_duplicate_notification(self):
        order = Order.objects.create(
            user=self.user,
            full_name='Test Buyer',
            address='123 Main St',
            total_price=99.99,
        )

        with patch('store.tasks.send_order_status_notification.delay') as delay:
            with self.captureOnCommitCallbacks(execute=True):
                order.save(update_fields=['order_status'])
            delay.assert_not_called()

    def test_confirmation_task_sends_mail_only_for_paid_order(self):
        order = Order.objects.create(
            user=self.user,
            full_name='Test Buyer',
            address='123 Main St',
            total_price=99.99,
            is_paid=True,
        )

        result = send_order_confirmation_email.apply(args=[order.pk])

        self.assertTrue(result.get())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        self.assertIn(order.order_id, mail.outbox[0].subject)

    def test_temporary_email_failure_is_retried(self):
        order = Order.objects.create(
            user=self.user,
            full_name='Test Buyer',
            address='123 Main St',
            total_price=99.99,
            is_paid=True,
        )
        retry_error = RuntimeError('retry requested')

        with patch('store.tasks.send_mail', side_effect=OSError('SMTP unavailable')):
            with patch.object(
                send_order_confirmation_email,
                'retry',
                side_effect=retry_error,
            ) as retry:
                with self.assertRaisesRegex(RuntimeError, 'retry requested'):
                    send_order_confirmation_email.run(order.pk)

        retry.assert_called_once()
        self.assertIsInstance(retry.call_args.kwargs['exc'], OSError)
        self.assertEqual(retry.call_args.kwargs['countdown'], 60)

    def test_status_task_reports_specific_transition(self):
        order = Order.objects.create(
            user=self.user,
            full_name='Test Buyer',
            address='123 Main St',
            total_price=99.99,
        )

        result = send_order_status_notification.apply(
            args=[order.pk, 'processing', 'shipped'],
        )

        self.assertTrue(result.get())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('processing to shipped', mail.outbox[0].body)
