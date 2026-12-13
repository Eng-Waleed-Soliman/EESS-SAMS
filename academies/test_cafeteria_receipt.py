import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import CafeteriaCategory, CafeteriaItem


@override_settings(SECURE_SSL_REDIRECT=False)
class CafeteriaInvoiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='receipt-user', password='password')
        self.client.force_login(self.user)
        self.category = CafeteriaCategory.objects.create(code=980, name='مشروبات ساخنة')
        self.item = CafeteriaItem.objects.create(
            category=self.category,
            code=980,
            name='قهوة تركي',
            opening_quantity=10,
            purchase_price=15,
            sale_price=30,
        )

    def test_sales_order_has_invoice_button(self):
        response = self.client.get(reverse('cafe_sale_list'))
        self.assertContains(response, reverse('cafe_order_invoice'))
        self.assertContains(response, '>طباعة فاتورة</button>', html=False)
        self.assertNotContains(response, 'طباعة ريسيت')

    def test_invoice_uses_current_order_without_creating_sale(self):
        second_item = CafeteriaItem.objects.create(
            category=self.category, code=981, name='شاي', opening_quantity=10,
            purchase_price=10, sale_price=20,
        )
        response = self.client.post(reverse('cafe_order_invoice'), {
            'order_items': json.dumps([
                {'item_id': self.item.pk, 'quantity': 2, 'unit_price': 35},
                {'item_id': second_item.pk, 'quantity': 1, 'unit_price': 20},
            ]),
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'قهوة تركي')
        self.assertContains(response, 'شاي')
        self.assertContains(response, 'فاتورة بيع أصناف')
        self.assertContains(response, 'إجمالي الفاتورة')
        self.assertContains(response, '90 جنيه')
        self.assertContains(response, 'class="invoice-cafe-meta"')
        self.assertNotContains(response, 'class="invoice-meta-line"')
        self.assertNotContains(response, 'توقيع المستلم')
        self.assertContains(response, 'توقيع مسئول الكافيتريا')
        self.assertContains(response, 'الشركة المصرية الإنجليزية')
        self.assertContains(response, 'للخدمات الرياضية')
        self.assertEqual(self.item.sales.count(), 0)
        self.assertEqual(second_item.sales.count(), 0)

    def test_hidden_category_item_cannot_be_invoiced(self):
        self.category.show_in_sales = False
        self.category.save(update_fields=['show_in_sales'])
        response = self.client.post(reverse('cafe_order_invoice'), {
            'order_items': json.dumps([
                {'item_id': self.item.pk, 'quantity': 1, 'unit_price': 30},
            ]),
        })
        self.assertRedirects(response, reverse('cafe_sale_list'))

    def test_checkout_still_records_sale_and_deducts_stock(self):
        response = self.client.post(reverse('cafe_sale_list'), {
            'checkout_action': 'sale',
            'order_items': json.dumps([
                {'item_id': self.item.pk, 'quantity': 2},
            ]),
        })
        self.assertRedirects(response, reverse('cafe_sale_list'))
        sale = self.item.sales.get()
        self.assertEqual(sale.quantity, 2)
        self.assertEqual(self.item.stock_quantity, 8)
