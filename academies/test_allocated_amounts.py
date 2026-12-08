from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Academy, AllocatedAmountCategory, AllocatedAmountTransaction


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
        self.academy = Academy.objects.create(
            name='أكاديمية الاختبار', sport_activity='كرة قدم', company_name='شركة الاختبار',
            manager_name='مدير الاختبار', manager_phone='01000000000',
            operation_place='الملعب الرئيسي', contract_start_date=date.today(),
            contract_end_date=date.today() + timedelta(days=365),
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
        self.assertContains(supply_form, self.academy.name)
        self.assertContains(supply_form, 'تصدير PDF')
        self.assertContains(supply_form, 'Egyptian English Sports Services')
        response = self.client.post(supply_url, {
            'income_source': 'sports_academies',
            'academy': self.academy.pk,
            'category': self.category.pk,
            'amount': 5000,
            'transaction_date': '2026-11-20',
            'statement': 'دفعة تطوير أولى',
        })
        self.assertEqual(response.status_code, 302)
        disbursement_url = reverse('allocated_amount_transaction_create', args=['disbursement'])
        disbursement_form = self.client.get(disbursement_url)
        self.assertNotIn('income_source', disbursement_form.context['form'].fields)
        self.assertContains(disbursement_form, 'تصدير PDF')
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
        self.assertEqual(supply_transaction.academy, self.academy)

        supply_register = self.client.get(reverse('allocated_amount_register'), {
            'tab': 'supply', 'year': 2026, 'month': 11, 'branch_id': 'all',
        })
        self.assertContains(supply_register, 'سجل توريد المبالغ المخصصة')
        self.assertContains(supply_register, 'دفعة تطوير أولى')
        self.assertContains(supply_register, self.academy.name)
        self.assertNotContains(supply_register, 'شراء خامات تطوير')
        self.assertEqual(supply_register.context['register_total'], 5000)
        self.assertEqual(supply_register.context['supply_total'], 5000)
        self.assertEqual(supply_register.context['disbursement_total'], 1200)

        disbursement_register = self.client.get(reverse('allocated_amount_register'), {
            'tab': 'disbursement', 'year': 2026, 'month': 11, 'branch_id': 'all',
        })
        self.assertContains(disbursement_register, 'سجل صرف المبالغ المخصصة')
        self.assertContains(disbursement_register, 'شراء خامات تطوير')
        self.assertNotContains(disbursement_register, 'دفعة تطوير أولى')
        self.assertEqual(disbursement_register.context['register_total'], 1200)
        self.assertEqual(disbursement_register.context['supply_total'], 5000)
        self.assertEqual(disbursement_register.context['disbursement_total'], 1200)

        accounts_page = self.client.get(reverse('accounts_home'), {
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(accounts_page, 'المبالغ المخصصة')
        self.assertNotContains(accounts_page, 'تقرير مبالغ التأمين')
        self.assertEqual(accounts_page.context['summary']['gross_income'], 0)

    def test_supply_register_supports_print_edit_and_delete(self):
        transaction = AllocatedAmountTransaction.objects.create(
            transaction_type=AllocatedAmountTransaction.TYPE_SUPPLY,
            income_source='sports_academies',
            academy=self.academy,
            category=self.category,
            amount=7800,
            transaction_date=date(2026, 8, 18),
            statement='توريد قابل للتعديل',
            created_by=self.user,
        )
        register = self.client.get(reverse('allocated_amount_register'), {
            'tab': 'supply', 'year': 2026, 'month': 8, 'branch_id': 'all',
        })
        self.assertContains(register, '>طباعة</button>', html=False)
        self.assertContains(register, reverse('allocated_amount_transaction_update', args=[transaction.pk]))
        self.assertContains(register, reverse('allocated_amount_transaction_delete', args=[transaction.pk]))
        self.assertContains(register, '>تعديل</a>', html=False)
        self.assertContains(register, '>حذف</a>', html=False)

        edit_url = reverse('allocated_amount_transaction_update', args=[transaction.pk])
        edit_page = self.client.get(edit_url, {'branch_id': 'all'})
        self.assertContains(edit_page, 'تعديل توريد مبلغ مخصص')
        response = self.client.post(f'{edit_url}?branch_id=all', {
            'income_source': 'sports_academies',
            'academy': self.academy.pk,
            'category': self.category.pk,
            'amount': 9000,
            'transaction_date': '2026-08-19',
            'statement': 'تم تعديل التوريد',
        })
        self.assertEqual(response.status_code, 302)
        transaction.refresh_from_db()
        self.assertEqual(transaction.amount, 9000)
        self.assertEqual(transaction.statement, 'تم تعديل التوريد')
        self.assertEqual(transaction.created_by, self.user)
        self.assertEqual(transaction.transaction_type, AllocatedAmountTransaction.TYPE_SUPPLY)

        delete_url = reverse('allocated_amount_transaction_delete', args=[transaction.pk])
        delete_page = self.client.get(delete_url, {'branch_id': 'all'})
        self.assertContains(delete_page, 'حذف توريد مبلغ مخصص')
        response = self.client.post(f'{delete_url}?branch_id=all')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AllocatedAmountTransaction.objects.filter(pk=transaction.pk).exists())

