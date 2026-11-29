from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import AllocatedAmountCategory, AllocatedAmountTransaction


@override_settings(SECURE_SSL_REDIRECT=False)
class AllocatedAmountsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='allocated-admin', password='test-password', email='admin@example.com',
        )
        self.client.force_login(self.user)
        self.category = AllocatedAmountCategory.objects.create(
            name='تطوير الملاعب', notes='مبلغ مخصص للتطوير',
        )

    def test_settings_category_card_and_list(self):
        settings_page = self.client.get(reverse('settings_home'))
        self.assertContains(settings_page, 'فئات المبالغ المخصصة')
        self.assertContains(settings_page, reverse('allocated_amount_category_list'))
        category_page = self.client.get(reverse('allocated_amount_category_list'))
        self.assertContains(category_page, 'إضافة فئة')
        self.assertContains(category_page, self.category.name)

    def test_supply_and_disbursement_registers_are_separate_from_income(self):
        supply_url = reverse('allocated_amount_transaction_create', args=['supply'])
        supply_form = self.client.get(supply_url)
        self.assertContains(supply_form, 'مصدر الدخل')
        self.assertContains(supply_form, 'الأكاديميات الرياضية')
        self.assertContains(supply_form, 'الحجز اليومي')
        self.assertContains(supply_form, 'دخل الكافيتريا')
        self.assertContains(supply_form, 'Egyptian English Sports Services')
        response = self.client.post(supply_url, {
            'income_source': 'sports_academies',
            'category': self.category.pk,
            'amount': 5000,
            'transaction_date': '2026-11-20',
            'statement': 'دفعة تطوير أولى',
        })
        self.assertEqual(response.status_code, 302)
        disbursement_url = reverse('allocated_amount_transaction_create', args=['disbursement'])
        disbursement_form = self.client.get(disbursement_url)
        self.assertNotContains(disbursement_form, 'name="income_source"')
        response = self.client.post(disbursement_url, {
            'category': self.category.pk,
            'amount': 1200,
            'transaction_date': '2026-11-21',
            'statement': 'شراء خامات تطوير',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AllocatedAmountTransaction.objects.count(), 2)
        supply_transaction = AllocatedAmountTransaction.objects.get(transaction_type='supply')
        self.assertEqual(supply_transaction.income_source, 'sports_academies')

        supply_register = self.client.get(reverse('allocated_amount_register'), {
            'tab': 'supply', 'year': 2026, 'month': 11, 'branch_id': 'all',
        })
        self.assertContains(supply_register, 'سجل توريد المبالغ المخصصة')
        self.assertContains(supply_register, 'دفعة تطوير أولى')
        self.assertContains(supply_register, 'الأكاديميات الرياضية')
        self.assertNotContains(supply_register, 'شراء خامات تطوير')
        self.assertEqual(supply_register.context['register_total'], 5000)

        disbursement_register = self.client.get(reverse('allocated_amount_register'), {
            'tab': 'disbursement', 'year': 2026, 'month': 11, 'branch_id': 'all',
        })
        self.assertContains(disbursement_register, 'سجل صرف المبالغ المخصصة')
        self.assertContains(disbursement_register, 'شراء خامات تطوير')
        self.assertNotContains(disbursement_register, 'دفعة تطوير أولى')
        self.assertEqual(disbursement_register.context['register_total'], 1200)

        accounts_page = self.client.get(reverse('accounts_home'), {
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(accounts_page, 'المبالغ المخصصة')
        self.assertNotContains(accounts_page, 'تقرير مبالغ التأمين')
        self.assertEqual(accounts_page.context['summary']['gross_income'], 0)

