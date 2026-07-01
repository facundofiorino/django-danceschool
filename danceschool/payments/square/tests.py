"""
Smoke tests for the Square Point-of-Sale callback flow.

The at-the-door checkout deep-links into the Square POS mobile app via the
``squareApplicationId`` / ``squareReturnUrl`` context populated by
``PayAtDoorFormPlugin``. After the staff swipes a card, Square redirects to
``processSquarePointOfSale`` (this view) with either:

  * iOS:     ``?data={"status":"ok","transaction_id":...,"state":<base64 metadata>}``
  * Android: ``?com.squareup.pos.SERVER_TRANSACTION_ID=...&com.squareup.pos.REQUEST_METADATA=<base64>``

These tests stub the Square API client (``ProcessPointOfSalePaymentView.getPayment``)
and assert that the view records the payment and finalises the invoice.
"""

import json
from base64 import b64encode
from unittest.mock import patch

from django.urls import reverse

from danceschool.core.models import Invoice
from danceschool.core.tests.defaults import DefaultSchoolTestCase
from danceschool.payments.square.models import SquarePaymentRecord


def _encode_metadata(metadata):
    return b64encode(json.dumps(metadata).encode()).decode()


class SquarePOSCallbackTest(DefaultSchoolTestCase):
    """
    Verify the Square POS callback path: GET → SquarePaymentRecord created,
    Invoice marked paid, success redirect served.
    """

    def setUp(self):
        super().setUp() if hasattr(super(), 'setUp') else None
        self.invoice = Invoice.create_from_item(
            15.0, 'Test door social',
            status=Invoice.PaymentStatus.preliminary,
        )
        self.fake_payment = {
            'id': 'PAY_ABC123',
            'order_id': 'ORDER_ABC123',
            'location_id': 'LOC_TEST',
            'amount_money': {'amount': 1500, 'currency': 'USD'},
            'refunded_money': {'amount': 0, 'currency': 'USD'},
        }
        self.metadata = {
            'invoice': str(self.invoice.id),
            'sourceUrl': '/registration/summary/',
            'customerEmail': 'walkin@test.com',
        }

    def _ios_callback_url(self, status='ok', transaction_id='SRV_TX_1', error_code=None):
        data = {
            'status': status,
            'transaction_id': transaction_id,
            'state': _encode_metadata(self.metadata),
        }
        if error_code:
            data['error_code'] = error_code
        return reverse('processSquarePointOfSale') + '?data=' + json.dumps(data)

    def _android_callback_url(self, server_tx='SRV_TX_2', error_code=None):
        from urllib.parse import urlencode
        params = {
            'com.squareup.pos.SERVER_TRANSACTION_ID': server_tx,
            'com.squareup.pos.REQUEST_METADATA': _encode_metadata(self.metadata),
        }
        if error_code:
            params['com.squareup.pos.ERROR_CODE'] = error_code
            params['com.squareup.pos.ERROR_DESCRIPTION'] = 'simulated'
        return reverse('processSquarePointOfSale') + '?' + urlencode(params)

    @patch(
        'danceschool.payments.square.views.ProcessPointOfSalePaymentView.getPayment'
    )
    def test_ios_callback_records_payment_and_marks_invoice_paid(self, mock_get):
        mock_get.return_value = self.fake_payment

        response = self.client.get(self._ios_callback_url())

        self.assertEqual(response.status_code, 302)
        record = SquarePaymentRecord.objects.filter(paymentId='PAY_ABC123').first()
        self.assertIsNotNone(record, 'SquarePaymentRecord should be created')
        self.assertEqual(record.orderId, 'ORDER_ABC123')
        self.assertEqual(record.invoice, self.invoice)

        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.PaymentStatus.paid)
        self.assertEqual(self.invoice.outstandingBalance, 0)

    @patch(
        'danceschool.payments.square.views.ProcessPointOfSalePaymentView.getPayment'
    )
    def test_android_callback_records_payment_and_marks_invoice_paid(self, mock_get):
        mock_get.return_value = self.fake_payment

        response = self.client.get(self._android_callback_url())

        self.assertEqual(response.status_code, 302)
        record = SquarePaymentRecord.objects.filter(paymentId='PAY_ABC123').first()
        self.assertIsNotNone(record, 'SquarePaymentRecord should be created')
        self.assertEqual(record.invoice, self.invoice)

        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.PaymentStatus.paid)

    @patch(
        'danceschool.payments.square.views.ProcessPointOfSalePaymentView.getPayment'
    )
    def test_error_code_in_callback_redirects_without_creating_record(self, mock_get):
        """
        If Square returns an error_code (e.g. customer canceled, card declined),
        the view must NOT create a SquarePaymentRecord and must NOT mark the
        invoice paid — it just bounces back to ``sourceUrl`` with a message.
        """
        response = self.client.get(self._ios_callback_url(
            status='error', error_code='PAYMENT_CANCELED',
        ))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/registration/summary/')
        self.assertFalse(
            SquarePaymentRecord.objects.filter(invoice=self.invoice).exists(),
            'No SquarePaymentRecord should be created on error',
        )
        self.invoice.refresh_from_db()
        self.assertEqual(self.invoice.status, Invoice.PaymentStatus.preliminary)
        # getPayment must never have been called on the error path.
        mock_get.assert_not_called()
