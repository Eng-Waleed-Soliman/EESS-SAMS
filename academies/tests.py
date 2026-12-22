import json
import zipfile
from unittest.mock import patch
from io import BytesIO
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth.models import User
from django.db import OperationalError
from django.db.models import Sum
from django.http import HttpResponse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .constants import OPERATION_PLACE_CHOICES, OPERATION_SCREEN_PLACES, TIME_CHOICES, WEEKDAY_AR
from .forms import (
    AcademyForm, AppSettingForm, BranchForm, BranchGalleryImageFormSet, DailyBookingForm,
    FacilityForm, FacilityGalleryImageFormSet,
    EESSUserUpdateForm, SportActivityMediaForm,
)
from .middleware import DatabaseRetryMiddleware
from .context_processors import active_sidebar_module
from .views import _academy_schedule_occurrences_for_date, _calculate_variable_income_by_facility
from .models import (
    Academy,
    AcademyMember,
    Activity,
    AcademyDepositPlan,
    AcademyDepositInstallment,
    AcademyMonthlyRentPayment,
    AcademyPlayerMonthlySubscription,
    AcademyOperationOverride,
    AcademyRentPaymentEntry,
    AppSetting,
    BonusTier,
    Branch,
    BranchGalleryImage,
    Facility,
    FacilityGalleryImage,
    CafeteriaAddon,
    CafeteriaCategory,
    CafeteriaHospitality,
    CafeteriaHospitalityItem,
    CafeteriaIngredientUsage,
    CafeteriaItem,
    CafeteriaOperatingExpense,
    CafeteriaPurchase,
    CafeteriaRecipeComponent,
    CafeteriaSale,
    Customer,
    DailyBooking,
    DailyBookingCheckout,
    DailyExpense,
    DailyIncomeSupply,
    Employee,
    ExpenseCategory,
    FinancialVoucher,
    FinancialVoucherIncomeAllocation,
    JobTitle,
    MonthlyExpense,
    OperatingExpense,
    Shareholder,
    ShareholderProfitWithdrawal,
    SecurityMovement,
    UserPermission,
    WebsiteSetting,
)


@override_settings(SECURE_SSL_REDIRECT=False)
class ApplicationFlowsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='tester', password='test-password')
        self.client.force_login(self.user)

    def test_sidebar_modules_use_uniform_rounded_hover_cards(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '.sidebar-nav{display:flex;flex-direction:column;gap:8px;padding:12px 10px 18px}')
        self.assertContains(response, '.sidebar-nav a{width:100%;height:52px;')
        self.assertContains(response, 'border-radius:14px;background:#effaff')
        self.assertContains(response, '.sidebar-nav a:hover,.sidebar-nav a:focus-visible{')
        self.assertContains(response, 'background:linear-gradient(135deg,#e0f7ff 0%,#b9e9ff 52%,#dff8ff 100%)')
        self.assertContains(response, '.sidebar-nav a.active-module,.sidebar-nav a.active-module:hover')
        self.assertContains(response, 'background:linear-gradient(135deg,#fb923c 0%,#f97316 55%,#ea580c 100%)')
        self.assertContains(response, 'class="active-module" aria-current="page" href="/dashboard/"')
        self.assertContains(response, 'transform:translateY(-2px) scale(1.01)')

    def test_sidebar_active_module_covers_main_and_nested_screens(self):
        factory = RequestFactory()
        expected_modules = {
            '/academies/8/edit/': 'academies',
            '/daily-bookings/add/': 'daily_booking',
            '/academy-rent-payments/3/entries/': 'academy_rent',
            '/operation/card-action/': 'operation',
            '/security/corrections/2/': 'security',
            '/employees/5/edit/': 'company',
            '/shareholders/profit-withdrawals/4/edit/': 'company',
            '/accounts/financial-vouchers/9/edit/': 'accounts',
            '/monthly-expenses/add/': 'accounts',
            '/cafeteria/purchases/add/': 'cafeteria',
            '/reports/': 'reports',
            '/settings/expense-categories/add/': 'settings',
            '/users/7/edit/': 'settings',
        }

        for path, expected_module in expected_modules.items():
            with self.subTest(path=path):
                self.assertEqual(active_sidebar_module(factory.get(path)), expected_module)

    def test_employee_rows_use_gear_action_dropdown(self):
        employee = Employee.objects.create(
            name='موظف قائمة الترس', job_title='إداري', phone='01000000000',
            national_id='29001010123456', salary=5000,
        )

        response = self.client.get(reverse('employee_list'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="employee-row-menu"')
        self.assertContains(response, f'فتح إجراءات الموظف {employee.name}')
        self.assertContains(response, reverse('employee_update', args=[employee.pk]))
        self.assertContains(response, reverse('employee_terminate', args=[employee.pk]))
        self.assertContains(response, reverse('employee_delete', args=[employee.pk]))
        self.assertContains(response, 'إنهاء عمل')
        self.assertContains(response, 'class="employee-delete-action"')
        self.assertNotContains(response, 'btn btn-sm btn-outline-primary')
        self.assertContains(response, "if(event.key === 'Escape')")

    def test_company_management_switches_between_employees_and_shareholders(self):
        employees_response = self.client.get(reverse('employee_list'))
        shareholders_response = self.client.get(reverse('shareholder_list'))

        for response in (employees_response, shareholders_response):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '<h3>إدارة الشركة</h3>', html=True)
            self.assertContains(response, 'id="companySectionSelect"')
            self.assertContains(response, reverse('employee_list'))
            self.assertContains(response, reverse('shareholder_list'))

    def test_employee_termination_records_reason_date_and_notes(self):
        employee = Employee.objects.create(name='موظف إنهاء عمل', salary=6000)
        termination_url = reverse('employee_terminate', args=[employee.pk])

        page = self.client.get(termination_url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'سبب إنهاء العمل')
        self.assertContains(page, 'استقالة')
        self.assertContains(page, 'إقالة')
        self.assertContains(page, 'وفاة')
        self.assertContains(page, 'id="terminationDetails"')

        response = self.client.post(termination_url, {
            'termination_reason': Employee.TERMINATION_RESIGNATION,
            'termination_date': '2026-12-01',
            'termination_notes': 'تم تسليم العهدة.',
        })

        self.assertRedirects(response, reverse('employee_list'))
        employee.refresh_from_db()
        self.assertEqual(employee.termination_reason, Employee.TERMINATION_RESIGNATION)
        self.assertEqual(employee.termination_date, date(2026, 12, 1))
        self.assertEqual(employee.termination_notes, 'تم تسليم العهدة.')
        self.assertTrue(employee.is_terminated)

        current_employees = self.client.get(reverse('employee_list'))
        self.assertNotContains(current_employees, employee.name)
        former_employees = self.client.get(reverse('employee_list'), {'view': 'former'})
        self.assertContains(former_employees, employee.name)
        self.assertContains(former_employees, 'استقالة')
        self.assertContains(former_employees, '01/12/2026')
        self.assertContains(former_employees, 'تم تسليم العهدة.')
        self.assertContains(former_employees, 'الموظفون الحاليون')

    def test_custom_period_income_report_groups_expenses_by_category_with_details(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        category = ExpenseCategory.objects.create(name='صيانة عامة')
        MonthlyExpense.objects.create(
            category=category, title=category.name,
            expense_month=date(2026, 11, 5), amount=100,
            notes='صيانة كهرباء',
        )
        MonthlyExpense.objects.create(
            category=category, title=category.name,
            expense_month=date(2026, 11, 15), amount=250,
            notes='صيانة سباكة',
        )
        DailyExpense.objects.create(
            title=category.name, expense_date=date(2026, 11, 20),
            amount=50, notes='خامات عاجلة', created_by=self.user,
        )

        response = self.client.get(reverse('reports_home'), {
            'report_type': 'monthly_income',
            'range_mode': 'custom',
            'date_from': '2026-11-01',
            'date_to': '2026-11-30',
            'branch_id': 'all',
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['income_expenses_grouped'])
        self.assertEqual(len(response.context['income_expense_category_rows']), 1)
        grouped = response.context['income_expense_category_rows'][0]
        self.assertEqual(grouped['category_name'], category.name)
        self.assertEqual(grouped['amount'], 400)
        self.assertEqual(len(grouped['details']), 3)
        self.assertContains(response, '<th colspan="3">فئة المصروف</th>', html=True)
        self.assertContains(response, '<th>عدد العمليات</th>', html=True)
        self.assertContains(response, 'class="expense-category-menu"')
        self.assertContains(response, '>التفاصيل</button>')
        self.assertContains(response, 'id="incomeExpenseCategoryDetails1"')
        self.assertContains(response, "toggleExpenseCategoryDetails('incomeDailyBookingDetails', this)")
        self.assertContains(response, "toggleExpenseCategoryDetails('incomeCafeteriaSalesDetails', this)")
        self.assertNotContains(response, 'ondblclick=')
        self.assertNotContains(response, 'دبل كليك')
        self.assertNotContains(response, 'إجمالي مشتروات أصناف الكافيتريا')
        self.assertNotContains(response, 'إجمالي مصاريف تشغيل الكافيتريا')
        self.assertNotContains(response, 'تاريخ الصرف')
        self.assertContains(response, 'صيانة كهرباء')
        self.assertContains(response, 'صيانة سباكة')
        self.assertContains(response, 'خامات عاجلة')

    def test_create_independent_user_with_selected_permissions_and_login(self):
        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])
        response = self.client.post(reverse('user_create'), {
            'username': 'booking.operator', 'first_name': 'مستخدم مستقل',
            'password1': 'Independent-pass-9284', 'password2': 'Independent-pass-9284',
            'is_active': 'on', 'can_daily_booking': 'on',
            'buttons_daily_booking': ['إضافة حجز'],
        })
        self.assertRedirects(response, reverse('user_list'))
        account = User.objects.get(username='booking.operator')
        self.assertFalse(Employee.objects.exists())
        self.assertFalse(JobTitle.objects.exists())
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        profile = account.eess_permissions
        self.assertTrue(profile.can_daily_booking)
        self.assertFalse(profile.can_accounts)
        self.assertFalse(profile.can_settings)
        self.assertEqual(profile.button_permissions['daily_booking'], ['إضافة حجز'])
        self.client.logout()
        self.assertTrue(self.client.login(username=account.username, password='Independent-pass-9284'))
        self.assertRedirects(self.client.get(reverse('accounts_home')), reverse('dashboard'))

    def test_accounts_permissions_list_every_header_action_and_control_visibility(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        managed_user = User.objects.create_user(username='accounts-user', password='test-password')
        managed_profile = UserPermission.objects.create(user=managed_user, can_accounts=True)

        permission_page = self.client.get(reverse('user_update', args=[managed_user.pk]))
        self.assertEqual(permission_page.status_code, 200)
        for button_label in [
            'الخزينة',
            'أمر صرف مبلغ مالي', 'أمر توريد مبلغ مالي',
            'سجل أوامر الصرف والتوريد', 'المبالغ المخصصة', 'المصروفات',
            'تصدير PDF', 'مرتبات الموظفين والبونص', 'المكافآت', 'الخصومات', 'السلف',
            'تصدير PDF لمرتبات الموظفين',
        ]:
            self.assertContains(permission_page, f'value="{button_label}"')
        self.assertNotContains(permission_page, 'value="طباعة"')

        managed_profile.button_permissions = {
            'accounts': [
                'الخزينة', 'أمر توريد مبلغ مالي', 'سجل أوامر الصرف والتوريد',
                'مرتبات الموظفين والبونص', 'المكافآت',
            ],
        }
        managed_profile.save(update_fields=['button_permissions'])
        self.client.force_login(managed_user)
        accounts_page = self.client.get(reverse('accounts_home'))
        self.assertEqual(accounts_page.status_code, 200)
        self.assertContains(accounts_page, 'أمر توريد مبلغ مالي')
        self.assertContains(accounts_page, 'سجل أوامر الصرف والتوريد')
        self.assertContains(accounts_page, '>الخزينة</a>', html=False)
        self.assertContains(accounts_page, '>المكافآت</a>', html=False)
        self.assertContains(accounts_page, 'id="payrollSectionToggle"')
        self.assertContains(accounts_page, 'id="payrollSection" hidden')
        self.assertContains(accounts_page, 'class="accounts-actions-menu"')
        self.assertContains(accounts_page, 'class="accounts-actions-toggle"')
        self.assertContains(accounts_page, 'const minimumAccountsMenuVisibilityMs = 1000')
        self.assertContains(accounts_page, "actionsMenu.addEventListener('mouseenter'")
        self.assertContains(accounts_page, "actionsMenu.addEventListener('mouseleave'")
        self.assertNotContains(accounts_page, 'أمر صرف مبلغ مالي')
        self.assertNotContains(accounts_page, '>المصروفات</a>', html=False)
        self.assertNotContains(accounts_page, 'onclick="printAccounts(true)"')
        self.assertNotContains(accounts_page, 'onclick="printAccounts(false)"')
        self.assertNotContains(accounts_page, '>الخصومات</a>', html=False)
        self.assertNotContains(accounts_page, '>السلف</a>', html=False)
        self.assertNotContains(accounts_page, 'onclick="printPayrollReport()"')

        managed_profile.button_permissions = {'accounts': ['الخزينة']}
        managed_profile.save(update_fields=['button_permissions'])
        accounts_page = self.client.get(reverse('accounts_home'))
        self.assertNotContains(accounts_page, 'id="payrollSectionToggle"')
        self.assertNotContains(accounts_page, 'id="payrollSection"')

    def test_accounting_and_sports_activity_manager_can_open_selected_reports(self):
        scenarios = [
            ('Accounting', {'monthly_income': True}, {'can_accounts': True}),
            ('Sports_Activity_Manager', {'academies': True}, {'can_report_income': True}),
            ('Sports_Activity_Manager_Legacy', ['academies'], {}),
            (
                'Financial_Manager',
                {key: False for key in [
                    'monthly_income', 'statistical_analysis', 'employees', 'academies',
                    'expenses', 'cafeteria', 'security_log',
                ]},
                {'can_reports': True, 'can_accounts': True},
            ),
        ]
        for username, report_permissions, profile_fields in scenarios:
            with self.subTest(username=username):
                user = User.objects.create_user(username=username, password='test-password')
                profile = UserPermission.objects.create(
                    user=user,
                    report_permissions=report_permissions,
                    **profile_fields,
                )
                self.client.force_login(user)
                response = self.client.get(reverse('reports_home'))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context['allowed_report_options'])
                profile.delete()
                user.delete()

    def test_financial_voucher_filtered_register_shows_matching_total_card(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.save(update_fields=['can_accounts'])
        FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY,
            amount=42600,
            statement='توريد أول',
            voucher_date=date.today(),
            signature_title='مدير التشغيل',
            created_by=self.user,
        )
        FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY,
            amount=43200,
            statement='توريد ثان',
            voucher_date=date.today(),
            signature_title='مدير التشغيل',
            created_by=self.user,
        )
        FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_DISBURSEMENT,
            amount=1740,
            statement='صرف',
            voucher_date=date.today(),
            signature_title='مدير التشغيل',
            created_by=self.user,
        )
        previous_month_date = date.today().replace(day=1) - timedelta(days=1)
        FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY,
            amount=100,
            statement='توريد شهر سابق',
            voucher_date=previous_month_date,
            signature_title='مدير التشغيل',
            created_by=self.user,
        )
        FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_DISBURSEMENT,
            amount=60,
            statement='صرف شهر سابق',
            voucher_date=previous_month_date,
            signature_title='مدير التشغيل',
            created_by=self.user,
        )

        supply_page = self.client.get(reverse('financial_voucher_list'), {'type': 'supply'})
        self.assertEqual(supply_page.status_code, 200)
        self.assertEqual(supply_page.context['voucher_total'], 85900)
        self.assertContains(supply_page, 'إجمالي المبالغ الموردة')
        self.assertContains(supply_page, '85900')

        disbursement_page = self.client.get(
            reverse('financial_voucher_list'), {'type': 'disbursement'},
        )
        self.assertEqual(disbursement_page.status_code, 200)
        self.assertEqual(disbursement_page.context['voucher_total'], 1800)
        self.assertContains(disbursement_page, 'إجمالي المبالغ المصروفة')
        self.assertContains(disbursement_page, '1800')

        current_month = date.today().strftime('%Y-%m')
        filtered_supply_page = self.client.get(reverse('financial_voucher_list'), {
            'type': 'supply', 'period_mode': 'month', 'filter_month': current_month,
        })
        self.assertEqual(filtered_supply_page.status_code, 200)
        self.assertEqual(filtered_supply_page.context['voucher_total'], 85800)
        self.assertContains(filtered_supply_page, 'عن شهر')
        self.assertNotContains(filtered_supply_page, 'توريد شهر سابق')

        filtered_disbursement_page = self.client.get(reverse('financial_voucher_list'), {
            'type': 'disbursement',
            'period_mode': 'range',
            'date_from': date.today().isoformat(),
            'date_to': date.today().isoformat(),
        })
        self.assertEqual(filtered_disbursement_page.status_code, 200)
        self.assertEqual(filtered_disbursement_page.context['voucher_total'], 1740)
        self.assertNotContains(filtered_disbursement_page, 'صرف شهر سابق')

    def test_public_website_uses_published_management_data(self):
        branch = Branch.objects.create(
            name='Public Branch', short_name='PB',
            website_description='Public branch introduction',
        )
        hidden_branch = Branch.objects.create(
            name='Hidden Branch', is_published_on_website=False,
        )
        academy = Academy.objects.create(
            branch=branch, name='Champions Academy', sport_activity='سباحة',
            company_name='Champions', manager_name='Manager', manager_phone='01000000000',
            manager_name_en='Academy Manager EN',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=30),
            website_description='A professional public academy.',
            website_image_data=b'academy-cover', website_image_name='cover.jpg',
            website_image_content_type='image/jpeg',
            manager_photo_data=b'manager-photo', manager_photo_name='manager.jpg',
            manager_photo_content_type='image/jpeg',
            manager_bio='Academy manager biography.',
            manager_bio_en='Academy manager English biography.',
        )
        coach = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_COACH, name='Public Coach',
            job_title='Head Coach', website_bio='Professional coach biography.',
        )
        administrator = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_ADMIN, name='Public Administrator',
            job_title='Academy Coordinator', website_bio='Professional administrator biography.',
        )
        Shareholder.objects.create(
            name='Board Leader', job_title='Chairman',
            website_bio='Board member biography.',
        )
        website = WebsiteSetting.current()
        website.hero_title_ar = 'عنوان الموقع الاحترافي'
        website.location_url = 'https://maps.google.com/?q=30.0,31.0'
        website.save()

        self.client.logout()
        response = self.client.get(reverse('public_website'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'عنوان الموقع الاحترافي')
        self.assertContains(response, branch.display_name)
        self.assertContains(response, academy.name)
        self.assertContains(
            response,
            reverse('persistent_media', args=['academy', academy.pk, 'website_image']),
        )
        self.assertContains(response, reverse('public_academy_detail', args=[academy.pk]))
        self.assertNotContains(response, 'مدربونا')
        self.assertNotContains(response, 'id="team"')
        self.assertContains(response, 'Board Leader')
        self.assertContains(response, website.location_url)
        self.assertContains(response, 'عرض الموقع على الخريطة')
        self.assertNotContains(response, hidden_branch.name)

        detail = self.client.get(reverse('public_academy_detail', args=[academy.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, academy.website_description)
        self.assertContains(detail, 'نصنع التميز في السباحة')
        self.assertContains(detail, academy.manager_name)
        self.assertContains(detail, academy.manager_bio)
        self.assertNotContains(detail, website.location_url)
        self.assertContains(detail, 'Public Coach')
        self.assertContains(detail, coach.website_bio)
        self.assertContains(detail, 'Public Administrator')
        self.assertContains(detail, administrator.website_bio)

        detail_en = self.client.get(reverse('public_academy_detail', args=[academy.pk]), {'lang': 'en'})
        self.assertContains(detail_en, 'Building Excellence in Swimming')
        self.assertNotContains(detail_en, 'Building Excellence in سباحة')
        self.assertContains(detail_en, academy.manager_name_en)
        self.assertContains(detail_en, academy.manager_bio_en)

    def test_board_member_photo_upload_and_chairman_position_in_both_languages(self):
        Shareholder.objects.create(
            name='خالد العضو',
            name_en='Khaled Member',
            job_title='عضو مجلس الإدارة',
            job_title_en='Board Member',
        )
        photo_stream = BytesIO()
        Image.new('RGB', (320, 420), color='#1769aa').save(photo_stream, format='PNG')
        photo = SimpleUploadedFile(
            'chairman.png',
            photo_stream.getvalue(),
            content_type='image/png',
        )
        response = self.client.post(reverse('shareholder_create'), {
            'name': 'أحمد الرئيس',
            'name_en': 'Ahmed Chairman',
            'share_percentage': 0,
            'job_title': 'رئيس مجلس الإدارة',
            'job_title_en': 'Chairman',
            'is_published_on_website': 'on',
            'photo': photo,
        })
        self.assertRedirects(response, reverse('shareholder_list'))
        chairman = Shareholder.objects.get(name='أحمد الرئيس')
        self.assertEqual(chairman.photo_content_type, 'image/webp')
        self.assertTrue(chairman.photo_name.endswith('.webp'))
        with Image.open(BytesIO(bytes(chairman.photo_data))) as stored_photo:
            self.assertEqual(stored_photo.format, 'WEBP')

        self.client.logout()
        arabic_response = self.client.get(reverse('public_website'), {'lang': 'ar'})
        arabic_html = arabic_response.content.decode()
        self.assertLess(
            arabic_html.index('أحمد الرئيس'),
            arabic_html.index('خالد العضو'),
        )
        self.assertContains(
            arabic_response,
            reverse('persistent_media', args=['shareholder', chairman.pk, 'photo']),
        )

        self.assertContains(arabic_response, '<html lang="ar" dir="rtl">')

        english_response = self.client.get(reverse('public_website'), {'lang': 'en'})
        english_html = english_response.content.decode()
        self.assertLess(
            english_html.index('Ahmed Chairman'),
            english_html.index('Khaled Member'),
        )
        self.assertContains(
            english_response,
            reverse('persistent_media', args=['shareholder', chairman.pk, 'photo']),
        )
        self.assertContains(english_response, '<html lang="en" dir="ltr">')

    def test_shareholder_monthly_salary_type_and_fixed_amount(self):
        create_url = reverse('shareholder_create')
        page = self.client.get(create_url)
        for field_id in (
            'id_has_monthly_salary', 'id_fixed_salary',
            'id_variable_salary', 'id_fixed_monthly_salary',
        ):
            self.assertContains(page, field_id)
        self.assertContains(page, 'syncSalaryFields')

        invalid = self.client.post(create_url, {
            'name': 'مساهم بدون نوع مرتب',
            'share_percentage': 10,
            'has_monthly_salary': 'on',
        })
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(
            invalid,
            'عند تفعيل مرتب شهري يجب اختيار نوع واحد فقط: مرتب ثابت أو مرتب متغير.',
        )
        self.assertFalse(Shareholder.objects.filter(name='مساهم بدون نوع مرتب').exists())

        response = self.client.post(create_url, {
            'name': 'مساهم بمرتب ثابت',
            'share_percentage': 10,
            'has_monthly_salary': 'on',
            'fixed_salary': 'on',
            'fixed_monthly_salary': 12000,
        })
        self.assertRedirects(response, reverse('shareholder_list'))
        shareholder = Shareholder.objects.get(name='مساهم بمرتب ثابت')
        self.assertTrue(shareholder.has_monthly_salary)
        self.assertEqual(shareholder.monthly_salary_type, Shareholder.SALARY_FIXED)
        self.assertEqual(shareholder.fixed_monthly_salary, 12000)

        edit_page = self.client.get(reverse('shareholder_update', args=[shareholder.pk]))
        self.assertContains(edit_page, 'id="id_fixed_salary" checked', html=False)
        response = self.client.post(reverse('shareholder_update', args=[shareholder.pk]), {
            'name': shareholder.name,
            'share_percentage': 10,
            'has_monthly_salary': 'on',
            'variable_salary': 'on',
            'fixed_monthly_salary': 12000,
        })
        self.assertRedirects(response, reverse('shareholder_list'))
        shareholder.refresh_from_db()
        self.assertEqual(shareholder.monthly_salary_type, Shareholder.SALARY_VARIABLE)
        self.assertEqual(shareholder.fixed_monthly_salary, 0)

    def test_public_website_does_not_load_persistent_image_blobs_into_page_context(self):
        branding = AppSetting.current()
        branding.company_logo_data = b'x' * 1024
        branding.company_logo_name = 'logo.png'
        branding.save()
        website = WebsiteSetting.current()
        website.hero_image_data = b'y' * 1024
        website.hero_image_name = 'hero.png'
        website.save()
        branch = Branch.objects.create(
            name='Memory Safe Branch',
            image_data=b'z' * 1024,
            image_name='branch.png',
        )
        academy = Academy.objects.create(
            branch=branch,
            name='Memory Safe Academy',
            logo_data=b'a' * 1024,
            logo_name='academy.png',
            sport_activity='Football',
            company_name='Company',
            manager_name='Manager',
            manager_phone='01000000000',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(),
            contract_end_date=date.today() + timedelta(days=30),
        )
        coach = AcademyMember.objects.create(
            academy=academy,
            role=AcademyMember.ROLE_COACH,
            name='Memory Safe Coach',
            photo_data=b'b' * 1024,
            photo_name='coach.png',
        )

        self.client.logout()
        response = self.client.get(reverse('public_website'))

        self.assertEqual(response.status_code, 200)
        self.assertIn('company_logo_data', response.context['branding'].get_deferred_fields())
        self.assertIn('hero_image_data', response.context['website'].get_deferred_fields())
        rendered_branch = next(item for item in response.context['branches'] if item.pk == branch.pk)
        rendered_academy = next(item for item in response.context['academies'] if item.pk == academy.pk)
        self.assertIn('image_data', rendered_branch.get_deferred_fields())
        self.assertIn('logo_data', rendered_academy.get_deferred_fields())
        self.assertIn('website_image_data', rendered_academy.get_deferred_fields())
        self.assertIn('manager_photo_data', rendered_academy.get_deferred_fields())
        detail = self.client.get(reverse('public_academy_detail', args=[academy.pk]))
        rendered_coach = next(item for item in detail.context['coaches'] if item.pk == coach.pk)
        self.assertIn('photo_data', rendered_coach.get_deferred_fields())

    def test_public_website_switches_all_public_content_to_english_and_remembers_language(self):
        branch = Branch.objects.create(
            name='فرع القاهرة',
            name_en='Cairo Branch',
            short_name='CAI',
            location='القاهرة',
            location_en='Cairo',
            website_description='وصف الفرع',
            website_description_en='Cairo branch description',
        )
        academy = Academy.objects.create(
            branch=branch,
            name='أكاديمية الأبطال',
            name_en='Champions Academy',
            sport_activity='كرة قدم',
            sport_activity_en='Football',
            company_name='Champions',
            manager_name='Manager',
            manager_phone='01000000000',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(),
            contract_end_date=date.today() + timedelta(days=30),
            website_description='نبذة عربية',
            website_description_en='English academy introduction',
        )
        AcademyMember.objects.create(
            academy=academy,
            role=AcademyMember.ROLE_COACH,
            name='مدرب عربي',
            name_en='English Coach',
            job_title='مدرب رئيسي',
            job_title_en='Head Coach',
            website_bio='نبذة عربية',
            website_bio_en='English coach biography',
        )
        website = WebsiteSetting.current()
        website.hero_text_en = 'A complete professional sports ecosystem.'
        website.about_title_en = 'Sport Without Limits'
        website.about_text_en = 'English company profile.'
        website.address_en = 'Cairo, Egypt'
        website.footer_text_en = 'EESS official website'
        website.save()

        self.client.logout()
        response = self.client.get(reverse('public_website'), {'lang': 'en'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<html lang="en" dir="ltr">')
        self.assertContains(response, 'About')
        self.assertNotContains(response, 'Management Login')
        self.assertNotContains(response, 'class="stats"')
        self.assertContains(response, 'Cairo Branch')
        self.assertContains(response, 'Champions Academy')
        self.assertContains(response, 'Football')
        self.assertNotContains(response, 'Our Coaches')
        self.assertNotContains(response, 'عن الشركة')

        detail = self.client.get(reverse('public_academy_detail', args=[academy.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, '<html lang="en" dir="ltr">')
        self.assertContains(detail, 'Back to Academies')
        self.assertContains(detail, 'English academy introduction')
        self.assertContains(detail, 'English Coach')
        self.assertContains(detail, 'Head Coach')
        self.assertContains(detail, 'English coach biography')

        arabic = self.client.get(reverse('public_website'), {'lang': 'ar'})
        self.assertContains(arabic, '<html lang="ar" dir="rtl">')
        self.assertContains(arabic, 'عن الشركة')

    def test_public_basketball_activity_uses_card_fallback_image(self):
        Academy.objects.create(
            name='Basketball website academy',
            sport_activity='كرة سلة',
            sport_activity_en='Basketball',
            company_name='Basketball company',
            manager_name='Basketball manager',
            manager_phone='01000000009',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(),
            contract_end_date=date.today() + timedelta(days=30),
            is_published_on_website=True,
        )
        response = self.client.get(reverse('public_website'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '/static/academies/images/basketball-card.webp')

    def test_sport_media_form_uses_registered_activities_dropdown_and_prevents_duplicates(self):
        Activity.objects.create(name='كرة يد', is_active=True)
        form = SportActivityMediaForm()
        self.assertEqual(form.fields['name'].widget.__class__.__name__, 'Select')
        self.assertIn(('كرة يد', 'كرة يد'), form.fields['name'].choices)
        self.assertEqual(
            [name for name in form.fields],
            ['name', 'name_en', 'image', 'description', 'description_en', 'is_active'],
        )

        form = SportActivityMediaForm(data={
            'name': 'كرة يد',
            'name_en': 'Handball',
            'description': 'وصف مختصر',
            'description_en': 'Short description',
            'is_active': True,
        })
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        duplicate = SportActivityMediaForm(data={
            'name': 'كرة يد',
            'name_en': 'Handball',
            'is_active': True,
        })
        self.assertFalse(duplicate.is_valid())
        self.assertIn('name', duplicate.errors)

    def test_database_retry_middleware_retries_reads_but_not_writes(self):
        calls = {'count': 0}

        def transient_response(request):
            calls['count'] += 1
            if calls['count'] == 1:
                raise OperationalError('temporary connection failure')
            return HttpResponse('ok')

        middleware = DatabaseRetryMiddleware(transient_response)
        response = middleware(RequestFactory().get('/admin/'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls['count'], 2)

        calls['count'] = 0
        with self.assertRaises(OperationalError):
            middleware(RequestFactory().post('/save/'))
        self.assertEqual(calls['count'], 1)

    def test_branch_short_name_is_used_as_the_display_label(self):
        branch = Branch.objects.create(
            name='British International College of Cairo',
            short_name='BICC',
            logo='branches/logos/bicc.png',
            image='branches/images/bicc.jpg',
        )
        self.assertEqual(str(branch), 'BICC')
        self.assertEqual(branch.display_name, 'BICC')
        self.assertIn('short_name', BranchForm().fields)

        form = BranchForm(data={
            'name': branch.name,
            'short_name': branch.short_name,
            'location': 'Cairo',
            'notes': '',
        }, instance=branch)
        self.assertTrue(form.is_valid(), form.errors)
        saved_branch = form.save()
        self.assertEqual(saved_branch.logo.name, 'branches/logos/bicc.png')
        self.assertEqual(saved_branch.image.name, 'branches/images/bicc.jpg')

        setting = AppSetting.objects.create(
            pk=99,
            company_logo='branding/company.png',
            main_screen_image='branding/main.jpg',
        )
        setting_form = AppSettingForm(data={
            'program_name': setting.program_name,
            'company_name': setting.company_name,
            'company_short_name': 'EESS TEST',
            'company_name_ar': setting.company_name_ar,
        }, instance=setting)
        self.assertTrue(setting_form.is_valid(), setting_form.errors)
        saved_setting = setting_form.save()
        self.assertEqual(saved_setting.company_logo.name, 'branding/company.png')
        self.assertEqual(saved_setting.main_screen_image.name, 'branding/main.jpg')
        self.assertEqual(saved_setting.company_short_name, 'EESS TEST')
        self.assertIn('company_short_name', setting_form.fields)

        branch.short_name = ''
        self.assertEqual(branch.display_name, branch.name)

    def test_branch_gallery_images_are_saved_displayed_and_can_be_deleted(self):
        branch = Branch.objects.create(
            name='Gallery Branch',
            short_name='GB',
            is_published_on_website=True,
        )
        image_stream = BytesIO()
        Image.new('RGB', (1200, 800), color='#1769aa').save(image_stream, format='PNG')
        image_stream.seek(0)
        upload = SimpleUploadedFile(
            'branch-gallery.png',
            image_stream.read(),
            content_type='image/png',
        )
        formset = BranchGalleryImageFormSet(
            data={
                'gallery-TOTAL_FORMS': '1',
                'gallery-INITIAL_FORMS': '0',
                'gallery-MIN_NUM_FORMS': '0',
                'gallery-MAX_NUM_FORMS': '1000',
                'gallery-0-caption': 'Main sports hall',
            },
            files={'gallery-0-image': upload},
            instance=branch,
            prefix='gallery',
        )
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()

        gallery_image = BranchGalleryImage.objects.get(branch=branch)
        self.assertTrue(gallery_image.image_data)
        self.assertEqual(gallery_image.caption, 'Main sports hall')

        self.client.logout()
        public_response = self.client.get(reverse('public_website'))
        self.assertContains(public_response, 'Main sports hall')
        media_url = reverse(
            'persistent_media',
            args=['branch_gallery', gallery_image.pk, 'image'],
        )
        self.assertContains(public_response, media_url)
        media_response = self.client.get(media_url)
        self.assertEqual(media_response.status_code, 200)
        self.assertEqual(media_response['Content-Type'], 'image/webp')

        delete_formset = BranchGalleryImageFormSet(
            data={
                'gallery-TOTAL_FORMS': '1',
                'gallery-INITIAL_FORMS': '1',
                'gallery-MIN_NUM_FORMS': '0',
                'gallery-MAX_NUM_FORMS': '1000',
                'gallery-0-id': str(gallery_image.pk),
                'gallery-0-caption': gallery_image.caption,
                'gallery-0-DELETE': 'on',
            },
            instance=branch,
            prefix='gallery',
        )
        self.assertTrue(delete_formset.is_valid(), delete_formset.errors)
        delete_formset.save()
        self.assertFalse(BranchGalleryImage.objects.filter(pk=gallery_image.pk).exists())

    def test_facility_gallery_supports_multiple_images_captions_and_deletion(self):
        branch = Branch.objects.create(
            name='Facility Gallery Branch',
            short_name='FGB',
            is_published_on_website=True,
        )
        facility = Facility.objects.create(
            branch=branch,
            name='Main basketball court',
            facility_type='field',
        )

        primary_stream = BytesIO()
        Image.new('RGB', (1100, 750), color='#153a5f').save(primary_stream, format='PNG')
        primary_form = FacilityForm(
            data={
                'branch': str(branch.pk),
                'name': facility.name,
                'facility_type': facility.facility_type,
                'hourly_rent': '0',
                'daily_rent': '0',
                'notes': '',
            },
            files={
                'image': SimpleUploadedFile(
                    'main-court.png',
                    primary_stream.getvalue(),
                    content_type='image/png',
                ),
            },
            instance=facility,
        )
        self.assertTrue(primary_form.is_valid(), primary_form.errors)
        facility = primary_form.save()
        self.assertTrue(facility.image_data)
        self.assertEqual(facility.image_content_type, 'image/webp')

        uploads = []
        for filename, colour in (
            ('court-one.png', '#1769aa'),
            ('court-two.png', '#d9ae55'),
        ):
            image_stream = BytesIO()
            Image.new('RGB', (1000, 700), color=colour).save(image_stream, format='PNG')
            uploads.append(SimpleUploadedFile(
                filename,
                image_stream.getvalue(),
                content_type='image/png',
            ))

        formset = FacilityGalleryImageFormSet(
            data={
                'gallery-TOTAL_FORMS': '2',
                'gallery-INITIAL_FORMS': '0',
                'gallery-MIN_NUM_FORMS': '0',
                'gallery-MAX_NUM_FORMS': '1000',
                'gallery-0-caption': 'واجهة ملعب كرة السلة',
                'gallery-1-caption': 'أرضية الملعب',
            },
            files={
                'gallery-0-image': uploads[0],
                'gallery-1-image': uploads[1],
            },
            instance=facility,
            prefix='gallery',
        )
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()

        photos = list(FacilityGalleryImage.objects.filter(facility=facility).order_by('id'))
        self.assertEqual(len(photos), 2)
        self.assertTrue(all(photo.image_data for photo in photos))

        self.client.logout()
        public_response = self.client.get(reverse('public_website'))
        self.assertContains(public_response, 'data-branch-gallery-open')
        self.assertContains(public_response, 'واجهة ملعب كرة السلة')
        self.assertContains(public_response, 'أرضية الملعب')
        for photo in photos:
            media_url = reverse('persistent_media', args=['facility_gallery', photo.pk, 'image'])
            self.assertContains(public_response, media_url)
            media_response = self.client.get(media_url)
            self.assertEqual(media_response.status_code, 200)
            self.assertEqual(media_response['Content-Type'], 'image/webp')

        primary_media_url = reverse('persistent_media', args=['facility', facility.pk, 'image'])
        self.assertContains(public_response, primary_media_url)
        primary_media_response = self.client.get(primary_media_url)
        self.assertEqual(primary_media_response.status_code, 200)
        self.assertEqual(primary_media_response['Content-Type'], 'image/webp')

        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=['is_staff', 'is_superuser'])
        self.client.force_login(self.user)
        edit_response = self.client.get(reverse('facility_update', args=[facility.pk]))
        self.assertEqual(edit_response.status_code, 200)
        self.assertContains(edit_response, 'add-facility-gallery-image')
        self.assertContains(edit_response, 'واجهة ملعب كرة السلة')

        delete_formset = FacilityGalleryImageFormSet(
            data={
                'gallery-TOTAL_FORMS': '2',
                'gallery-INITIAL_FORMS': '2',
                'gallery-MIN_NUM_FORMS': '0',
                'gallery-MAX_NUM_FORMS': '1000',
                'gallery-0-id': str(photos[0].pk),
                'gallery-0-caption': photos[0].caption,
                'gallery-0-DELETE': 'on',
                'gallery-1-id': str(photos[1].pk),
                'gallery-1-caption': 'تعليق تم تعديله',
            },
            instance=facility,
            prefix='gallery',
        )
        self.assertTrue(delete_formset.is_valid(), delete_formset.errors)
        delete_formset.save()
        self.assertFalse(FacilityGalleryImage.objects.filter(pk=photos[0].pk).exists())
        photos[1].refresh_from_db()
        self.assertEqual(photos[1].caption, 'تعليق تم تعديله')

    def test_security_entry_exit_visitors_qr_and_report(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_security = True
        profile.save()
        branch = Branch.objects.create(name='Security branch full name', short_name='SEC')
        academy = Academy.objects.create(
            branch=branch, name='Security Academy', sport_activity='Football',
            company_name='Security Company', manager_name='Manager',
            manager_phone='01012345678', operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=30),
        )
        member = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_PLAYER, name='Security Player',
        )

        response = self.client.get(reverse('security_home'))
        self.assertContains(response, 'تسجيل الدخول')
        self.assertContains(response, 'اختر الأكاديمية')

        response = self.client.post(reverse('security_movement', args=['entry']), {
            'action': 'record_member',
            'member_id': member.pk,
            'academy_id': academy.pk,
            'group': 'player',
            'source': 'manual',
        })
        self.assertEqual(response.status_code, 302)
        movement = SecurityMovement.objects.get(member=member, movement_type='entry')
        self.assertEqual(movement.person_name, member.name)
        self.assertEqual(movement.academy, academy)
        self.assertEqual(movement.recorded_by, self.user)

        response = self.client.post(reverse('security_movement', args=['exit']), {
            'action': 'lookup_qr',
            'qr_value': f'المعرف: {member.qr_token}',
        })
        self.assertContains(response, member.name)
        self.assertContains(response, academy.name)

        response = self.client.post(reverse('security_movement', args=['entry']), {
            'action': 'record_visitor',
            'academy_id': academy.pk,
            'group': 'staff',
            'visitor_name': 'Visitor Parent',
            'contact_phone': '01000000888',
            'visit_reason': 'استلام لاعب',
            'host_name': 'مسؤول الأكاديمية',
            'visitor_type': 'parent',
            'notes': 'Test visitor',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(SecurityMovement.objects.filter(
            person_name='Visitor Parent', source='visitor', person_type='parent',
        ).exists())

        response = self.client.get(reverse('reports_home'), {
            'report_type': 'security_log',
            'month': date.today().strftime('%Y-%m'),
        })
        self.assertContains(response, 'سجل الدخول والخروج')
        self.assertContains(response, member.name)
        self.assertContains(response, 'Visitor Parent')
        self.assertContains(response, 'SEC')

    @override_settings(DEBUG=False)
    def test_django_admin_renders_without_a_static_manifest(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=['is_staff', 'is_superuser'])
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'admin/css/base.css')

    def test_academy_deposit_plan_installments_payments_and_supplies(self):
        today = date.today()
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.save()
        academy = Academy.objects.create(
            name='Deposit Academy', sport_activity='Football', company_name='Deposit Company',
            manager_name='Manager', manager_phone='01099999999',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1),
            contract_end_date=date(today.year, 12, 31),
            subscription_type='fixed', monthly_subscription=2000, security_deposit=1000,
        )
        rent_url = reverse('academy_rent_payments') + f'?month={today:%Y-%m}'
        response = self.client.get(rent_url)
        self.assertContains(response, 'إعداد الخطة')
        self.assertNotContains(response, 'رجوع للإعدادات')
        self.assertEqual(response.context['deposit_totals']['expected'], 1000)

        plan_url = reverse('academy_deposit_plan', args=[academy.pk])
        response = self.client.post(plan_url, {
            'action': 'save_plan',
            'total_amount': 1000,
            'notes': 'Flexible monthly installments',
        })
        self.assertRedirects(response, plan_url)
        plan = AcademyDepositPlan.objects.get(academy=academy)
        self.assertEqual(plan.installments.count(), 0)

        response = self.client.post(plan_url, {
            'action': 'add_installment',
            'new_paid_amount': 400,
            'new_payment_date': today.isoformat(),
            'new_supplied_amount': 200,
            'new_supplied_date': today.isoformat(),
            'new_notes': 'First payment',
        })
        self.assertRedirects(response, plan_url)
        first = plan.installments.get()
        self.assertEqual(first.paid_recorded_by, self.user)
        self.assertEqual(first.supplied_recorded_by, self.user)
        self.assertEqual(first.remaining_amount, 0)
        self.assertEqual(first.due_amount, 400)
        self.assertEqual(first.unsupplied_amount, 200)

        response = self.client.post(plan_url, {
            'action': 'add_installment',
            'new_paid_amount': 158,
            'new_payment_date': (today + timedelta(days=2)).isoformat(),
            'new_supplied_amount': 0,
            'new_supplied_date': '',
            'new_notes': 'Second payment with a different value',
        })
        self.assertRedirects(response, plan_url)
        self.assertEqual(plan.installments.count(), 2)
        plan.refresh_from_db()
        self.assertEqual(plan.installments_count, 2)

        response = self.client.get(rent_url)
        self.assertEqual(response.context['deposit_totals']['paid'], 558)
        self.assertEqual(response.context['deposit_totals']['remaining'], 442)
        self.assertEqual(response.context['deposit_totals']['supplied'], 200)
        self.assertEqual(response.context['deposit_totals']['unsupplied'], 358)
        self.assertContains(response, 'إدارة الأقساط')

        response = self.client.post(plan_url, {
            'action': 'save_installments',
            f'installment_{first.id}_paid_amount': 450,
            f'installment_{first.id}_payment_date': today.isoformat(),
            f'installment_{first.id}_supplied_amount': 250,
            f'installment_{first.id}_supplied_date': today.isoformat(),
            f'installment_{first.id}_notes': 'Edited first installment',
            **{
                f'installment_{item.id}_{field}': value
                for item in plan.installments.exclude(pk=first.pk)
                for field, value in {
                    'paid_amount': item.paid_amount,
                    'payment_date': item.payment_date.isoformat(),
                    'supplied_amount': item.supplied_amount,
                    'supplied_date': '',
                    'notes': item.notes,
                }.items()
            },
        })
        self.assertRedirects(response, plan_url)
        first.refresh_from_db()
        self.assertEqual(first.paid_amount, 450)
        self.assertEqual(first.supplied_amount, 250)

        second = plan.installments.exclude(pk=first.pk).get()
        response = self.client.post(plan_url, {
            'action': 'delete_installment', 'installment_id': second.pk,
        })
        self.assertRedirects(response, plan_url)
        self.assertEqual(plan.installments.count(), 1)
        plan.refresh_from_db()
        self.assertEqual(plan.installments_count, 1)

    def test_monthly_rent_supports_multiple_editable_and_deletable_payments(self):
        today = date.today()
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.save()
        academy = Academy.objects.create(
            name='Monthly Installments Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01012345678',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1), contract_end_date=date(today.year, 12, 31),
            subscription_type='fixed', monthly_subscription=2000,
        )
        overview_url = reverse('academy_rent_payments') + f'?month={today:%Y-%m}'
        self.client.get(overview_url)
        payment = AcademyMonthlyRentPayment.objects.get(academy=academy, month=date(today.year, today.month, 1))
        entries_url = reverse('academy_rent_payment_entries', args=[payment.pk])

        for paid, supplied in ((600, 300), (400, 0)):
            response = self.client.post(entries_url, {
                'action': 'add_entry', 'new_paid_amount': paid,
                'new_payment_date': today.isoformat(), 'new_supplied_amount': supplied,
                'new_supplied_date': today.isoformat() if supplied else '', 'new_notes': '',
            })
            self.assertRedirects(response, entries_url + f'?month={today:%Y-%m}')
        payment.refresh_from_db()
        self.assertEqual(payment.entries.count(), 2)
        self.assertEqual(payment.paid_amount, 1000)
        self.assertEqual(payment.supplied_amount, 300)

        entries = list(payment.entries.all())
        payload = {'action': 'save_entries'}
        for index, entry in enumerate(entries):
            payload.update({
                f'entry_{entry.id}_paid_amount': 700 if index == 0 else 400,
                f'entry_{entry.id}_payment_date': today.isoformat(),
                f'entry_{entry.id}_supplied_amount': 350 if index == 0 else 100,
                f'entry_{entry.id}_supplied_date': today.isoformat(),
                f'entry_{entry.id}_notes': 'edited',
            })
        response = self.client.post(entries_url, payload)
        self.assertRedirects(response, entries_url + f'?month={today:%Y-%m}')
        payment.refresh_from_db()
        self.assertEqual(payment.paid_amount, 1100)
        self.assertEqual(payment.supplied_amount, 450)

        response = self.client.post(entries_url, {
            'action': 'delete_entry', 'entry_id': entries[1].pk,
        })
        self.assertRedirects(response, entries_url + f'?month={today:%Y-%m}')
        payment.refresh_from_db()
        self.assertEqual(AcademyRentPaymentEntry.objects.filter(payment=payment).count(), 1)
        self.assertEqual(payment.paid_amount, 700)
        self.assertEqual(payment.supplied_amount, 350)

    def test_financial_disbursement_and_supply_vouchers_render_numbers_and_words(self):
        today = date.today()
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.can_accounts = True
        profile.save()
        JobTitle.objects.create(name='المدير المالي')
        signer = Employee.objects.create(name='أحمد محمود', job_title='المدير المالي')
        sports_manager = Employee.objects.create(name='حسين البيسوني', job_title='المدير الرياضي')
        operations_manager = Employee.objects.create(name='وليد سليمان', job_title='مدير التشغيل')
        expense_category = ExpenseCategory.objects.create(name='مستلزمات تشغيل')

        reports_response = self.client.get(reverse('reports_home'))
        self.assertNotContains(reports_response, reverse('financial_voucher_create', args=['disbursement']))
        self.assertNotContains(reports_response, reverse('financial_voucher_create', args=['supply']))
        accounts_response = self.client.get(reverse('accounts_home'))
        self.assertContains(accounts_response, reverse('financial_voucher_create', args=['disbursement']))
        self.assertContains(accounts_response, reverse('financial_voucher_create', args=['supply']))
        self.assertContains(accounts_response, reverse('financial_voucher_list'))
        self.assertContains(accounts_response, 'accountsSignatureSelector')
        self.assertContains(accounts_response, 'accountsSignatureName')
        self.assertNotContains(accounts_response, 'onclick="printAccounts(false)"')

        disbursement_url = reverse('financial_voucher_create', args=['disbursement'])
        create_screen = self.client.get(disbursement_url)
        self.assertContains(create_screen, 'name="submit_action" value="pdf"')
        self.assertContains(create_screen, 'name="submit_action" value="print"')
        self.assertContains(create_screen, 'voucher-form-header')
        self.assertContains(create_screen, 'مدير النشاط الرياضي')
        self.assertContains(create_screen, sports_manager.name)
        self.assertContains(create_screen, 'مدير التشغيل')
        self.assertContains(create_screen, operations_manager.name)
        self.assertContains(create_screen, 'مستند A5')
        response = self.client.post(disbursement_url, {
            'expense_category': expense_category.pk,
            'amount': 1250,
            'statement': 'شراء مستلزمات تشغيل',
            'voucher_date': today.isoformat(),
            'signature_title': 'المدير المالي',
        })
        voucher = FinancialVoucher.objects.get(voucher_type=FinancialVoucher.TYPE_DISBURSEMENT)
        self.assertRedirects(response, reverse('financial_voucher_detail', args=[voucher.pk]))
        self.assertEqual(voucher.created_by, self.user)
        self.assertEqual(voucher.voucher_number, 'ص-00001')
        self.assertEqual(voucher.signature_name, sports_manager.name)
        self.assertEqual(voucher.amount_in_words, 'ألف ومائتان وخمسون جنيه مصري فقط لا غير')

        detail = self.client.get(reverse('financial_voucher_detail', args=[voucher.pk]))
        self.assertContains(detail, 'أمر صرف مبلغ مالي')
        self.assertContains(detail, '1250 جنيه مصري')
        self.assertContains(detail, voucher.amount_in_words)
        self.assertContains(detail, WEEKDAY_AR[today.weekday()])
        self.assertContains(detail, 'مدير النشاط الرياضي')
        self.assertContains(detail, sports_manager.name)
        self.assertContains(detail, operations_manager.name)
        self.assertContains(detail, 'يتم صرف')
        self.assertContains(detail, 'المبلغ المالي الموضح أدناه اليوم')
        self.assertContains(detail, 'voucher-number-block')
        self.assertContains(detail, 'grid-template-areas:"number . brand" "heading heading heading"')
        self.assertContains(detail, '@page{size:A4 portrait')
        self.assertNotContains(detail, 'تم إنشاء أمر صرف مبلغ مالي بنجاح')
        self.assertContains(detail, 'تصدير PDF')
        self.assertContains(detail, 'window.print()')

        supply_url = reverse('financial_voucher_create', args=['supply'])
        supply_screen = self.client.get(supply_url)
        self.assertContains(supply_screen, 'id="dailyBookingPeriodSection"')
        self.assertContains(supply_screen, 'name="daily_booking_date_from"')
        self.assertContains(supply_screen, 'name="daily_booking_date_to"')
        period_start = today - timedelta(days=6)
        invalid_period = self.client.post(supply_url, {
            'income_sources': [FinancialVoucher.SOURCE_DAILY_BOOKING],
            'daily_booking_date_from': today.isoformat(),
            'daily_booking_date_to': period_start.isoformat(),
            'daily_booking_amount': 2000,
            'amount': 0,
            'voucher_date': today.isoformat(),
        })
        self.assertEqual(invalid_period.status_code, 200)
        self.assertContains(invalid_period, 'تاريخ النهاية يجب ألا يسبق تاريخ البداية')
        self.assertFalse(FinancialVoucher.objects.filter(voucher_type=FinancialVoucher.TYPE_SUPPLY).exists())
        response = self.client.post(supply_url, {
            'income_sources': [FinancialVoucher.SOURCE_DAILY_BOOKING],
            'daily_booking_date_from': period_start.isoformat(),
            'daily_booking_date_to': today.isoformat(),
            'daily_booking_amount': 2000,
            'amount': 0,
            'statement': 'توريد إيراد يومي',
            'voucher_date': today.isoformat(),
            'signature_title': 'المدير المالي',
        })
        supply = FinancialVoucher.objects.get(voucher_type=FinancialVoucher.TYPE_SUPPLY)
        self.assertRedirects(response, reverse('financial_voucher_detail', args=[supply.pk]))
        self.assertEqual(supply.voucher_number, 'ت-00001')
        self.assertEqual(supply.amount_in_words, 'ألفان جنيه مصري فقط لا غير')
        self.assertEqual(supply.daily_booking_date_from, period_start)
        self.assertEqual(supply.daily_booking_date_to, today)
        supply_detail = self.client.get(reverse('financial_voucher_detail', args=[supply.pk]))
        self.assertContains(supply_detail, 'يتم استلام')
        self.assertContains(supply_detail, 'المبلغ المالي الموضح أدناه اليوم')
        self.assertContains(supply_detail, 'فترة الحجز اليومي')
        self.assertContains(supply_detail, period_start.strftime('%d/%m/%Y'))
        self.assertContains(supply_detail, today.strftime('%d/%m/%Y'))
        self.assertNotContains(supply_detail, '>البيان<')
        list_response = self.client.get(reverse('financial_voucher_list'))
        self.assertContains(list_response, voucher.voucher_number)
        self.assertContains(list_response, supply.voucher_number)
        self.assertContains(list_response, 'printVoucherRegister')
        self.assertContains(list_response, 'voucher-register-header')
        self.assertContains(list_response, 'registerSignatureSelector')
        self.assertContains(list_response, 'registerSignatureName')
        self.assertContains(list_response, 'registerEmployeeNames')
        self.assertContains(list_response, 'voucher-register-toolbar')
        self.assertContains(list_response, 'voucher-menu-toggle')
        self.assertContains(list_response, 'id="voucherMenu"')
        self.assertContains(list_response, 'رجوع للحسابات')
        self.assertContains(list_response, 'تصدير PDF')
        self.assertNotContains(list_response, 'printVoucherRegister(false)')
        self.assertContains(list_response, 'مدير التشغيل')

        response = self.client.post(reverse('financial_voucher_update', args=[voucher.pk]), {
            'expense_category': expense_category.pk,
            'amount': voucher.amount,
            'statement': voucher.statement,
            'voucher_date': voucher.voucher_date.isoformat(),
            'signature_title': voucher.signature_title,
            'submit_action': 'pdf',
        })
        expected_print_url = reverse('financial_voucher_detail', args=[voucher.pk]) + '?auto_print=1&pdf=1'
        self.assertRedirects(response, expected_print_url)
        print_detail = self.client.get(expected_print_url)
        self.assertContains(print_detail, "printVoucher(true)")
        self.assertNotContains(print_detail, 'تم تحديث الأمر المالي بنجاح')
        self.assertContains(print_detail, '@media print{.global-messages{display:none!important')

    def test_supply_voucher_supports_multiple_academies_and_calculates_total(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.save(update_fields=['can_accounts'])
        JobTitle.objects.create(name='مدير التوريدات')
        Employee.objects.create(name='موظف التوريدات', job_title='مدير التوريدات')
        academy_one = Academy.objects.create(
            name='أكاديمية النجوم', sport_activity='كرة قدم', company_name='شركة النجوم',
            manager_name='مدير النجوم', manager_phone='01000000101',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=365),
        )
        academy_two = Academy.objects.create(
            name='أكاديمية الأبطال', sport_activity='سباحة', company_name='شركة الأبطال',
            manager_name='مدير الأبطال', manager_phone='01000000102',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=365),
        )
        supply_url = reverse('financial_voucher_create', args=['supply'])
        create_screen = self.client.get(supply_url)
        self.assertContains(create_screen, 'مصادر الدخل')
        self.assertContains(create_screen, 'الأكاديميات الرياضية')
        self.assertContains(create_screen, 'الحجز اليومي')
        self.assertContains(create_screen, 'دخل الكافيتريا')
        self.assertContains(create_screen, 'id="academyIncomeSection"')
        self.assertNotContains(create_screen, 'نوع مبلغ الأكاديميات الرياضية')
        self.assertContains(create_screen, academy_one.name)
        self.assertContains(create_screen, academy_two.name)

        allocations = [
            {'academy_id': academy_one.pk, 'amount': 1250},
            {'academy_id': academy_two.pk, 'amount': 2000},
        ]
        response = self.client.post(supply_url, {
            'income_sources': [
                FinancialVoucher.SOURCE_SPORTS_ACADEMIES,
                FinancialVoucher.SOURCE_DAILY_BOOKING,
                FinancialVoucher.SOURCE_CAFETERIA,
            ],
            'academies': [academy_one.pk, academy_two.pk],
            'academy_allocations': json.dumps(allocations),
            'daily_booking_amount': 300,
            'daily_booking_date_from': date.today().isoformat(),
            'daily_booking_date_to': date.today().isoformat(),
            'cafeteria_amount': 450,
            'cafeteria_date_from': date.today().isoformat(),
            'cafeteria_date_to': date.today().isoformat(),
            'amount': 0,
            'statement': 'توريد إيرادات أكاديميات رياضية',
            'voucher_date': date.today().isoformat(),
            'signature_title': 'مدير التوريدات',
        })
        voucher = FinancialVoucher.objects.get(voucher_type=FinancialVoucher.TYPE_SUPPLY)
        self.assertRedirects(response, reverse('financial_voucher_detail', args=[voucher.pk]))
        self.assertEqual(voucher.income_source, FinancialVoucher.SOURCE_SPORTS_ACADEMIES)
        self.assertEqual(voucher.academy_payment_kind, FinancialVoucher.ACADEMY_PAYMENT_RENT)
        self.assertEqual(voucher.amount, 4000)
        self.assertEqual(voucher.income_allocations.count(), 3)
        saved_allocations = list(voucher.academy_allocations.order_by('amount'))
        self.assertEqual(
            [(row.academy_id, row.amount) for row in saved_allocations],
            [(academy_one.pk, 1250), (academy_two.pk, 2000)],
        )

        detail = self.client.get(reverse('financial_voucher_detail', args=[voucher.pk]))
        self.assertContains(detail, academy_one.name)
        self.assertContains(detail, academy_two.name)
        self.assertContains(detail, academy_one.sport_activity)
        self.assertContains(detail, academy_two.sport_activity)
        self.assertContains(detail, '<th>النشاط</th>', html=True)
        self.assertContains(detail, '1250 جنيه')
        self.assertContains(detail, '2000 جنيه')
        self.assertContains(detail, '4000 جنيه مصري')
        self.assertContains(detail, voucher.amount_in_words)
        self.assertContains(detail, saved_allocations[0].amount_in_words)
        self.assertContains(detail, saved_allocations[1].amount_in_words)

    def test_login_uses_typed_username_without_exposing_user_list(self):
        hidden_user = User.objects.create_user(username='private_operator', password='operator-password')
        self.client.logout()
        response = self.client.get(reverse('login'))
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'placeholder="اكتب اسم المستخدم"')
        self.assertNotContains(response, '<select name="username"')
        self.assertNotContains(response, hidden_user.username)

        response = self.client.post(reverse('login'), {
            'username': hidden_user.username,
            'password': 'operator-password',
        })
        self.assertRedirects(response, reverse('dashboard'))

    def test_dashboard_is_the_direct_login_entry_point_for_anonymous_users(self):
        UserPermission.objects.update_or_create(user=self.user, defaults={'can_dashboard': True})
        self.client.logout()
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertEqual(response.context['next'], 'dashboard')

        response = self.client.post(reverse('dashboard'), {
            'username': self.user.username,
            'password': 'test-password',
            'next': 'dashboard',
        })
        self.assertRedirects(response, reverse('dashboard'))
        dashboard = self.client.get(reverse('dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertTemplateUsed(dashboard, 'academies/dashboard.html')

    def test_admin_can_set_replacement_password_but_hash_is_never_displayed(self):
        target = User.objects.create_user(username='password_reset_user', password='old-secret-password')
        original_hash = target.password
        mismatch_form = EESSUserUpdateForm(data={
            'username': target.username,
            'first_name': target.first_name,
            'email': target.email,
            'is_active': 'on',
            'new_password': 'replacement-password-123',
            'confirm_new_password': 'different-password',
        }, instance=target)
        self.assertFalse(mismatch_form.is_valid())
        self.assertIn('confirm_new_password', mismatch_form.errors)

        form = EESSUserUpdateForm(data={
            'username': target.username,
            'first_name': target.first_name,
            'email': target.email,
            'is_active': 'on',
            'new_password': 'replacement-password-123',
            'confirm_new_password': 'replacement-password-123',
        }, instance=target)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        updated = form.save()
        self.assertNotEqual(updated.password, original_hash)
        self.assertTrue(updated.check_password('replacement-password-123'))

        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])
        password_page = self.client.get(reverse('user_update', args=[target.pk]))
        self.assertContains(password_page, 'id="generateUserPassword"')
        self.assertContains(password_page, 'id="copyUserPassword"')
        self.assertContains(password_page, 'generateStrongPassword')
        self.assertNotContains(password_page, original_hash)
        response = self.client.post(reverse('user_update', args=[target.pk]), {
            'username': target.username,
            'first_name': target.first_name,
            'email': target.email,
            'is_active': 'on',
            'new_password': 'saved-through-user-screen',
            'confirm_new_password': 'saved-through-user-screen',
        })
        self.assertRedirects(response, reverse('user_list'))
        target.refresh_from_db()
        self.assertFalse(target.check_password('replacement-password-123'))
        self.assertTrue(target.check_password('saved-through-user-screen'))
        self.client.logout()
        self.assertFalse(self.client.login(username=target.username, password='replacement-password-123'))
        self.assertTrue(self.client.login(username=target.username, password='saved-through-user-screen'))

    def test_academy_create_and_edit_keep_browser_date_format(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        start = date.today()
        end = start + timedelta(days=30)
        payload = {
            'name': 'أكاديمية اختبار',
            'sport_activity': 'كرة قدم',
            'company_name': 'شركة اختبار',
            'manager_name': 'مدير اختبار',
            'manager_national_id': '',
            'manager_phone': '01000000000',
            'contract_start_date': start.isoformat(),
            'contract_end_date': end.isoformat(),
            'subscription_type': 'fixed',
            'monthly_subscription': 1000,
            'eess_share_percentage': 0,
            'security_deposit': 500,
            'training_schedule_data': json.dumps([{'place': place}]),
            'operation_place': place,
            'notes': '',
        }
        response = self.client.post(reverse('academy_create'), payload)
        self.assertRedirects(response, reverse('academy_list'))
        academy = Academy.objects.get(name='أكاديمية اختبار')
        response = self.client.get(reverse('academy_update', args=[academy.pk]))
        self.assertContains(response, f'value="{start.isoformat()}"')
        self.assertContains(response, f'value="{end.isoformat()}"')

    def test_cafeteria_sale_uses_configured_price_and_inventory_period(self):
        category = CafeteriaCategory.objects.create(code=1, name='مشروبات')
        item = CafeteriaItem.objects.create(
            category=category, code=1, name='مياه', opening_quantity=2,
            purchase_price=5, sale_price=10,
        )
        CafeteriaPurchase.objects.create(
            item=item, purchase_date=date.today(), quantity=8, unit_price=5,
        )
        response = self.client.post(reverse('cafe_sale_list'), {
            'sale_date': date.today().isoformat(),
            'notes': '',
            'order_items': json.dumps([{'item_id': item.pk, 'quantity': 3, 'unit_price': 999}]),
        })
        self.assertRedirects(response, reverse('cafe_sale_list'))
        sale = CafeteriaSale.objects.get(item=item)
        self.assertEqual(sale.unit_price, 10)
        response = self.client.get(reverse('cafe_inventory'), {'preset': 'today'})
        self.assertContains(response, 'جرد الكافيتريا')
        self.assertContains(response, 'المخزون المتاح')
        self.assertContains(response, 'id="inventoryActionsMenu"')
        self.assertContains(response, 'const minimumMenuVisibilityMs = 1000')
        self.assertContains(response, "setupTimedActionsMenu('inventoryActionsMenu')")
        self.assertContains(response, 'id="inventoryFilterForm"')
        self.assertContains(response, 'id="inventorySort"')
        self.assertContains(response, 'الأكثر مبيعًا')
        self.assertContains(response, '<th>الفئة</th>', html=True)
        self.assertContains(response, 'inventoryFilterForm.submit()')
        self.assertNotContains(response, 'عرض الفترة')
        self.assertContains(response, '<td>8</td>', html=True)
        self.assertContains(response, '<td>3</td>', html=True)
        self.assertContains(response, '<td class="fw-bold">7</td>', html=True)

    def test_cafeteria_inventory_can_sort_by_best_selling_or_category(self):
        drinks = CafeteriaCategory.objects.create(code=901, name='مشروبات')
        food = CafeteriaCategory.objects.create(code=902, name='مأكولات')
        water = CafeteriaItem.objects.create(
            category=drinks, code=901, name='مياه', opening_quantity=20,
            purchase_price=5, sale_price=10,
        )
        sandwich = CafeteriaItem.objects.create(
            category=food, code=902, name='ساندوتش', opening_quantity=20,
            purchase_price=10, sale_price=20,
        )
        CafeteriaSale.objects.create(
            item=water, sale_date=date.today(), quantity=2, unit_price=10,
        )
        CafeteriaSale.objects.create(
            item=sandwich, sale_date=date.today(), quantity=7, unit_price=20,
        )

        response = self.client.get(reverse('cafe_inventory'), {
            'preset': 'today',
            'sort': 'best_selling',
        })
        self.assertEqual(response.context['sort_by'], 'best_selling')
        sorted_items = [row['item'] for row in response.context['rows']]
        self.assertLess(sorted_items.index(sandwich), sorted_items.index(water))

        response = self.client.get(reverse('cafe_inventory'), {
            'preset': 'today',
            'sort': 'category',
        })
        self.assertEqual(response.context['sort_by'], 'category')
        sorted_items = [row['item'] for row in response.context['rows']]
        self.assertLess(sorted_items.index(water), sorted_items.index(sandwich))

    def test_cafeteria_sales_and_items_use_requested_action_menus(self):
        sales_page = self.client.get(reverse('cafe_sale_list'))
        self.assertEqual(sales_page.status_code, 200)
        self.assertContains(sales_page, 'class="cafe-actions-menu"')
        self.assertNotContains(sales_page, reverse('cafe_category_list'))
        self.assertNotContains(sales_page, reverse('cafe_cash_supply_create'))

        items_page = self.client.get(reverse('cafe_item_list'))
        self.assertEqual(items_page.status_code, 200)
        self.assertContains(items_page, 'id="itemActionsMenu"')
        self.assertContains(items_page, 'aria-label="فتح قائمة إجراءات أصناف الكافيتريا"')
        self.assertContains(items_page, reverse('cafe_sale_list'))
        self.assertContains(items_page, reverse('cafe_purchase_list'))
        self.assertContains(items_page, reverse('cafe_inventory'))
        self.assertContains(items_page, reverse('cafe_item_create'))
        self.assertNotContains(items_page, reverse('cafe_category_list'))

    def test_cafeteria_cash_ignores_expenses_and_deducts_cafeteria_supply_voucher(self):
        today = date.today()
        category = CafeteriaCategory.objects.create(code=903, name='اختبار كاش الكافيتريا')
        item = CafeteriaItem.objects.create(
            category=category, code=903, name='صنف اختبار الكاش',
            opening_quantity=20, purchase_price=100, sale_price=100,
        )
        CafeteriaSale.objects.create(
            item=item, sale_date=today, quantity=10, unit_price=100,
        )
        CafeteriaPurchase.objects.create(
            item=item, purchase_date=today, quantity=3, unit_price=100,
        )
        CafeteriaOperatingExpense.objects.create(
            expense_date=today, title='تشغيل اختبار', amount=150, created_by=self.user,
        )
        expense_category = ExpenseCategory.objects.create(name='مشتروات أصناف الكافيتريا')
        MonthlyExpense.objects.create(
            category=expense_category, title=expense_category.name,
            expense_month=today, amount=75,
        )
        voucher = FinancialVoucher.objects.create(
            voucher_type=FinancialVoucher.TYPE_SUPPLY,
            amount=200,
            statement='توريد دخل الكافيتريا',
            voucher_date=today,
            signature_title='مدير التشغيل',
            created_by=self.user,
        )
        FinancialVoucherIncomeAllocation.objects.create(
            voucher=voucher,
            source=FinancialVoucher.SOURCE_CAFETERIA,
            amount=200,
        )

        response = self.client.get(reverse('cafe_inventory'), {'preset': 'today'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cafeteria_cash'], 800)

    def test_cafeteria_staff_prices_are_saved_and_used_for_staff_orders(self):
        category = CafeteriaCategory.objects.create(code=813, name='Staff prices')
        item = CafeteriaItem.objects.create(
            category=category, code=813, name='Staff item', opening_quantity=10,
            purchase_price=5, sale_price=20, staff_sale_price=15,
        )

        response = self.client.get(reverse('cafe_sale_prices'))
        self.assertContains(response, 'سعر البيع Staff')
        self.assertContains(response, f'name="staff_price_{item.id}"')

        response = self.client.post(reverse('cafe_sale_prices'), {
            f'price_{item.id}': 22,
            f'staff_price_{item.id}': 14,
        })
        self.assertRedirects(response, reverse('cafe_item_list'))
        item.refresh_from_db()
        self.assertEqual(item.sale_price, 22)
        self.assertEqual(item.staff_sale_price, 14)

        response = self.client.post(reverse('cafe_sale_list'), {
            'sale_date': date.today().isoformat(),
            'checkout_action': 'sale',
            'is_staff_order': '1',
            'order_items': json.dumps([{
                'item_id': item.pk,
                'quantity': 2,
                'unit_price': 999,
            }]),
        })
        self.assertRedirects(response, reverse('cafe_sale_list'))
        sale = CafeteriaSale.objects.get(item=item)
        self.assertTrue(sale.is_staff_sale)
        self.assertEqual(sale.unit_price, 14)
        self.assertEqual(sale.total_amount, 28)

        response = self.client.get(reverse('cafe_sale_list'))
        self.assertContains(response, 'id="staffPricing"')
        self.assertContains(response, '"staff_sale_price": 14')
        self.assertContains(response, 'Staff')

    def test_cafeteria_sales_history_shows_all_selected_day_sales_newest_first(self):
        today = date.today()
        yesterday = today - timedelta(days=1)
        category = CafeteriaCategory.objects.create(code=812, name='Sales History')
        item = CafeteriaItem.objects.create(
            category=category, code=812, name='History Item', opening_quantity=100,
            purchase_price=5, sale_price=10,
        )
        old_sale = CafeteriaSale.objects.create(
            item=item, sale_date=yesterday, quantity=1, unit_price=10,
        )
        today_sales = [
            CafeteriaSale.objects.create(
                item=item, sale_date=today, quantity=index + 1, unit_price=10,
            )
            for index in range(55)
        ]

        response = self.client.get(reverse('cafe_sale_list'))
        displayed_sales = list(response.context['sales'])
        self.assertEqual(len(displayed_sales), 55)
        self.assertEqual(displayed_sales[0], today_sales[-1])
        self.assertEqual(displayed_sales[-1], today_sales[0])
        self.assertNotIn(old_sale, displayed_sales)
        self.assertEqual(response.context['history_date'], today)

        response = self.client.get(reverse('cafe_sale_list'), {
            'history_date': yesterday.isoformat(),
        })
        self.assertEqual(list(response.context['sales']), [old_sale])
        self.assertEqual(response.context['history_date'], yesterday)
        self.assertContains(response, 'اختيار اليوم')

    def test_cafeteria_sale_addon_uses_configured_price_and_updates_order_total(self):
        category = CafeteriaCategory.objects.create(code=811, name='مشروبات الإضافات')
        item = CafeteriaItem.objects.create(
            category=category,
            code=1,
            name='قهوة تركي',
            opening_quantity=10,
            purchase_price=10,
            sale_price=25,
        )
        addon = CafeteriaAddon.objects.create(name='لبن', sale_price=8)

        response = self.client.post(reverse('cafe_sale_list'), {
            'sale_date': date.today().isoformat(),
            'notes': '',
            'order_items': json.dumps([{
                'item_id': item.pk,
                'quantity': 2,
                'unit_price': 999,
                'addon_id': addon.pk,
                'addon_quantity': 3,
                'addon_unit_price': 999,
            }]),
        })

        self.assertRedirects(response, reverse('cafe_sale_list'))
        sale = CafeteriaSale.objects.get(item=item)
        self.assertEqual(sale.unit_price, 25)
        self.assertEqual(sale.addon, addon)
        self.assertEqual(sale.addon_name, 'لبن')
        self.assertEqual(sale.addon_quantity, 3)
        self.assertEqual(sale.addon_unit_price, 8)
        self.assertEqual(sale.total_amount, 74)
        self.assertEqual(sale.estimated_profit, 54)

        addon.delete()
        sale.refresh_from_db()
        self.assertIsNone(sale.addon)
        self.assertEqual(sale.addon_name, 'لبن')
        self.assertEqual(sale.total_amount, 74)

    def test_cafeteria_settings_contains_addons_management(self):
        response = self.client.get(reverse('cafe_settings'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'الإضافات')
        self.assertContains(response, reverse('cafe_addon_list'))

    def test_cafeteria_hospitality_deducts_stock_and_appears_in_report(self):
        self.user.is_staff = True
        self.user.is_superuser = True
        self.user.save(update_fields=['is_staff', 'is_superuser'])
        board_member = Shareholder.objects.create(
            name='عضو مجلس الإدارة',
            job_title='عضو مجلس الإدارة',
        )
        category = CafeteriaCategory.objects.create(code=901, name='ضيافة')
        item = CafeteriaItem.objects.create(
            category=category,
            code=1,
            name='مياه معدنية',
            opening_quantity=10,
            purchase_price=5,
            sale_price=15,
        )

        response = self.client.post(reverse('cafe_sale_list'), {
            'sale_date': '2026-07-28',
            'order_items': json.dumps([{'item_id': item.pk, 'quantity': 2}]),
            'checkout_action': 'hospitality',
            'hospitality_board_member': board_member.pk,
            'hospitality_employee_name': 'موظف الاختبار',
        })

        self.assertRedirects(response, reverse('cafe_sale_list'))
        hospitality = CafeteriaHospitality.objects.get()
        line = CafeteriaHospitalityItem.objects.get(hospitality=hospitality)
        self.assertEqual(hospitality.board_member, board_member)
        self.assertEqual(hospitality.employee_name, 'موظف الاختبار')
        self.assertEqual(line.item, item)
        self.assertEqual(line.quantity, 2)
        self.assertEqual(line.unit_price, 15)
        self.assertEqual(hospitality.total_amount, 30)
        self.assertFalse(CafeteriaSale.objects.filter(item=item).exists())
        item.refresh_from_db()
        self.assertEqual(item.stock_quantity, 8)

        report = self.client.get(reverse('reports_home'), {
            'report_type': 'cafeteria',
            'section': 'hospitality',
            'range_mode': 'custom',
            'date_from': '2026-07-28',
            'date_to': '2026-07-28',
        })
        self.assertEqual(report.status_code, 200)
        self.assertContains(report, 'عضو مجلس الإدارة')
        self.assertContains(report, 'موظف الاختبار')
        self.assertContains(report, 'مياه معدنية')
        self.assertContains(report, '30')

    def test_cafeteria_stock_adjustment_replaces_old_balance_and_appears_in_sales(self):
        today = date.today()
        category = CafeteriaCategory.objects.create(code=77, name='Stock adjustment')
        item = CafeteriaItem.objects.create(
            category=category, code=1, name='Adjusted item', opening_quantity=10,
            purchase_price=5, sale_price=10,
        )
        CafeteriaPurchase.objects.create(item=item, purchase_date=today, quantity=5, unit_price=5)
        CafeteriaSale.objects.create(item=item, sale_date=today, quantity=3, unit_price=10)
        self.assertEqual(item.stock_quantity, 12)

        response = self.client.post(reverse('cafe_stock_adjust'), {
            f'quantity_{item.id}': 40,
        })
        self.assertRedirects(response, reverse('cafe_item_list'))
        item.refresh_from_db()
        self.assertEqual(item.stock_quantity, 40)

        CafeteriaPurchase.objects.create(item=item, purchase_date=today, quantity=2, unit_price=5)
        CafeteriaSale.objects.create(item=item, sale_date=today, quantity=1, unit_price=10)
        item.refresh_from_db()
        self.assertEqual(item.stock_quantity, 41)

        response = self.client.get(reverse('cafe_item_list'))
        self.assertContains(response, 'المخزون المتاح')
        self.assertContains(response, '<td>41</td>', html=True)
        response = self.client.get(reverse('cafe_inventory'), {'preset': 'today'})
        self.assertContains(response, '<td class="fw-bold">41</td>', html=True)
        response = self.client.get(reverse('cafe_stock_adjust'))
        self.assertContains(response, f'name="quantity_{item.id}" value="41"')
        response = self.client.get(reverse('cafe_sale_list'))
        self.assertContains(response, 'id="stock_quantity_display"')
        self.assertContains(response, '"stock_quantity": 41')

    def test_cafeteria_item_edit_includes_and_saves_sale_price(self):
        category = CafeteriaCategory.objects.create(code=78, name='Prices')
        item = CafeteriaItem.objects.create(
            category=category, code=2, name='Priced item', opening_quantity=5,
            purchase_price=6, sale_price=10,
        )
        response = self.client.get(reverse('cafe_item_update', args=[item.pk]))
        self.assertContains(response, 'id="id_sale_price"')
        self.assertContains(response, 'value="10"')

        response = self.client.post(reverse('cafe_item_update', args=[item.pk]), {
            'category': category.pk,
            'code': item.code,
            'name': item.name,
            'opening_quantity': item.opening_quantity,
            'purchase_price': item.purchase_price,
            'sale_price': 15,
            'notes': '',
        })
        self.assertRedirects(response, reverse('cafe_item_list'))
        item.refresh_from_db()
        self.assertEqual(item.sale_price, 15)

    def test_variable_academy_accepts_multiple_intervals_in_same_day(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        selected_date = date.today()
        day_name = WEEKDAY_AR[selected_date.weekday()]
        schedule = [
            {'place': place, 'day': day_name, 'start_time': TIME_CHOICES[0][0], 'end_time': TIME_CHOICES[2][0], 'hourly_rent': 100},
            {'place': place, 'day': day_name, 'start_time': TIME_CHOICES[4][0], 'end_time': TIME_CHOICES[6][0], 'hourly_rent': 200},
        ]
        form = AcademyForm(data={
            'name': 'أكاديمية مواعيد متعددة', 'sport_activity': 'كرة قدم',
            'company_name': 'شركة اختبار', 'manager_name': 'مدير اختبار',
            'manager_phone': '01000000001', 'contract_start_date': selected_date.isoformat(),
            'contract_end_date': selected_date.isoformat(), 'subscription_type': 'variable',
            'monthly_subscription': 0, 'variable_rent_type': 'hour', 'variable_rent_value': 0,
            'eess_share_percentage': 0, 'security_deposit': 0,
            'training_schedule_data': json.dumps(schedule), 'operation_place': [place],
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())
        academy = form.save()
        occurrences = _academy_schedule_occurrences_for_date(academy, selected_date)
        self.assertEqual(len(occurrences), 4)
        with self.assertNumQueries(3):
            calculated_income = _calculate_variable_income_by_facility(
                academy,
                selected_date.year,
                selected_date.month,
            )
        self.assertEqual(calculated_income, 300)

    def test_fixed_academy_can_save_optional_schedule_without_variable_pricing(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        selected_date = date.today()
        day_name = WEEKDAY_AR[selected_date.weekday()]
        schedule = [{
            'place': place,
            'day': day_name,
            'start_time': TIME_CHOICES[0][0],
            'end_time': TIME_CHOICES[2][0],
            'hourly_rent': 9999,
        }]
        form = AcademyForm(data={
            'name': 'Fixed schedule academy', 'sport_activity': 'كرة قدم',
            'company_name': 'Test company', 'manager_name': 'Test manager',
            'manager_phone': '01000000003', 'contract_start_date': selected_date.isoformat(),
            'contract_end_date': (selected_date + timedelta(days=30)).isoformat(),
            'subscription_type': 'fixed', 'monthly_subscription': 1200,
            'variable_rent_type': 'hour', 'variable_rent_value': 9999,
            'eess_share_percentage': 0, 'security_deposit': 0,
            'training_schedule_data': json.dumps(schedule), 'operation_place': [place],
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())
        academy = form.save()

        self.assertEqual(academy.training_schedule, [{
            'place': place, 'day': day_name,
            'start_time': TIME_CHOICES[0][0], 'end_time': TIME_CHOICES[2][0],
            'hourly_rent': 0,
        }])
        self.assertEqual(academy.training_days, day_name)
        self.assertEqual(len(academy.training_hours_list), 2)
        self.assertEqual(academy.variable_rent_type, '')
        self.assertEqual(academy.variable_rent_value, 0)
        self.assertEqual(academy.fixed_rent_for_month(selected_date.year, selected_date.month), 1200)
        self.assertEqual(
            _calculate_variable_income_by_facility(academy, selected_date.year, selected_date.month),
            1200,
        )
        self.assertEqual(len(_academy_schedule_occurrences_for_date(academy, selected_date)), 2)
        self.assertEqual(
            _academy_schedule_occurrences_for_date(academy, selected_date + timedelta(days=1)),
            [],
        )

    def test_fixed_schedule_conflicts_only_with_its_selected_times(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        selected_date = date.today()
        day_name = WEEKDAY_AR[selected_date.weekday()]
        common = {
            'sport_activity': 'كرة قدم', 'company_name': 'Test company',
            'manager_name': 'Test manager', 'manager_phone': '01000000004',
            'contract_start_date': selected_date.isoformat(),
            'contract_end_date': (selected_date + timedelta(days=30)).isoformat(),
            'subscription_type': 'fixed', 'monthly_subscription': 1200,
            'eess_share_percentage': 0, 'security_deposit': 0, 'operation_place': [place],
        }
        first_schedule = [{
            'place': place, 'day': day_name,
            'start_time': TIME_CHOICES[0][0], 'end_time': TIME_CHOICES[2][0],
        }]
        first_form = AcademyForm(data={
            **common, 'name': 'First fixed schedule',
            'training_schedule_data': json.dumps(first_schedule),
        })
        self.assertTrue(first_form.is_valid(), first_form.errors.as_json())
        first_form.save()
        second_schedule = [{
            'place': place, 'day': day_name,
            'start_time': TIME_CHOICES[3][0], 'end_time': TIME_CHOICES[5][0],
        }]
        second_form = AcademyForm(data={
            **common, 'name': 'Second fixed schedule',
            'training_schedule_data': json.dumps(second_schedule),
        })
        self.assertTrue(second_form.is_valid(), second_form.errors.as_json())

    def test_schedule_effective_date_blends_old_and_new_variable_rent_in_same_month(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        month_start = date(2026, 10, 1)
        month_end = date(2026, 10, 31)
        effective_date = date(2026, 10, 16)
        old_day = WEEKDAY_AR[0]
        new_day = WEEKDAY_AR[2]
        old_schedule = [{
            'place': place, 'day': old_day,
            'start_time': TIME_CHOICES[0][0], 'end_time': TIME_CHOICES[2][0],
            'hourly_rent': 100,
        }]
        new_schedule = [{
            'place': place, 'day': new_day,
            'start_time': TIME_CHOICES[4][0], 'end_time': TIME_CHOICES[6][0],
            'hourly_rent': 200,
        }]
        academy = Academy.objects.create(
            name='Effective schedule academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000111', operation_place=place,
            contract_start_date=month_start, contract_end_date=month_end,
            subscription_type='variable', variable_rent_type='hour', variable_rent_value=50,
            training_days=old_day, training_schedule=old_schedule,
            training_schedule_effective_date=month_start,
        )
        form = AcademyForm(data={
            'name': academy.name, 'sport_activity': academy.sport_activity,
            'company_name': academy.company_name, 'manager_name': academy.manager_name,
            'manager_phone': academy.manager_phone, 'contract_start_date': month_start.isoformat(),
            'contract_end_date': month_end.isoformat(), 'subscription_type': 'variable',
            'variable_rent_type': 'hour', 'variable_rent_value': 50,
            'eess_share_percentage': 0, 'security_deposit': 0,
            'training_schedule_data': json.dumps(new_schedule), 'operation_place': [place],
            'schedule_effective_date': effective_date.isoformat(),
        }, instance=academy)
        self.assertTrue(form.is_valid(), form.errors.as_json())
        academy = form.save()

        self.assertEqual(academy.training_schedule_effective_date, effective_date)
        self.assertEqual(academy.training_schedule_history, [{
            'effective_date': month_start.isoformat(), 'schedule': old_schedule,
        }])
        self.assertEqual(academy.training_schedule_for_date(date(2026, 10, 15)), old_schedule)
        self.assertEqual(academy.training_schedule_for_date(effective_date), new_schedule)
        old_sessions = sum(
            1 for day_number in range(1, effective_date.day)
            if date(2026, 10, day_number).weekday() == 0
        )
        new_sessions = sum(
            1 for day_number in range(effective_date.day, 32)
            if date(2026, 10, day_number).weekday() == 2
        )
        expected_rent = (old_sessions * 100) + (new_sessions * 200)
        self.assertEqual(_calculate_variable_income_by_facility(academy, 2026, 10), expected_rent)

    def test_schedule_effective_date_is_rendered_as_calendar_and_validated(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        academy = Academy.objects.create(
            name='Schedule date academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000112', operation_place=place,
            contract_start_date=date(2026, 10, 1), contract_end_date=date(2027, 6, 30),
            subscription_type='fixed', monthly_subscription=1000,
            training_schedule=[{'place': place}],
            training_schedule_effective_date=date(2026, 10, 1),
        )
        page = self.client.get(reverse('academy_update', args=[academy.pk]))
        self.assertContains(page, 'name="schedule_effective_date"')
        self.assertContains(page, 'type="date"')
        self.assertContains(page, 'تاريخ التطبيق')
        form = AcademyForm(data={
            'name': academy.name, 'sport_activity': academy.sport_activity,
            'company_name': academy.company_name, 'manager_name': academy.manager_name,
            'manager_phone': academy.manager_phone, 'contract_start_date': '2026-10-01',
            'contract_end_date': '2027-06-30', 'subscription_type': 'fixed',
            'monthly_subscription': 1000, 'eess_share_percentage': 0, 'security_deposit': 0,
            'training_schedule_data': json.dumps([{'place': place}]), 'operation_place': [place],
            'schedule_effective_date': '2026-09-30',
        }, instance=academy)
        self.assertFalse(form.is_valid())
        self.assertIn('schedule_effective_date', form.errors)

    def test_revenue_share_academy_saves_schedule_without_hourly_rent(self):
        place = OPERATION_PLACE_CHOICES[0][0]
        selected_date = date.today()
        day_name = WEEKDAY_AR[selected_date.weekday()]
        schedule = [{
            'place': place,
            'day': day_name,
            'start_time': TIME_CHOICES[0][0],
            'end_time': TIME_CHOICES[2][0],
        }]
        form = AcademyForm(data={
            'name': 'Revenue share schedule academy', 'sport_activity': 'كرة قدم',
            'company_name': 'Test company', 'manager_name': 'Test manager',
            'manager_phone': '01000000002', 'contract_start_date': selected_date.isoformat(),
            'contract_end_date': selected_date.isoformat(), 'subscription_type': 'revenue_share',
            'monthly_subscription': 0, 'variable_rent_type': '', 'variable_rent_value': 0,
            'eess_share_percentage': 40, 'security_deposit': 0,
            'training_schedule_data': json.dumps(schedule), 'operation_place': [place],
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())
        academy = form.save()
        self.assertEqual(academy.operation_place, place)
        self.assertEqual(academy.training_days, day_name)
        self.assertEqual(len(academy.training_schedule), 1)
        self.assertEqual(academy.training_schedule[0]['hourly_rent'], 0)
        occurrences = _academy_schedule_occurrences_for_date(academy, selected_date)
        self.assertEqual(len(occurrences), 2)
        self.assertTrue(all(row['place'] == place for row in occurrences))
        self.assertTrue(all(row['hourly_rent'] == 0 for row in occurrences))

    def test_operation_keeps_football_fields_with_partially_configured_facilities(self):
        branch = Branch.objects.create(name='BICC operation branch', short_name='BICC')
        Facility.objects.create(
            branch=branch,
            name='حمام السباحة',
            facility_type='other',
        )
        session = self.client.session
        session['active_branch_id'] = branch.pk
        session.save()

        response = self.client.get(reverse('operation_screen'), {
            'date': date.today().isoformat(),
            'period': 'evening',
            'branch_id': str(branch.pk),
        })

        self.assertEqual(response.status_code, 200)
        places = [row['place'] for row in response.context['rows']]
        self.assertIn(OPERATION_SCREEN_PLACES[0], places)
        self.assertIn(OPERATION_SCREEN_PLACES[1], places)
        self.assertIn('حمام السباحة', places)
        self.assertEqual(len(places), len({_norm_place.casefold() for _norm_place in places}))

    def test_daily_booking_checkout_from_operation(self):
        booking = DailyBooking.objects.create(
            venue=OPERATION_PLACE_CHOICES[0][0], booking_date=date.today(),
            start_time=TIME_CHOICES[0][0], end_time=TIME_CHOICES[1][0],
            customer_name='عميل اختبار', customer_phone='01111111111',
            players_count=1, amount=200, advance_payment=50,
            total_amount=200, remaining_amount=150,
        )
        operation_response = self.client.get(reverse('operation_screen'), {'date': date.today().isoformat(), 'period': 'all'})
        self.assertContains(operation_response, 'operation-tooltip')
        self.assertContains(operation_response, 'operation-entry-data')
        self.assertContains(operation_response, 'عميل اختبار')
        response = self.client.post(reverse('operation_card_action'), {
            'action': 'checkout', 'item_type': 'daily', 'item_id': booking.pk,
            'date': date.today().isoformat(), 'period': 'all',
        })
        self.assertEqual(response.status_code, 302)
        checkout = DailyBookingCheckout.objects.get(booking=booking)
        self.assertEqual(checkout.total_amount, 200)
        self.assertEqual(checkout.remaining_amount, 150)

    def test_cancelled_variable_academy_slot_becomes_bookable_and_reduces_rent(self):
        selected_date = date.today()
        place = OPERATION_PLACE_CHOICES[0][0]
        day_name = WEEKDAY_AR[selected_date.weekday()]
        academy = Academy.objects.create(
            name='Cancelled Slot Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000777', operation_place=place,
            contract_start_date=selected_date, contract_end_date=selected_date,
            subscription_type='variable', variable_rent_type='hour', variable_rent_value=500,
            training_schedule=[{
                'place': place, 'day': day_name,
                'start_time': TIME_CHOICES[0][0], 'end_time': TIME_CHOICES[2][0],
                'hourly_rent': 500,
            }],
        )
        self.assertEqual(
            _calculate_variable_income_by_facility(academy, selected_date.year, selected_date.month),
            500,
        )

        response = self.client.post(reverse('operation_card_action'), {
            'action': 'delete', 'item_type': 'academy', 'item_id': academy.pk,
            'date': selected_date.isoformat(), 'period': 'all',
            'original_place': place, 'original_slot_index': 0,
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(AcademyOperationOverride.objects.get(academy=academy).is_deleted)
        self.assertEqual(
            _calculate_variable_income_by_facility(academy, selected_date.year, selected_date.month),
            250,
        )

        def booking_form(start_time, end_time):
            return DailyBookingForm(data={
                'customer_code': '', 'customer_name': 'Replacement Customer',
                'customer_phone': '01010000777', 'national_id': '', 'players_count': 1,
                'amount': 300, 'advance_payment': 0, 'total_amount': 0, 'remaining_amount': 0,
                'venue': place, 'booking_date': selected_date.isoformat(),
                'booking_dates': selected_date.isoformat(),
                'booking_date_times': json.dumps([{
                    'date': selected_date.isoformat(),
                    'start_time': start_time, 'end_time': end_time,
                }]),
                'start_time': start_time, 'end_time': end_time, 'notes': '',
            })

        cancelled_slot = booking_form(TIME_CHOICES[0][0], TIME_CHOICES[1][0])
        occupied_slot = booking_form(TIME_CHOICES[1][0], TIME_CHOICES[2][0])
        self.assertTrue(cancelled_slot.is_valid(), cancelled_slot.errors.as_json())
        self.assertFalse(occupied_slot.is_valid())

    def test_operation_daily_expense_records_user_and_is_in_reports(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_report_expenses = True
        profile.save()
        today = date.today()

        operation_response = self.client.get(reverse('operation_screen'), {'date': today.isoformat()})
        expected_create_url = reverse('daily_expense_create') + f'?date={today.isoformat()}'
        self.assertContains(operation_response, expected_create_url)
        self.assertNotContains(operation_response, reverse('daily_income') + f'?date={today.isoformat()}')

        response = self.client.post(reverse('daily_expense_create') + f'?date={today.isoformat()}', {
            'title': 'مصروف اختبار يومي',
            'expense_date': today.isoformat(),
            'amount': 125,
            'notes': 'اختبار اسم المدخل',
        })
        self.assertRedirects(response, reverse('daily_expense_list'))
        expense = DailyExpense.objects.get(title='مصروف اختبار يومي')
        self.assertEqual(expense.created_by, self.user)

        report_response = self.client.get(reverse('reports_home'), {
            'report_type': 'daily_expenses',
            'month': today.strftime('%Y-%m'),
        })
        self.assertContains(report_response, 'مصروف اختبار يومي')
        self.assertContains(report_response, self.user.username)

        old_module_response = self.client.get(reverse('daily_income'))
        self.assertRedirects(
            old_module_response,
            '/reports/?report_type=monthly_income',
            fetch_redirect_response=False,
        )

    def test_reports_hub_contains_only_requested_management_reports(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.save()
        today = date.today()
        Employee.objects.create(name='موظف تقرير', job_title='مشغل', salary=5000)
        academy = Academy.objects.create(
            name='أكاديمية تقرير', sport_activity='كرة قدم', company_name='شركة تقرير',
            manager_name='مدير تقرير', manager_phone='01000000123',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1), contract_end_date=date(today.year, 12, 31),
            subscription_type='fixed', monthly_subscription=1000,
        )
        ended_academy = Academy.objects.create(
            name='أكاديمية منتهية', sport_activity='كرة سلة', company_name='شركة منتهية',
            manager_name='مدير سابق', manager_phone='01000000999',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year - 1, 1, 1),
            contract_end_date=date(today.year - 1, 12, 31),
            subscription_type='fixed', monthly_subscription=800,
        )
        report_coach = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_COACH, name='مدرب تقرير',
            job_title='مدرب رئيسي', photo_data=b'photo-bytes', photo_content_type='image/png',
        )
        AcademyMonthlyRentPayment.objects.create(
            academy=academy, month=date(today.year, today.month, 1),
            expected_amount=1000, paid_amount=700, supplied_amount=500,
            payment_date=today, supplied_date=today,
        )
        MonthlyExpense.objects.create(title='مصروف شهري تقرير', expense_month=date(today.year, today.month, 1), amount=200)
        DailyExpense.objects.create(title='مصروف يومي تقرير', expense_date=today, amount=100, created_by=self.user)
        OperatingExpense.objects.create(title='مصروف تشغيل تقرير', expense_date=today, amount=50, notes='ملاحظة تشغيل')
        booking = DailyBooking.objects.create(
            venue=OPERATION_PLACE_CHOICES[0][0], booking_date=today,
            start_time=TIME_CHOICES[0][0], end_time=TIME_CHOICES[2][0],
            customer_name='عميل تقرير الدخل', customer_phone='01100000123',
            total_amount=300, advance_payment=300, remaining_amount=0,
        )
        DailyBookingCheckout.objects.create(
            booking=booking, income_date=today, customer_name=booking.customer_name,
            customer_phone=booking.customer_phone, venue=booking.venue,
            booking_date=today, start_time=booking.start_time, end_time=booking.end_time,
            total_amount=300, advance_payment=300, remaining_amount=0,
        )
        category = CafeteriaCategory.objects.create(code=901, name='فئة تقرير')
        item = CafeteriaItem.objects.create(
            category=category, code=1, name='صنف إحصائيات', opening_quantity=0,
            purchase_price=10, sale_price=20,
        )
        CafeteriaPurchase.objects.create(item=item, purchase_date=today, quantity=5, unit_price=10)
        CafeteriaSale.objects.create(item=item, sale_date=today, quantity=3, unit_price=20)

        default_response = self.client.get(reverse('reports_home'))
        self.assertEqual(default_response.context['report_type'], 'monthly_income')
        self.assertEqual(default_response.context['allowed_report_options'][0], ('monthly_income', 'التقرير العام'))
        self.assertContains(default_response, '<option value="monthly_income" selected>التقرير العام</option>', html=True)

        response = self.client.get(reverse('reports_home'), {'report_type': 'board_members'})
        self.assertNotContains(response, 'أعضاء مجلس الإدارة')
        self.assertEqual(response.context['report_type'], 'academies')
        self.assertEqual(len(response.context['allowed_report_options']), 8)
        for label in ['التقرير العام', 'التقرير الخاص', 'التحليل الإحصائي', 'بيانات الموظفين', 'بيانات الأكاديميات', 'المصروفات', 'الكافيتريا']:
            self.assertContains(response, label)
        self.assertNotContains(response, 'تقرير المرتبات الشهرية والبونص')
        self.assertNotContains(response, 'تقرير مبالغ التأمين')
        self.assertContains(response, 'تصدير PDF')
        self.assertContains(response, 'طباعة')
        self.assertContains(response, 'name="signature_title"')
        self.assertContains(response, 'print-report-header')

        response = self.client.get(reverse('reports_home'), {
            'report_type': 'academies', 'academy_id': academy.pk, 'section': 'staff',
        })
        self.assertContains(response, 'أكاديمية تقرير')
        self.assertContains(response, 'بيانات المدربين والإداريين')
        self.assertContains(response, 'بيانات اللاعبين')
        self.assertContains(response, 'كروت التعارف')
        self.assertContains(response, report_coach.name)
        self.assertContains(response, report_coach.job_title)
        self.assertContains(response, reverse('academy_member_qr', args=[academy.pk, report_coach.pk]))
        self.assertContains(response, 'data:image/png;base64,')

        response = self.client.get(reverse('reports_home'), {
            'report_type': 'monthly_income', 'month': today.strftime('%Y-%m'),
            'section': 'expected', 'signature_title': 'مشغل',
        })
        for heading in ('الأكاديميات', 'الحجز اليومي', 'دخل الكافيتريا', 'المصروفات', 'صافي الدخل'):
            self.assertContains(response, f'class="fs-5">{heading}</th>')
        self.assertNotContains(response, 'الجزء الأول:')
        self.assertNotContains(response, 'عرض التقرير')
        self.assertContains(response, 'name="range_mode"')
        self.assertContains(response, 'عن فترة محددة')
        self.assertContains(response, 'report-filter-grid')
        self.assertContains(response, 'name="signature_title"')
        self.assertContains(response, '<option value="مشغل" selected>مشغل</option>', html=True)
        self.assertEqual(response.context['signature_title'], 'مشغل')
        self.assertContains(response, 'id="printSignatureTitle" class="fw-bold">مشغل</div>')
        self.assertContains(response, 'onchange="this.form.submit()"')
        self.assertContains(response, 'أكاديمية تقرير')
        self.assertNotContains(response, 'مصروف تشغيل تقرير')
        self.assertNotContains(response, 'incomeCafeteriaPurchaseDetails')
        self.assertContains(response, 'id="incomeDailyBookingDetails" class="cafeteria-detail-row d-none"')
        self.assertContains(response, 'id="incomeCafeteriaSalesDetails" class="cafeteria-detail-row d-none"')
        self.assertContains(response, 'إجمالي الحجز اليومي خلال الفترة')
        self.assertContains(response, 'إجمالي دخل الكافيتريا خلال الفترة')
        self.assertContains(response, WEEKDAY_AR[today.weekday()])
        self.assertEqual(response.context['income_expected_total'], 1000)
        self.assertEqual(response.context['income_paid_total'], 700)
        self.assertEqual(response.context['income_supplied_total'], 500)
        self.assertEqual(response.context['income_daily_booking_total'], 300)
        self.assertEqual(response.context['income_cafeteria_total'], 60)
        self.assertEqual(response.context['income_expenses_total'], 350)
        self.assertEqual(response.context['income_total'], 860)
        self.assertEqual(response.context['income_net_total'], 510)

        special_academy = self.client.get(reverse('reports_home'), {
            'report_type': 'special_report', 'month': today.strftime('%Y-%m'),
            'special_source': 'academies', 'special_academy': academy.pk,
        })
        self.assertEqual(special_academy.context['special_academy_total'], 700)
        self.assertContains(special_academy, 'التقرير الخاص')
        self.assertContains(special_academy, 'أكاديمية تقرير')
        self.assertContains(special_academy, 'أكاديمية منتهية')
        self.assertContains(special_academy, str(ended_academy.pk))
        self.assertContains(special_academy, 'إجمالي دخل أكاديمية تقرير')
        self.assertContains(special_academy, 'تصدير PDF')
        self.assertContains(special_academy, 'تقرير شهري')
        self.assertContains(special_academy, 'تقرير عن مدة')
        self.assertContains(special_academy, 'جميع الأكاديميات')

        all_academies = self.client.get(reverse('reports_home'), {
            'report_type': 'special_report', 'month': today.strftime('%Y-%m'),
            'special_source': 'academies',
        })
        self.assertEqual(all_academies.context['special_academy_total'], 700)
        self.assertContains(all_academies, 'إجمالي دخل جميع الأكاديميات')

        special_daily = self.client.get(reverse('reports_home'), {
            'report_type': 'special_report', 'range_mode': 'custom',
            'date_from': today.isoformat(), 'date_to': today.isoformat(),
            'special_source': 'daily_booking',
        })
        self.assertEqual(special_daily.context['special_daily_total'], 300)
        self.assertEqual(len(special_daily.context['special_daily_rows']), 1)
        self.assertEqual(special_daily.context['special_daily_rows'][0]['daily_income'], 300)
        self.assertContains(special_daily, 'إجمالي دخل الحجز اليومي')
        self.assertContains(special_daily, 'دخل اليوم')
        self.assertNotContains(special_daily, 'اسم العميل')
        self.assertNotContains(special_daily, 'مكان الحجز')
        self.assertNotContains(special_daily, 'تاريخ الحجز')
        self.assertNotContains(special_daily, '<th>الفترة</th>')
        self.assertContains(special_daily, 'id="specialAcademyField" class="report-special-academy-field" style="display:none"')

        special_cafeteria = self.client.get(reverse('reports_home'), {
            'report_type': 'special_report', 'month': today.strftime('%Y-%m'),
            'special_source': 'cafeteria',
        })
        self.assertEqual(special_cafeteria.context['special_cafeteria_income_total'], 60)
        self.assertEqual(special_cafeteria.context['special_cafeteria_expense_total'], 50)
        self.assertContains(special_cafeteria, 'دخل الكافيتريا')
        self.assertContains(special_cafeteria, 'مصروفات الكافيتريا')
        self.assertContains(special_cafeteria, 'صنف إحصائيات')
        self.assertContains(special_cafeteria, 'id="specialAcademyField" class="report-special-academy-field" style="display:none"')

        training_start_year = today.year if today.month >= 7 else today.year - 1
        training_year = f'{training_start_year}-{training_start_year + 1}'
        analysis_month_index = (today.year - training_start_year) * 12 + today.month - 7
        analysis_response = self.client.get(reverse('reports_home'), {
            'report_type': 'statistical_analysis',
            'analysis_metric': 'total_income',
            'training_year': training_year,
        })
        self.assertEqual(analysis_response.context['report_type'], 'statistical_analysis')
        self.assertEqual(analysis_response.context['analysis_metric'], 'total_income')
        self.assertEqual(len(analysis_response.context['analysis_labels']), 12)
        self.assertEqual(len(analysis_response.context['analysis_charts']), 1)
        self.assertEqual(
            analysis_response.context['analysis_charts'][0]['values'][analysis_month_index], 860
        )
        self.assertContains(analysis_response, 'العام التدريبي')
        self.assertContains(analysis_response, 'إجمالي الدخل في كل شهر')
        self.assertContains(analysis_response, 'id="chart-total_income"')
        self.assertContains(analysis_response, 'chart.js@4.4.7')

        financial_overview = self.client.get(reverse('reports_home'), {
            'report_type': 'statistical_analysis',
            'analysis_metric': 'financial_overview',
            'training_year': training_year,
        })
        self.assertEqual(financial_overview.context['analysis_metric'], 'financial_overview')
        self.assertEqual(len(financial_overview.context['analysis_charts']), 3)
        financial_charts = {
            chart['key']: chart for chart in financial_overview.context['analysis_charts']
        }
        self.assertEqual(financial_charts['financial_income']['values'][analysis_month_index], 860)
        self.assertEqual(financial_charts['financial_expenses']['values'][analysis_month_index], 350)
        self.assertEqual(financial_charts['financial_profit']['values'][analysis_month_index], 510)
        self.assertTrue(all(chart['wide'] for chart in financial_charts.values()))
        self.assertContains(financial_overview, 'تصدير PDF للرسم البياني')
        self.assertContains(financial_overview, 'التحليل المالي — الدخل والمصروفات وصافي الربح')
        for chart_key in ('financial_income', 'financial_expenses', 'financial_profit'):
            self.assertContains(financial_overview, f'id="chart-{chart_key}"')

        expected_analysis_values = {
            'net_profit': 510,
            'academies': 500,
            'daily_booking': 300,
        }
        for metric, expected_value in expected_analysis_values.items():
            metric_response = self.client.get(reverse('reports_home'), {
                'report_type': 'statistical_analysis',
                'analysis_metric': metric,
                'training_year': training_year,
            })
            self.assertEqual(
                metric_response.context['analysis_charts'][0]['values'][analysis_month_index],
                expected_value,
            )

        cafeteria_analysis = self.client.get(reverse('reports_home'), {
            'report_type': 'statistical_analysis',
            'analysis_metric': 'cafeteria',
            'training_year': training_year,
        })
        self.assertEqual(len(cafeteria_analysis.context['analysis_charts']), 3)
        cafeteria_charts = {
            chart['key']: chart for chart in cafeteria_analysis.context['analysis_charts']
        }
        self.assertEqual(cafeteria_charts['cafeteria_income']['values'][analysis_month_index], 60)
        self.assertEqual(cafeteria_charts['cafeteria_expenses']['values'][analysis_month_index], 50)
        self.assertEqual(cafeteria_charts['cafeteria_profit']['values'][analysis_month_index], 10)
        for chart_key in ('cafeteria_income', 'cafeteria_expenses', 'cafeteria_profit'):
            self.assertContains(cafeteria_analysis, f'id="chart-{chart_key}"')
        daily_averages = self.client.get(reverse('reports_home'), {
            'report_type': 'statistical_analysis',
            'analysis_metric': 'daily_income_averages',
            'training_year': training_year,
            'analysis_month': today.strftime('%Y-%m'),
        })
        elapsed_days = today.day
        self.assertEqual(daily_averages.context['analysis_metric'], 'daily_income_averages')
        self.assertEqual(daily_averages.context['analysis_month'], today.strftime('%Y-%m'))
        self.assertEqual(daily_averages.context['cafeteria_daily_average'], round(60 / elapsed_days, 2))
        self.assertEqual(daily_averages.context['booking_daily_average'], round(300 / elapsed_days, 2))
        self.assertEqual(len(daily_averages.context['daily_average_rows']), 7)
        same_weekday_count = sum(
            1 for day_number in range(1, today.day + 1)
            if date(today.year, today.month, day_number).weekday() == today.weekday()
        )
        weekday_row = next(
            row for row in daily_averages.context['daily_average_rows']
            if row['day_name'] == WEEKDAY_AR[today.weekday()]
        )
        self.assertEqual(weekday_row['cafeteria_average'], round(60 / same_weekday_count, 2))
        self.assertEqual(weekday_row['booking_average'], round(300 / same_weekday_count, 2))
        self.assertContains(daily_averages, 'متوسطات الدخل اليومي')
        self.assertContains(daily_averages, 'متوسط الدخل اليومي للكافيتريا')
        self.assertContains(daily_averages, 'متوسط دخل الحجز اليومي')
        self.assertContains(daily_averages, 'name="analysis_month"')
        self.assertContains(daily_averages, 'إجمالي الربح')
        self.assertContains(
            daily_averages,
            'class="btn btn-sm average-sort-button no-print"',
            count=2,
        )
        self.assertContains(daily_averages, 'data-target="cafeteriaAverageTable"')
        self.assertContains(daily_averages, 'data-target="bookingAverageTable"')
        self.assertContains(daily_averages, 'function setupAverageSorting()')

        outside_academy = Academy.objects.create(
            name='أكاديمية سداد خارج الفترة', sport_activity='سباحة',
            company_name='شركة خارج الفترة', manager_name='مدير خارج الفترة',
            manager_phone='01000000999',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1),
            contract_end_date=date(today.year, 12, 31),
            subscription_type='fixed', monthly_subscription=2000,
        )
        AcademyMonthlyRentPayment.objects.create(
            academy=outside_academy, month=date(today.year, today.month, 1),
            expected_amount=2000, paid_amount=1500, supplied_amount=1500,
            payment_date=today - timedelta(days=2),
            supplied_date=today - timedelta(days=2),
        )
        response = self.client.get(reverse('reports_home'), {
            'report_type': 'monthly_income', 'range_mode': 'custom',
            'date_from': today.isoformat(), 'date_to': today.isoformat(),
        })
        self.assertEqual(response.context['range_mode'], 'custom')
        self.assertEqual(
            [row['academy'].pk for row in response.context['income_rows']],
            [academy.pk],
        )
        self.assertEqual(response.context['income_paid_total'], 700)
        self.assertEqual(response.context['income_daily_booking_total'], 300)
        self.assertEqual(response.context['income_cafeteria_total'], 60)
        self.assertContains(response, f'من {today.strftime("%d/%m/%Y")} إلى {today.strftime("%d/%m/%Y")}')

        response = self.client.get(reverse('reports_home'), {
            'report_type': 'expenses', 'month': today.strftime('%Y-%m'), 'section': 'daily',
        })
        self.assertEqual(response.context['monthly_expenses_total'], 200)
        self.assertEqual(response.context['daily_expenses_total'], 100)
        self.assertEqual(response.context['all_expenses_total'], 300)
        self.assertContains(response, 'مصروف يومي تقرير')
        self.assertContains(response, 'مصروف شهري تقرير')
        self.assertEqual(len(response.context['expense_report_rows']), 2)
        self.assertContains(response, 'شهر محدد')
        self.assertContains(response, 'عن فترة')
        self.assertNotContains(response, 'section=monthly')
        self.assertNotContains(response, 'section=daily')
        self.assertNotContains(response, 'onclick="printReport(false)"')

        custom_expenses = self.client.get(reverse('reports_home'), {
            'report_type': 'expenses', 'range_mode': 'custom',
            'date_from': today.isoformat(), 'date_to': today.isoformat(),
        })
        self.assertEqual(custom_expenses.context['range_mode'], 'custom')
        self.assertEqual(len(custom_expenses.context['expense_report_rows']), 1)
        self.assertContains(custom_expenses, 'مصروف يومي تقرير')
        self.assertNotContains(custom_expenses, 'مصروف شهري تقرير')

        response = self.client.get(reverse('reports_home'), {
            'report_type': 'cafeteria', 'month': today.strftime('%Y-%m'), 'section': 'statistics',
        })
        self.assertEqual(response.context['cafeteria_purchase_total'], 50)
        self.assertEqual(response.context['cafeteria_sales_total'], 60)
        self.assertEqual(response.context['cafeteria_net_profit'], 10)
        self.assertEqual(response.context['cafeteria_statistics'][0]['sold'], 3)
        self.assertEqual(response.context['cafeteria_statistics'][0]['profit_percentage'], 50.0)
        self.assertContains(response, 'class="report-actions-menu no-print"')
        self.assertContains(response, 'aria-label="فتح قائمة إجراءات تقرير الكافيتريا"')
        self.assertContains(response, '>تصدير PDF</button>', html=False)
        self.assertContains(response, '>ملخص الكافيتريا</a>', html=False)
        self.assertContains(response, '>الجرد</a>', html=False)
        self.assertContains(response, '>الإحصائيات</a>', html=False)
        self.assertContains(response, '>الضيافة</a>', html=False)
        self.assertNotContains(response, 'onclick="printReport(false)"')

        response = self.client.get(reverse('cafe_purchase_list'))
        self.assertContains(response, 'إجمالي مشتروات أصناف الكافيتريا')
        self.assertContains(response, 'class="purchase-day-menu"')
        self.assertContains(response, '>التفاصيل</button>')
        self.assertNotContains(response, 'dblclick')
        self.assertNotContains(response, 'دبل كليك')
        self.assertNotContains(response, reverse('operating_expense_list'))
        response = self.client.get(reverse('cafe_item_list'))
        self.assertContains(response, 'مخزون الكافيتريا')
        self.assertNotContains(response, reverse('operating_expense_list'))
        response = self.client.get(reverse('cafe_sale_list'))
        self.assertContains(response, 'مخزون الكافيتريا')

    def test_dashboard_shows_activity_cards_instead_of_financial_cards(self):
        UserPermission.objects.update_or_create(user=self.user, defaults={'can_dashboard': True})
        today = date.today()
        academy = Academy.objects.create(
            name='أكاديمية لوحة التحكم', sport_activity='كرة قدم', company_name='شركة',
            manager_name='مدير', manager_phone='01000000456',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1), contract_end_date=date(today.year, 12, 31),
            subscription_type='fixed', monthly_subscription=1000,
        )
        AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_PLAYER,
            name='لاعب لوحة التحكم', is_active=True,
        )
        AcademyMonthlyRentPayment.objects.create(
            academy=academy, month=date(today.year, today.month, 1),
            expected_amount=1000, paid_amount=800, supplied_amount=600,
            payment_date=today,
        )
        booking = DailyBooking.objects.create(
            venue=OPERATION_PLACE_CHOICES[0][0], booking_date=today,
            start_time=TIME_CHOICES[0][0], end_time=TIME_CHOICES[2][0],
            customer_name='عميل لوحة', customer_phone='01100000456',
            total_amount=500, advance_payment=500, remaining_amount=0,
        )
        DailyBookingCheckout.objects.create(
            booking=booking, income_date=today, customer_name=booking.customer_name,
            customer_phone=booking.customer_phone, venue=booking.venue,
            booking_date=today, start_time=booking.start_time, end_time=booking.end_time,
            total_amount=500, advance_payment=500, remaining_amount=0,
        )
        DailyIncomeSupply.objects.create(supply_date=today, amount=450, notes='توريد حجز يومي')
        category = CafeteriaCategory.objects.create(code=902, name='فئة لوحة')
        item = CafeteriaItem.objects.create(category=category, code=1, name='صنف لوحة', sale_price=20)
        CafeteriaSale.objects.create(item=item, sale_date=today, quantity=3, unit_price=20)

        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['activities']), 1)
        self.assertEqual(response.context['activities'][0]['academy_count'], 1)
        self.assertEqual(response.context['activities'][0]['player_count'], 1)
        self.assertEqual(response.content.decode().count('class="activity-card"'), 1)
        self.assertEqual(len(response.context['dashboard_kpis']), 6)
        self.assertEqual(response.context['dashboard_kpis'][0]['value'], '1')
        self.assertEqual(response.context['dashboard_kpis'][1]['value'], '1,360')
        self.assertEqual(response.context['dashboard_kpis'][2]['value'], '1')
        self.assertEqual(response.context['dashboard_kpis'][3]['value'], '1')
        self.assertEqual(len(response.context['dashboard_chart']['labels']), 7)
        self.assertEqual(len(response.context['dashboard_chart']['booking_revenue']), 7)
        self.assertEqual(len(response.context['dashboard_chart']['cafeteria_revenue']), 7)
        self.assertEqual(response.context['dashboard_chart']['booking_revenue'][-1], 500)
        self.assertEqual(response.context['dashboard_chart']['cafeteria_revenue'][-1], 60)
        self.assertTrue(response.context['recent_activities'])
        self.assertContains(response, 'إيراد الحجز اليومي والكافيتريا')
        self.assertContains(response, 'التشغيل الحالي والقادم')
        self.assertContains(response, 'يحتاج انتباهك')
        self.assertContains(response, 'آخر النشاطات')
        self.assertContains(response, 'dashboard-chart-data')
        self.assertContains(response, 'id="dashboardChartTooltip"')
        self.assertContains(response, 'إيراد الحجز اليومي:')
        self.assertContains(response, 'إيراد الكافيتريا:')
        self.assertNotContains(response, 'عدد الحجوزات:')
        self.assertContains(response, 'values.length - 1 - index')
        self.assertContains(response, "circle.addEventListener('mouseenter'", html=False)
        self.assertNotContains(response, 'dashboard-card-col')

    def test_dashboard_weekday_filter_marks_only_academy_training_slots_busy(self):
        UserPermission.objects.update_or_create(user=self.user, defaults={'can_dashboard': True})
        football_field = OPERATION_PLACE_CHOICES[0][0]
        Academy.objects.create(
            name='Sunday Academy',
            sport_activity='Football',
            company_name='Company',
            manager_name='Manager',
            manager_phone='01000000999',
            operation_place=football_field,
            contract_start_date=date(2026, 7, 1),
            contract_end_date=date(2027, 6, 30),
            subscription_type='variable',
            training_schedule=[{
                'place': football_field,
                'day': WEEKDAY_AR[6],
                'start_time': TIME_CHOICES[20][0],
                'end_time': TIME_CHOICES[22][0],
                'hourly_rent': 500,
            }],
        )

        response = self.client.get(reverse('dashboard'), {
            'training_year': '2026-2027',
            'schedule_day': WEEKDAY_AR[6],
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_schedule_day'], WEEKDAY_AR[6])
        self.assertEqual(len(response.context['schedule_weekdays']), 7)
        football_row = next(
            row for row in response.context['academy_schedule_rows']
            if row['place'] == football_field
        )
        self.assertFalse(football_row['cells'][19]['busy'])
        self.assertTrue(football_row['cells'][20]['busy'])
        self.assertTrue(football_row['cells'][21]['busy'])
        self.assertFalse(football_row['cells'][22]['busy'])
        self.assertEqual(football_row['cells'][20]['academy_names'], ['Sunday Academy'])
        self.assertContains(response, 'class="schedule-cell busy"')
        self.assertContains(response, 'Sunday Academy')

    def test_dashboard_does_not_leak_activities_between_branches(self):
        UserPermission.objects.update_or_create(user=self.user, defaults={'can_dashboard': True})
        first = Branch.objects.create(name='الفرع الرئيسي')
        second = Branch.objects.create(name='الفرع الثاني')
        Academy.objects.create(
            branch=first, name='أكاديمية الفرع الأول', sport_activity='كرة سلة',
            company_name='شركة', manager_name='مدير', manager_phone='01000000000',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today(),
            subscription_type='fixed',
        )
        response = self.client.get(reverse('dashboard'), {
            'branch_id': second.pk,
            'training_year': '2027-2028',
        })
        self.assertEqual(response.context['activities'], [])
        self.assertEqual(response.context['training_year'], '2027-2028')
        self.assertNotContains(response, 'كرة سلة')

    def test_daily_booking_cash_supply_screen_records_multiple_entries(self):
        today = date.today()
        response = self.client.get(reverse('booking_list'))
        self.assertContains(response, reverse('daily_income_supply'))
        response = self.client.get(reverse('daily_income_supply'))
        self.assertContains(response, f'value="{today.isoformat()}"')
        self.assertContains(response, 'المبلغ المورد')

        for amount in (300, 200):
            response = self.client.post(reverse('daily_income_supply'), {
                'supply_date': today.isoformat(),
                'amount': amount,
                'notes': 'توريد نقدي للاختبار',
            })
            self.assertRedirects(response, reverse('daily_income_supply'))
        self.assertEqual(DailyIncomeSupply.objects.filter(supply_date=today).count(), 2)
        self.assertEqual(
            DailyIncomeSupply.objects.filter(supply_date=today).aggregate(total=Sum('amount'))['total'],
            500,
        )

    def test_daily_booking_list_filters_by_calendar_date_and_uses_single_line_rows(self):
        selected_date = date.today()
        other_date = selected_date + timedelta(days=1)
        common = {
            'venue': OPERATION_PLACE_CHOICES[0][0],
            'start_time': TIME_CHOICES[0][0],
            'end_time': TIME_CHOICES[2][0],
            'customer_phone': '01000000111',
            'total_amount': 500,
            'advance_payment': 100,
            'remaining_amount': 400,
        }
        DailyBooking.objects.create(
            **common, booking_date=selected_date, customer_name='حجز اليوم المختار',
        )
        DailyBooking.objects.create(
            **{**common, 'customer_phone': '01000000222'},
            booking_date=other_date, customer_name='حجز يوم آخر',
        )
        response = self.client.get(reverse('booking_list'), {
            'booking_date': selected_date.isoformat(),
        })
        self.assertContains(response, 'حجز اليوم المختار')
        self.assertNotContains(response, 'حجز يوم آخر')
        self.assertContains(response, f'value="{selected_date.isoformat()}"')
        self.assertContains(response, 'white-space:nowrap!important')
        self.assertContains(response, 'min-width:1650px')
        self.assertContains(response, 'bookingFilterForm')
        self.assertNotContains(response, '<button class="btn btn-primary">عرض</button>', html=True)
        self.assertNotContains(response, '<th>المقدم</th>', html=True)
        self.assertNotContains(response, '<th>المتبقي</th>', html=True)

    def test_daily_booking_list_defaults_to_today_and_uses_timed_actions_menu(self):
        today = date.today()
        tomorrow = today + timedelta(days=1)
        common = {
            'venue': OPERATION_PLACE_CHOICES[0][0],
            'start_time': TIME_CHOICES[0][0],
            'end_time': TIME_CHOICES[2][0],
            'customer_phone': '01000000123',
            'total_amount': 500,
            'advance_payment': 100,
            'remaining_amount': 400,
        }
        DailyBooking.objects.create(
            **common, booking_date=today, customer_name='Default today booking',
        )
        DailyBooking.objects.create(
            **{**common, 'customer_phone': '01000000456'},
            booking_date=tomorrow, customer_name='Tomorrow booking',
        )

        response = self.client.get(reverse('booking_list'))

        self.assertContains(response, 'Default today booking')
        self.assertNotContains(response, 'Tomorrow booking')
        self.assertContains(response, f'value="{today.isoformat()}"')
        self.assertContains(response, 'id="bookingActionsMenu"')
        self.assertContains(response, 'const minimumMenuVisibilityMs = 1000')
        self.assertContains(response, "setupTimedActionsMenu('bookingActionsMenu')")

        all_bookings_response = self.client.get(reverse('booking_list'), {'booking_date': ''})
        self.assertContains(all_bookings_response, 'Default today booking')
        self.assertContains(all_bookings_response, 'Tomorrow booking')

    def test_daily_booking_list_uses_booking_branch_without_requiring_facilities(self):
        selected_date = date.today()
        active_branch = Branch.objects.create(name='BICC', short_name='BICC')
        other_branch = Branch.objects.create(name='Other Branch', short_name='OTHER')
        common = {
            'venue': OPERATION_PLACE_CHOICES[0][0],
            'booking_date': selected_date,
            'start_time': TIME_CHOICES[0][0],
            'end_time': TIME_CHOICES[2][0],
            'customer_phone': '01000000333',
            'total_amount': 500,
            'advance_payment': 100,
            'remaining_amount': 400,
        }
        DailyBooking.objects.create(
            **common, branch=active_branch, customer_name='Active branch booking',
        )
        DailyBooking.objects.create(
            **{**common, 'customer_phone': '01000000444'},
            branch=other_branch, customer_name='Other branch booking',
        )

        session = self.client.session
        session['active_branch_id'] = active_branch.pk
        session.save()
        response = self.client.get(reverse('booking_list'), {
            'booking_date': selected_date.isoformat(),
        })

        self.assertContains(response, 'Active branch booking')
        self.assertNotContains(response, 'Other branch booking')

    def test_morning_operation_period_and_booking_prefill_from_available_slot(self):
        selected_date = date.today()
        place = OPERATION_PLACE_CHOICES[0][0]
        response = self.client.get(reverse('operation_screen'), {
            'date': selected_date.isoformat(),
            'period': 'morning',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['rows'][0]['cards']), 16)
        self.assertEqual(response.context['rows'][0]['cards'][0]['start_time'], TIME_CHOICES[0][0])
        self.assertEqual(response.context['rows'][0]['cards'][-1]['end_time'], TIME_CHOICES[16][0])
        self.assertContains(response, 'الفترة الصباحية')
        self.assertContains(response, 'إضافة حجز')
        self.assertContains(response, 'openSingleAvailableCard')
        self.assertContains(response, 'openSelectedAvailableSlots')
        self.assertContains(response, 'operation-filter-date')
        self.assertContains(response, 'width:175px!important')
        self.assertContains(response, 'operation-filter-period')
        self.assertContains(response, 'width:310px!important')
        self.assertContains(response, 'operationTopScroll')
        self.assertContains(response, 'operationFilterForm')
        self.assertContains(response, 'id="operationActionsMenu"')
        self.assertContains(response, 'const minimumMenuVisibilityMs = 1000')
        self.assertContains(response, "setupTimedActionsMenu('operationActionsMenu')")
        self.assertNotContains(response, '<button class="btn btn-primary">عرض</button>', html=True)

        booking_response = self.client.get(reverse('booking_create'), {
            'date': selected_date.isoformat(),
            'venue': place,
            'start_time': TIME_CHOICES[2][0],
            'end_time': TIME_CHOICES[5][0],
        })
        form = booking_response.context['form']
        self.assertEqual(form['booking_date'].value(), selected_date)
        self.assertEqual(form['venue'].value(), place)
        self.assertEqual(form['start_time'].value(), TIME_CHOICES[2][0])
        self.assertEqual(form['end_time'].value(), TIME_CHOICES[5][0])

    def test_daily_booking_hourly_rate_counts_two_half_hour_slots_as_one_hour(self):
        booking_date = date.today()
        form = DailyBookingForm(data={
            'customer_code': '', 'customer_name': 'عميل حساب الساعة',
            'customer_phone': '01111111112', 'national_id': '', 'players_count': 10,
            'amount': 500, 'advance_payment': 0, 'total_amount': 0, 'remaining_amount': 0,
            'venue': OPERATION_PLACE_CHOICES[0][0],
            'booking_date': booking_date.isoformat(),
            'booking_dates': booking_date.isoformat(),
            'booking_date_times': json.dumps([{
                'date': booking_date.isoformat(),
                'start_time': TIME_CHOICES[0][0],
                'end_time': TIME_CHOICES[2][0],
            }]),
            'start_time': TIME_CHOICES[0][0], 'end_time': TIME_CHOICES[2][0],
            'notes': '',
        })
        self.assertTrue(form.is_valid(), form.errors.as_json())
        self.assertEqual(form.cleaned_data['total_amount'], 500)
        booking = form.save_all()[0]
        self.assertEqual(booking.total_amount, 500)

    def test_daily_booking_accepts_times_touching_academy_boundaries(self):
        booking_date = date.today()
        place = OPERATION_PLACE_CHOICES[0][0]
        day_name = WEEKDAY_AR[booking_date.weekday()]
        academy_start = TIME_CHOICES[22][0]  # 7:00 PM
        academy_end = TIME_CHOICES[24][0]    # 8:00 PM
        Academy.objects.create(
            name='Boundary Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000999', operation_place=place,
            contract_start_date=booking_date, contract_end_date=booking_date + timedelta(days=1),
            subscription_type='variable', variable_rent_type='hour', variable_rent_value=500,
            training_schedule=[{
                'place': place, 'day': day_name, 'start_time': academy_start,
                'end_time': academy_end, 'hourly_rent': 500,
            }],
        )

        def booking_form(start_time, end_time, phone):
            return DailyBookingForm(data={
                'customer_code': '', 'customer_name': 'Boundary Customer',
                'customer_phone': phone, 'national_id': '', 'players_count': 1,
                'amount': 500, 'advance_payment': 0, 'total_amount': 0, 'remaining_amount': 0,
                'venue': place, 'booking_date': booking_date.isoformat(),
                'booking_dates': booking_date.isoformat(),
                'booking_date_times': json.dumps([{
                    'date': booking_date.isoformat(), 'start_time': start_time, 'end_time': end_time,
                }]),
                'start_time': start_time, 'end_time': end_time, 'notes': '',
            })

        before = booking_form(TIME_CHOICES[20][0], academy_start, '01010000001')
        after = booking_form(academy_end, TIME_CHOICES[26][0], '01010000002')
        self.assertTrue(before.is_valid(), before.errors.as_json())
        self.assertTrue(after.is_valid(), after.errors.as_json())

    def test_booking_create_prefills_new_code_and_phone_lookup_data(self):
        response = self.client.get(reverse('booking_create'))
        self.assertEqual(response.context['form']['customer_code'].value(), 'C00001')

        customer = Customer.objects.create(
            customer_code='C00420', customer_name='Existing Customer',
            customer_phone='01012345678', national_id='29001011234567',
        )
        response = self.client.get(reverse('booking_create'))
        self.assertEqual(response.context['form']['customer_code'].value(), Customer.next_code())
        customers = json.loads(response.context['customers_json'])
        self.assertIn({
            'code': customer.customer_code,
            'name': customer.customer_name,
            'phone': customer.customer_phone,
            'national_id': customer.national_id,
            'visits_count': 0,
            'last_visit_date': '',
            'last_visit_display': '',
        }, customers)
        self.assertContains(response, "addEventListener('input', lookupByPhone)")

    def test_staff_member_screen_combines_coaches_and_admins(self):
        academy = Academy.objects.create(
            name='أكاديمية الأعضاء', sport_activity='كرة قدم', company_name='شركة',
            manager_name='مدير', manager_phone='01000000002',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=30),
        )
        AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_ADMIN,
            name='إداري موجود', job_title='مدير إداري',
        )
        list_url = reverse('academy_member_list', args=[academy.pk]) + '?role=staff'
        response = self.client.get(list_url)
        self.assertContains(response, 'إضافة مدرب أو إداري')
        self.assertContains(response, 'إداري موجود')
        self.assertNotContains(response, 'إضافة لاعب')

        create_url = reverse('academy_member_create', args=[academy.pk]) + '?role=staff'
        response = self.client.get(create_url)
        self.assertContains(response, 'id_role')
        self.assertContains(response, '<option value="coach">مدرب</option>', html=True)
        self.assertContains(response, '<option value="admin">إداري</option>', html=True)
        self.assertNotContains(response, 'id_monthly_subscription')
        self.assertNotContains(response, 'id_birth_date')
        self.assertContains(response, 'id_job_title')
        self.assertContains(response, 'id_photo')
        self.assertContains(response, 'حفظ وتوليد QR Code')
        coach_image = BytesIO()
        Image.new('RGBA', (2200, 1600), (20, 110, 210, 255)).save(coach_image, format='PNG')
        coach_photo = SimpleUploadedFile('coach.png', coach_image.getvalue(), content_type='image/png')
        response = self.client.post(create_url, {
            'role': AcademyMember.ROLE_COACH,
            'name': 'مدرب اختبار', 'phone': '', 'national_id': '',
            'job_title': 'مدرب لياقة', 'photo': coach_photo,
            'is_active': 'on', 'notes': '', 'submit_action': 'generate_qr',
        })
        self.assertEqual(response.status_code, 302)
        coach = AcademyMember.objects.get(name='مدرب اختبار')
        self.assertEqual(coach.role, AcademyMember.ROLE_COACH)
        self.assertEqual(coach.job_title, 'مدرب لياقة')
        self.assertTrue(coach.photo_data)
        self.assertEqual(coach.photo_content_type, 'image/webp')
        with Image.open(BytesIO(bytes(coach.photo_data))) as resized_photo:
            self.assertLessEqual(resized_photo.width, 1000)
            self.assertLessEqual(resized_photo.height, 1400)
            self.assertAlmostEqual(resized_photo.width / resized_photo.height, 2200 / 1600, places=2)
        edit_url = reverse('academy_member_update', args=[academy.pk, coach.pk]) + '?role=staff'
        edit_page = self.client.get(edit_url)
        self.assertContains(edit_page, 'id_delete_photo')
        self.assertContains(edit_page, 'حذف')
        delete_response = self.client.post(edit_url, {
            'role': AcademyMember.ROLE_COACH,
            'name': coach.name, 'phone': '', 'national_id': '',
            'job_title': coach.job_title, 'delete_photo': 'on',
            'is_active': 'on', 'notes': '', 'submit_action': 'save',
        })
        self.assertEqual(delete_response.status_code, 302)
        coach.refresh_from_db()
        self.assertFalse(coach.photo_data)
        self.assertEqual(coach.photo_name, '')
        qr_response = self.client.get(reverse('academy_member_qr', args=[academy.pk, coach.pk]))
        self.assertEqual(qr_response.status_code, 200)
        self.assertEqual(qr_response['Content-Type'], 'image/svg+xml')
        self.assertIn(b'<svg', qr_response.content)

        player_url = reverse('academy_member_create', args=[academy.pk]) + '?role=player'
        response = self.client.get(player_url)
        self.assertContains(response, 'id_birth_date')
        self.assertContains(response, 'type="date"')
        self.assertNotContains(response, 'id_monthly_subscription')
        self.assertContains(response, 'id_photo')
        self.assertNotContains(response, 'id_job_title')
    def test_player_monthly_subscriptions_save_totals_and_filters(self):
        academy = Academy.objects.create(
            name='Monthly Players Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000991',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(),
            contract_end_date=date.today() + timedelta(days=30),
        )
        first_player = AcademyMember.objects.create(
            academy=academy,
            role=AcademyMember.ROLE_PLAYER,
            name='لاعب عليه متبقي',
            monthly_subscription=1500,
        )
        AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_PLAYER,
            name='لاعب لم يحدد له اشتراك', monthly_subscription=0,
        )
        paid_player = AcademyMember.objects.create(
            academy=academy,
            role=AcademyMember.ROLE_PLAYER,
            name='لاعب مسدد بالكامل',
            monthly_subscription=1500,
        )
        list_response = self.client.get(
            reverse('academy_member_list', args=[academy.pk]),
            {'role': 'player'},
        )
        subscriptions_url = reverse('academy_player_subscriptions', args=[academy.pk])
        self.assertContains(list_response, subscriptions_url)
        self.assertContains(list_response, 'الاشتراكات الشهرية')
        self.assertNotContains(list_response, 'اشتراك اللاعب')

        today = date.today()
        page = self.client.get(subscriptions_url, {
            'year': today.year,
            'month': today.month,
        })
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, first_player.name)
        self.assertContains(page, paid_player.name)
        self.assertEqual(page.context['totals']['expected'], 3000)
        self.assertEqual(page.context['player_counts'], {'subscribed': 2, 'paid': 0, 'unpaid': 2})
        self.assertContains(page, 'إجمالي الاشتراكات')
        self.assertContains(page, 'إجمالي المبلغ المسدد')
        self.assertContains(page, 'إجمالي المبلغ المتبقي')
        self.assertNotContains(page, 'الأعداد لكل الأكاديمية في الشهر المختار')
        self.assertContains(page, 'grid-template-columns:repeat(auto-fit,minmax(210px,260px));justify-content:center;gap:12px')
        self.assertContains(page, '.subscription-summary-card{min-height:88px;padding:14px 16px;')
        self.assertContains(page, 'background:#dcfce7!important;color:#14532d')
        self.assertContains(page, '.subscription-summary-card span{display:block;font-size:.9rem;font-weight:900}')
        self.assertContains(page, '.subscription-summary-card:hover{background:linear-gradient(135deg,#d1fae5 0%,#86efac 52%,#dcfce7 100%)!important;')
        self.assertContains(page, 'transform:translateY(-2px) scale(1.01)')
        self.assertContains(page, 'onclick="printSubscriptionsPdf()"')
        self.assertContains(page, 'id="subscriptionPdfReport"')
        self.assertContains(page, 'class="subscription-pdf-total-row"')
        self.assertNotContains(page, '<tfoot>')
        self.assertContains(page, f'اشتراكات أكاديمية {academy.name}')
        self.assertContains(page, f"شهر {page.context['selected_month_label']} {today.year}")
        self.assertContains(page, '<th>م</th>', html=True)
        self.assertContains(page, '<th>اسم اللاعب</th>', html=True)
        self.assertContains(page, '<th>مبلغ الاشتراك</th>', html=True)
        self.assertContains(page, '<th>المبلغ المسدد</th>', html=True)
        self.assertNotContains(page, 'class="subscription-screen-share-summary"')
        self.assertNotContains(page, 'class="subscription-pdf-share-table"')
        response = self.client.post(subscriptions_url, {
            'year': str(today.year),
            'month': str(today.month),
            'default_amount': '2000',
            'player_id': [str(first_player.pk), str(paid_player.pk)],
            f'expected_{first_player.pk}': '1800',
            f'paid_{first_player.pk}': '1000',
            f'supplied_{first_player.pk}': '500',
            f'expected_{paid_player.pk}': '2000',
            f'paid_{paid_player.pk}': '2000',
            f'supplied_{paid_player.pk}': '2000',
        })
        self.assertEqual(response.status_code, 302)
        first_subscription = AcademyPlayerMonthlySubscription.objects.get(
            player=first_player,
            month=date(today.year, today.month, 1),
        )
        paid_subscription = AcademyPlayerMonthlySubscription.objects.get(
            player=paid_player,
            month=date(today.year, today.month, 1),
        )
        self.assertEqual(first_subscription.expected_amount, 1800)
        self.assertEqual(first_subscription.paid_amount, 1000)
        self.assertEqual(first_subscription.supplied_amount, 0)
        self.assertEqual(first_subscription.unsupplied_amount, 1000)
        self.assertFalse(first_subscription.supply_is_recorded)
        self.assertFalse(AcademyMonthlyRentPayment.objects.filter(academy=academy).exists())
        self.assertEqual(first_subscription.remaining_amount, 800)
        self.assertFalse(first_subscription.is_paid)
        self.assertEqual(paid_subscription.remaining_amount, 0)
        self.assertTrue(paid_subscription.is_paid)

        totals_page = self.client.get(subscriptions_url, {
            'year': today.year,
            'month': today.month,
        })
        self.assertEqual(totals_page.context['totals'], {
            'expected': 3800,
            'paid': 3000,
            'supplied': 0,
            'remaining': 800,
        })
        self.assertNotContains(totals_page, 'المبلغ المورد للشركة')
        self.assertEqual(totals_page.context['player_counts'], {'subscribed': 2, 'paid': 1, 'unpaid': 1})
        self.assertEqual(totals_page.context['displayed_paid_total'], 3000)
        self.assertContains(totals_page, '<th>3000 جنيه</th>', html=True)
        paid_page = self.client.get(subscriptions_url, {
            'year': today.year,
            'month': today.month,
            'status': 'paid',
        })
        self.assertContains(paid_page, paid_player.name)
        self.assertEqual(paid_page.context['player_counts'], {'subscribed': 2, 'paid': 1, 'unpaid': 1})
        self.assertEqual(paid_page.context['displayed_paid_total'], 2000)
        self.assertContains(paid_page, '<th>2000 جنيه</th>', html=True)
        self.assertNotContains(paid_page, first_player.name)
        due_page = self.client.get(subscriptions_url, {
            'year': today.year,
            'month': today.month,
            'status': 'due',
        })
        self.assertContains(due_page, first_player.name)
        self.assertNotContains(due_page, paid_player.name)
        search_page = self.client.get(subscriptions_url, {
            'year': today.year,
            'month': today.month,
            'q': 'متبقي',
        })
        self.assertContains(search_page, first_player.name)
        self.assertNotContains(search_page, paid_player.name)

    def test_non_share_player_subscriptions_do_not_change_contract_accounts(self):
        today = date.today().replace(day=1)
        for contract_type in ('fixed', 'variable'):
            with self.subTest(contract_type=contract_type):
                academy = Academy.objects.create(
                    name=f'Independent {contract_type}', sport_activity='Football', company_name='Company',
                    manager_name='Manager', manager_phone='01000000991',
                    operation_place=OPERATION_PLACE_CHOICES[0][0],
                    contract_start_date=today, contract_end_date=today + timedelta(days=365),
                    subscription_type=contract_type, monthly_subscription=2000,
                )
                player = AcademyMember.objects.create(academy=academy, role='player', name='Independent player')
                rent = AcademyMonthlyRentPayment.objects.create(
                    academy=academy, month=today, expected_amount=2000, paid_amount=900, supplied_amount=700,
                )
                response = self.client.post(reverse('academy_player_subscriptions', args=[academy.pk]), {
                    'year': today.year, 'month': today.month, 'player_id': [player.pk],
                    f'expected_{player.pk}': 1500, f'paid_{player.pk}': 1000,
                    f'supplied_{player.pk}': 99999,
                })
                self.assertEqual(response.status_code, 302)
                rent.refresh_from_db()
                self.assertEqual((rent.expected_amount, rent.paid_amount, rent.supplied_amount), (2000, 900, 700))
                subscription = AcademyPlayerMonthlySubscription.objects.get(player=player, month=today)
                self.assertEqual((subscription.expected_amount, subscription.paid_amount, subscription.supplied_amount), (1500, 1000, 0))
                self.assertFalse(subscription.supply_is_recorded)

    def test_revenue_share_subscriptions_sync_company_due_paid_and_supplied_amounts(self):
        today = date.today()
        academy = Academy.objects.create(
            name='Revenue Share Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000992',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1),
            contract_end_date=date(today.year, 12, 31),
            subscription_type='revenue_share', eess_share_percentage=60,
            monthly_subscription=1500,
        )
        players = [
            AcademyMember.objects.create(
                academy=academy, role=AcademyMember.ROLE_PLAYER, name=f'لاعب {index}'
            )
            for index in range(1, 5)
        ]
        expected_amounts = [650, 650, 1500, 750]
        paid_amounts = [650, 650, 0, 750]
        supplied_amounts = [300, 390, 0, 300]
        payload = {
            'year': str(today.year),
            'month': str(today.month),
            'default_amount': '650',
            'player_id': [str(player.pk) for player in players],
        }
        for player, expected, paid, supplied in zip(players, expected_amounts, paid_amounts, supplied_amounts):
            payload[f'expected_{player.pk}'] = str(expected)
            payload[f'paid_{player.pk}'] = str(paid)
            payload[f'supplied_{player.pk}'] = str(supplied)

        response = self.client.post(
            reverse('academy_player_subscriptions', args=[academy.pk]),
            payload,
        )
        self.assertEqual(response.status_code, 302)
        payment = AcademyMonthlyRentPayment.objects.get(
            academy=academy,
            month=date(today.year, today.month, 1),
        )
        self.assertEqual(payment.expected_amount, 2130)
        self.assertEqual(payment.paid_amount, 1230)
        self.assertEqual(payment.supplied_amount, 990)
        self.assertEqual(payment.supplied_date, today)
        self.assertEqual(payment.remaining_amount, 900)

        subscriptions_page = self.client.get(
            reverse('academy_player_subscriptions', args=[academy.pk]),
            {'year': today.year, 'month': today.month},
        )
        self.assertEqual(subscriptions_page.context['totals']['expected'], 3550)
        self.assertEqual(subscriptions_page.context['totals']['paid'], 2050)
        self.assertEqual(subscriptions_page.context['totals']['supplied'], 990)
        self.assertEqual(subscriptions_page.context['company_share_percentage'], 60)
        self.assertEqual(subscriptions_page.context['company_share_amount'], 2130)
        self.assertEqual(subscriptions_page.context['academy_share_percentage'], 40)
        self.assertEqual(subscriptions_page.context['academy_share_amount'], 1420)
        self.assertContains(subscriptions_page, 'نسبة الشركة')
        self.assertContains(subscriptions_page, '60%')
        self.assertContains(subscriptions_page, 'نسبة الأكاديمية')
        self.assertContains(subscriptions_page, '40%')
        self.assertContains(subscriptions_page, 'class="card p-3 mt-3 subscription-screen-share-summary"')
        self.assertContains(subscriptions_page, 'class="subscription-share-table"')
        self.assertContains(subscriptions_page, 'class="subscription-pdf-share-table"')
        self.assertContains(subscriptions_page, '<tr><th>البيان</th><th>النسبة</th><th>القيمة المالية</th></tr>', count=2, html=True)
        self.assertContains(subscriptions_page, '<tr><th>نسبة الشركة</th><td>60%</td><td>2130 جنيه</td></tr>', count=2, html=True)
        self.assertContains(subscriptions_page, '<tr><th>نسبة الأكاديمية</th><td>40%</td><td>1420 جنيه</td></tr>', count=2, html=True)
        self.assertContains(subscriptions_page, 'مبلغ التوريد:')
        self.assertContains(subscriptions_page, '<strong>2130 جنيه</strong>', count=2, html=True)

        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.save(update_fields=['can_reports'])
        rent_page = self.client.get(
            reverse('academy_rent_payments'),
            {'month': f'{today.year}-{today.month:02d}'},
        )
        row = next(row for row in rent_page.context['rows'] if row['academy'] == academy)
        self.assertEqual(row['expected'], 2130)
        self.assertEqual(row['paid'], 1230)
        self.assertEqual(row['supplied'], 990)
        self.assertEqual(row['remaining'], 900)

        accounts_page = self.client.get(
            reverse('accounts_home'),
            {'month': f'{today.year}-{today.month:02d}'},
        )
        self.assertEqual(accounts_page.context['summary']['academy_income'], 990)
        self.assertEqual(accounts_page.context['summary']['gross_income'], 990)

        reports_page = self.client.get(reverse('reports_home'), {
            'report_type': 'monthly_income',
            'month': f'{today.year}-{today.month:02d}',
        })
        self.assertEqual(reports_page.context['income_academy_total'], 990)
        self.assertEqual(reports_page.context['income_total'], 990)


    def test_player_supplied_amount_cannot_exceed_paid_and_save_is_atomic(self):
        today = date.today()
        academy = Academy.objects.create(
            name='Supply Validation Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000993',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1),
            contract_end_date=date(today.year, 12, 31),
            subscription_type='revenue_share', eess_share_percentage=50,
        )
        first = AcademyMember.objects.create(academy=academy, role=AcademyMember.ROLE_PLAYER, name='First')
        second = AcademyMember.objects.create(academy=academy, role=AcademyMember.ROLE_PLAYER, name='Second')
        response = self.client.post(reverse('academy_player_subscriptions', args=[academy.pk]), {
            'year': str(today.year), 'month': str(today.month), 'default_amount': '1000',
            'player_id': [str(first.pk), str(second.pk)],
            f'expected_{first.pk}': '1000', f'paid_{first.pk}': '800', f'supplied_{first.pk}': '600',
            f'expected_{second.pk}': '1000', f'paid_{second.pk}': '200', f'supplied_{second.pk}': '300',
        }, follow=True)
        self.assertContains(response, 'لا يمكن أن يزيد عن المبلغ المسدد')
        self.assertFalse(AcademyPlayerMonthlySubscription.objects.filter(player__academy=academy).exists())

    def test_legacy_rent_supply_is_preserved_until_player_supply_is_recorded(self):
        today = date.today()
        academy = Academy.objects.create(
            name='Legacy Supply Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000994',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1), contract_end_date=date(today.year, 12, 31),
            subscription_type='revenue_share', eess_share_percentage=50,
        )
        player = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_PLAYER, name='Legacy Player',
        )
        AcademyPlayerMonthlySubscription.objects.create(
            player=player, month=date(today.year, today.month, 1),
            expected_amount=2000, paid_amount=1500,
        )
        payment = AcademyMonthlyRentPayment.objects.create(
            academy=academy, month=date(today.year, today.month, 1),
            expected_amount=1000, paid_amount=750, supplied_amount=700,
            supplied_date=today,
        )
        self.client.get(reverse('academy_rent_payments'), {
            'month': f'{today.year}-{today.month:02d}',
        })
        payment.refresh_from_db()
        self.assertEqual(payment.supplied_amount, 700)
        self.assertEqual(payment.supplied_date, today)

    def test_rent_entries_remain_authoritative_over_revenue_share_rollup(self):
        today = date.today()
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.save(update_fields=['can_reports'])
        month_start = date(today.year, today.month, 1)
        academy = Academy.objects.create(
            name='Manual Supply Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000995',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1), contract_end_date=date(today.year, 12, 31),
            subscription_type='revenue_share', eess_share_percentage=50,
        )
        player = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_PLAYER, name='Manual Supply Player',
        )
        AcademyPlayerMonthlySubscription.objects.create(
            player=player, month=month_start, expected_amount=10080, paid_amount=10080,
            supplied_amount=0, supply_is_recorded=True,
        )
        payment = AcademyMonthlyRentPayment.objects.create(
            academy=academy, month=month_start,
            expected_amount=5040, paid_amount=5040, supplied_amount=0,
        )
        AcademyRentPaymentEntry.objects.create(
            payment=payment, paid_amount=5040, payment_date=today,
            supplied_amount=5040, supplied_date=today, recorded_by=self.user,
        )

        response = self.client.get(reverse('academy_rent_payments'), {
            'month': f'{today.year}-{today.month:02d}',
        })

        row = next(row for row in response.context['rows'] if row['academy'] == academy)
        self.assertEqual(row['paid'], 5040)
        self.assertEqual(row['supplied'], 5040)
        self.assertEqual(row['unsupplied'], 0)
        payment.refresh_from_db()
        self.assertEqual(payment.supplied_amount, 5040)
        self.assertEqual(payment.supplied_date, today)

    def test_academy_list_rows_show_hover_summary_with_member_counts_and_remaining_rent(self):
        today = date.today()
        academy = Academy.objects.create(
            name='أكاديمية ملخص الهوفر', sport_activity='كرة قدم', company_name='Hover Company',
            manager_name='مدير الهوفر', manager_phone='01000000996',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(today.year, 1, 1), contract_end_date=date(today.year, 12, 31),
            subscription_type='fixed', monthly_subscription=1000,
        )
        AcademyMember.objects.create(academy=academy, role=AcademyMember.ROLE_COACH, name='مدرب الهوفر')
        AcademyMember.objects.create(academy=academy, role=AcademyMember.ROLE_ADMIN, name='إداري الهوفر')
        AcademyMember.objects.create(academy=academy, role=AcademyMember.ROLE_PLAYER, name='لاعب الهوفر')
        AcademyMonthlyRentPayment.objects.create(
            academy=academy,
            month=date(today.year, today.month, 1),
            expected_amount=1000,
            paid_amount=300,
        )

        response = self.client.get(reverse('academy_list'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="academy-summary-row"')
        self.assertContains(response, 'class="academy-hover-cloud"')
        self.assertNotContains(response, '<th>الشركة</th>', html=True)
        self.assertNotContains(response, 'class="academy-scrollbar"')
        self.assertContains(response, '.academy-list-table{width:100%;min-width:0!important;table-layout:fixed}')
        self.assertContains(response, '.academy-table-responsive{overflow:visible!important;direction:ltr}')
        self.assertContains(response, '<span><em>مدرب وإداري مسجل</em><b>2</b></span>', html=True)
        self.assertContains(response, '<span><em>لاعب مسجل</em><b>1</b></span>', html=True)
        self.assertContains(response, '<span><em>جنيه متبقي للإيجار الشهري</em><b>700</b></span>', html=True)
        self.assertContains(response, 'grid-template-columns:minmax(46px,auto) 1fr;direction:ltr')
        self.assertContains(response, '.academy-hover-cloud em{grid-column:2;grid-row:1;direction:rtl;text-align:right;font-style:normal}')
        self.assertContains(response, '.academy-hover-cloud b{grid-column:1;grid-row:1;')

    def test_training_year_selector_and_portrait_identity_cards(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_reports = True
        profile.save()
        branch = Branch.objects.create(
            name='British International College of Cairo',
            short_name='BICC',
            logo='branches/logos/test-branch-logo.png',
        )
        academy = Academy.objects.create(
            branch=branch,
            name='أكاديمية البطاقات', sport_activity='كرة قدم', company_name='Card Academy Company',
            manager_name='مدير البطاقات', manager_phone='01000000003',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=30),
            logo_data=b'academy-logo', logo_content_type='image/png',
        )
        coach = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_COACH,
            name='مدرب البطاقة', job_title='مدرب عام',
        )
        admin_member = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_ADMIN,
            name='إداري البطاقة', job_title='مدير فريق',
        )
        player = AcademyMember.objects.create(
            academy=academy, role=AcademyMember.ROLE_PLAYER,
            name='لاعب البطاقة', birth_date=date(2010, 1, 1),
        )
        app_setting = AppSetting.current()
        app_setting.company_short_name = 'EESS CARD'
        app_setting.save(update_fields=['company_short_name'])

        response = self.client.get(reverse('academy_list'), {'training_year': '2099-2100'})
        self.assertContains(response, '2026 - 2027')
        self.assertContains(response, '2099 - 2100')
        self.assertEqual(response.context['training_year'], '2099-2100')
        self.assertEqual(self.client.session['training_year'], '2099-2100')
        self.assertNotContains(response, academy.name)
        self.assertNotContains(response, '>المدربين<')

        cards_url = reverse('academy_id_cards')
        response = self.client.get(cards_url, {
            'academy_id': academy.pk,
            'training_year': '2027-2028',
            'card_group': 'staff',
        })
        self.assertContains(response, 'كروت تعارف المدربين والإداريين')
        self.assertContains(response, coach.name)
        self.assertContains(response, admin_member.name)
        self.assertNotContains(response, player.name)
        self.assertContains(response, 'width:54mm')
        self.assertContains(response, 'height:86mm')
        self.assertContains(response, '2027-2028')
        self.assertContains(response, reverse('academy_member_qr', args=[academy.pk, coach.pk]))
        self.assertContains(response, branch.logo.url)
        self.assertContains(response, 'BICC')
        self.assertContains(response, 'EESS CARD')
        self.assertContains(response, 'background-color:#fff')
        self.assertContains(response, 'border:1.15mm solid #082d61')
        self.assertContains(response, 'linear-gradient(132deg')
        self.assertContains(response, '@page{size:54mm 86mm;margin:0}')
        self.assertContains(response, 'printSelectedCards(true)')
        self.assertContains(response, 'printSelectedCards(false)')
        self.assertContains(response, 'printOneCard')
        self.assertContains(response, 'member-card-checkbox')
        self.assertNotContains(response, '@page{size:A4 portrait')
        self.assertContains(response, 'تصدير PDF')
        self.assertContains(response, 'طباعة')

        response = self.client.get(cards_url, {
            'academy_id': academy.pk,
            'training_year': '2027-2028',
            'card_group': 'player',
        })
        self.assertContains(response, player.name)
        self.assertNotContains(response, coach.name)

    def test_company_management_opens_shareholders_directly_and_expenses_remain_in_accounts(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_shareholders = True
        profile.can_employees = True
        profile.can_general_expenses = True
        profile.save()
        response = self.client.get(reverse('company_management_home'))
        self.assertRedirects(response, reverse('shareholder_list'))
        shareholder = Shareholder.objects.create(
            name='مساهم الإدارة', job_title='رئيس مجلس الإدارة', share_percentage=100,
        )
        response = self.client.get(reverse('shareholder_list'))
        self.assertContains(response, shareholder.name)
        self.assertContains(response, shareholder.job_title)
        self.assertContains(response, '<th>الوظيفة</th>', html=True)
        self.assertNotContains(response, 'فتح الموظفين')
        response = self.client.get(reverse('accounts_home'))
        self.assertContains(response, '>المصروفات</a>', html=False)
        self.assertNotContains(response, 'المصروفات العامة')
        self.assertNotContains(response, 'إجمالي الدخل الشهري')

    def test_monthly_expenses_use_registered_categories_and_month_filter(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_general_expenses = True
        profile.can_reports = True
        profile.can_report_income = True
        profile.can_report_expenses = True
        profile.save(update_fields=[
            'can_general_expenses', 'can_reports',
            'can_report_income', 'can_report_expenses',
        ])
        category = ExpenseCategory.objects.create(name='صيانة', notes='مصروفات الصيانة')

        form_response = self.client.get(reverse('monthly_expense_create'))
        self.assertContains(form_response, 'id="amountInWords"')
        self.assertContains(form_response, 'function numberToArabicWords(value)')
        self.assertContains(form_response, "amountInput.addEventListener('input', updateAmountWords)")

        response = self.client.post(reverse('monthly_expense_create'), {
            'expense_month': '2026-11-10',
            'category': category.pk,
            'amount': 750,
            'notes': 'صيانة شهر نوفمبر',
        })
        self.assertRedirects(response, reverse('general_expenses_home'))
        expense = MonthlyExpense.objects.get(category=category)
        self.assertEqual(expense.title, category.name)
        self.assertEqual(expense.amount, 750)

        MonthlyExpense.objects.create(
            category=category,
            title=category.name,
            expense_month=date(2026, 10, 15),
            amount=200,
            notes='مصروف شهر آخر',
        )
        response = self.client.get(reverse('general_expenses_home'), {'month': '2026-11'})
        self.assertContains(response, 'إضافة مصروف')
        self.assertContains(response, 'صيانة شهر نوفمبر')
        self.assertNotContains(response, 'مصروف شهر آخر')
        self.assertEqual(response.context['total'], 750)
        self.assertContains(response, '<th>فئة المصروف</th>', html=True)

        other_category = ExpenseCategory.objects.create(name='مرافق', notes='مصروفات المرافق')
        MonthlyExpense.objects.create(
            category=other_category,
            title=other_category.name,
            expense_month=date(2026, 11, 20),
            amount=300,
            notes='مرافق شهر نوفمبر',
        )

        expense_report = self.client.get(reverse('reports_home'), {
            'report_type': 'expenses',
            'month': '2026-11',
            'branch_id': 'all',
        })
        self.assertEqual(expense_report.context['monthly_expenses_total'], 1050)
        self.assertEqual(expense_report.context['all_expenses_total'], 1050)
        self.assertContains(expense_report, category.name)
        self.assertContains(expense_report, other_category.name)
        self.assertContains(expense_report, 'صيانة شهر نوفمبر')
        self.assertContains(expense_report, 'name="expense_category"')
        self.assertContains(expense_report, '<th>فئة المصروف</th>', html=True)
        self.assertNotContains(expense_report, '<th>نوع المصروف</th>', html=True)

        filtered_expense_report = self.client.get(reverse('reports_home'), {
            'report_type': 'expenses',
            'month': '2026-11',
            'expense_category': category.pk,
            'branch_id': 'all',
        })
        self.assertEqual(filtered_expense_report.context['all_expenses_total'], 750)
        self.assertEqual(len(filtered_expense_report.context['expense_report_rows']), 1)
        self.assertContains(filtered_expense_report, 'صيانة شهر نوفمبر')
        self.assertNotContains(filtered_expense_report, 'مرافق شهر نوفمبر')
        self.assertContains(
            filtered_expense_report,
            f'<option value="{category.pk}" selected>{category.name}</option>',
            html=True,
        )

        income_report = self.client.get(reverse('reports_home'), {
            'report_type': 'monthly_income',
            'month': '2026-11',
            'branch_id': 'all',
        })
        self.assertEqual(income_report.context['income_expenses_total'], 1050)
        self.assertEqual(income_report.context['income_net_total'], -1050)
        self.assertEqual(len(income_report.context['income_expense_rows']), 2)
        self.assertTrue(income_report.context['income_expenses_grouped'])
        self.assertEqual(len(income_report.context['income_expense_category_rows']), 2)
        self.assertContains(income_report, '<th>عدد العمليات</th>', html=True)
        self.assertContains(income_report, '<th class="no-print">الإجراء</th>', html=True)
        self.assertContains(income_report, 'aria-label="فتح إجراءات فئة', count=2)
        self.assertContains(income_report, '>التفاصيل</button>')
        self.assertContains(income_report, 'id="incomeExpenseCategoryDetails1"')
        self.assertContains(income_report, 'id="incomeExpenseCategoryDetails2"')
        self.assertNotContains(income_report, '<th>تاريخ الصرف</th>', html=True)

    def test_settings_has_expense_categories_management(self):
        self.user.is_staff = True
        self.user.save(update_fields=['is_staff'])
        response = self.client.get(reverse('settings_home'))
        self.assertContains(response, 'فئات المصاريف')
        self.assertContains(response, reverse('expense_category_list'))

        response = self.client.post(reverse('expense_category_create'), {
            'name': 'مرافق',
            'notes': 'كهرباء ومياه',
        })
        self.assertRedirects(response, reverse('expense_category_list'))
        category = ExpenseCategory.objects.get(name='مرافق')
        response = self.client.get(reverse('expense_category_list'))
        self.assertContains(response, category.name)
        self.assertContains(response, 'إضافة فئة مصروف')
        self.assertContains(response, 'class="expense-category-row-menu"')
        self.assertContains(response, reverse('expense_category_update', args=[category.pk]))
        self.assertContains(response, reverse('expense_category_delete', args=[category.pk]))

        response = self.client.post(reverse('expense_category_delete', args=[category.pk]))
        self.assertRedirects(response, reverse('expense_category_list'))
        self.assertFalse(ExpenseCategory.objects.filter(pk=category.pk).exists())

    def test_accounts_payroll_rows_are_built_from_employees_only(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.save()
        shareholder = Shareholder.objects.create(
            name='مساهم غير موظف', job_title='عضو مجلس إدارة', share_percentage=10,
        )
        employee = Employee.objects.create(
            name='موظف المرتبات', job_title='محاسب', salary=7000,
        )
        zero_salary_employee = Employee.objects.create(
            name='موظف بدون مرتب', job_title='متطوع', salary=0,
        )
        terminated_employee = Employee.objects.create(
            name='موظف انتهى عمله', job_title='إداري', salary=5000,
            termination_reason=Employee.TERMINATION_RESIGNATION,
            termination_date=date(2026, 7, 31),
        )
        response = self.client.get(reverse('accounts_home'), {'month': '2026-08'})
        payroll_names = [row['employee'].name for row in response.context['summary']['payroll_rows']]
        self.assertIn(employee.name, payroll_names)
        self.assertNotIn(shareholder.name, payroll_names)
        self.assertNotIn(zero_salary_employee.name, payroll_names)
        self.assertNotIn(terminated_employee.name, payroll_names)
        self.assertEqual(response.context['summary']['payroll_total'], 7000)
        self.assertContains(response, 'مرتبات الموظفين والبونص')
        self.assertContains(response, 'class="payroll-employee-row-menu"')
        self.assertContains(response, f'فتح إجراءات الموظف {employee.name}')
        self.assertContains(response, reverse('employee_update', args=[employee.pk]))
        self.assertContains(response, 'إجمالي المرتبات')
        self.assertContains(response, 'class="payroll-signatures"')
        self.assertContains(response, 'مدير النشاط الرياضي')
        self.assertContains(response, 'مدير التشغيل')
        self.assertContains(response, 'class="payroll-details-action"')
        self.assertContains(response, '<th>اسم الموظف</th>', html=True)
        self.assertContains(response, 'id="payrollDetailsModal"')
        self.assertContains(response, 'اسم الموظف')
        self.assertContains(response, 'أساسي المرتب')
        self.assertContains(response, 'صافي المرتب')
        self.assertContains(response, '.payroll-export-only,.payroll-detail-column{display:none}')
        self.assertContains(response, 'body.payroll-print-mode .payroll-detail-column{display:table-cell!important}')
        response_text = response.content.decode()
        self.assertLess(response_text.index('>تفاصيل المرتب</button>'), response_text.index('>تعديل</a>'))
        self.assertContains(response, reverse('employee_delete', args=[employee.pk]))
        self.assertNotContains(response, 'هذا الجزء خاص بالموظفين المسجلين فقط')
        self.assertNotContains(response, 'صافي المرتب = الأساسي + البونص + المكافآت − الخصومات − السلف')

    def test_shareholder_screen_contains_profit_distribution_filters(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.can_shareholders = True
        profile.save()
        shareholder = Shareholder.objects.create(
            name='مساهم أرباح', share_percentage=10,
        )
        MonthlyExpense.objects.create(
            title='مصروف أرباح المساهمين', expense_month=date(2026, 7, 1), amount=1000,
        )
        MonthlyExpense.objects.create(
            title='مصروف أرباح الشهر التالي', expense_month=date(2026, 8, 1), amount=500,
        )
        response = self.client.get(reverse('shareholder_list'), {
            'profit_scope': 'month', 'profit_year': 2026, 'profit_month': 7,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'توزيع الأرباح على المساهمين')
        self.assertContains(response, 'صرف مبلغ من نصيب مساهم')
        self.assertNotContains(response, '>عرض</button>', html=False)
        self.assertContains(response, 'onchange="this.form.submit()"')
        self.assertContains(response, 'name="profit_scope"')
        self.assertContains(response, 'إجمالي السنة')
        self.assertContains(response, 'الإجمالي العام')
        self.assertContains(response, 'يوليو 2026')
        self.assertContains(response, 'سجل صرف جاري المساهمين')
        self.assertContains(response, '<th>النصيب المستحق</th>', html=True)
        self.assertContains(response, '<th>إجمالي المصروف</th>', html=True)
        self.assertContains(response, '<th>المتبقي</th>', html=True)
        self.assertEqual(response.context['shareholder_profit_total'], -1000)
        self.assertEqual(response.context['shareholder_profit_rows'][0]['shareholder'], shareholder)
        self.assertEqual(response.context['shareholder_profit_rows'][0]['profit_share'], -100)

        with patch(
            'academies.views._month_financial_summary',
            side_effect=AssertionError('year/all totals must use the range calculation'),
        ):
            yearly_response = self.client.get(reverse('shareholder_list'), {
                'profit_scope': 'year', 'profit_year': 2026,
            })
            self.assertEqual(yearly_response.context['shareholder_profit_total'], -1500)
            self.assertEqual(yearly_response.context['shareholder_profit_rows'][0]['profit_share'], -150)
            total_response = self.client.get(reverse('shareholder_list'), {'profit_scope': 'all'})
            self.assertEqual(total_response.context['shareholder_profit_total'], -1500)

        withdrawal_url = reverse('shareholder_profit_withdrawal_create')
        withdrawal_page = self.client.get(withdrawal_url)
        self.assertEqual(withdrawal_page.status_code, 200)
        self.assertContains(withdrawal_page, 'name="shareholder"')
        self.assertContains(withdrawal_page, 'name="amount"')
        self.assertContains(withdrawal_page, 'name="withdrawal_date"')
        with patch('academies.views._month_financial_summary', return_value={'net_profit': 10000}):
            saved = self.client.post(withdrawal_url, {
                'shareholder': shareholder.pk,
                'amount': '250',
                'withdrawal_date': '2026-07-15',
            })
            self.assertRedirects(
                saved,
                reverse('shareholder_list') + '?profit_scope=month&profit_year=2026&profit_month=7',
            )
            updated = self.client.get(reverse('shareholder_list'), {
                'profit_scope': 'month', 'profit_year': 2026, 'profit_month': 7,
            })
            rejected = self.client.post(withdrawal_url, {
                'shareholder': shareholder.pk,
                'amount': '800',
                'withdrawal_date': '2026-07-20',
            })
        self.assertEqual(ShareholderProfitWithdrawal.objects.count(), 1)
        self.assertEqual(rejected.status_code, 200)
        self.assertContains(rejected, 'المبلغ يتجاوز النصيب المتاح للمساهم')
        self.assertEqual(updated.context['shareholder_profit_rows'][0]['withdrawn_amount'], Decimal('250'))
        self.assertEqual(updated.context['shareholder_profit_rows'][0]['profit_share'], Decimal('750'))
        withdrawal = ShareholderProfitWithdrawal.objects.get()
        self.assertEqual(
            list(updated.context['shareholder_current_account_entries']),
            [withdrawal],
        )
        self.assertContains(updated, 'تاريخ الصرف')
        self.assertContains(updated, '15/07/2026')
        self.assertContains(updated, shareholder.name)
        self.assertContains(updated, 'class="shareholder-withdrawal-menu"')
        self.assertContains(updated, reverse('shareholder_profit_withdrawal_update', args=[withdrawal.pk]))
        self.assertContains(updated, reverse('shareholder_profit_withdrawal_delete', args=[withdrawal.pk]))

        accounts_response = self.client.get(reverse('accounts_home'), {'month': '2026-07'})
        self.assertNotContains(accounts_response, 'توزيع الأرباح على المساهمين')

        with patch('academies.views._month_financial_summary', return_value={'net_profit': 10000}):
            edited = self.client.post(
                reverse('shareholder_profit_withdrawal_update', args=[withdrawal.pk]),
                {
                    'shareholder': shareholder.pk,
                    'amount': '200',
                    'withdrawal_date': '2026-07-18',
                },
            )
        self.assertRedirects(
            edited,
            reverse('shareholder_list') + '?profit_scope=month&profit_year=2026&profit_month=7',
        )
        withdrawal.refresh_from_db()
        self.assertEqual(withdrawal.amount, Decimal('200'))
        self.assertEqual(withdrawal.withdrawal_date, date(2026, 7, 18))

        delete_url = reverse('shareholder_profit_withdrawal_delete', args=[withdrawal.pk])
        self.assertContains(self.client.get(delete_url), 'حذف مبلغ مصروف من نصيب مساهم')
        deleted = self.client.post(delete_url)
        self.assertRedirects(
            deleted,
            reverse('shareholder_list') + '?profit_scope=month&profit_year=2026&profit_month=7',
        )
        self.assertFalse(ShareholderProfitWithdrawal.objects.filter(pk=withdrawal.pk).exists())

    def test_accounts_distributable_profit_matches_monthly_income_net_total(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.can_reports = True
        profile.save()
        Employee.objects.create(name='Net income test employee', job_title='Admin', salary=62500)
        MonthlyExpense.objects.create(
            title='Recorded payroll expense',
            expense_month=date(2026, 8, 1),
            amount=1000,
        )
        OperatingExpense.objects.create(
            title='Excluded operating expense',
            expense_date=date(2026, 8, 15),
            amount=500,
        )

        accounts_response = self.client.get(reverse('accounts_home'), {
            'month': '2026-08', 'branch_id': 'all',
        })
        shareholder_response = self.client.get(reverse('shareholder_list'), {
            'profit_scope': 'month', 'profit_year': 2026, 'profit_month': 8,
        })
        report_response = self.client.get(reverse('reports_home'), {
            'report_type': 'monthly_income', 'range_mode': 'month',
            'month': '2026-08', 'branch_id': 'all',
        })

        self.assertEqual(accounts_response.status_code, 200)
        self.assertEqual(shareholder_response.status_code, 200)
        self.assertEqual(report_response.status_code, 200)
        self.assertEqual(
            accounts_response.context['summary']['net_profit'],
            report_response.context['income_net_total'],
        )
        self.assertEqual(accounts_response.context['summary']['net_profit'], -1000)
        self.assertEqual(shareholder_response.context['shareholder_profit_total'], -1000)
        self.assertEqual(accounts_response.context['summary']['payroll_total'], 62500)

    def test_sports_manager_signature_is_used_across_reports_and_new_vouchers(self):
        self.user.username = 'المدير الرياضي'
        self.user.first_name = 'حسين البيسوني'
        self.user.save()
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.can_reports = True
        profile.save()
        JobTitle.objects.create(name='مدير التشغيل')
        JobTitle.objects.create(name='المدير الرياضي')
        Employee.objects.create(name='مدير التشغيل المسجل', job_title='مدير التشغيل')
        Employee.objects.create(name='حسين البيسوني', job_title='المدير الرياضي')
        expense_category = ExpenseCategory.objects.create(name='بند توقيع الحساب')
        for route in ['accounts_home', 'financial_voucher_list', 'reports_home']:
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {
                    'month': '2026-08', 'signature_title': 'مدير التشغيل', 'branch_id': 'all',
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['signature_title'], 'المدير الرياضي')
                self.assertEqual(response.context['signature_name'], 'حسين البيسوني')
                self.assertEqual(response.context['signature_titles'], ['المدير الرياضي'])
                self.assertEqual(response.context['employee_names_by_title'], {
                    'المدير الرياضي': ['حسين البيسوني'],
                })

        create_url = reverse('financial_voucher_create', args=['disbursement'])
        page = self.client.get(create_url)
        self.assertTrue(page.context['form'].fields['signature_title'].disabled)
        self.assertEqual(page.context['form'].initial['signature_name'], 'حسين البيسوني')
        response = self.client.post(create_url, {
            'expense_category': expense_category.pk,
            'amount': 100, 'statement': 'اختبار توقيع الحساب', 'voucher_date': '2026-08-01',
            'signature_title': 'مدير التشغيل', 'signature_name': 'اسم غير صحيح',
        })
        self.assertEqual(response.status_code, 302)
        voucher = FinancialVoucher.objects.get(statement='اختبار توقيع الحساب')
        self.assertEqual(voucher.signature_title, 'مدير النشاط الرياضي')
        self.assertEqual(voucher.signature_name, 'حسين البيسوني')

        # Viewing an existing document must not relabel its historical signer.
        voucher.signature_title = 'مدير التشغيل'
        voucher.signature_name = 'مدير التشغيل المسجل'
        voucher.save()
        detail = self.client.get(reverse('financial_voucher_detail', args=[voucher.pk]))
        self.assertContains(detail, 'مدير التشغيل المسجل')
        voucher.refresh_from_db()
        self.assertEqual(voucher.signature_title, 'مدير التشغيل')

        self.user.first_name = ''
        self.user.save()
        fallback = self.client.get(reverse('accounts_home'))
        self.assertEqual(fallback.context['signature_name'], 'حسين البيسوني')
        self.user.username = 'tester'
        self.user.save()
        normal = self.client.get(reverse('accounts_home'))
        self.assertEqual(normal.context['signature_title'], 'مدير التشغيل')

    def test_accounts_payroll_actions_menu_and_a5_employee_receipt(self):
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.save()
        employee = Employee.objects.create(
            name='موظف إقرار المرتب',
            job_title='مسئول إداري أول',
            salary=8500,
        )
        branding = AppSetting.current()
        branding.company_logo_data = b'payroll-logo'
        branding.company_logo_content_type = 'image/png'
        branding.company_logo_name = 'payroll-logo.png'
        branding.save()

        response = self.client.get(reverse('accounts_home'), {'month': '2026-08'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="payroll-actions-menu no-print"')
        self.assertContains(response, 'id="payrollSectionToggle"')
        self.assertContains(response, 'id="payrollSection" hidden')
        self.assertContains(response, "payrollSectionToggle.addEventListener('click'")
        self.assertContains(response, 'class="payroll-actions-toggle"')
        self.assertContains(response, 'class="payroll-actions-dropdown"')
        self.assertContains(response, 'المكافآت')
        self.assertContains(response, 'الخصومات')
        self.assertContains(response, 'السلف')
        self.assertContains(response, 'تصدير PDF لمرتبات الموظفين')
        self.assertContains(response, 'onclick="printPayrollReport()"')
        self.assertContains(response, 'function printPayrollReport()')
        self.assertContains(response, 'تقرير مرتبات الموظفين')
        self.assertContains(response, 'class="payroll-export-only">إجمالي المرتب</th>')
        self.assertContains(response, reverse('persistent_media', args=['branding', branding.pk, 'company_logo']))
        self.assertEqual(response.context['summary']['payroll_rows'][0]['gross_total'], 8500)
        self.assertNotContains(response, 'payroll-employee-checkbox')
        self.assertNotContains(response, 'تحديد كل الموظفين')
        self.assertNotContains(response, 'تصدير PDF للمحدد')
        self.assertNotContains(response, 'exportSelectedPayroll')
        self.assertContains(response, "document.querySelectorAll('.accounts-actions-menu, .payroll-actions-menu')")
        receipt_url = reverse('payroll_receipt', args=[employee.pk])
        self.assertContains(response, receipt_url)
        self.assertContains(response, 'data-receipt-url=')

        receipt = self.client.get(receipt_url, {'month': '2026-08', 'branch_id': 'all'})
        self.assertEqual(receipt.status_code, 200)
        self.assertContains(receipt, 'إقرار استلام مرتب')
        self.assertContains(receipt, 'موظف إقرار المرتب')
        self.assertContains(receipt, 'أغسطس 2026')
        self.assertContains(receipt, '8,500 جنيه مصري')
        self.assertContains(receipt, 'ثمانية آلاف وخمسمائة جنيه مصري فقط لا غير')
        self.assertContains(receipt, '@page{size:A5 portrait')
        self.assertContains(receipt, 'التوقيع:')
        self.assertContains(receipt, 'مسئول إداري أول')
        self.assertContains(receipt, 'printPayrollReceipt()')
        self.assertContains(receipt, 'font-family:"Times New Roman",Times,serif')
        self.assertContains(receipt, 'class="payroll-receipt-header" dir="ltr"')
        self.assertContains(receipt, 'justify-content:flex-start')
        self.assertContains(receipt, 'grid-template-areas:"amount label"')
        self.assertNotContains(receipt, 'جميع الفروع')

    def test_bonus_daily_income_combines_bookings_with_paid_ball_field_academies_only(self):
        target_day = date(2026, 7, 15)
        profile, _ = UserPermission.objects.get_or_create(user=self.user)
        profile.can_accounts = True
        profile.save()
        job = JobTitle.objects.create(name='مسئول إداري أول')
        BonusTier.objects.create(
            job_title=job,
            source_type=BonusTier.SOURCE_DAILY_BOOKING,
            from_amount=1000,
            to_amount=1500,
            bonus_amount=300,
        )
        Employee.objects.create(name='مسئول اختبار البونص', job_title=job.name, salary=5000)

        football_academy = Academy.objects.create(
            name='أكاديمية ملاعب الكرة', sport_activity='كرة قدم', company_name='شركة الكرة',
            manager_name='مدير الكرة', manager_phone='01000000201',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date(2026, 1, 1), contract_end_date=date(2026, 12, 31),
            subscription_type='fixed', monthly_subscription=700,
        )
        swimming_academy = Academy.objects.create(
            name='أكاديمية حمام السباحة', sport_activity='سباحة', company_name='شركة السباحة',
            manager_name='مدير السباحة', manager_phone='01000000202',
            operation_place=OPERATION_PLACE_CHOICES[3][0],
            contract_start_date=date(2026, 1, 1), contract_end_date=date(2026, 12, 31),
            subscription_type='fixed', monthly_subscription=900,
        )
        AcademyMonthlyRentPayment.objects.create(
            academy=football_academy, month=date(2026, 7, 1),
            expected_amount=700, paid_amount=700, payment_date=target_day,
        )
        AcademyMonthlyRentPayment.objects.create(
            academy=swimming_academy, month=date(2026, 7, 1),
            expected_amount=900, paid_amount=900, payment_date=target_day,
        )
        booking = DailyBooking.objects.create(
            venue=OPERATION_PLACE_CHOICES[0][0], booking_date=target_day,
            start_time=TIME_CHOICES[0][0], end_time=TIME_CHOICES[2][0],
            customer_name='عميل دخل يومي', customer_phone='01100000201',
            total_amount=400, advance_payment=400, remaining_amount=0,
        )
        DailyBookingCheckout.objects.create(
            booking=booking, income_date=target_day,
            customer_name=booking.customer_name, customer_phone=booking.customer_phone,
            venue=booking.venue, booking_date=booking.booking_date,
            start_time=booking.start_time, end_time=booking.end_time,
            total_amount=400, advance_payment=400, remaining_amount=0,
        )

        response = self.client.get(reverse('accounts_home'), {'month': '2026-07'})
        summary = response.context['summary']
        self.assertEqual(summary['daily_booking_income'], 400)
        self.assertEqual(summary['ball_field_academy_income'], 700)
        self.assertEqual(summary['daily_income_total'], 1100)
        self.assertEqual(summary['gross_income'], 400)
        self.assertEqual(summary['payroll_rows'][0]['bonus'], 300)
        self.assertContains(response, 'الدخل اليومي المعتمد للبونص')
        self.assertNotContains(response, 'الحجز اليومي: 400 + أكاديميات ملاعب الكرة والباسكت: 700')
        self.assertNotContains(response, 'تكلفة الأجور شاملة السلف')
        self.assertContains(response, '.accounts-summary-cards .card{width:100%;height:132px')

    def test_cafeteria_specialist_is_limited_to_sales_menu_and_inventory(self):
        specialist = User.objects.create_user(username='Cafeteria_Specialist', password='test-password')
        profile = UserPermission.objects.create(user=specialist, can_cafeteria=True)
        category = CafeteriaCategory.objects.create(code=55, name='اختبار المنيو')
        CafeteriaItem.objects.create(
            category=category, code=1, name='صنف منخفض', opening_quantity=4,
            purchase_price=5, sale_price=10,
        )
        self.client.force_login(specialist)

        response = self.client.get(reverse('dashboard'))
        self.assertRedirects(response, reverse('cafe_sale_list'))
        response = self.client.get(reverse('academy_list'))
        self.assertRedirects(response, reverse('cafe_sale_list'))

        response = self.client.get(reverse('cafe_sale_list'))
        self.assertContains(response, reverse('cafe_menu'))
        self.assertNotContains(response, reverse('cafe_cash_supply_create'))
        self.assertNotContains(response, reverse('cafe_category_list'))
        self.assertNotContains(response, reverse('cafe_item_list'))
        self.assertNotContains(response, reverse('cafe_purchase_list'))
        self.assertNotContains(response, 'لوحة التحكم')

        response = self.client.get(reverse('cafe_cash_supply_create') + '?next=sales')
        self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse('cafe_menu'))
        self.assertContains(response, 'اختبار المنيو')
        self.assertContains(response, 'صنف منخفض')
        self.assertContains(response, 'menu-low-stock')

    def test_academy_member_excel_templates_and_buttons_are_available_for_both_screens(self):
        academy = Academy.objects.create(
            name='Excel Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000111',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=30),
        )
        for role in ('staff', 'player'):
            list_url = reverse('academy_member_list', args=[academy.pk]) + f'?role={role}'
            response = self.client.get(list_url)
            self.assertContains(response, 'id="academyMemberActionsMenu"')
            self.assertContains(response, 'aria-label="فتح قائمة إجراءات الأعضاء"')
            self.assertContains(response, 'const minimumMenuVisibilityMs = 1000;')
            self.assertContains(response, '.timed-actions-dropdown label.btn{width:100%!important;min-width:0!important;box-sizing:border-box}')
            self.assertContains(response, '<a class="btn btn-secondary" href="/academies/">رجوع</a>', html=True)
            self.assertContains(response, 'استيراد من Excel')
            self.assertContains(response, 'نموذج ملف الإضافة')
            self.assertContains(response, reverse('academy_member_excel_import', args=[academy.pk]))

            template_url = reverse('academy_member_excel_template', args=[academy.pk]) + f'?role={role}'
            response = self.client.get(template_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response['Content-Type'],
                'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            )
            with zipfile.ZipFile(BytesIO(response.content)) as workbook:
                worksheet_names = [
                    name for name in workbook.namelist()
                    if name.startswith('xl/worksheets/') and name.endswith('.xml')
                ]
                self.assertTrue(any(
                    b'dataValidations' in workbook.read(name)
                    for name in worksheet_names
                ))

    def test_academy_member_excel_import_accepts_incomplete_staff_and_player_rows(self):
        academy = Academy.objects.create(
            name='Import Academy', sport_activity='Football', company_name='Company',
            manager_name='Manager', manager_phone='01000000112',
            operation_place=OPERATION_PLACE_CHOICES[0][0],
            contract_start_date=date.today(), contract_end_date=date.today() + timedelta(days=30),
        )
        fixtures = Path(__file__).resolve().parent / 'testdata'
        import_url = reverse('academy_member_excel_import', args=[academy.pk])

        staff_bytes = (fixtures / 'academy_staff_import_sample.xlsx').read_bytes()
        response = self.client.post(import_url, {
            'role': 'staff',
            'excel_file': SimpleUploadedFile(
                'staff.xlsx', staff_bytes,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            ),
        })
        self.assertRedirects(response, reverse('academy_member_list', args=[academy.pk]) + '?role=staff')
        self.assertTrue(academy.members.filter(role=AcademyMember.ROLE_ADMIN, name='إداري مستورد').exists())
        unnamed_staff = academy.members.get(role=AcademyMember.ROLE_COACH, name='بدون اسم - صف 6')
        self.assertEqual(unnamed_staff.phone, '')
        self.assertEqual(unnamed_staff.job_title, 'مدرب')

        player_bytes = (fixtures / 'academy_players_import_sample.xlsx').read_bytes()
        response = self.client.post(import_url, {
            'role': 'player',
            'excel_file': SimpleUploadedFile(
                'players.xlsx', player_bytes,
                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            ),
        })
        self.assertRedirects(response, reverse('academy_member_list', args=[academy.pk]) + '?role=player')
        player = academy.members.get(role=AcademyMember.ROLE_PLAYER, name='لاعب مستورد')
        self.assertEqual(player.birth_date, date(2012, 5, 6))
        self.assertEqual(player.monthly_subscription, 250)
        unnamed_player = academy.members.get(role=AcademyMember.ROLE_PLAYER, name='بدون اسم - صف 6')
        self.assertFalse(unnamed_player.is_active)
        self.assertFalse(unnamed_player.is_published_on_website)

    def test_weight_item_uses_kilogram_price_and_gram_stock(self):
        item = CafeteriaItem.objects.create(
            code=801, name='Coffee beans', item_type=CafeteriaItem.TYPE_WEIGHT,
            opening_quantity=1000, purchase_price=600, sale_price=1000,
        )
        purchase = CafeteriaPurchase.objects.create(
            item=item, purchase_date=date.today(), quantity=500, unit_price=600,
        )
        sale = CafeteriaSale.objects.create(
            item=item, sale_date=date.today(), quantity=250, unit_price=1000,
        )
        self.assertEqual(purchase.total_amount, 300)
        self.assertEqual(sale.total_amount, 250)
        self.assertEqual(sale.estimated_profit, 100)
        self.assertEqual(item.stock_quantity, 1250)

    def test_mixed_recipe_checkout_deducts_components_and_delete_restores_them(self):
        beans = CafeteriaItem.objects.create(
            code=811, name='Beans', item_type=CafeteriaItem.TYPE_WEIGHT,
            opening_quantity=100, purchase_price=500,
        )
        sugar = CafeteriaItem.objects.create(
            code=812, name='Sugar', item_type=CafeteriaItem.TYPE_WEIGHT,
            opening_quantity=100, purchase_price=100,
        )
        coffee = CafeteriaItem.objects.create(
            code=813, name='Turkish coffee', item_type=CafeteriaItem.TYPE_MIXED,
            sale_price=20,
        )
        CafeteriaRecipeComponent.objects.create(product=coffee, component=beans, quantity=10)
        CafeteriaRecipeComponent.objects.create(product=coffee, component=sugar, quantity=10)
        self.assertEqual(coffee.stock_quantity, 10)
        self.assertEqual(coffee.base_unit_cost, Decimal('6'))

        response = self.client.post(reverse('cafe_sale_list'), {
            'sale_date': date.today().isoformat(),
            'checkout_action': 'sale',
            'order_items': json.dumps([{'item_id': coffee.id, 'quantity': 2}]),
        })
        self.assertRedirects(response, reverse('cafe_sale_list'))
        sale = CafeteriaSale.objects.get(item=coffee)
        self.assertEqual(CafeteriaIngredientUsage.objects.filter(sale=sale).count(), 2)
        self.assertEqual(beans.stock_quantity, 80)
        self.assertEqual(sugar.stock_quantity, 80)
        self.assertEqual(sale.estimated_profit, 28)

        sale.delete()
        self.assertEqual(beans.stock_quantity, 100)
        self.assertEqual(sugar.stock_quantity, 100)
