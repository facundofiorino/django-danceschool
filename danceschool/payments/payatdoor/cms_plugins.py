from cms.plugin_base import CMSPluginBase
from cms.plugin_pool import plugin_pool
from cms.models.pluginmodel import CMSPlugin
from django.utils.translation import gettext_lazy as _
from django.conf import settings

from danceschool.core.constants import getConstant

from .models import PayAtDoorFormModel
from .forms import WillPayAtDoorForm, DoorPaymentForm
from .constants import ATTHEDOOR_PAYMENTMETHOD_CHOICES


class WillPayAtDoorFormPlugin(CMSPluginBase):
    model = PayAtDoorFormModel
    name = _('Agreement to pay at-the-door')
    module = _('Payments')
    cache = False
    render_template = 'cms/forms/plugin_crispy_form.html'

    def render(self, context, instance, placeholder):
        ''' Add the cart-specific context to this form '''
        context = super().render(context, instance, placeholder)

        context.update({
            'business_name': getConstant('contact__businessName'),
            'currencyCode': getConstant('general__currencyCode'),
            'form': self.get_cart_form(context, instance, placeholder),
        })

        return context

    def get_cart_form(self, context, instance, *args, **kwargs):
        invoice = getattr(context.get('invoice', None), 'id', None)
        user = getattr(context.get('user', None), 'id', None)

        return WillPayAtDoorForm(
            user=user, invoice=invoice, instance=instance.id
        )


class PayAtDoorFormPlugin(CMSPluginBase):
    model = CMSPlugin
    name = _('At-the-door payment form')
    module = _('Payments')
    cache = False
    render_template = 'payatdoor/checkout.html'

    def render(self, context, instance, placeholder):
        ''' Add the cart-specific context to this form '''
        context = super().render(context, instance, placeholder)

        methodChoices = [str(x[0]) for x in ATTHEDOOR_PAYMENTMETHOD_CHOICES]

        reg_data = getattr(context.get('registration', None), 'data', {})
        paymentMethod = reg_data.get('paymentMethod', None)
        autoSubmit = reg_data.get('autoSubmit', False)

        # Only permit auto-submit for specific valid payment methods (e.g. Cash)
        if paymentMethod in methodChoices and autoSubmit:
            context.update({
                'paymentMethod': paymentMethod,
                'autoSubmit': autoSubmit,
            })

        # Square POS deep-link context. When the Square app is installed AND
        # the user has handle_pos_payments permission AND SQUARE_APPLICATION_ID
        # is set, the door checkout template will redirect to the Square POS
        # app when the paymentMethod dropdown is changed to "Credit Card".
        from django.conf import settings as django_settings
        from django.apps import apps
        square_installed = apps.is_installed('danceschool.payments.square')
        user = context['request'].user if 'request' in context else None
        has_pos_perm = bool(
            user and user.is_authenticated and
            user.has_perm('square.handle_pos_payments')
        )
        square_app_id = getattr(django_settings, 'SQUARE_APPLICATION_ID', '')
        if square_installed and has_pos_perm and square_app_id:
            from django.urls import reverse
            context.update({
                'squareApplicationId': square_app_id,
                'squareReturnUrl': context['request'].build_absolute_uri(
                    reverse('processSquarePointOfSale')
                ),
                'squarePosEnabled': True,
            })
        else:
            context['squarePosEnabled'] = False

        context.update({
            'business_name': getConstant('contact__businessName'),
            'currencyCode': getConstant('general__currencyCode'),
            'form': self.get_cart_form(context, instance, placeholder),
        })

        return context

    def get_cart_form(self, context, instance, *args, **kwargs):
        invoice_obj = context.get('invoice', None)
        invoice = str(getattr(invoice_obj, 'id', ''))
        user = getattr(context.get('user', None), 'id', '')
        initialAmount = getattr(invoice_obj, 'outstandingBalance', 0)
        payerEmail = getattr(invoice_obj, 'email', '') or ''

        return DoorPaymentForm(
            user=user, invoice=invoice,
            initialAmount=round(initialAmount, 2),
            payerEmail=payerEmail,
        )


plugin_pool.register_plugin(WillPayAtDoorFormPlugin)
plugin_pool.register_plugin(PayAtDoorFormPlugin)
