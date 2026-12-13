from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import CafeteriaCategory, CafeteriaItem


@override_settings(SECURE_SSL_REDIRECT=False)
class CafeteriaReceiptTests(TestCase):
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

    def test_sales_menu_links_to_receipt_screen(self):
        response = self.client.get(reverse('cafe_sale_list'))
        self.assertContains(response, reverse('cafe_receipt_print'))
        self.assertContains(response, '>طباعة ريسيت</a>', html=False)

    def test_receipt_uses_selected_item_price_without_creating_sale(self):
        response = self.client.post(reverse('cafe_receipt_print'), {
            'item': self.item.pk,
            'price': 35,
            'quantity': 2,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'قهوة تركي')
        self.assertContains(response, 'ريسيت كافيتريا')
        self.assertContains(response, 'TIME')
        self.assertContains(response, '70 جنيه')
        self.assertContains(response, 'طباعة الريسيت')
        self.assertEqual(self.item.sales.count(), 0)

    def test_hidden_category_item_cannot_be_printed(self):
        self.category.show_in_sales = False
        self.category.save(update_fields=['show_in_sales'])
        response = self.client.post(reverse('cafe_receipt_print'), {
            'item': self.item.pk,
            'price': 30,
            'quantity': 1,
        })
        self.assertContains(response, 'اختر صنفًا صحيحًا')
        self.assertFalse(response.context['show_receipt'])
