from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    Academy,
    ExpenseCategory,
    FinancialVoucher,
    FinancialVoucherAcademyAllocation,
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

    def test_monthly_report_groups_supply_and_disbursement_by_item(self):
        report = self.client.get(reverse('treasury_monthly_report'), {
            'month': '2026-11', 'branch_id': 'all',
        })
        self.assertEqual(report.status_code, 200)
        self.assertContains(report, 'التقرير الشهري المجمع لأوامر التوريد والصرف')
        self.assertContains(report, 'أوامر التوريد')
        self.assertContains(report, 'أوامر الصرف')
        self.assertContains(report, self.academy.name)
        self.assertContains(report, self.expense_category.name)
        self.assertContains(report, 'نوع المبلغ: إيجار شهري')
        self.assertContains(report, 'صيانة الملعب')
        self.assertContains(report, 'إجمالي البند: 2500')
        self.assertContains(report, 'إجمالي البند: 700')
        self.assertContains(report, 'printTreasuryMonthlyReport()')
        self.assertContains(report, 'data-report-target="supplyOrdersSection"')
        self.assertContains(report, 'data-report-target="disbursementOrdersSection"')
        self.assertContains(report, 'id="supplyOrdersSection"')
        self.assertContains(report, 'id="disbursementOrdersSection"')
        self.assertContains(report, 'showMonthlyReportSection')
        self.assertEqual(report.context['supply_total'], 2500)
        self.assertEqual(report.context['disbursement_total'], 700)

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
