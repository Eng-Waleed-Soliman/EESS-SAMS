import json
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    Academy,
    ExpenseCategory,
    FinancialVoucher,
    FinancialVoucherAcademyAllocation,
    FinancialVoucherExpenseAllocation,
    FinancialVoucherIncomeAllocation,
    UserPermission,
)


@override_settings(SECURE_SSL_REDIRECT=False)
class TreasuryRegisterTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='treasury-user', password='test-password')
        UserPermission.objects.create(user=self.user, can_accounts=True)
        self.client.force_login(self.user)
        self.academy = Academy.objects.create(
            name='أكاديمية أبطال', sport_activity='كرة قدم', company_name='EESS',
            manager_name='مدير الأكاديمية', manager_phone='01000000000',
            operation_place='الملعب', contract_start_date=date(2026, 1, 1),
            contract_end_date=date(2026, 12, 31),
        )
        self.expense_category = ExpenseCategory.objects.create(name='صيانة الملاعب')
        self.supply = FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY, amount=2500,
            income_source=FinancialVoucher.SOURCE_SPORTS_ACADEMIES,
            statement='توريد أكاديمية', voucher_date=date(2026, 11, 10),
            signature_title='مدير النشاط الرياضي', created_by=self.user,
        )
        FinancialVoucherAcademyAllocation.objects.create(
            voucher=self.supply, academy=self.academy, amount=2500,
        )
        FinancialVoucherIncomeAllocation.objects.create(
            voucher=self.supply,
            source=FinancialVoucher.SOURCE_SPORTS_ACADEMIES,
            amount=2500,
        )
        self.disbursement = FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_DISBURSEMENT, amount=700,
            expense_category=self.expense_category,
            statement='صيانة الملعب', voucher_date=date(2026, 11, 12),
            signature_title='مدير النشاط الرياضي', created_by=self.user,
        )

    def test_accounts_filter_is_automatic_and_links_to_treasury(self):
        response = self.client.get(reverse('accounts_home'), {'month': '2026-11', 'branch_id': 'all'})
        self.assertContains(response, 'onchange="this.form.submit()"', count=2)
        self.assertContains(response, '>الخزينة</a>', html=False)
        self.assertNotContains(response, '>عرض</button>', html=False)

    def test_supply_and_disbursement_tabs_and_review_flow(self):
        daily_voucher = FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY, amount=600,
            income_source=FinancialVoucher.SOURCE_DAILY_BOOKING,
            statement='', voucher_date=date(2026, 11, 11),
            signature_title='مدير النشاط الرياضي', created_by=self.user,
        )
        FinancialVoucherIncomeAllocation.objects.create(
            voucher=daily_voucher,
            source=FinancialVoucher.SOURCE_DAILY_BOOKING,
            amount=600,
            daily_booking_date_from=date(2026, 11, 1),
            daily_booking_date_to=date(2026, 11, 10),
        )
        cafeteria_voucher = FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY, amount=300,
            income_source=FinancialVoucher.SOURCE_CAFETERIA,
            statement='مبيعات الوردية المسائية', voucher_date=date(2026, 11, 11),
            signature_title='مدير النشاط الرياضي', created_by=self.user,
        )
        FinancialVoucherIncomeAllocation.objects.create(
            voucher=cafeteria_voucher,
            source=FinancialVoucher.SOURCE_CAFETERIA,
            amount=300,
        )
        FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY, amount=400,
            income_source=FinancialVoucher.SOURCE_SPORTS_ACADEMIES,
            statement='قيمة إيجار أكاديمية أبطال عن الشهر',
            voucher_date=date(2026, 11, 9),
            signature_title='مدير النشاط الرياضي', created_by=self.user,
        )
        treasury_url = reverse('treasury_register')
        response = self.client.get(treasury_url, {
            'tab': 'supply', 'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(response, 'أكاديمية أبطال')
        self.assertContains(response, '2500')
        self.assertNotContains(response, 'صيانة الملعب')
        self.assertContains(response, 'سجل أوامر التوريد')
        self.assertContains(response, 'سجل أوامر الصرف')
        self.assertContains(response, reverse('treasury_monthly_report'))
        self.assertContains(response, '>تقارير</a>', html=False)
        self.assertContains(response, '<button type="button" onclick="printTreasuryRegister()">تصدير PDF</button>', html=True)
        self.assertContains(response, 'treasury-menu-back')
        self.assertContains(response, 'printTreasuryRegister()')
        self.assertContains(response, 'اسم الأكاديمية / الحجز اليومي / دخل الكافيتريا')
        self.assertContains(response, 'نوع المبلغ: إيجار شهري')
        self.assertContains(response, 'الحجز اليومي')
        self.assertContains(response, 'فترة الحجز اليومي من 01/11/2026 إلى 10/11/2026')
        self.assertContains(response, 'دخل الكافيتريا')
        self.assertContains(response, 'توريد إيراد الكافيتريا')
        self.assertNotContains(response, 'مبيعات الوردية المسائية')
        self.assertNotContains(response, 'treasury-tabs')
        for heading in ['التاريخ', 'البيان', 'المبلغ المالي']:
            self.assertContains(response, heading)

        review_response = self.client.post(reverse('treasury_review', args=[self.supply.pk]), {
            'tab': 'supply', 'month': '2026-11', 'branch_id': 'all',
        })
        self.assertRedirects(
            review_response,
            treasury_url + '?tab=supply&month=2026-11&branch_id=all',
        )
        self.supply.refresh_from_db()
        self.assertIsNotNone(self.supply.reviewed_at)
        self.assertEqual(self.supply.reviewed_by, self.user)

        reviewed = self.client.get(treasury_url, {
            'tab': 'supply', 'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(reviewed, 'تمت المراجعة')
        self.assertContains(reviewed, 'تصدير PDF')

        expenses = self.client.get(treasury_url, {
            'tab': 'disbursement', 'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(expenses, 'صيانة الملعب')
        self.assertContains(expenses, 'صيانة الملاعب')
        self.assertContains(expenses, '700')
        self.assertNotContains(expenses, 'أكاديمية أبطال')

    def test_treasury_reports_support_month_year_and_custom_periods(self):
        report = self.client.get(reverse('treasury_monthly_report'), {
            'report_type': 'supply', 'period_mode': 'month',
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertEqual(report.status_code, 200)
        self.assertContains(report, 'تقارير الخزينة')
        self.assertContains(report, 'المبالغ الموردة')
        self.assertContains(report, 'المبالغ المصروفة')
        self.assertContains(report, 'شهر ميلادي')
        self.assertContains(report, 'سنة ميلادية')
        self.assertContains(report, 'فترة محددة')
        self.assertContains(report, '10/11/2026')
        self.assertContains(report, 'توريد أكاديمية')
        self.assertContains(report, 'من أوامر التوريد فقط')
        self.assertEqual(report.context['supply_total'], 2500)
        self.assertEqual(report.context['disbursement_total'], 700)

        annual_expenses = self.client.get(reverse('treasury_monthly_report'), {
            'report_type': 'disbursement', 'period_mode': 'year',
            'year': '2026', 'branch_id': 'all',
        })
        self.assertContains(annual_expenses, 'تقرير المبالغ المصروفة')
        self.assertContains(annual_expenses, 'صيانة الملعب')
        self.assertContains(annual_expenses, '12/11/2026')

        treasury = self.client.get(reverse('treasury_monthly_report'), {
            'report_type': 'treasury', 'period_mode': 'custom',
            'date_from': '2026-11-10', 'date_to': '2026-11-12',
            'branch_id': 'all',
        })
        self.assertContains(treasury, 'تقرير الخزينة')
        self.assertContains(treasury, 'إجمالي المبالغ الموردة')
        self.assertContains(treasury, 'إجمالي المبالغ المصروفة')
        self.assertContains(treasury, 'الفرق')
        self.assertEqual(treasury.context['treasury_balance'], 1800)

        self.supply.academy_allocations.update(amount=2400)
        order_based = self.client.get(reverse('treasury_monthly_report'), {
            'report_type': 'treasury', 'period_mode': 'month',
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertEqual(order_based.context['supply_total'], 2500)
        self.assertEqual(order_based.context['disbursement_total'], 700)
        self.assertEqual(order_based.context['treasury_balance'], 1800)

    def test_disbursement_form_requires_and_saves_registered_expense_category(self):
        create_url = reverse('financial_voucher_create', args=[FinancialVoucher.TYPE_DISBURSEMENT])
        form_page = self.client.get(create_url)
        self.assertEqual(form_page.status_code, 200)
        self.assertContains(form_page, 'بند الصرف')
        self.assertContains(form_page, self.expense_category.name)

        response = self.client.post(create_url, {
            'expense_category': self.expense_category.pk,
            'amount': 900,
            'statement': 'إصلاح بوابة الملعب',
            'voucher_date': '2026-11-20',
            'submit_action': 'save',
        })
        self.assertEqual(response.status_code, 302)
        created = FinancialVoucher.objects.get(statement='إصلاح بوابة الملعب')
        self.assertEqual(created.expense_category, self.expense_category)

    def test_vouchers_support_multiple_expense_items_and_cafeteria_periods(self):
        purchase_category = ExpenseCategory.objects.create(name='مشتروات أصناف الكافيتريا')
        transport_category = ExpenseCategory.objects.create(name='انتقالات')
        disbursement_url = reverse('financial_voucher_create', args=[FinancialVoucher.TYPE_DISBURSEMENT])
        form_page = self.client.get(disbursement_url)
        self.assertContains(form_page, 'إضافة بند صرف')
        self.assertContains(form_page, 'id="expenseAllocationRows"')

        response = self.client.post(disbursement_url, {
            'expense_allocations': json.dumps([
                {
                    'category_id': purchase_category.pk,
                    'amount': 3200,
                    'date_from': '2026-11-01',
                    'date_to': '2026-11-15',
                },
                {
                    'category_id': transport_category.pk,
                    'amount': 800,
                    'date_from': '',
                    'date_to': '',
                },
            ]),
            'amount': 0,
            'statement': '',
            'voucher_date': '2026-11-20',
            'submit_action': 'save',
        })
        self.assertEqual(response.status_code, 302)
        voucher = FinancialVoucher.objects.filter(
            voucher_type=FinancialVoucher.TYPE_DISBURSEMENT,
        ).latest('id')
        self.assertEqual(voucher.amount, 4000)
        self.assertEqual(voucher.expense_category, purchase_category)
        self.assertEqual(voucher.expense_allocations.count(), 2)
        purchase_row = FinancialVoucherExpenseAllocation.objects.get(
            voucher=voucher, category=purchase_category,
        )
        self.assertEqual(purchase_row.period_date_from, date(2026, 11, 1))
        self.assertEqual(purchase_row.period_date_to, date(2026, 11, 15))
        self.assertIn('مشتروات أصناف الكافيتريا: 3,200 جنيه', voucher.statement)
        self.assertIn('من 01/11/2026 إلى 15/11/2026', voucher.statement)
        self.assertIn('انتقالات: 800 جنيه', voucher.statement)

        report = self.client.get(reverse('treasury_monthly_report'), {
            'report_type': 'disbursement', 'period_mode': 'month',
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(report, 'مشتروات أصناف الكافيتريا: 3,200 جنيه')
        self.assertContains(report, 'انتقالات: 800 جنيه')
        self.assertEqual(report.context['disbursement_total'], 4700)

        supply_url = reverse('financial_voucher_create', args=[FinancialVoucher.TYPE_SUPPLY])
        supply_page = self.client.get(supply_url)
        self.assertContains(supply_page, 'name="cafeteria_date_from"')
        self.assertContains(supply_page, 'name="cafeteria_date_to"')
        supply_response = self.client.post(supply_url, {
            'income_sources': [FinancialVoucher.SOURCE_CAFETERIA],
            'cafeteria_amount': 1500,
            'cafeteria_date_from': '2026-11-16',
            'cafeteria_date_to': '2026-11-20',
            'amount': 0,
            'voucher_date': '2026-11-20',
        })
        self.assertEqual(supply_response.status_code, 302)
        supply = FinancialVoucher.objects.filter(
            voucher_type=FinancialVoucher.TYPE_SUPPLY,
        ).latest('id')
        cafeteria_row = supply.income_allocations.get(source=FinancialVoucher.SOURCE_CAFETERIA)
        self.assertEqual(cafeteria_row.daily_booking_date_from, date(2026, 11, 16))
        self.assertEqual(cafeteria_row.daily_booking_date_to, date(2026, 11, 20))
        treasury = self.client.get(reverse('treasury_register'), {
            'tab': 'supply', 'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(treasury, 'فترة دخل الكافيتريا من 16/11/2026 إلى 20/11/2026')

    def test_deposit_vouchers_have_a_separate_report_and_do_not_change_income(self):
        deposit_voucher = FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY,
            academy_payment_kind=FinancialVoucher.ACADEMY_PAYMENT_DEPOSIT,
            amount=1200,
            statement='',
            voucher_date=date(2026, 11, 18),
            signature_title='مدير النشاط الرياضي',
            created_by=self.user,
        )
        FinancialVoucherAcademyAllocation.objects.create(
            voucher=deposit_voucher, academy=self.academy, amount=1200,
        )

        accounts_page = self.client.get(reverse('accounts_home'), {
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertContains(accounts_page, reverse('allocated_amount_register'))
        self.assertNotContains(accounts_page, reverse('academy_deposit_voucher_report'))
        self.assertEqual(accounts_page.context['summary']['gross_income'], 0)

        report = self.client.get(reverse('academy_deposit_voucher_report'), {
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.context['deposit_total'], 1200)
        self.assertContains(report, 'تقرير مبالغ تأمين الأكاديميات')
        self.assertContains(report, self.academy.name)
        self.assertContains(report, '1200')
