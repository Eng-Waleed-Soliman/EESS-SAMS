from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import (
    Branch,
    CafeteriaCategory,
    CafeteriaHospitality,
    CafeteriaHospitalityItem,
    CafeteriaHospitalityPayment,
    CafeteriaItem,
    CafeteriaSale,
    Shareholder,
)


class CafeteriaHospitalityPaymentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='hospitality-payment-admin',
            email='hospitality@example.com',
            password='test-password',
        )
        self.client.force_login(self.user)
        self.branch = Branch.objects.create(name='Hospitality Branch', short_name='HB')
        session = self.client.session
        session['active_branch_id'] = self.branch.pk
        session.save()
        category = CafeteriaCategory.objects.create(code=9810, name='Hospitality Category')
        self.item = CafeteriaItem.objects.create(
            branch=self.branch,
            category=category,
            code=9810,
            name='Hospitality Item',
            opening_quantity=20,
            purchase_price=10,
            sale_price=25,
        )
        self.member = Shareholder.objects.create(name='عضو ضيافة', job_title='عضو مجلس الإدارة')
        movement = CafeteriaHospitality.objects.create(
            board_member=self.member,
            employee_name='موظف مستلم',
            hospitality_date=date.today(),
            created_by=self.user,
        )
        CafeteriaHospitalityItem.objects.create(
            hospitality=movement,
            item=self.item,
            item_code=self.item.code,
            item_name=self.item.name,
            quantity=4,
            unit_price=25,
        )

    def test_hospitality_link_and_grouped_person_table_are_visible(self):
        sales_page = self.client.get(reverse('cafe_sale_list'), secure=True)
        self.assertContains(sales_page, reverse('cafe_hospitality_list'))
        self.assertContains(sales_page, '>الضيافة</a>', html=False)

        page = self.client.get(reverse('cafe_hospitality_list'), secure=True)
        self.assertContains(page, self.member.name)
        self.assertContains(page, 'موظف مستلم')
        self.assertContains(page, 'توريد مبلغ ضيافة')
        self.assertContains(page, 'المتبقي')
        self.assertEqual(page.context['hospitality_groups'][0]['outstanding'], 100)

    def test_payment_reduces_balance_and_creates_sale_without_stock_change(self):
        stock_before = self.item.stock_quantity
        response = self.client.post(reverse('cafe_hospitality_list'), {
            'board_member': self.member.pk,
            'amount': 40,
            'payment_date': '',
        }, secure=True)
        self.assertRedirects(
            response,
            reverse('cafe_hospitality_list'),
            fetch_redirect_response=False,
        )

        payment = CafeteriaHospitalityPayment.objects.get()
        self.assertEqual(payment.amount, 40)
        self.assertEqual(payment.payment_date, date.today())
        self.assertEqual(payment.created_by, self.user)
        self.assertEqual(payment.sale.sale_date, date.today())
        self.assertEqual(payment.sale.quantity, 0)
        self.assertEqual(payment.sale.total_amount, 40)
        self.assertEqual(payment.sale.estimated_profit, 40)
        self.assertEqual(self.item.stock_quantity, stock_before)

        page = self.client.get(reverse('cafe_hospitality_list'), secure=True)
        self.assertEqual(page.context['hospitality_groups'][0]['supplied_total'], 40)
        self.assertEqual(page.context['hospitality_groups'][0]['outstanding'], 60)

        sales_page = self.client.get(reverse('cafe_sale_list'), secure=True)
        self.assertEqual(sales_page.context['today_total'], 40)
        self.assertContains(sales_page, 'توريد مبلغ ضيافة')

        cafeteria_report = self.client.get(reverse('reports_home'), {
            'report_type': 'cafeteria',
            'month': date.today().strftime('%Y-%m'),
        }, secure=True)
        self.assertEqual(cafeteria_report.context['cafeteria_sales_total'], 40)
        item_row = next(
            row for row in cafeteria_report.context['cafeteria_rows']
            if row['item'].pk == self.item.pk
        )
        self.assertEqual(item_row['sold'], 0)
        self.assertEqual(item_row['revenue'], 0)

    def test_payment_cannot_exceed_outstanding_hospitality(self):
        response = self.client.post(reverse('cafe_hospitality_list'), {
            'board_member': self.member.pk,
            'amount': 101,
            'payment_date': date.today().isoformat(),
        }, follow=True, secure=True)

        self.assertFalse(CafeteriaHospitalityPayment.objects.exists())
        self.assertFalse(CafeteriaSale.objects.exists())
        self.assertContains(response, 'المبلغ المورد أكبر من الرصيد المستحق')

