import json
import logging
import re
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from io import BytesIO
from pathlib import Path
from calendar import monthrange
from decimal import Decimal
from django.contrib.auth.decorators import login_required
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib import messages
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.db import DatabaseError, transaction
from django.db.models.deletion import ProtectedError
from django.db.models import Sum, Q, Count, Prefetch
from django.http import HttpResponse, Http404, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from datetime import date, timedelta
from .models import Academy, DailyBooking, Customer, OperationDayCancellation, AcademyOperationOverride, Shareholder, ShareholderProfitWithdrawal, Employee, FoundingExpense, ExpenseCategory, AllocatedAmountCategory, AllocatedAmountTransaction, MonthlyExpense, DailyExpense, OperatingExpense, CafeteriaCategory, CafeteriaItem, CafeteriaRecipeComponent, CafeteriaIngredientUsage, CafeteriaPurchase, CafeteriaAddon, CafeteriaSale, CafeteriaHospitality, CafeteriaHospitalityItem, CafeteriaHospitalityPayment, CafeteriaCashSupply, CafeteriaOperatingExpense, UserPermission, DailyBookingCheckout, DailyIncomeSupply, JobTitle, BonusTier, AppSetting, WebsiteSetting, Branch, BranchGalleryImage, Facility, SportActivityMedia, Activity, AcademyMember, AcademyMonthlyRentPayment, AcademyRentPaymentEntry, AcademyDepositPlan, AcademyDepositInstallment, FinancialVoucher, FinancialVoucherAcademyAllocation, FinancialVoucherIncomeAllocation, SecurityMovement
from .forms import AcademyForm, DailyBookingForm, ShareholderForm, ShareholderProfitWithdrawalForm, EmployeeForm, EmployeeTerminationForm, FoundingExpenseForm, ExpenseCategoryForm, AllocatedAmountCategoryForm, AllocatedAmountTransactionForm, MonthlyExpenseForm, DailyExpenseForm, OperatingExpenseForm, CafeteriaCategoryForm, CafeteriaItemForm, CafeteriaRecipeComponentFormSet, CafeteriaPurchaseForm, CafeteriaAddonForm, CafeteriaSaleForm, CafeteriaCashSupplyForm, CafeteriaOperatingExpenseForm, EESSUserForm, EESSUserUpdateForm, EESSPermissionForm, JobTitleForm, BonusTierForm, AppSettingForm, WebsiteSettingForm, BranchForm, BranchGalleryImageFormSet, FacilityForm, SportActivityMediaForm, ActivityForm, AcademyMemberForm, DailyIncomeSupplyForm, AcademyDepositPlanForm, FinancialVoucherForm, split_values
from .constants import OPERATION_SCREEN_PLACES, TIME_INDEX, SLOT_LABELS, WEEKDAY_AR, PERIOD_CHOICES, PERIOD_SLOT_RANGES, TIME_CHOICES
from .models import AcademyPlayerMonthlySubscription
from .models import FacilityGalleryImage
from .forms import FacilityGalleryImageFormSet
from .middleware import (
    external_cafeteria_user,
    issue_external_cafeteria_access,
    is_cafeteria_specialist,
)


logger = logging.getLogger(__name__)
from .branching import TRAINING_YEAR_CHOICES, selected_branch, selected_training_year
from .member_excel import parse_academy_members_xlsx
from .models import PayrollAdjustment
from .models import CafeteriaStaffOrder, CafeteriaStaffOrderItem
from .payroll_forms import PayrollAdjustmentForm
from .models import AcademyTrainingAttendance, AcademyTrainingGroup, AcademyTrainingGroupPlayer
from .group_forms import AcademyTrainingGroupForm, AcademyTrainingGroupPlayerForm
from .restricted_access import restricted_academy_portal
from .security_views import security_home, security_movement, security_correction


def health_check(request):
    response = JsonResponse({'status': 'ok'})
    response['Cache-Control'] = 'no-store'
    return response

def persistent_media(request, model_name, pk, field_name):
    allowed = {
        'branding': (AppSetting, {'company_logo', 'main_screen_image'}),
        'website': (WebsiteSetting, {'hero_image', 'about_image'}),
        'branch': (Branch, {'logo', 'image'}),
        'branch_gallery': (BranchGalleryImage, {'image'}),
        'facility_gallery': (FacilityGalleryImage, {'image'}),
        'facility': (Facility, {'image'}),
        'sport': (SportActivityMedia, {'image'}),
        'academy': (Academy, {'logo', 'website_image', 'manager_photo'}),
        'member': (AcademyMember, {'photo'}),
        'shareholder': (Shareholder, {'photo'}),
        'cafeteria_category': (CafeteriaCategory, {'image'}),
        'cafeteria_item': (CafeteriaItem, {'image'}),
    }
    model_config = allowed.get(model_name)
    if not model_config or field_name not in model_config[1]:
        raise Http404
    data_field = f'{field_name}_data'
    content_type_field = f'{field_name}_content_type'
    # Fetch only the requested image instead of loading every binary image
    # stored on the same settings/branch record.
    instance = get_object_or_404(
        model_config[0].objects.only(data_field, content_type_field),
        pk=pk,
    )
    data = getattr(instance, data_field, None)
    if not data:
        raise Http404
    response = HttpResponse(
        bytes(data),
        content_type=getattr(instance, content_type_field, '') or 'image/jpeg',
    )
    response['Cache-Control'] = 'public, no-cache'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def _selected_training_year(request):
    return selected_training_year(request)


def _training_year_bounds(value):
    try:
        start_year, end_year = [int(part) for part in value.split('-', 1)]
    except (TypeError, ValueError):
        start_year, end_year = 2026, 2027
    return date(start_year, 7, 1), date(end_year, 6, 30)


def _activity_symbol(name):
    value = (name or '').lower()
    symbols = (
        (('قدم', 'football', 'soccer'), '⚽'),
        (('سلة', 'basket'), '🏀'),
        (('طائرة', 'volley'), '🏐'),
        (('تنس', 'tennis'), '🎾'),
        (('سباحة', 'swim'), '🏊'),
        (('جيم', 'لياقة', 'gym', 'fitness'), '🏋️'),
        (('قوس', 'سهم', 'archery'), '🏹'),
        (('كاراتيه', 'تايكوندو', 'كونغ', 'martial'), '🥋'),
        (('يد', 'handball'), '🤾'),
        (('بادل', 'padel'), '🎾'),
    )
    for keywords, symbol in symbols:
        if any(keyword in value for keyword in keywords):
            return symbol
    return '🏅'


def _company_short_name(company_name):
    words = re.findall(r'[A-Za-z0-9]+', company_name or '')
    if words:
        return ''.join(word[0].upper() for word in words[:6])
    return 'EESS'


PUBLIC_TEXT = {
    'ar': {
        'menu': 'القائمة',
        'nav_about': 'عن الشركة', 'nav_activities': 'الأنشطة', 'nav_branches': 'الفروع',
        'nav_academies': 'الأكاديميات', 'nav_team': 'فريقنا', 'nav_contact': 'تواصل معنا',
        'admin_login': 'دخول الإدارة', 'rights': 'جميع الحقوق محفوظة',
        'hero_default': 'نقدم منظومة رياضية متكاملة تجمع بين الإدارة الاحترافية، التدريب المتخصص، وصناعة بيئة آمنة ومحفزة لبناء أجيال أقوى.',
        'explore_academies': 'استكشف الأكاديميات', 'contact_us': 'تواصل معنا',
        'stat_branches': 'فرع رياضي', 'stat_activities': 'لعبة ونشاط',
        'stat_academies': 'أكاديمية متخصصة', 'stat_coaches': 'مدرب محترف',
        'about_kicker': 'من نحن', 'about_default_title': 'رياضة باحترافية.. مستقبل بلا حدود',
        'about_default': 'نحوّل الرياضة إلى تجربة متكاملة واحترافية. ندير الفروع والأكاديميات ونطوّر البرامج التدريبية وفق أعلى معايير الجودة، لنمنح كل لاعب مساحة حقيقية للنمو والتفوق.',
        'value_1_title': 'احترافية', 'value_1_text': 'معايير واضحة في الإدارة والتدريب',
        'value_2_title': 'تطوير مستمر', 'value_2_text': 'برامج تناسب كل مستوى ومرحلة',
        'value_3_title': 'بيئة آمنة', 'value_3_text': 'تجربة موثوقة للاعب والأسرة',
        'value_4_title': 'نتائج قابلة للقياس', 'value_4_text': 'نحو أهداف رياضية حقيقية',
        'activities_kicker': 'اكتشف شغفك', 'activities_title': 'الألعاب والأنشطة',
        'activities_intro': 'مجموعة متنوعة من الأنشطة الرياضية بإشراف فرق تدريب متخصصة داخل فروعنا.',
        'academy_singular': 'أكاديمية', 'activity_default': 'برامج تدريبية متخصصة لجميع المستويات.',
        'activities_empty': 'سيتم إضافة الأنشطة قريبًا.',
        'branches_kicker': 'أقرب إليك', 'branches_title': 'فروعنا',
        'branches_intro': 'منشآت رياضية مجهزة لتقديم تجربة تدريب وتشغيل عالية الجودة.',
        'branch_default': 'فرع متكامل لخدمة مختلف الألعاب والأنشطة الرياضية.',
        'branches_empty': 'سيتم الإعلان عن الفروع قريبًا.',
        'academies_kicker': 'تدريب يصنع الفارق', 'academies_title': 'أكاديمياتنا الرياضية',
        'academies_intro': 'اختر الأكاديمية المناسبة وابدأ رحلتك مع تدريب منظم وخبرة احترافية.',
        'academy_default': 'أكاديمية متخصصة تقدم تجربة تدريبية احترافية.',
        'learn_more': 'اعرف المزيد', 'academies_empty': 'سيتم إضافة الأكاديميات قريبًا.',
        'team_kicker': 'خبرة وشغف', 'team_title': 'مدربونا',
        'team_intro': 'طاقم تدريبي يضع تطوير اللاعب وسلامته في مقدمة الأولويات.',
        'coach': 'مدرب', 'board_kicker': 'قيادة برؤية', 'board_title': 'مجلس الإدارة',
        'board_intro': 'فريق يقود نمو الشركة ويطوّر أثرها في القطاع الرياضي.',
        'board_member': 'عضو مجلس الإدارة', 'contact_kicker': 'ابدأ الآن',
        'contact_title': 'جاهز تبدأ رحلتك الرياضية؟',
        'contact_intro': 'تواصل معنا لمعرفة البرامج المتاحة، مواعيد التدريب، وأقرب فرع إليك.',
        'phone': 'الهاتف', 'email': 'البريد الإلكتروني', 'address': 'العنوان', 'location': 'الموقع',
        'whatsapp': 'تواصل عبر واتساب', 'whatsapp_label': 'واتساب',
        'back_academies': 'العودة إلى الأكاديميات', 'about_academy': 'عن الأكاديمية',
        'academy_manager': 'مدير الأكاديمية', 'academy_coaches': 'مدربو الأكاديمية',
        'professional_training': 'تدريب احترافي في', 'activity': 'النشاط', 'branch': 'الفرع',
        'view_location': 'عرض الموقع على الخريطة',
        'academy_detail_default': 'أكاديمية متخصصة تعمل ضمن منظومة EESS لتقديم تدريب رياضي منظم وآمن وفعّال.',
        'training_team': 'فريق التدريب', 'academy_coaches': 'مدربو الأكاديمية',
        'join': 'انضم إلى', 'join_intro': 'تواصل معنا لمعرفة المواعيد والبرامج المتاحة.',
    },
    'en': {
        'menu': 'Menu',
        'nav_about': 'About', 'nav_activities': 'Activities', 'nav_branches': 'Branches',
        'nav_academies': 'Academies', 'nav_team': 'Our Team', 'nav_contact': 'Contact',
        'admin_login': 'Management Login', 'rights': 'All rights reserved',
        'hero_default': 'We deliver an integrated sports ecosystem combining professional management, specialist coaching, and a safe, inspiring environment for stronger generations.',
        'explore_academies': 'Explore Academies', 'contact_us': 'Contact Us',
        'stat_branches': 'Sports Branches', 'stat_activities': 'Sports & Activities',
        'stat_academies': 'Specialist Academies', 'stat_coaches': 'Professional Coaches',
        'about_kicker': 'Who We Are', 'about_default_title': 'Professional Sport. Limitless Potential.',
        'about_default': 'We turn sport into a complete professional experience. We manage branches and academies and develop training programmes to high quality standards, giving every athlete a real opportunity to grow and excel.',
        'value_1_title': 'Professionalism', 'value_1_text': 'Clear standards in management and coaching',
        'value_2_title': 'Continuous Growth', 'value_2_text': 'Programmes for every level and stage',
        'value_3_title': 'Safe Environment', 'value_3_text': 'A trusted experience for athletes and families',
        'value_4_title': 'Measurable Results', 'value_4_text': 'Progress towards real sporting goals',
        'activities_kicker': 'Discover Your Passion', 'activities_title': 'Sports & Activities',
        'activities_intro': 'A diverse selection of sports led by specialist coaching teams across our branches.',
        'academy_singular': 'Academies', 'activity_default': 'Specialist training programmes for every level.',
        'activities_empty': 'Activities will be added soon.',
        'branches_kicker': 'Closer to You', 'branches_title': 'Our Branches',
        'branches_intro': 'Well-equipped sports facilities delivering high-quality training and operations.',
        'branch_default': 'A fully equipped branch serving a wide range of sports and activities.',
        'branches_empty': 'Our branches will be announced soon.',
        'academies_kicker': 'Training That Makes a Difference', 'academies_title': 'Our Sports Academies',
        'academies_intro': 'Choose the right academy and begin your journey with structured training and professional expertise.',
        'academy_default': 'A specialist academy delivering a professional training experience.',
        'learn_more': 'Learn More', 'academies_empty': 'Academies will be added soon.',
        'team_kicker': 'Experience & Passion', 'team_title': 'Our Coaches',
        'team_intro': 'A coaching team committed to athlete development, wellbeing, and safety.',
        'coach': 'Coach', 'board_kicker': 'Leadership with Vision', 'board_title': 'Board of Directors',
        'board_intro': 'A leadership team driving the company’s growth and impact across the sports sector.',
        'board_member': 'Board Member', 'contact_kicker': 'Start Today',
        'contact_title': 'Ready to Begin Your Sporting Journey?',
        'contact_intro': 'Contact us to learn about available programmes, training schedules, and your nearest branch.',
        'phone': 'Phone', 'email': 'Email', 'address': 'Address', 'location': 'Location',
        'whatsapp': 'Contact Us on WhatsApp', 'whatsapp_label': 'WhatsApp',
        'back_academies': 'Back to Academies', 'about_academy': 'About the Academy',
        'academy_manager': 'Academy Manager', 'academy_coaches': 'Academy Coaches',
        'professional_training': 'Professional Training in', 'activity': 'Activity', 'branch': 'Branch',
        'view_location': 'View Location on Map',
        'academy_detail_default': 'A specialist academy within the EESS ecosystem, delivering structured, safe, and effective sports training.',
        'training_team': 'Coaching Team', 'academy_coaches': 'Academy Coaches',
        'join': 'Join', 'join_intro': 'Contact us to learn about schedules and available programmes.',
    },
}


def _public_language_context(request):
    requested = request.GET.get('lang')
    if requested in PUBLIC_TEXT:
        request.session['public_language'] = requested
    language = request.session.get('public_language', 'ar')
    if language not in PUBLIC_TEXT:
        language = 'ar'
    return {
        'site_lang': language,
        'is_english': language == 'en',
        't': PUBLIC_TEXT[language],
        'language_switch_label': 'العربية' if language == 'en' else 'English',
        'language_switch_url': f'{request.path}?lang={"ar" if language == "en" else "en"}',
    }


def _localized_value(obj, arabic_field, english_field, language, fallback=''):
    if language == 'en':
        value = getattr(obj, english_field, '')
        if value and str(value).strip():
            return value
    value = getattr(obj, arabic_field, '')
    return value if value and str(value).strip() else fallback


_PUBLIC_ACTIVITY_NAMES_EN = {
    'سباحة': 'Swimming',
    'كرة قدم': 'Football',
    'جمباز': 'Gymnastics',
    'جيم': 'Fitness',
    'كرة سلة': 'Basketball',
    'كرة طائرة': 'Volleyball',
    'القوس والسهم': 'Archery',
    'fitness': 'Fitness',
    'gym': 'Fitness',
    'football': 'Football',
    'swimming': 'Swimming',
}

_PUBLIC_ACTIVITY_HEADLINES_AR = {
    'سباحة': 'نصنع التميز في السباحة',
    'كرة قدم': 'نصنع التميز في كرة القدم',
    'جمباز': 'نصنع التميز في الجمباز',
    'جيم': 'نصنع التميز في اللياقة البدنية',
    'كرة سلة': 'نصنع التميز في كرة السلة',
    'كرة طائرة': 'نصنع التميز في الكرة الطائرة',
    'القوس والسهم': 'نصنع التميز في القوس والسهم',
}


def _public_activity_name(academy, language):
    arabic_name = str(academy.sport_activity or '').strip()
    english_name = str(academy.sport_activity_en or '').strip()
    if language == 'en':
        return english_name or _PUBLIC_ACTIVITY_NAMES_EN.get(arabic_name.casefold(), arabic_name)
    return arabic_name


def _public_activity_headline(academy, language, activity_name):
    arabic_name = str(academy.sport_activity or '').strip()
    if language == 'en':
        return f'Building Excellence in {activity_name}' if activity_name else 'Building Sporting Excellence'
    return _PUBLIC_ACTIVITY_HEADLINES_AR.get(arabic_name.casefold(), 'نصنع التميز الرياضي')


def _prepare_public_objects(language, branding, website, branches, academies, coaches, board_members):
    branding.public_company_name = (
        branding.company_name
        if language == 'en'
        else (branding.company_name_ar or branding.company_name)
    )
    website.public_hero_title = website.hero_title_en if language == 'en' else website.hero_title_ar
    website.public_hero_text = _localized_value(website, 'hero_text', 'hero_text_en', language)
    website.public_about_title = _localized_value(website, 'about_title', 'about_title_en', language)
    website.public_about_text = _localized_value(website, 'about_text', 'about_text_en', language)
    website.public_address = _localized_value(website, 'address', 'address_en', language)
    website.public_footer_text = _localized_value(website, 'footer_text', 'footer_text_en', language)
    def prepare_branch(branch):
        if not branch:
            return
        branch.public_name = _localized_value(branch, 'display_name', 'name_en', language, branch.display_name)
        branch.public_location = _localized_value(branch, 'location', 'location_en', language)
        branch.public_description = _localized_value(
            branch, 'website_description', 'website_description_en', language,
        )

    def prepare_academy(academy):
        if not academy:
            return
        academy.public_name = _localized_value(academy, 'name', 'name_en', language, academy.name)
        academy.public_activity = _public_activity_name(academy, language)
        academy.public_detail_title = _public_activity_headline(
            academy, language, academy.public_activity,
        )
        academy.public_description = _localized_value(
            academy, 'website_description', 'website_description_en', language,
        )
        academy.public_manager_name = _localized_value(
            academy, 'manager_name', 'manager_name_en', language, academy.manager_name,
        )
        academy.public_manager_bio = _localized_value(
            academy, 'manager_bio', 'manager_bio_en', language,
        )
        prepare_branch(getattr(academy, 'branch', None))

    for branch in branches:
        prepare_branch(branch)
    for academy in academies:
        prepare_academy(academy)
    for person in coaches:
        person.public_name = _localized_value(person, 'name', 'name_en', language, person.name)
        person.public_job_title = _localized_value(person, 'job_title', 'job_title_en', language)
        person.public_bio = _localized_value(person, 'website_bio', 'website_bio_en', language)
        prepare_academy(getattr(person, 'academy', None))
    for person in board_members:
        person.public_name = _localized_value(person, 'name', 'name_en', language, person.name)
        person.public_job_title = _localized_value(person, 'job_title', 'job_title_en', language)
        person.public_bio = _localized_value(person, 'website_bio', 'website_bio_en', language)
        identity = f'{person.name or ""} {person.name_en or ""}'.casefold()
        person.photo_focus_up = 'حسين' in identity or 'hussein' in identity or 'bassiouni' in identity


def _can_manage_users(user):
    if user.is_superuser or user.is_staff:
        return True
    try:
        return bool(user.eess_permissions.can_users or user.eess_permissions.can_settings)
    except Exception:
        return False


def _board_member_display_rank(member):
    """Keep the chairman first while preserving the saved order for everyone else."""
    arabic_title = (member.job_title or '').strip().casefold()
    english_title = (member.job_title_en or '').strip().casefold()
    combined_title = f'{arabic_title} {english_title}'
    if 'نائب رئيس' in combined_title or 'vice chairman' in combined_title:
        return 1
    if 'رئيس مجلس الإدارة' in combined_title or 'chairman' in combined_title:
        return 0
    return 2


def public_website(request):
    language_context = _public_language_context(request)
    language = language_context['site_lang']
    branding, _ = AppSetting.objects.defer(
        'company_logo_data',
        'main_screen_image_data',
    ).get_or_create(pk=1)
    website, _ = WebsiteSetting.objects.defer(
        'hero_image_data',
        'about_image_data',
    ).get_or_create(pk=1)
    branches = list(
        Branch.objects.filter(is_published_on_website=True)
        .defer('logo_data', 'image_data')
        .prefetch_related(
            Prefetch(
                'gallery_images',
                queryset=BranchGalleryImage.objects.defer('image_data').order_by('id'),
            ),
            Prefetch(
                'facilities',
                queryset=Facility.objects.defer('image_data').prefetch_related(
                    Prefetch('gallery_images', queryset=FacilityGalleryImage.objects.defer('image_data').order_by('id'))
                ).order_by('name'),
            ),
        )
        .order_by('name')
    )
    academies = list(
        Academy.objects.filter(is_published_on_website=True)
        .select_related('branch')
        .defer('logo_data', 'website_image_data', 'manager_photo_data', 'branch__logo_data', 'branch__image_data')
        .order_by('name')
    )
    activity_media = {
        item.name.strip().casefold(): item
        for item in SportActivityMedia.objects.filter(is_active=True).defer('image_data')
    }
    activity_names = []
    for academy in academies:
        name = (academy.sport_activity or '').strip()
        if name and name not in activity_names:
            activity_names.append(name)
    activities = [
        {
            'name': (
                activity_media.get(name.casefold()).name_en
                if language == 'en' and activity_media.get(name.casefold()) and activity_media.get(name.casefold()).name_en
                else (
                    next(
                        (
                            academy.sport_activity_en for academy in academies
                            if (academy.sport_activity or '').strip() == name and academy.sport_activity_en
                        ),
                        name,
                    )
                    if language == 'en' else name
                )
            ),
            'media': activity_media.get(name.casefold()),
            'fallback_image': (
                'academies/images/basketball-card.webp'
                if 'سلة' in name.casefold() or 'basket' in name.casefold()
                else ''
            ),
            'academy_count': sum(1 for academy in academies if (academy.sport_activity or '').strip() == name),
            'description': (
                activity_media.get(name.casefold()).description_en
                if language == 'en' and activity_media.get(name.casefold()) and activity_media.get(name.casefold()).description_en
                else (activity_media.get(name.casefold()).description if activity_media.get(name.casefold()) else '')
            ),
        }
        for name in activity_names
    ]
    board_members = list(
        Shareholder.objects.filter(is_published_on_website=True)
        .defer('photo_data')
        .order_by('name')
    )
    board_members.sort(key=_board_member_display_rank)
    _prepare_public_objects(
        language, branding, website, branches, academies, [], board_members,
    )
    return render(request, 'public/home.html', {
        'branding': branding,
        'website': website,
        'branches': branches,
        'academies': academies,
        'activities': activities,
        'board_members': board_members,
        **language_context,
    })


def public_academy_detail(request, pk):
    language_context = _public_language_context(request)
    language = language_context['site_lang']
    branding, _ = AppSetting.objects.defer(
        'company_logo_data',
        'main_screen_image_data',
    ).get_or_create(pk=1)
    website, _ = WebsiteSetting.objects.defer(
        'hero_image_data',
        'about_image_data',
    ).get_or_create(pk=1)
    academy = get_object_or_404(
        Academy.objects.select_related('branch').defer(
            'logo_data',
            'website_image_data',
            'manager_photo_data',
            'branch__logo_data',
            'branch__image_data',
        ),
        pk=pk,
        is_published_on_website=True,
    )
    staff = list(academy.members.filter(
        role__in=(AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN),
        is_active=True,
        is_published_on_website=True,
    ).defer('photo_data').order_by('role', 'name'))
    coaches = [member for member in staff if member.role == AcademyMember.ROLE_COACH]
    administrators = [member for member in staff if member.role == AcademyMember.ROLE_ADMIN]
    branches = [academy.branch] if academy.branch else []
    _prepare_public_objects(
        language, branding, website, branches, [academy], staff, [],
    )
    return render(request, 'public/academy_detail.html', {
        'branding': branding,
        'website': website,
        'academy': academy,
        'coaches': coaches,
        'administrators': administrators,
        **language_context,
    })

def _ensure_user_profile(user):
    profile, _ = UserPermission.objects.get_or_create(user=user)
    return profile


REPORT_PERMISSION_FIELDS = {
    'monthly_income': 'can_report_income',
    'special_report': 'can_report_income',
    'statistical_analysis': 'can_report_income',
    'employees': 'can_report_employees',
    'academies': 'can_report_income',
    'expenses': 'can_report_expenses',
    'cafeteria': 'can_report_cafeteria',
    'security_log': 'can_security',
}

SIDEBAR_PERMISSION_MODULES = [
    {'key': 'dashboard', 'field': 'can_dashboard', 'label': 'لوحة التحكم', 'buttons': ['عرض لوحة التحكم']},
    {'key': 'academies', 'field': 'can_academies', 'label': 'الأكاديميات', 'buttons': ['إضافة أكاديمية', 'تعديل أكاديمية', 'حذف أكاديمية', 'المدربين والإداريين', 'اللاعبين', 'كروت التعارف']},
    {'key': 'daily_booking', 'field': 'can_daily_booking', 'label': 'الحجز اليومي', 'buttons': ['إضافة حجز', 'تعديل حجز', 'حذف حجز', 'Checkout', 'إلغاء يوم تشغيل']},
    {'key': 'academy_rent', 'field': 'can_academy_rent', 'label': 'إيجارات الأكاديميات', 'buttons': ['عرض', 'تعديل المسدد', 'تعديل التوريد للشركة', 'تصدير PDF']},
    {'key': 'operation', 'field': 'can_operation', 'label': 'التشغيل', 'buttons': ['تعديل موعد', 'حذف من التشغيل', 'نقل مكان التدريب', 'إرجاع للحالة الأصلية']},
    {'key': 'security', 'field': 'can_security', 'label': 'الأمن', 'buttons': ['الدخول', 'الخروج', 'مسح QR Code', 'تسجيل زائر']},
    {'key': 'shareholders', 'field': 'can_shareholders', 'label': 'المساهمين', 'buttons': ['إضافة مساهم', 'تعديل مساهم', 'حذف مساهم', 'صرف مبلغ من نصيب مساهم']},
    {'key': 'employees', 'field': 'can_employees', 'label': 'الموظفين', 'buttons': ['إضافة موظف', 'تعديل موظف', 'حذف موظف']},
    {'key': 'general_expenses', 'field': 'can_general_expenses', 'label': 'المصروفات', 'buttons': ['إضافة مصروف', 'تعديل', 'حذف']},
    {
        'key': 'accounts',
        'field': 'can_accounts',
        'label': 'الحسابات',
        'buttons': [
            'الخزينة',
            'أمر صرف مبلغ مالي',
            'أمر توريد مبلغ مالي',
            'سجل أوامر الصرف والتوريد',
            'المبالغ المخصصة',
            'المصروفات',
            'تصدير PDF',
            'مرتبات الموظفين والبونص',
            'المكافآت',
            'الخصومات',
            'السلف',
            'تصدير PDF لمرتبات الموظفين',
        ],
    },
    {'key': 'cafeteria', 'field': 'can_cafeteria', 'label': 'الكافيتريا', 'buttons': ['إضافة صنف', 'فئات الأصناف', 'مخزون الكافيتريا', 'إضافة للأوردر', 'Checkout', 'تعديل حركة بيع', 'حذف حركة بيع']},
    {'key': 'reports', 'field': 'can_reports', 'label': 'التقارير', 'buttons': ['عرض التقرير', 'تصدير PDF']},
    {'key': 'settings', 'field': 'can_settings', 'label': 'الإعدادات', 'buttons': ['المستخدمين والصلاحيات', 'الوظائف والمرتبات', 'شرائح البونص', 'فئات المصاريف', 'فئات المبالغ المخصصة', 'هوية البرنامج', 'الأفرع', 'الملاعب والصالات', 'صور الرياضات والأنشطة']},
]

REPORT_TYPE_OPTIONS = [
    ('monthly_income', 'التقرير العام'),
    ('special_report', 'التقرير الخاص'),
    ('statistical_analysis', 'التحليل الإحصائي'),
    ('employees', 'بيانات الموظفين'),
    ('academies', 'بيانات الأكاديميات'),
    ('expenses', 'المصروفات'),
    ('cafeteria', 'الكافيتريا'),
    ('security_log', 'سجل الأمن'),
]

ARABIC_MONTH_NAMES = {
    1: 'يناير',
    2: 'فبراير',
    3: 'مارس',
    4: 'أبريل',
    5: 'مايو',
    6: 'يونيو',
    7: 'يوليو',
    8: 'أغسطس',
    9: 'سبتمبر',
    10: 'أكتوبر',
    11: 'نوفمبر',
    12: 'ديسمبر',
}

def _user_allowed_report_types(user):
    all_report_types = list(REPORT_PERMISSION_FIELDS.keys())
    if user.is_superuser or user.is_staff:
        return all_report_types
    try:
        profile = user.eess_permissions
    except Exception:
        return []
    report_permissions = getattr(profile, 'report_permissions', {}) or {}
    # Some long-lived user profiles were saved by older screens as a list of
    # selected keys (or as double-encoded JSON) instead of the current mapping.
    # Normalise those values before using ``.get`` so opening reports can never
    # fail merely because the user's permission record predates the new form.
    if isinstance(report_permissions, str):
        try:
            report_permissions = json.loads(report_permissions)
        except (TypeError, ValueError):
            report_permissions = {}
    if isinstance(report_permissions, (list, tuple, set)):
        report_permissions = {str(key): True for key in report_permissions}
    elif not isinstance(report_permissions, dict):
        report_permissions = {}
    if report_permissions:
        legacy_permissions = {
            'employees': ('employees',),
            'academies': ('income', 'academy_rent_payments', 'deposits', 'board_members', 'shareholders'),
            'monthly_income': ('company_income', 'income', 'academy_rent_payments', 'daily_booking_monthly'),
            'special_report': ('company_income', 'income', 'academy_rent_payments', 'daily_booking_monthly'),
            'statistical_analysis': ('company_income', 'income', 'academy_rent_payments', 'daily_booking_monthly'),
            'expenses': ('expenses', 'monthly_expenses', 'daily_expenses', 'operating_expenses'),
            'cafeteria': ('cafeteria', 'cafeteria_inventory', 'cafeteria_sales', 'cafeteria_purchases'),
        }
        selected_report_types = [
            key for key, field in REPORT_PERMISSION_FIELDS.items()
            if report_permissions.get(key)
            or any(report_permissions.get(old_key) for old_key in legacy_permissions.get(key, ()))
            or getattr(profile, field, False)
            or (key == 'academies' and getattr(profile, 'can_report_shareholders', False))
        ]
        if selected_report_types:
            return selected_report_types
        # The permissions form stores every report key with a false value when
        # no detailed report type was selected.  Older finance and sports
        # manager profiles can therefore have a non-empty JSON object while the
        # parent reports module itself is enabled.  Honour the parent module in
        # that legacy state instead of treating the user as having no reports.
        if getattr(profile, 'can_reports', False):
            return all_report_types
    if getattr(profile, 'can_reports', False):
        return all_report_types
    return [
        key for key, field in REPORT_PERMISSION_FIELDS.items()
        if getattr(profile, field, False)
        or (key == 'academies' and getattr(profile, 'can_report_shareholders', False))
    ]

def _can_access_reports(user):
    return bool(_user_allowed_report_types(user))


def _can_access_academy_rent(user):
    if user.is_superuser or user.is_staff:
        return True
    try:
        profile = user.eess_permissions
    except Exception:
        return False
    return bool(
        profile.can_academy_rent or profile.can_accounts
        or profile.can_report_income or profile.can_reports
    )


def _can_access_security(user):
    if user.is_superuser or user.is_staff:
        return True
    try:
        return bool(user.eess_permissions.can_security)
    except Exception:
        return False


def _security_member_type(member):
    return (
        SecurityMovement.PERSON_PLAYER
        if member.role == AcademyMember.ROLE_PLAYER
        else SecurityMovement.PERSON_STAFF
    )


def _security_member_from_qr(raw_value, academy_queryset):
    token_match = re.search(
        r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}',
        raw_value or '',
    )
    if not token_match:
        return None
    return (
        AcademyMember.objects.select_related('academy', 'academy__branch')
        .filter(qr_token=token_match.group(0), academy__in=academy_queryset, is_active=True)
        .first()
    )


@login_required
def legacy_security_home(request):
    if not _can_access_security(request.user):
        messages.error(request, 'ليس لديك صلاحية الدخول إلى موديول الأمن.')
        return redirect('dashboard')
    return render(request, 'academies/security_home.html')


@login_required
def legacy_security_movement(request, movement_type):
    if not _can_access_security(request.user):
        messages.error(request, 'ليس لديك صلاحية الدخول إلى موديول الأمن.')
        return redirect('dashboard')
    if movement_type not in {SecurityMovement.MOVEMENT_ENTRY, SecurityMovement.MOVEMENT_EXIT}:
        return redirect('security_home')

    active_branch, all_branches = selected_branch(request)
    academies = Academy.objects.select_related('branch').order_by('sport_activity', 'name')
    if not all_branches:
        academies = academies.filter(branch=active_branch)

    academy_id = request.GET.get('academy_id') or request.POST.get('academy_id')
    group = request.GET.get('group') or request.POST.get('group') or 'staff'
    if group not in {'staff', 'player'}:
        group = 'staff'
    try:
        selected_academy = academies.filter(pk=int(academy_id)).first() if academy_id else None
    except (TypeError, ValueError):
        selected_academy = None

    scanned_member = None
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'lookup_qr':
            scanned_member = _security_member_from_qr(request.POST.get('qr_value', ''), academies)
            if not scanned_member:
                messages.error(request, 'لم يتم العثور على شخص مسجل بهذا الـ QR Code.')
            else:
                selected_academy = scanned_member.academy
                group = 'player' if scanned_member.role == AcademyMember.ROLE_PLAYER else 'staff'

        elif action == 'record_member':
            member = get_object_or_404(
                AcademyMember.objects.select_related('academy', 'academy__branch').filter(
                    academy__in=academies, is_active=True,
                ),
                pk=request.POST.get('member_id'),
            )
            source = (
                SecurityMovement.SOURCE_QR
                if request.POST.get('source') == SecurityMovement.SOURCE_QR
                else SecurityMovement.SOURCE_MANUAL
            )
            SecurityMovement.objects.create(
                branch=member.academy.branch,
                academy=member.academy,
                member=member,
                academy_name=member.academy.name,
                person_name=member.name,
                person_type=_security_member_type(member),
                movement_type=movement_type,
                source=source,
                recorded_by=request.user,
            )
            messages.success(request, f'تم تسجيل {dict(SecurityMovement.MOVEMENT_CHOICES)[movement_type]} {member.name} بنجاح.')
            return redirect(
                f'{reverse("security_movement", args=[movement_type])}?academy_id={member.academy_id}&group='
                f'{"player" if member.role == AcademyMember.ROLE_PLAYER else "staff"}'
            )

        elif action == 'record_visitor':
            visitor_name = request.POST.get('visitor_name', '').strip()
            visitor_type = request.POST.get('visitor_type', '')
            notes = request.POST.get('notes', '').strip()
            if not selected_academy:
                messages.error(request, 'اختر الأكاديمية أولًا.')
            elif not visitor_name:
                messages.error(request, 'اكتب اسم الزائر.')
            elif visitor_type not in dict(SecurityMovement.PERSON_CHOICES):
                messages.error(request, 'اختر فئة الزائر.')
            else:
                SecurityMovement.objects.create(
                    branch=selected_academy.branch,
                    academy=selected_academy,
                    academy_name=selected_academy.name,
                    person_name=visitor_name,
                    person_type=visitor_type,
                    movement_type=movement_type,
                    source=SecurityMovement.SOURCE_VISITOR,
                    recorded_by=request.user,
                    notes=notes,
                )
                messages.success(request, f'تم تسجيل {dict(SecurityMovement.MOVEMENT_CHOICES)[movement_type]} الزائر {visitor_name} بنجاح.')
                return redirect(
                    f'{reverse("security_movement", args=[movement_type])}?academy_id={selected_academy.pk}&group={group}'
                )

    members = AcademyMember.objects.none()
    if selected_academy:
        members = selected_academy.members.filter(is_active=True)
        if group == 'player':
            members = members.filter(role=AcademyMember.ROLE_PLAYER)
        else:
            members = members.filter(role__in=[AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN])
        members = members.order_by('name')

    return render(request, 'academies/security_movement.html', {
        'movement_type': movement_type,
        'movement_label': dict(SecurityMovement.MOVEMENT_CHOICES)[movement_type],
        'academies': academies,
        'selected_academy': selected_academy,
        'group': group,
        'members': members,
        'scanned_member': scanned_member,
        'visitor_types': SecurityMovement.PERSON_CHOICES,
    })


def login_view(request):
    """Custom login screen where users enter their username and password."""
    next_url = request.GET.get('next') or request.POST.get('next') or 'dashboard'
    if request.user.is_authenticated:
        if is_cafeteria_specialist(request.user):
            return redirect('cafe_sale_list')
        return redirect(next_url if next_url != 'dashboard' else 'dashboard')
    error = None
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            if UserPermission.objects.filter(user=user, academy_only=True).exists():
                return redirect('restricted_academy_portal')
            if UserPermission.objects.filter(user=user, security_only=True).exists():
                return redirect('security_home')
            if is_cafeteria_specialist(user):
                return redirect('cafe_sale_list')
            return redirect(next_url if next_url != 'dashboard' else 'dashboard')
        error = 'اسم المستخدم أو كلمة المرور غير صحيحة.'
    return render(request, 'academies/login.html', {
        'login_error': error,
        'login_username': request.POST.get('username', '').strip(),
        'next': next_url,
    })


def logout_view(request):
    logout(request)
    return redirect('login')


def _is_dashboard_schedule_place(place_name):
    """Limit the dashboard availability board to football and basketball venues."""
    normalized = _norm(place_name)
    lowered = normalized.casefold()
    return (
        'كرة القدم' in normalized
        or 'الباسكت' in normalized
        or 'basket' in lowered
        or 'football' in lowered
        or 'soccer' in lowered
    )


def _dashboard_academy_schedule_rows(academies, selected_date, branch=None, all_branches=False):
    """Build half-hour availability rows using only recurring academy schedules."""
    rows_by_key = {}

    def ensure_row(row_branch, place_name):
        place_name = (place_name or '').strip()
        if not place_name or not _is_dashboard_schedule_place(place_name):
            return None
        branch_id = row_branch.pk if row_branch else None
        key = (branch_id, _norm(place_name)) if all_branches else _norm(place_name)
        if key not in rows_by_key:
            rows_by_key[key] = {
                'place': place_name,
                'branch_name': row_branch.display_name if row_branch else '',
                'cells': [
                    {
                        'label': label,
                        'busy': False,
                        'academy_names': [],
                        'title': 'متاح',
                    }
                    for label in SLOT_LABELS
                ],
            }
        return rows_by_key[key]

    facilities = Facility.objects.select_related('branch')
    if not all_branches:
        facilities = facilities.filter(branch=branch) if branch else facilities.none()
    facility_row_count = 0
    for facility in facilities:
        if ensure_row(facility.branch, facility.name) is not None:
            facility_row_count += 1

    if facility_row_count == 0:
        if all_branches:
            fallback_branches = []
            seen_branch_ids = set()
            for academy in academies:
                academy_branch_id = academy.branch_id
                if academy_branch_id in seen_branch_ids:
                    continue
                seen_branch_ids.add(academy_branch_id)
                fallback_branches.append(academy.branch)
            if not fallback_branches:
                fallback_branches = [None]
        else:
            fallback_branches = [branch]
        for fallback_branch in fallback_branches:
            for place_name in OPERATION_SCREEN_PLACES[:3]:
                ensure_row(fallback_branch, place_name)

    for academy in academies:
        for occurrence in _academy_schedule_occurrences_for_date(academy, selected_date):
            row = ensure_row(academy.branch, occurrence.get('place'))
            slot_index = occurrence.get('slot_index')
            if row is None or slot_index is None or not (0 <= slot_index < len(SLOT_LABELS)):
                continue
            cell = row['cells'][slot_index]
            cell['busy'] = True
            if academy.name not in cell['academy_names']:
                cell['academy_names'].append(academy.name)

    rows = list(rows_by_key.values())
    for row in rows:
        for cell in row['cells']:
            if cell['academy_names']:
                cell['title'] = '، '.join(cell['academy_names'])
    return rows


def dashboard(request):
    if not request.user.is_authenticated:
        return login_view(request)
    profile = UserPermission.objects.filter(user=request.user).first()
    is_admin = request.user.is_superuser or request.user.is_staff
    if not is_admin and (
        not profile or not profile.can_dashboard or profile.security_only or profile.academy_only
    ):
        return render(request, 'academies/access_landing.html')
    branch, all_branches = selected_branch(request)
    training_year = _selected_training_year(request)
    academies = Academy.objects.select_related('branch').defer(
        'logo_data',
        'website_image_data',
        'manager_photo_data',
        'branch__logo_data',
        'branch__image_data',
    )
    if not all_branches:
        academies = academies.filter(branch=branch)
    training_start, training_end = _training_year_bounds(training_year)
    academies = academies.filter(
        contract_start_date__lte=training_end,
        contract_end_date__gte=training_start,
    )
    activity_names = list(
        academies.exclude(sport_activity='')
        .values_list('sport_activity', flat=True).distinct().order_by('sport_activity')
    )
    media_by_name = {
        media.name.strip().casefold(): media
        for media in SportActivityMedia.objects.filter(is_active=True).defer('image_data')
    }
    activities = []
    for name in activity_names:
        media = media_by_name.get(name.strip().casefold())
        activity_academies = academies.filter(sport_activity=name)
        activities.append({
            'name': name,
            'media': media,
            'symbol': _activity_symbol(name),
            'academy_count': activity_academies.count(),
            'player_count': AcademyMember.objects.filter(
                academy__in=activity_academies,
                role=AcademyMember.ROLE_PLAYER,
                is_active=True,
            ).count(),
        })
    schedule_weekdays = [
        {'index': weekday_index, 'name': WEEKDAY_AR[weekday_index]}
        for weekday_index in (5, 6, 0, 1, 2, 3, 4)
    ]
    valid_schedule_days = {item['name'] for item in schedule_weekdays}
    selected_schedule_day = request.GET.get('schedule_day', '').strip()
    if selected_schedule_day not in valid_schedule_days:
        selected_schedule_day = WEEKDAY_AR[date.today().weekday()]

    selected_weekday_index = next(
        item['index'] for item in schedule_weekdays
        if item['name'] == selected_schedule_day
    )
    representative_date = date.today() + timedelta(
        days=(selected_weekday_index - date.today().weekday()) % 7
    )
    academy_records = list(academies)
    schedule_rows = _dashboard_academy_schedule_rows(
        academy_records,
        representative_date,
        branch=branch,
        all_branches=all_branches,
    )

    today = date.today()
    yesterday = today - timedelta(days=1)
    chart_start = today - timedelta(days=6)

    def branch_filter(field_name):
        if all_branches or branch is None:
            return Q()
        condition = Q(**{field_name: branch})
        default_branch_id = Branch.objects.order_by('pk').values_list('pk', flat=True).first()
        if branch.pk == default_branch_id:
            condition |= Q(**{f'{field_name}__isnull': True})
        return condition

    bookings = DailyBooking.objects.filter(branch_filter('branch'))
    booking_checkouts = DailyBookingCheckout.objects.filter(branch_filter('booking__branch'))
    cafeteria_sales = CafeteriaSale.objects.filter(
        branch_filter('item__branch'),
    ).select_related('item').defer('item__image_data')
    cafeteria_items = list(
        CafeteriaItem.objects.filter(is_active=True)
        .filter(branch_filter('branch'))
        .defer('image_data')
        .prefetch_related(Prefetch(
            'recipe_components',
            queryset=CafeteriaRecipeComponent.objects.select_related('component').defer(
                'component__image_data',
            ),
        ))
    )
    academy_rent_entries = AcademyRentPaymentEntry.objects.filter(
        payment__academy__in=academies,
    ).select_related('payment__academy').defer(
        'payment__academy__logo_data',
        'payment__academy__website_image_data',
        'payment__academy__manager_photo_data',
    )
    legacy_academy_payments = AcademyMonthlyRentPayment.objects.filter(
        academy__in=academies,
        entries__isnull=True,
    )

    try:
        pending_staff_orders_qs = CafeteriaStaffOrder.objects.filter(
            branch_filter('branch'),
            status__in=[
                CafeteriaStaffOrder.STATUS_PENDING,
                CafeteriaStaffOrder.STATUS_PREPARING,
                CafeteriaStaffOrder.STATUS_READY,
            ],
        )
        pending_staff_orders_count = pending_staff_orders_qs.count()
    except DatabaseError:
        logger.exception('Could not load pending cafeteria staff orders for dashboard.')
        pending_staff_orders_qs = CafeteriaStaffOrder.objects.none()
        pending_staff_orders_count = 0

    booking_counts_by_day = {
        row['booking_date']: row['total']
        for row in bookings.filter(booking_date__range=(chart_start, today))
        .values('booking_date').annotate(total=Count('id'))
    }
    booking_revenue_by_day = {chart_start + timedelta(days=offset): 0 for offset in range(7)}
    cafeteria_revenue_by_day = {chart_start + timedelta(days=offset): 0 for offset in range(7)}
    revenue_by_day = {chart_start + timedelta(days=offset): 0 for offset in range(7)}
    for row in booking_checkouts.filter(income_date__range=(chart_start, today)).values(
        'income_date',
    ).annotate(total=Sum('total_amount')):
        daily_booking_revenue = int(row['total'] or 0)
        booking_revenue_by_day[row['income_date']] += daily_booking_revenue
        revenue_by_day[row['income_date']] += daily_booking_revenue
    for row in academy_rent_entries.filter(payment_date__range=(chart_start, today)).values(
        'payment_date',
    ).annotate(total=Sum('paid_amount')):
        revenue_by_day[row['payment_date']] += int(row['total'] or 0)
    for row in legacy_academy_payments.filter(payment_date__range=(chart_start, today)).values(
        'payment_date',
    ).annotate(total=Sum('paid_amount')):
        revenue_by_day[row['payment_date']] += int(row['total'] or 0)
    for sale in cafeteria_sales.filter(sale_date__range=(chart_start, today)):
        daily_cafeteria_revenue = int(sale.total_amount)
        cafeteria_revenue_by_day[sale.sale_date] += daily_cafeteria_revenue
        revenue_by_day[sale.sale_date] += daily_cafeteria_revenue

    today_bookings = bookings.filter(booking_date=today)
    today_booking_count = booking_counts_by_day.get(today, 0)
    yesterday_booking_count = booking_counts_by_day.get(yesterday, 0)
    today_revenue = revenue_by_day.get(today, 0)
    yesterday_revenue = revenue_by_day.get(yesterday, 0)
    active_academies_count = len(academy_records)
    active_players_count = AcademyMember.objects.filter(
        academy__in=academies,
        role=AcademyMember.ROLE_PLAYER,
        is_active=True,
    ).count()

    expiring_contracts = academies.filter(
        contract_end_date__range=(today, today + timedelta(days=30)),
    ).order_by('contract_end_date')
    expiring_contracts_count = expiring_contracts.count()
    overdue_installments = [
        installment
        for installment in AcademyDepositInstallment.objects.filter(
            plan__academy__in=academies,
            due_month__lte=today.replace(day=1),
        ).select_related('plan__academy').defer(
            'plan__academy__logo_data',
            'plan__academy__website_image_data',
            'plan__academy__manager_photo_data',
        )
        if installment.remaining_amount > 0
    ]
    cafeteria_item_ids = [item.pk for item in cafeteria_items]
    purchased_by_item = {
        row['item_id']: row['total'] or 0
        for row in CafeteriaPurchase.objects.filter(item_id__in=cafeteria_item_ids)
        .values('item_id').annotate(total=Sum('quantity'))
    }
    sold_by_item = {
        row['item_id']: row['total'] or 0
        for row in CafeteriaSale.objects.filter(item_id__in=cafeteria_item_ids)
        .values('item_id').annotate(total=Sum('quantity'))
    }
    hospitality_by_item = {
        row['item_id']: row['total'] or 0
        for row in CafeteriaHospitalityItem.objects.filter(item_id__in=cafeteria_item_ids)
        .values('item_id').annotate(total=Sum('quantity'))
    }
    ingredient_by_item = {
        row['component_id']: row['total'] or 0
        for row in CafeteriaIngredientUsage.objects.filter(component_id__in=cafeteria_item_ids)
        .values('component_id').annotate(total=Sum('quantity'))
    }
    stock_by_item = {
        item.pk: int(
            item.opening_quantity
            + purchased_by_item.get(item.pk, 0)
            - sold_by_item.get(item.pk, 0)
            - hospitality_by_item.get(item.pk, 0)
            - ingredient_by_item.get(item.pk, 0)
            + item.stock_adjustment
        )
        for item in cafeteria_items
        if item.item_type != CafeteriaItem.TYPE_MIXED
    }
    for item in cafeteria_items:
        if item.item_type == CafeteriaItem.TYPE_MIXED:
            stock_by_item[item.pk] = min(
                (
                    stock_by_item.get(component.component_id, 0) // component.quantity
                    for component in item.recipe_components.all()
                ),
                default=0,
            )
    low_stock_items = [
        item
        for item in cafeteria_items
        if (
            item.opening_quantity + purchased_by_item.get(item.pk, 0) > 0
            and stock_by_item.get(item.pk, 0) < max(
                1,
                int((item.opening_quantity + purchased_by_item.get(item.pk, 0)) / 4),
            )
        )
    ]
    urgent_alerts_count = (
        expiring_contracts_count
        + len(overdue_installments)
        + len(low_stock_items)
        + pending_staff_orders_count
    )

    def trend(current, previous):
        if previous:
            return int(round(((current - previous) / previous) * 100))
        return 100 if current else 0

    dashboard_kpis = [
        {
            'label': 'حجوزات اليوم', 'value': f'{today_booking_count:,}', 'icon': '▣',
            'tone': 'blue', 'trend': trend(today_booking_count, yesterday_booking_count),
            'hint': 'مقارنة بالأمس', 'url': reverse('booking_list'),
        },
        {
            'label': 'إيراد اليوم', 'value': f'{today_revenue:,}', 'suffix': 'جنيه', 'icon': '£',
            'tone': 'green', 'trend': trend(today_revenue, yesterday_revenue),
            'hint': 'الحجوزات والأكاديميات والكافيتريا', 'url': reverse('accounts_home'),
        },
        {
            'label': 'الأكاديميات النشطة', 'value': f'{active_academies_count:,}', 'icon': '◆',
            'tone': 'violet', 'hint': f'ضمن العام {training_year}', 'url': reverse('academy_list'),
        },
        {
            'label': 'اللاعبون المشتركون', 'value': f'{active_players_count:,}', 'icon': '●',
            'tone': 'indigo', 'hint': 'لاعب نشط', 'url': reverse('academy_list'),
        },
        {
            'label': 'طلبات الكافيتريا', 'value': f'{pending_staff_orders_count:,}', 'icon': '☕',
            'tone': 'amber', 'hint': 'طلب قيد التنفيذ', 'url': reverse('cafe_sale_list'),
        },
        {
            'label': 'تنبيهات عاجلة', 'value': f'{urgent_alerts_count:,}', 'icon': '!',
            'tone': 'red', 'hint': 'تحتاج إلى مراجعة', 'url': '#dashboard-alerts',
        },
    ]

    chart_days = [chart_start + timedelta(days=offset) for offset in range(7)]
    dashboard_chart = {
        'labels': [day.strftime('%d/%m') for day in chart_days],
        'booking_revenue': [booking_revenue_by_day.get(day, 0) for day in chart_days],
        'cafeteria_revenue': [cafeteria_revenue_by_day.get(day, 0) for day in chart_days],
    }

    current_time = timezone.localtime().strftime('%H:%M')
    live_operations = []
    for booking in today_bookings.order_by('start_time', 'venue'):
        if booking.end_time <= current_time:
            continue
        status = 'قيد التنفيذ' if booking.start_time <= current_time < booking.end_time else 'قريبًا'
        live_operations.append({
            'time': f'{booking.start_time} - {booking.end_time}',
            'place': booking.venue,
            'name': booking.customer_name,
            'status': status,
            'tone': 'success' if status == 'قيد التنفيذ' else 'info',
        })
    if len(live_operations) < 4:
        today_schedule_rows = _dashboard_academy_schedule_rows(
            academy_records,
            today,
            branch=branch,
            all_branches=all_branches,
        )
        current_slot = _time_to_index(current_time)
        seen_academy_slots = set()
        for row in today_schedule_rows:
            for slot_index, cell in enumerate(row['cells']):
                if not cell['busy'] or (current_slot is not None and slot_index + 1 < current_slot):
                    continue
                for academy_name in cell['academy_names']:
                    key = (academy_name, row['place'])
                    if key in seen_academy_slots:
                        continue
                    seen_academy_slots.add(key)
                    live_operations.append({
                        'time': SLOT_LABELS[slot_index],
                        'place': row['place'],
                        'name': academy_name,
                        'status': 'تدريب أكاديمية',
                        'tone': 'academy',
                    })
                    if len(live_operations) >= 4:
                        break
                if len(live_operations) >= 4:
                    break
            if len(live_operations) >= 4:
                break

    dashboard_alerts = [
        {
            'title': f'{expiring_contracts_count} عقود أكاديميات تنتهي خلال 30 يوم',
            'detail': '، '.join(expiring_contracts.values_list('name', flat=True)[:3]) or 'لا توجد عقود قاربت على الانتهاء',
            'count': expiring_contracts_count, 'tone': 'danger', 'icon': '⌛',
            'url': reverse('academy_list'),
        },
        {
            'title': f'{len(overdue_installments)} أقساط تأمين متأخرة',
            'detail': f'إجمالي متبقٍ {sum(row.remaining_amount for row in overdue_installments):,} جنيه',
            'count': len(overdue_installments), 'tone': 'warning', 'icon': '▤',
            'url': reverse('accounts_home'),
        },
        {
            'title': f'{len(low_stock_items)} أصناف كافيتريا منخفضة',
            'detail': '، '.join(item.name for item in low_stock_items[:3]) or 'المخزون في المستوى الآمن',
            'count': len(low_stock_items), 'tone': 'amber', 'icon': '☕',
            'url': reverse('cafe_inventory'),
        },
        {
            'title': f'{pending_staff_orders_count} طلبات موظفين معلقة',
            'detail': 'طلبات في انتظار التنفيذ من الكافيتريا',
            'count': pending_staff_orders_count, 'tone': 'info', 'icon': '●',
            'url': reverse('cafe_sale_list'),
        },
    ]

    recent_activities = []
    for booking in bookings.order_by('-created_at')[:4]:
        recent_activities.append({
            'when': booking.created_at, 'title': 'حجز يومي جديد',
            'detail': f'{booking.customer_name} — {booking.venue}', 'icon': '▣', 'tone': 'blue',
        })
    for payment in academy_rent_entries.order_by('-created_at')[:4]:
        recent_activities.append({
            'when': payment.created_at, 'title': 'سداد أكاديمية',
            'detail': f'{payment.payment.academy.name} — {payment.paid_amount:,} جنيه', 'icon': '£', 'tone': 'green',
        })
    for sale in cafeteria_sales.order_by('-created_at')[:4]:
        recent_activities.append({
            'when': sale.created_at, 'title': 'بيع من الكافيتريا',
            'detail': f'{sale.item.name} — {sale.total_amount:,} جنيه', 'icon': '☕', 'tone': 'amber',
        })
    for member in AcademyMember.objects.filter(academy__in=academies).select_related('academy').defer(
        'photo_data',
        'academy__logo_data',
        'academy__website_image_data',
        'academy__manager_photo_data',
    ).order_by('-created_at')[:4]:
        recent_activities.append({
            'when': member.created_at,
            'title': 'تسجيل لاعب جديد' if member.role == AcademyMember.ROLE_PLAYER else 'إضافة عضو أكاديمية',
            'detail': f'{member.name} — {member.academy.name}', 'icon': '●', 'tone': 'indigo',
        })
    recent_activities = sorted(
        recent_activities,
        key=lambda row: row['when'],
        reverse=True,
    )[:5]

    context = {
        'activities': activities,
        'active_branch': branch,
        'active_branch_is_all': all_branches,
        'training_year': training_year,
        'schedule_weekdays': schedule_weekdays,
        'selected_schedule_day': selected_schedule_day,
        'academy_schedule_rows': schedule_rows,
        'dashboard_kpis': dashboard_kpis,
        'dashboard_chart': dashboard_chart,
        'dashboard_alerts': dashboard_alerts,
        'live_operations': live_operations[:4],
        'recent_activities': recent_activities,
    }
    return render(request, 'academies/dashboard.html', context)


@login_required
def academy_list(request):
    q = request.GET.get('q', '').strip()
    training_year = _selected_training_year(request)
    branch, all_branches = selected_branch(request)
    academies = Academy.objects.annotate(
        registered_staff_count=Count(
            'members',
            filter=Q(members__role__in=[AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN]),
            distinct=True,
        ),
        registered_players_count=Count(
            'members',
            filter=Q(members__role=AcademyMember.ROLE_PLAYER),
            distinct=True,
        ),
    )
    if not all_branches:
        academies = academies.filter(branch=branch)
    training_start, training_end = _training_year_bounds(training_year)
    academies = academies.filter(
        contract_start_date__lte=training_end,
        contract_end_date__gte=training_start,
    )
    activity = request.GET.get('activity', '').strip()
    if activity:
        academies = academies.filter(sport_activity=activity)
    if q:
        academies = academies.filter(
            Q(name__icontains=q)
            | Q(sport_activity__icontains=q)
            | Q(manager_name__icontains=q)
            | Q(operation_place__icontains=q)
        )
    academies = list(academies)
    today = timezone.localdate()
    current_month_start = today.replace(day=1)
    current_month_end = date(today.year, today.month, monthrange(today.year, today.month)[1])
    current_rent_rows = _academy_rent_rows(
        today.year,
        today.month,
        current_month_start,
        current_month_end,
        None if all_branches else branch,
    )
    rent_remaining_by_academy = {
        row['academy'].pk: row['remaining']
        for row in current_rent_rows
    }
    for academy in academies:
        academy.monthly_rent_remaining = rent_remaining_by_academy.get(academy.pk, 0)
    return render(request, 'academies/academy_list.html', {
        'academies': academies,
        'q': q,
        'training_year_choices': TRAINING_YEAR_CHOICES,
        'training_year': training_year,
        'activity': activity,
        'rent_month_label': f'{ARABIC_MONTH_NAMES[today.month]} {today.year}',
    })


@login_required
def academy_create(request):
    branch, all_branches = selected_branch(request)
    form = AcademyForm(request.POST or None, request.FILES or None, initial={'branch': branch})
    if form.is_valid():
        academy = form.save(commit=False)
        if academy.branch_id is None and not all_branches:
            academy.branch = branch
        academy.save()
        form.save_m2m()
        return redirect('academy_list')
    return render(request, 'academies/academy_form.html', {'form': form, 'title': 'إضافة أكاديمية'})


@login_required
def academy_update(request, pk):
    academy = get_object_or_404(Academy, pk=pk)
    old_schedule = {
        'operation_place': academy.operation_place,
        'training_days': academy.training_days,
        'training_hours': academy.training_hours,
        'has_extra_hours': academy.has_extra_hours,
        'extra_training_days': academy.extra_training_days,
        'extra_training_place': academy.extra_training_place,
        'extra_training_hours': academy.extra_training_hours,
    }
    form = AcademyForm(request.POST or None, request.FILES or None, instance=academy)
    if form.is_valid():
        academy = form.save()
        new_schedule = {
            'operation_place': academy.operation_place,
            'training_days': academy.training_days,
            'training_hours': academy.training_hours,
            'has_extra_hours': academy.has_extra_hours,
            'extra_training_days': academy.extra_training_days,
            'extra_training_place': academy.extra_training_place,
            'extra_training_hours': academy.extra_training_hours,
        }
        if old_schedule != new_schedule:
            # أي تعديل في مواعيد/أماكن الأكاديمية يسري على كل الأيام المخصصة للأكاديمية من تاريخ التعديل.
            # لذلك يتم حذف تعديلات شاشة التشغيل المستقبلية لنفس الأكاديمية حتى تظهر المواعيد الجديدة مباشرة.
            AcademyOperationOverride.objects.filter(academy=academy, booking_date__gte=date.today()).delete()
            messages.success(request, 'تم حفظ تعديل مواعيد الأكاديمية، وسيتم تطبيقها من تاريخ التعديل على الأيام المخصصة لها.')
        else:
            messages.success(request, 'تم حفظ بيانات الأكاديمية.')
        return redirect('academy_list')
    return render(request, 'academies/academy_form.html', {'form': form, 'title': 'تعديل أكاديمية'})


@login_required
def academy_delete(request, pk):
    academy = get_object_or_404(Academy, pk=pk)
    if request.method == 'POST':
        academy.delete()
        return redirect('academy_list')
    return render(request, 'academies/academy_confirm_delete.html', {'academy': academy})


def _customers_lookup_context():
    customers = []
    for c in Customer.objects.all().order_by('customer_name'):
        visits = DailyBooking.objects.filter(customer_phone=c.customer_phone).order_by('-booking_date')
        last = visits.first()
        customers.append({
            'code': c.customer_code,
            'name': c.customer_name,
            'phone': c.customer_phone,
            'national_id': c.national_id,
            'visits_count': visits.count(),
            'last_visit_date': last.booking_date.isoformat() if last else '',
            'last_visit_display': last.booking_date.strftime('%A %d/%m/%Y') if last else '',
        })
    return json.dumps(customers, ensure_ascii=False)


@login_required
def booking_list(request):
    q = request.GET.get('q', '').strip()
    requested_booking_date = request.GET.get('booking_date')
    booking_date_value = (
        date.today().isoformat()
        if requested_booking_date is None
        else requested_booking_date.strip()
    )
    bookings = DailyBooking.objects.all()
    active_branch, all_branches = selected_branch(request)
    if not all_branches:
        # Daily bookings already carry their branch explicitly. Filtering by
        # facility names hides every booking when the facilities table is
        # empty or a legacy venue label differs from the configured name.
        branch_filter = Q(branch=active_branch)
        default_branch_id = Branch.objects.order_by('pk').values_list('pk', flat=True).first()
        if active_branch.pk == default_branch_id:
            branch_filter |= Q(branch__isnull=True)
        bookings = bookings.filter(branch_filter)
    if booking_date_value:
        try:
            selected_booking_date = date.fromisoformat(booking_date_value)
            bookings = bookings.filter(booking_date=selected_booking_date)
        except ValueError:
            booking_date_value = ''
    if q:
        bookings = bookings.filter(
            Q(customer_name__icontains=q) |
            Q(customer_phone__icontains=q) |
            Q(venue__icontains=q)
        )
    return render(request, 'academies/booking_list.html', {
        'bookings': bookings,
        'q': q,
        'booking_date_value': booking_date_value,
    })


@login_required
def daily_income_supply(request):
    """Record cash supplied from daily bookings and show the recent supply history."""
    active_branch, all_branches = selected_branch(request)
    form = DailyIncomeSupplyForm(request.POST or None, initial={'supply_date': date.today()})
    if form.is_valid():
        supply = form.save(commit=False)
        supply.branch = None if all_branches else active_branch
        supply.save()
        messages.success(request, 'تم تسجيل توريد المبلغ النقدي بنجاح.')
        return redirect('daily_income_supply')
    supplies = DailyIncomeSupply.objects.all().order_by('-supply_date', '-created_at')
    voucher_supplies = FinancialVoucherIncomeAllocation.objects.select_related(
        'voucher', 'voucher__created_by', 'voucher__branch',
    ).filter(
        voucher__voucher_type=FinancialVoucher.TYPE_SUPPLY,
        source=FinancialVoucher.SOURCE_DAILY_BOOKING,
    )
    if not all_branches:
        supplies = supplies.filter(branch=active_branch)
        voucher_supplies = voucher_supplies.filter(voucher__branch=active_branch)
    supply_rows = [
        {
            'date': supply.supply_date,
            'amount': supply.amount,
            'notes': supply.notes,
            'source': 'توريد نقدي مباشر',
            'sort_id': supply.pk,
        }
        for supply in supplies
    ]
    supply_rows.extend({
        'date': allocation.voucher.voucher_date,
        'amount': allocation.amount,
        'notes': (
            f'أمر التوريد {allocation.voucher.voucher_number} — '
            f'فترة الحجز من {allocation.daily_booking_date_from:%d/%m/%Y} '
            f'إلى {allocation.daily_booking_date_to:%d/%m/%Y}'
            if allocation.daily_booking_date_from and allocation.daily_booking_date_to
            else f'أمر التوريد {allocation.voucher.voucher_number}'
        ),
        'source': 'أمر توريد مالي',
        'sort_id': allocation.voucher_id,
    } for allocation in voucher_supplies)
    supply_rows.sort(key=lambda row: (row['date'], row['sort_id']), reverse=True)
    return render(request, 'academies/daily_income_supply.html', {
        'form': form,
        'supplies': supplies,
        'supply_rows': supply_rows,
        'supplied_total': sum(row['amount'] for row in supply_rows),
    })


@login_required
def booking_create(request):
    initial = {'customer_code': Customer.next_code()}
    requested_date = (request.GET.get('date') or '').strip()
    requested_venue = (request.GET.get('venue') or '').strip()
    requested_start = (request.GET.get('start_time') or '').strip()
    requested_end = (request.GET.get('end_time') or '').strip()
    try:
        parsed_date = date.fromisoformat(requested_date)
    except ValueError:
        parsed_date = None
    if parsed_date:
        initial['booking_date'] = parsed_date
        initial['booking_dates'] = parsed_date.isoformat()
    if requested_venue in OPERATION_SCREEN_PLACES:
        initial['venue'] = requested_venue
    if (
        requested_start in TIME_INDEX and requested_end in TIME_INDEX
        and TIME_INDEX[requested_end] > TIME_INDEX[requested_start]
    ):
        initial['start_time'] = requested_start
        initial['end_time'] = requested_end
        if parsed_date:
            initial['booking_date_times'] = json.dumps([{
                'date': parsed_date.isoformat(),
                'start_time': requested_start,
                'end_time': requested_end,
            }], ensure_ascii=False)
    active_branch, all_branches = selected_branch(request)
    form = DailyBookingForm(request.POST or None, initial=initial, branch=None if all_branches else active_branch)
    if form.is_valid():
        form.save_all()
        return redirect('booking_list')
    return render(request, 'academies/booking_form.html', {'form': form, 'title': 'إضافة حجز يومي', 'customers_json': _customers_lookup_context()})


@login_required
def booking_update(request, pk):
    booking = get_object_or_404(DailyBooking, pk=pk)
    form = DailyBookingForm(request.POST or None, instance=booking)
    if form.is_valid():
        form.save_all()
        return redirect('booking_list')
    return render(request, 'academies/booking_form.html', {'form': form, 'title': 'تعديل حجز يومي', 'customers_json': _customers_lookup_context()})


@login_required
def booking_delete(request, pk):
    booking = get_object_or_404(DailyBooking, pk=pk)
    if request.method == 'POST':
        booking.delete()
        return redirect('booking_list')
    return render(request, 'academies/booking_confirm_delete.html', {'booking': booking})




def _norm(value):
    if value is None:
        return ''
    value = str(value)
    for mark in ['ً', 'ٌ', 'ٍ', 'َ', 'ُ', 'ِ', 'ّ', 'ْ', 'ـ']:
        value = value.replace(mark, '')
    value = value.replace('# ', '#').replace(' #', '#')
    return ' '.join(value.split()).strip()


def _contains_value(csv_value, target):
    target_n = _norm(target)
    return any(_norm(item) == target_n for item in split_values(csv_value))

def _time_range_indexes(start, end):
    try:
        start_i = _time_to_index(start)
        end_i = _time_to_index(end)
        if start_i is None or end_i is None:
            return []
    except KeyError:
        return []
    if end_i <= start_i:
        return []
    return list(range(start_i, end_i))


def _time_to_index(value):
    if value in TIME_INDEX:
        return TIME_INDEX[value]
    value_n = _norm(value)
    for label, idx in TIME_INDEX.items():
        if _norm(label) == value_n:
            return idx
    return None


def _slot_label_to_index(slot_label):
    if not slot_label:
        return None
    if ' - ' in slot_label:
        start = slot_label.split(' - ', 1)[0].strip()
        return _time_to_index(start)
    return _time_to_index(slot_label)


def _academy_schedule_occurrences_for_date(academy, selected_date):
    schedule = academy.training_schedule_for_date(selected_date)
    if not schedule:
        return []
    selected_day_ar = WEEKDAY_AR[selected_date.weekday()]
    occurrences = []
    if academy.subscription_type == 'fixed':
        detailed_rows = [
            row for row in schedule
            if row.get('place') and row.get('day') and _time_range_indexes(
                row.get('start_time'), row.get('end_time')
            )
        ]
        detailed_places = {row.get('place') for row in detailed_rows}
        for row in detailed_rows:
            if row.get('day') != selected_day_ar:
                continue
            place = row.get('place')
            for idx in _time_range_indexes(row.get('start_time'), row.get('end_time')):
                occurrences.append({
                    'place': place,
                    'slot_index': idx,
                    'original_place': place,
                    'original_slot_index': idx,
                    'is_extra': False,
                    'hourly_rent': 0,
                })
        schedule_places = {
            row.get('place') for row in schedule
            if isinstance(row, dict) and row.get('place')
        } or set(academy.operation_places_list)
        for place in schedule_places:
            if place in detailed_places:
                continue
            for idx in range(len(SLOT_LABELS)):
                occurrences.append({'place': place, 'slot_index': idx, 'original_place': place, 'original_slot_index': idx, 'is_extra': False, 'hourly_rent': 0})
        return occurrences
    for row in schedule:
        if row.get('day') != selected_day_ar:
            continue
        place = row.get('place')
        start_time = row.get('start_time')
        end_time = row.get('end_time')
        if not place:
            continue
        for idx in _time_range_indexes(start_time, end_time):
            occurrences.append({
                'place': place,
                'slot_index': idx,
                'original_place': place,
                'original_slot_index': idx,
                'is_extra': False,
                'hourly_rent': int(row.get('hourly_rent') or 0),
            })
    return occurrences


def _academy_time_indexes_for_place(academy, place):
    indexes = []
    if _contains_value(academy.operation_place, place):
        indexes += [idx for idx in (_slot_label_to_index(slot) for slot in split_values(academy.training_hours)) if idx is not None]
    if _contains_value(academy.extra_training_place, place):
        indexes += [idx for idx in (_slot_label_to_index(slot) for slot in split_values(academy.extra_training_hours)) if idx is not None]
    return indexes


@login_required
def cancel_operation_day(request):
    selected_date_text = request.POST.get('date') or request.GET.get('date')
    try:
        selected_date = date.fromisoformat(selected_date_text)
    except Exception:
        selected_date = date.today()
    if request.method == 'POST':
        branch, all_branches = selected_branch(request)
        bookings = DailyBooking.objects.filter(booking_date=selected_date)
        overrides = AcademyOperationOverride.objects.filter(booking_date=selected_date)
        if all_branches:
            bookings.delete()
            overrides.delete()
            for item in Branch.objects.all():
                OperationDayCancellation.objects.get_or_create(branch=item, cancel_date=selected_date)
        else:
            bookings.filter(branch=branch).delete()
            overrides.filter(academy__branch=branch).delete()
            OperationDayCancellation.objects.get_or_create(branch=branch, cancel_date=selected_date)
        messages.success(request, f'تم إلغاء كل حجوزات يوم {selected_date}، وتم حذف الحجز اليومي وعدم احتساب حجوزات الأكاديميات لهذا اليوم.')
    branch_value = request.POST.get('branch_id') or request.GET.get('branch_id') or 'all'
    return redirect(f'/operation/?date={selected_date.isoformat()}&period={request.POST.get("period", request.GET.get("period", "evening"))}&branch_id={branch_value}')


def _academy_occurrences_for_date(selected_date, include_cancelled=False, branch=None):
    selected_day_ar = WEEKDAY_AR[selected_date.weekday()]
    if branch is not None and OperationDayCancellation.objects.filter(
        cancel_date=selected_date,
    ).filter(Q(branch=branch) | Q(branch__isnull=True)).exists() and not include_cancelled:
        return []
    occurrences = []
    academies = Academy.objects.filter(contract_start_date__lte=selected_date, contract_end_date__gte=selected_date)
    if branch is not None:
        academies = academies.filter(branch=branch)
    override_map = {
        (ov.academy_id, _norm(ov.original_place), ov.original_slot_index): ov
        for ov in AcademyOperationOverride.objects.filter(booking_date=selected_date).select_related('academy')
    }
    for academy in academies:
        if not include_cancelled and OperationDayCancellation.objects.filter(
            cancel_date=selected_date,
        ).filter(Q(branch=academy.branch) | Q(branch__isnull=True)).exists():
            continue
        detailed_occurrences = _academy_schedule_occurrences_for_date(academy, selected_date)
        if detailed_occurrences:
            for occ in detailed_occurrences:
                key = (academy.id, _norm(occ['original_place']), occ['original_slot_index'])
                ov = override_map.get(key)
                if ov and ov.is_deleted and not include_cancelled:
                    continue
                final_place = ov.new_place if ov and ov.new_place else occ['place']
                final_idx = ov.new_slot_index if ov and ov.new_slot_index is not None else occ['slot_index']
                occurrences.append({
                    'academy': academy,
                    'place': final_place,
                    'slot_index': final_idx,
                    'original_place': occ['original_place'],
                    'original_slot_index': occ['original_slot_index'],
                    'is_extra': occ.get('is_extra', False),
                    'hourly_rent': occ.get('hourly_rent', 0),
                })
            continue
        if academy.training_schedule_for_date(selected_date):
            continue
        # أساسي
        if _contains_value(academy.training_days, selected_day_ar):
            for place in split_values(academy.operation_place):
                for slot in split_values(academy.training_hours):
                    idx = _slot_label_to_index(slot)
                    if idx is None:
                        continue
                    key = (academy.id, _norm(place), idx)
                    ov = override_map.get(key)
                    if ov and ov.is_deleted and not include_cancelled:
                        continue
                    final_place = ov.new_place if ov and ov.new_place else place
                    final_idx = ov.new_slot_index if ov and ov.new_slot_index is not None else idx
                    occurrences.append({'academy': academy, 'place': final_place, 'slot_index': final_idx, 'original_place': place, 'original_slot_index': idx, 'is_extra': False})
        # إضافي
        extra_days = academy.extra_training_days or academy.training_days
        if academy.has_extra_hours and _contains_value(extra_days, selected_day_ar):
            for place in split_values(academy.extra_training_place):
                for slot in split_values(academy.extra_training_hours):
                    idx = _slot_label_to_index(slot)
                    if idx is None:
                        continue
                    key = (academy.id, _norm(place), idx)
                    ov = override_map.get(key)
                    if ov and ov.is_deleted and not include_cancelled:
                        continue
                    final_place = ov.new_place if ov and ov.new_place else place
                    final_idx = ov.new_slot_index if ov and ov.new_slot_index is not None else idx
                    occurrences.append({'academy': academy, 'place': final_place, 'slot_index': final_idx, 'original_place': place, 'original_slot_index': idx, 'is_extra': True})
    return occurrences


@login_required
def operation_card_action(request):
    if request.method != 'POST':
        return redirect('operation_screen')
    action = request.POST.get('action')
    item_type = request.POST.get('item_type')
    selected_date_text = request.POST.get('date')
    period = request.POST.get('period', 'all')
    try:
        selected_date = date.fromisoformat(selected_date_text)
    except Exception:
        selected_date = date.today()

    if item_type == 'daily':
        booking = get_object_or_404(DailyBooking, pk=request.POST.get('item_id'))
        if action == 'delete':
            # حذف الحجز اليومي يحذف أي Checkout مرتبط به تلقائيًا ويلغي قيمته من الدخل اليومي.
            booking.delete()
            messages.success(request, 'تم حذف الحجز اليومي وإلغاء قيمته من الدخل.')
        elif action == 'checkout':
            DailyBookingCheckout.objects.update_or_create(
                booking=booking,
                defaults={
                    'income_date': booking.booking_date,
                    'customer_name': booking.customer_name,
                    'customer_phone': booking.customer_phone,
                    'venue': booking.venue,
                    'booking_date': booking.booking_date,
                    'start_time': booking.start_time,
                    'end_time': booking.end_time,
                    'total_amount': booking.total_amount,
                    'advance_payment': booking.advance_payment,
                    'remaining_amount': booking.remaining_amount,
                }
            )
            messages.success(request, 'تم عمل Checkout وتسجيل قيمة الحجز في الدخل اليومي.')
            return redirect(f'/operation/?date={booking.booking_date.isoformat()}&period={period}')
        elif action == 'edit':
            new_start = request.POST.get('new_start_time')
            new_end = request.POST.get('new_end_time')
            if new_start and new_end and TIME_INDEX.get(new_end, 0) > TIME_INDEX.get(new_start, 0):
                # تحقق بسيط من التعارض بعد استبعاد نفس الحجز
                form_data = {
                    'customer_name': booking.customer_name, 'customer_phone': booking.customer_phone,
                    'national_id': booking.national_id, 'players_count': booking.players_count, 'amount': booking.amount,
                    'advance_payment': booking.advance_payment, 'total_amount': booking.total_amount, 'remaining_amount': booking.remaining_amount,
                    'venue': booking.venue, 'booking_date': booking.booking_date, 'booking_dates': booking.booking_date.isoformat(),
                    'booking_date_times': json.dumps([{'date': booking.booking_date.isoformat(), 'start_time': new_start, 'end_time': new_end}]),
                    'start_time': new_start, 'end_time': new_end, 'notes': booking.notes,
                }
                from .forms import DailyBookingForm
                form = DailyBookingForm(form_data, instance=booking)
                if form.is_valid():
                    form.save()
                    messages.success(request, 'تم تعديل توقيت الحجز اليومي.')
                else:
                    messages.error(request, 'لم يتم تعديل الحجز: ' + ' '.join([str(e) for e in form.non_field_errors()]))
            else:
                messages.error(request, 'اختر توقيت صحيح.')

    elif item_type == 'academy':
        academy = get_object_or_404(Academy, pk=request.POST.get('item_id'))
        original_place = request.POST.get('original_place')
        try:
            original_slot_index = int(request.POST.get('original_slot_index'))
        except Exception:
            original_slot_index = -1
        if original_slot_index >= 0 and original_place:
            ov, _ = AcademyOperationOverride.objects.get_or_create(
                academy=academy, booking_date=selected_date, original_place=original_place, original_slot_index=original_slot_index,
                defaults={'new_place': original_place, 'new_slot_index': original_slot_index}
            )
            if action == 'delete':
                ov.is_deleted = True
                ov.save()
                messages.success(request, 'تم حذف حجز الأكاديمية لهذا اليوم وإلغاء قيمته من الدخل المتغير.')
            elif action == 'edit':
                new_slot = request.POST.get('new_slot_index')
                try:
                    new_slot_index = int(new_slot)
                except Exception:
                    new_slot_index = original_slot_index
                ov.is_deleted = False
                ov.new_place = original_place
                ov.new_slot_index = new_slot_index
                ov.save()
                messages.success(request, 'تم تعديل توقيت حجز الأكاديمية لهذا اليوم فقط.')
    return redirect(f'/operation/?date={selected_date.isoformat()}&period={period}')


@login_required
def operation_screen(request):
    active_branch, all_branches = selected_branch(request)
    selected_date = request.GET.get('date')
    if selected_date:
        try:
            selected_date = date.fromisoformat(selected_date)
        except ValueError:
            selected_date = date.today()
    else:
        selected_date = date.today()

    selected_day_ar = WEEKDAY_AR[selected_date.weekday()]
    selected_period = request.GET.get('period', 'evening')
    if selected_period not in PERIOD_SLOT_RANGES:
        selected_period = 'all'
    visible_slot_indexes = list(PERIOD_SLOT_RANGES[selected_period])
    cancellation_query = OperationDayCancellation.objects.filter(cancel_date=selected_date)
    day_cancelled = (
        cancellation_query.exists()
        if all_branches
        else cancellation_query.filter(Q(branch=active_branch) | Q(branch__isnull=True)).exists()
    )

    academy_occurrences = _academy_occurrences_for_date(
        selected_date, branch=None if all_branches else active_branch
    )

    rows = []
    place_names = list(OPERATION_SCREEN_PLACES)
    if not all_branches:
        configured_places = list(active_branch.facilities.values_list('name', flat=True))
        place_names = []
        seen_places = set()
        for place in [*OPERATION_SCREEN_PLACES[:3], *configured_places]:
            normalized_place = _norm(place)
            if normalized_place and normalized_place not in seen_places:
                seen_places.add(normalized_place)
                place_names.append(place)
    for place in place_names:
        cards = []
        for slot_index in visible_slot_indexes:
            slot_label = SLOT_LABELS[slot_index]
            entries = []
            for occ in academy_occurrences:
                if _norm(occ['place']) == _norm(place) and occ['slot_index'] == slot_index:
                    academy = occ['academy']
                    entries.append({
                        'label': f'أكاديمية: {academy.name}',
                        'item_type': 'academy',
                        'item_id': academy.id,
                        'original_place': occ['original_place'],
                        'original_slot_index': occ['original_slot_index'],
                    })

            booking_qs = DailyBooking.objects.filter(venue=place, booking_date=selected_date)
            if not all_branches:
                booking_qs = booking_qs.filter(branch=active_branch)
            for booking in booking_qs:
                if slot_index in _time_range_indexes(booking.start_time, booking.end_time):
                    entries.append({
                        'label': f'حجز: {booking.customer_name}',
                        'item_type': 'daily',
                        'item_id': booking.id,
                        'original_place': place,
                        'original_slot_index': slot_index,
                        'customer_name': booking.customer_name,
                        'customer_phone': booking.customer_phone,
                        'booking_date': booking.booking_date.strftime('%d/%m/%Y'),
                        'booking_day': WEEKDAY_AR[booking.booking_date.weekday()],
                        'start_time': booking.start_time,
                        'end_time': booking.end_time,
                        'total_amount': booking.total_amount,
                        'advance_payment': booking.advance_payment,
                        'remaining_amount': booking.remaining_amount,
                        'checked_out': hasattr(booking, 'checkout'),
                    })

            has_checked_out = any(e.get('item_type') == 'daily' and e.get('checked_out') for e in entries)
            has_academy = any(e.get('item_type') == 'academy' for e in entries)
            has_daily = any(e.get('item_type') == 'daily' for e in entries)
            if has_checked_out:
                card_class = 'checkout-busy'
            elif has_academy:
                card_class = 'academy-busy'
            elif has_daily:
                card_class = 'daily-busy'
            else:
                card_class = ''
            cards.append({
                'time': slot_label,
                'slot_index': slot_index,
                'start_time': TIME_CHOICES[slot_index][0],
                'end_time': TIME_CHOICES[slot_index + 1][0],
                'busy': bool(entries),
                'card_class': card_class,
                'entries': entries,
            })
        rows.append({'place': place, 'cards': cards})

    return render(request, 'academies/operation_screen.html', {
        'selected_date': selected_date,
        'selected_day_ar': selected_day_ar,
        'selected_period': selected_period,
        'period_choices': PERIOD_CHOICES,
        'rows': rows,
        'day_cancelled': day_cancelled,
        'slot_choices': [(i, SLOT_LABELS[i]) for i in visible_slot_indexes],
        'time_choices': TIME_CHOICES,
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
    })


@login_required
def daily_income(request):
    return redirect('/reports/?report_type=monthly_income')


def _legacy_daily_income(request):
    selected_date = request.GET.get('date')
    if selected_date:
        try:
            selected_date = date.fromisoformat(selected_date)
        except ValueError:
            selected_date = date.today()
    else:
        selected_date = date.today()

    view_mode = request.GET.get('view', 'daily')

    if request.method == 'POST' and view_mode == 'monthly':
        days_count = monthrange(selected_date.year, selected_date.month)[1]
        for day_no in range(1, days_count + 1):
            current_date = date(selected_date.year, selected_date.month, day_no)
            raw_amount = (request.POST.get(f'supply_{current_date.isoformat()}') or '0').strip()
            try:
                amount = max(0, int(raw_amount or 0))
            except ValueError:
                amount = 0
            if amount:
                DailyIncomeSupply.objects.update_or_create(
                    supply_date=current_date,
                    defaults={'amount': amount},
                )
            else:
                DailyIncomeSupply.objects.filter(supply_date=current_date).delete()
        return redirect(f"{request.path}?date={selected_date.isoformat()}&view=monthly")

    rows = DailyBookingCheckout.objects.filter(income_date=selected_date).order_by('start_time', 'customer_name')
    total_income = rows.aggregate(total=Sum('total_amount'))['total'] or 0
    total_advance = rows.aggregate(total=Sum('advance_payment'))['total'] or 0
    total_remaining = rows.aggregate(total=Sum('remaining_amount'))['total'] or 0

    month_rows = []
    month_income_total = 0
    month_expense_total = 0
    month_profit_total = 0
    month_supply_total = 0
    month_treasury_remaining = 0
    if view_mode == 'monthly':
        days_count = monthrange(selected_date.year, selected_date.month)[1]
        supply_map = {
            item.supply_date: item.amount
            for item in DailyIncomeSupply.objects.filter(
                supply_date__year=selected_date.year,
                supply_date__month=selected_date.month,
            )
        }
        for day_no in range(1, days_count + 1):
            current_date = date(selected_date.year, selected_date.month, day_no)
            day_income = DailyBookingCheckout.objects.filter(income_date=current_date).aggregate(total=Sum('total_amount'))['total'] or 0
            day_expenses = (DailyExpense.objects.filter(expense_date=current_date).aggregate(total=Sum('amount'))['total'] or 0) + (OperatingExpense.objects.filter(expense_date=current_date).aggregate(total=Sum('amount'))['total'] or 0)
            net_profit = int(day_income) - int(day_expenses)
            day_supply = int(supply_map.get(current_date, 0) or 0)
            month_treasury_remaining = month_treasury_remaining + int(day_income) - day_supply
            month_income_total += int(day_income)
            month_expense_total += int(day_expenses)
            month_profit_total += int(net_profit)
            month_supply_total += day_supply
            month_rows.append({
                'date': current_date,
                'day_name': WEEKDAY_AR[current_date.weekday()],
                'income': day_income,
                'expenses': day_expenses,
                'net_profit': net_profit,
                'supply': day_supply,
                'treasury_remaining': month_treasury_remaining,
            })

    return render(request, 'academies/daily_income.html', {
        'selected_date': selected_date,
        'selected_day_ar': WEEKDAY_AR[selected_date.weekday()],
        'view_mode': view_mode,
        'rows': rows,
        'total_income': total_income,
        'total_advance': total_advance,
        'total_remaining': total_remaining,
        'month_rows': month_rows,
        'month_income_total': month_income_total,
        'month_expense_total': month_expense_total,
        'month_profit_total': month_profit_total,
        'month_supply_total': month_supply_total,
        'month_treasury_remaining': month_treasury_remaining,
        'month_name': ARABIC_MONTH_NAMES[selected_date.month],
    })


def _shareholder_profit_total(period_start, period_end):
    """Calculate distributable profit for a date range without rebuilding every month."""
    academy_income = AcademyMonthlyRentPayment.objects.filter(
        month__range=(period_start.replace(day=1), period_end)
    ).aggregate(total=Sum('supplied_amount'))['total'] or 0
    daily_booking_income = DailyBookingCheckout.objects.filter(
        income_date__range=(period_start, period_end)
    ).aggregate(total=Sum('total_amount'))['total'] or 0

    cafeteria_sales = CafeteriaSale.objects.filter(
        sale_date__range=(period_start, period_end)
    ).select_related('item').defer('item__image_data')
    cafeteria_income = sum(sale.total_amount for sale in cafeteria_sales)

    cafeteria_purchases = CafeteriaPurchase.objects.filter(
        purchase_date__range=(period_start, period_end)
    ).select_related('item').defer('item__image_data')
    cafeteria_stock_purchases = sum(
        purchase.total_amount for purchase in cafeteria_purchases
    )
    cafeteria_operating_expenses = CafeteriaOperatingExpense.objects.filter(
        expense_date__range=(period_start, period_end)
    ).aggregate(total=Sum('amount'))['total'] or 0

    monthly_expense_rows = list(
        MonthlyExpense.objects.filter(
            expense_month__range=(period_start, period_end)
        ).select_related('category')
    )
    categorized_cafeteria_purchases = _cafeteria_purchase_expense_rows(
        monthly_expense_rows
    )
    categorized_cafeteria_purchase_total = sum(
        int(expense.amount or 0) for expense in categorized_cafeteria_purchases
    )
    monthly_expenses = (
        sum(int(expense.amount or 0) for expense in monthly_expense_rows)
        - categorized_cafeteria_purchase_total
    )
    daily_expenses = DailyExpense.objects.filter(
        expense_date__range=(period_start, period_end)
    ).aggregate(total=Sum('amount'))['total'] or 0

    return _income_statement_totals(
        academy_income,
        daily_booking_income,
        cafeteria_income,
        monthly_expenses,
        daily_expenses,
        cafeteria_stock_purchases + categorized_cafeteria_purchase_total,
        cafeteria_operating_expenses,
    )['net_profit']


@login_required
def shareholder_list(request):
    profile = _ensure_user_profile(request.user)
    saved_shareholder_buttons = (profile.button_permissions or {}).get('shareholders')
    can_withdraw_shareholder_profit = bool(
        request.user.is_superuser or request.user.is_staff or (
            profile.can_shareholders and (
                not saved_shareholder_buttons or
                'صرف مبلغ من نصيب مساهم' in saved_shareholder_buttons
            )
        )
    )
    q = request.GET.get('q', '').strip()
    shareholders = Shareholder.objects.all()
    if q:
        shareholders = (Shareholder.objects.filter(name__icontains=q) |
                        Shareholder.objects.filter(phone__icontains=q) |
                        Shareholder.objects.filter(national_id__icontains=q) |
                        Shareholder.objects.filter(job_title__icontains=q))
    today = timezone.localdate()
    financial_years = {today.year}
    financial_date_sources = (
        (AcademyMonthlyRentPayment.objects.all(), 'month'),
        (DailyBookingCheckout.objects.all(), 'income_date'),
        (CafeteriaSale.objects.all(), 'sale_date'),
        (CafeteriaPurchase.objects.all(), 'purchase_date'),
        (CafeteriaOperatingExpense.objects.all(), 'expense_date'),
        (MonthlyExpense.objects.all(), 'expense_month'),
        (DailyExpense.objects.all(), 'expense_date'),
        (ShareholderProfitWithdrawal.objects.all(), 'withdrawal_date'),
    )
    for queryset, field_name in financial_date_sources:
        financial_years.update(value.year for value in queryset.dates(field_name, 'year'))
    financial_year_choices = sorted(financial_years, reverse=True)
    try:
        profit_year = int(request.GET.get('profit_year', today.year))
    except (TypeError, ValueError):
        profit_year = today.year
    if profit_year not in financial_years:
        profit_year = financial_year_choices[0]
    try:
        profit_month = int(request.GET.get('profit_month', today.month))
    except (TypeError, ValueError):
        profit_month = today.month
    if profit_month not in range(1, 13):
        profit_month = today.month
    profit_scope = request.GET.get('profit_scope', 'month')
    if profit_scope not in {'month', 'year', 'all'}:
        profit_scope = 'month'
    if profit_scope == 'all':
        first_year = min(financial_years)
        last_year = max(financial_years)
        profit_period_start = date(first_year, 1, 1)
        profit_period_end = date(last_year, 12, 31)
        profit_period_label = 'الإجمالي العام لكل السنوات'
    elif profit_scope == 'year':
        profit_period_start = date(profit_year, 1, 1)
        profit_period_end = date(profit_year, 12, 31)
        profit_period_label = f'إجمالي سنة {profit_year}'
    else:
        profit_period_start = date(profit_year, profit_month, 1)
        profit_period_end = date(
            profit_year, profit_month, monthrange(profit_year, profit_month)[1]
        )
        profit_period_label = f'{ARABIC_MONTH_NAMES[profit_month]} {profit_year}'
    if profit_scope == 'month':
        shareholder_profit_total = int(
            _month_financial_summary(
                profit_year,
                profit_month,
                profit_period_start,
                profit_period_end,
            )['net_profit'] or 0
        )
    else:
        shareholder_profit_total = _shareholder_profit_total(
            profit_period_start, profit_period_end
        )
    period_withdrawals = list(
        ShareholderProfitWithdrawal.objects.filter(
            withdrawal_date__range=(profit_period_start, profit_period_end)
        ).select_related('shareholder', 'created_by').order_by(
            '-withdrawal_date', '-created_at'
        )
    )
    withdrawals_by_shareholder = {}
    withdrawn_by_shareholder = {}
    for withdrawal in period_withdrawals:
        withdrawals_by_shareholder.setdefault(withdrawal.shareholder_id, []).append(withdrawal)
        withdrawn_by_shareholder[withdrawal.shareholder_id] = (
            withdrawn_by_shareholder.get(withdrawal.shareholder_id, Decimal('0'))
            + withdrawal.amount
        )
    shareholder_profit_rows = []
    for shareholder in Shareholder.objects.all():
        gross_profit_share = int(
            shareholder_profit_total * shareholder.share_percentage / 100
        )
        withdrawn_amount = withdrawn_by_shareholder.get(shareholder.pk, Decimal('0'))
        shareholder_profit_rows.append({
            'shareholder': shareholder,
            'gross_profit_share': gross_profit_share,
            'withdrawn_amount': withdrawn_amount,
            'withdrawals': withdrawals_by_shareholder.get(shareholder.pk, []),
            'profit_share': Decimal(gross_profit_share) - withdrawn_amount,
        })
    return render(request, 'academies/shareholder_list.html', {
        'shareholders': shareholders,
        'q': q,
        'profit_scope': profit_scope,
        'profit_year': profit_year,
        'profit_month': profit_month,
        'profit_year_choices': financial_year_choices,
        'profit_month_choices': list(ARABIC_MONTH_NAMES.items()),
        'profit_period_label': profit_period_label,
        'shareholder_profit_total': shareholder_profit_total,
        'shareholder_profit_rows': shareholder_profit_rows,
        'shareholder_current_account_entries': period_withdrawals,
        'can_withdraw_shareholder_profit': can_withdraw_shareholder_profit,
    })


@login_required
def shareholder_profit_withdrawal_create(request):
    return _shareholder_profit_withdrawal_form(request)


def _can_manage_shareholder_profit_withdrawals(user):
    profile = _ensure_user_profile(user)
    saved_buttons = (profile.button_permissions or {}).get('shareholders')
    return bool(
        user.is_superuser or user.is_staff or (
            profile.can_shareholders and (
                not saved_buttons or 'صرف مبلغ من نصيب مساهم' in saved_buttons
            )
        )
    )


def _shareholder_profit_withdrawal_form(request, withdrawal=None):
    if not _can_manage_shareholder_profit_withdrawals(request.user):
        messages.error(request, 'ليس لديك صلاحية صرف مبلغ من نصيب مساهم.')
        return redirect('shareholder_list')

    form = ShareholderProfitWithdrawalForm(
        request.POST or None,
        instance=withdrawal,
        initial={} if withdrawal else {'withdrawal_date': timezone.localdate()},
    )
    if form.is_valid():
        amount = form.cleaned_data['amount']
        withdrawal_date = form.cleaned_data['withdrawal_date']
        period_start = withdrawal_date.replace(day=1)
        period_end = withdrawal_date.replace(
            day=monthrange(withdrawal_date.year, withdrawal_date.month)[1]
        )
        with transaction.atomic():
            shareholder = Shareholder.objects.select_for_update().get(
                pk=form.cleaned_data['shareholder'].pk
            )
            month_profit = Decimal(str(_month_financial_summary(
                withdrawal_date.year, withdrawal_date.month, period_start, period_end
            )['net_profit'] or 0))
            gross_share = (
                month_profit * Decimal(shareholder.share_percentage) / Decimal('100')
            )
            already_withdrawn = ShareholderProfitWithdrawal.objects.filter(
                shareholder=shareholder,
                withdrawal_date__range=(period_start, period_end),
            )
            if withdrawal is not None:
                already_withdrawn = already_withdrawn.exclude(pk=withdrawal.pk)
            already_withdrawn = already_withdrawn.aggregate(total=Sum('amount'))['total'] or Decimal('0')
            available = gross_share - already_withdrawn
            if amount > available:
                form.add_error(
                    'amount',
                    f'المبلغ يتجاوز النصيب المتاح للمساهم في هذا الشهر ({max(available, Decimal("0"))}).',
                )
            else:
                withdrawal = form.save(commit=False)
                withdrawal.shareholder = shareholder
                withdrawal.created_by = request.user
                withdrawal.save()
                messages.success(
                    request,
                    'تم تعديل المبلغ المصروف وإعادة احتساب نصيب المساهم.'
                    if withdrawal else
                    'تم حفظ الصرف وخصم المبلغ من نصيب المساهم في صافي الربح.'
                )
                query = urlencode({
                    'profit_scope': 'month',
                    'profit_year': withdrawal_date.year,
                    'profit_month': withdrawal_date.month,
                })
                return redirect(f'{reverse("shareholder_list")}?{query}')
    return render(request, 'academies/shareholder_profit_withdrawal_form.html', {
        'form': form,
        'title': 'تعديل مبلغ مصروف من نصيب مساهم' if withdrawal else 'صرف مبلغ من نصيب مساهم',
        'back_url_path': reverse('shareholder_list'),
    })


@login_required
def shareholder_profit_withdrawal_update(request, pk):
    withdrawal = get_object_or_404(ShareholderProfitWithdrawal, pk=pk)
    return _shareholder_profit_withdrawal_form(request, withdrawal)


@login_required
def shareholder_profit_withdrawal_delete(request, pk):
    if not _can_manage_shareholder_profit_withdrawals(request.user):
        messages.error(request, 'ليس لديك صلاحية حذف مبلغ مصروف من نصيب مساهم.')
        return redirect('shareholder_list')
    withdrawal = get_object_or_404(ShareholderProfitWithdrawal, pk=pk)
    query = urlencode({
        'profit_scope': 'month',
        'profit_year': withdrawal.withdrawal_date.year,
        'profit_month': withdrawal.withdrawal_date.month,
    })
    back_url_path = f'{reverse("shareholder_list")}?{query}'
    if request.method == 'POST':
        withdrawal.delete()
        messages.success(request, 'تم حذف المبلغ المصروف وإعادة احتساب نصيب المساهم.')
        return redirect(back_url_path)
    return render(request, 'academies/simple_confirm_delete.html', {
        'object': withdrawal,
        'title': 'حذف مبلغ مصروف من نصيب مساهم',
        'back_url_path': back_url_path,
    })

@login_required
def shareholder_create(request):
    form = ShareholderForm(request.POST or None, request.FILES or None)
    if form.is_valid():
        form.save()
        return redirect('shareholder_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'إضافة مساهم', 'back_url': 'shareholder_list'})

@login_required
def shareholder_update(request, pk):
    shareholder = get_object_or_404(Shareholder, pk=pk)
    form = ShareholderForm(request.POST or None, request.FILES or None, instance=shareholder)
    if form.is_valid():
        form.save()
        return redirect('shareholder_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'تعديل مساهم', 'back_url': 'shareholder_list'})

@login_required
def shareholder_delete(request, pk):
    shareholder = get_object_or_404(Shareholder, pk=pk)
    if request.method == 'POST':
        shareholder.delete()
        return redirect('shareholder_list')
    return render(request, 'academies/simple_confirm_delete.html', {'object': shareholder, 'title': 'حذف مساهم', 'back_url': 'shareholder_list'})

@login_required
def employee_list(request):
    q = request.GET.get('q', '').strip()
    employee_view = request.GET.get('view', 'current').strip()
    if employee_view not in {'current', 'former'}:
        employee_view = 'current'
    employees = Employee.objects.all()
    if employee_view == 'former':
        employees = employees.filter(termination_date__isnull=False)
    else:
        employees = employees.filter(termination_date__isnull=True)
    active_branch, all_branches = selected_branch(request)
    if not all_branches:
        employees = employees.filter(branch=active_branch)
    if q:
        employees = employees.filter(
            Q(name__icontains=q) | Q(phone__icontains=q) |
            Q(national_id__icontains=q) | Q(job_title__icontains=q)
        )
    return render(request, 'academies/employee_list.html', {
        'employees': employees,
        'q': q,
        'employee_view': employee_view,
    })

@login_required
def employee_create(request):
    active_branch, all_branches = selected_branch(request)
    form = EmployeeForm(request.POST or None)
    if form.is_valid():
        employee = form.save(commit=False)
        if employee.branch_id is None and not all_branches:
            employee.branch = active_branch
        employee.save()
        return redirect('employee_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'إضافة موظف', 'back_url': 'employee_list'})

@login_required
def employee_update(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    form = EmployeeForm(request.POST or None, instance=employee)
    if form.is_valid():
        form.save()
        return redirect('employee_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'تعديل موظف', 'back_url': 'employee_list'})


@login_required
def employee_terminate(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    form = EmployeeTerminationForm(request.POST or None, instance=employee)
    if form.is_valid():
        form.save()
        messages.success(request, f'تم تسجيل إنهاء عمل الموظف {employee.name}.')
        return redirect('employee_list')
    return render(request, 'academies/employee_termination_form.html', {
        'form': form,
        'employee': employee,
    })


@login_required
def employee_delete(request, pk):
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        try:
            employee.delete()
        except ProtectedError:
            messages.error(request, 'لا يمكن حذف الموظف لوجود حركات مرتبات مرتبطة به. راجع الحركات أولاً.')
        return redirect('employee_list')
    return render(request, 'academies/simple_confirm_delete.html', {'object': employee, 'title': 'حذف موظف', 'back_url': 'employee_list'})



def _month_bounds(month_text):
    if month_text:
        try:
            year, month = [int(x) for x in month_text.split('-')[:2]]
        except Exception:
            today = date.today(); year, month = today.year, today.month
    else:
        today = date.today(); year, month = today.year, today.month
    from calendar import monthrange
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    return year, month, start, end, f'{year:04d}-{month:02d}'


def _generic_crud_list(request, model, template, context_name, search_fields=None):
    q = request.GET.get('q', '').strip()
    objects = model.objects.all()
    active_branch, all_branches = selected_branch(request)
    if not all_branches and any(field.name == 'branch' for field in model._meta.fields):
        objects = objects.filter(branch=active_branch)
    if q and search_fields:
        query = None
        for field in search_fields:
            part = {f'{field}__icontains': q}
            query = Q(**part) if query is None else query | Q(**part)
        objects = objects.filter(query)
    return render(request, template, {context_name: objects, 'q': q})


def _generic_form(request, form_class, title, back_url, instance=None):
    form = form_class(request.POST or None, request.FILES or None, instance=instance)
    if form.is_valid():
        obj = form.save(commit=False)
        active_branch, all_branches = selected_branch(request)
        if hasattr(obj, 'branch_id') and not all_branches:
            obj.branch = active_branch
        obj.save()
        if hasattr(form, 'save_m2m'):
            form.save_m2m()
        return redirect(back_url)
    return render(request, 'academies/simple_form.html', {'form': form, 'title': title, 'back_url': back_url})


def _generic_delete(request, obj, title, back_url):
    if request.method == 'POST':
        obj.delete()
        return redirect(back_url)
    return render(request, 'academies/simple_confirm_delete.html', {'object': obj, 'title': title, 'back_url': back_url})


@login_required
def general_expenses_home(request):
    year, month, start, end, month_value = _month_bounds(request.GET.get('month'))
    expenses = MonthlyExpense.objects.select_related('category', 'branch').filter(
        expense_month__range=(start, end),
    )
    active_branch, all_branches = selected_branch(request)
    if not all_branches:
        expenses = expenses.filter(branch=active_branch)
    return render(request, 'academies/general_expenses.html', {
        'expenses': expenses,
        'month_value': month_value,
        'total': expenses.aggregate(total=Sum('amount'))['total'] or 0,
    })

@login_required
def founding_expense_list(request):
    return _generic_crud_list(request, FoundingExpense, 'academies/founding_expense_list.html', 'expenses', ['title', 'notes'])

@login_required
def founding_expense_create(request):
    return _generic_form(request, FoundingExpenseForm, 'إضافة مصروف تأسيس', 'founding_expense_list')

@login_required
def founding_expense_update(request, pk):
    return _generic_form(request, FoundingExpenseForm, 'تعديل مصروف تأسيس', 'founding_expense_list', get_object_or_404(FoundingExpense, pk=pk))

@login_required
def founding_expense_delete(request, pk):
    return _generic_delete(request, get_object_or_404(FoundingExpense, pk=pk), 'حذف مصروف تأسيس', 'founding_expense_list')

@login_required
def monthly_expense_list(request):
    return general_expenses_home(request)

@login_required
def monthly_expense_create(request):
    return _generic_form(request, MonthlyExpenseForm, 'إضافة مصروف', 'general_expenses_home')

@login_required
def monthly_expense_update(request, pk):
    return _generic_form(request, MonthlyExpenseForm, 'تعديل مصروف', 'general_expenses_home', get_object_or_404(MonthlyExpense, pk=pk))

@login_required
def monthly_expense_delete(request, pk):
    return _generic_delete(request, get_object_or_404(MonthlyExpense, pk=pk), 'حذف مصروف', 'general_expenses_home')


@login_required
def daily_expense_list(request):
    return _generic_crud_list(request, DailyExpense, 'academies/daily_expense_list.html', 'expenses', ['title', 'notes'])

@login_required
def daily_expense_create(request):
    selected_date = request.GET.get('date', '').strip()
    try:
        initial_date = date.fromisoformat(selected_date) if selected_date else date.today()
    except ValueError:
        initial_date = date.today()
    form = DailyExpenseForm(
        request.POST or None,
        initial={'expense_date': initial_date},
    )
    if form.is_valid():
        expense = form.save(commit=False)
        expense.created_by = request.user
        active_branch, all_branches = selected_branch(request)
        if not all_branches:
            expense.branch = active_branch
        expense.save()
        messages.success(request, 'تم تسجيل المصروف اليومي بنجاح.')
        return redirect('daily_expense_list')
    return render(request, 'academies/simple_form.html', {
        'form': form,
        'title': 'إضافة مصروف يومي',
        'back_url_path': f'/operation/?date={initial_date.isoformat()}',
    })

@login_required
def daily_expense_update(request, pk):
    return _generic_form(request, DailyExpenseForm, 'تعديل مصروف يومي', 'daily_expense_list', get_object_or_404(DailyExpense, pk=pk))

@login_required
def daily_expense_delete(request, pk):
    return _generic_delete(request, get_object_or_404(DailyExpense, pk=pk), 'حذف مصروف يومي', 'daily_expense_list')


@login_required
def operating_expense_list(request):
    return _generic_crud_list(request, OperatingExpense, 'academies/operating_expense_list.html', 'expenses', ['title', 'notes'])

@login_required
def operating_expense_create(request):
    return _generic_form(request, OperatingExpenseForm, 'إضافة مصروف تشغيل', 'operating_expense_list')

@login_required
def operating_expense_update(request, pk):
    return _generic_form(request, OperatingExpenseForm, 'تعديل مصروف تشغيل', 'operating_expense_list', get_object_or_404(OperatingExpense, pk=pk))

@login_required
def operating_expense_delete(request, pk):
    return _generic_delete(request, get_object_or_404(OperatingExpense, pk=pk), 'حذف مصروف تشغيل', 'operating_expense_list')


@login_required
def cafe_item_list(request):
    q = request.GET.get('q', '').strip()
    items = (
        CafeteriaItem.objects.filter(is_active=True)
        .select_related('category')
        .defer('image_data', 'category__image_data')
        .order_by('category__code', 'code', 'name')
    )
    active_branch, all_branches = selected_branch(request)
    if not all_branches:
        items = items.filter(branch=active_branch)
    if q:
        items = items.filter(Q(name__icontains=q) | Q(name_en__icontains=q) | Q(notes__icontains=q) | Q(category__name__icontains=q) | Q(category__name_en__icontains=q))
    return render(request, 'academies/cafe_item_list.html', {'items': items, 'q': q})

@login_required
def cafe_category_list(request):
    q = request.GET.get('q', '').strip()
    categories = CafeteriaCategory.objects.defer('image_data').order_by('code', 'name')
    if q:
        categories = categories.filter(Q(name__icontains=q) | Q(name_en__icontains=q) | Q(notes__icontains=q))
    return render(request, 'academies/cafe_category_list.html', {'categories': categories, 'q': q})

@login_required
def cafe_category_create(request):
    return _generic_form(request, CafeteriaCategoryForm, 'إضافة فئة أصناف', 'cafe_category_list')

@login_required
def cafe_category_update(request, pk):
    return _generic_form(request, CafeteriaCategoryForm, 'تعديل فئة أصناف', 'cafe_category_list', get_object_or_404(CafeteriaCategory, pk=pk))

@login_required
def cafe_category_delete(request, pk):
    return _generic_delete(request, get_object_or_404(CafeteriaCategory, pk=pk), 'حذف فئة أصناف', 'cafe_category_list')

@login_required
def cafe_settings(request):
    return render(request, 'academies/cafe_settings.html', {
        'category_count': CafeteriaCategory.objects.count(),
        'item_count': CafeteriaItem.objects.filter(is_active=True).count(),
        'addon_count': CafeteriaAddon.objects.count(),
    })


@login_required
def cafe_addon_list(request):
    query = request.GET.get('q', '').strip()
    addons = CafeteriaAddon.objects.all().order_by('name')
    if query:
        addons = addons.filter(name__icontains=query)
    return render(request, 'academies/cafe_addon_list.html', {'addons': addons, 'q': query})


@login_required
def cafe_addon_create(request):
    return _generic_form(request, CafeteriaAddonForm, 'إضافة إضافة للكافيتريا', 'cafe_addon_list')


@login_required
def cafe_addon_update(request, pk):
    return _generic_form(
        request,
        CafeteriaAddonForm,
        'تعديل إضافة الكافيتريا',
        'cafe_addon_list',
        get_object_or_404(CafeteriaAddon, pk=pk),
    )


@login_required
def cafe_addon_delete(request, pk):
    return _generic_delete(
        request,
        get_object_or_404(CafeteriaAddon, pk=pk),
        'حذف إضافة الكافيتريا',
        'cafe_addon_list',
    )

@login_required
def cafe_stock_adjust(request):
    items = CafeteriaItem.objects.filter(is_active=True).exclude(item_type=CafeteriaItem.TYPE_MIXED).select_related('category').order_by('category__code', 'code', 'name')
    if request.method == 'POST':
        for item in items:
            value = request.POST.get(f'quantity_{item.id}', '').strip()
            if value != '':
                try:
                    desired_quantity = max(0, int(value))
                    quantity_before_adjustment = (
                        item.opening_quantity + item.purchased_quantity - item.sold_quantity
                        - item.hospitality_quantity - item.ingredient_quantity
                    )
                    item.stock_adjustment = desired_quantity - quantity_before_adjustment
                    item.save(update_fields=['stock_adjustment'])
                except ValueError:
                    messages.error(request, f'قيمة المخزون للصنف {item.name} غير صحيحة.')
                    return redirect('cafe_stock_adjust')
        messages.success(request, 'تم حفظ كميات المخزون بنجاح.')
        return redirect('cafe_item_list')
    return render(request, 'academies/cafe_stock_adjust.html', {'items': items})

@login_required
def cafe_sale_prices(request):
    items = (
        CafeteriaItem.objects.filter(is_active=True)
        .select_related('category')
        .defer('image_data', 'category__image_data')
        .order_by('category__code', 'code', 'name')
    )
    if request.method == 'POST':
        for item in items:
            value = request.POST.get(f'price_{item.id}', '').strip()
            staff_value = request.POST.get(f'staff_price_{item.id}', '').strip()
            try:
                update_fields = []
                if value != '':
                    item.sale_price = max(0, int(value))
                    update_fields.append('sale_price')
                if staff_value != '':
                    item.staff_sale_price = max(0, int(staff_value))
                    update_fields.append('staff_sale_price')
                if update_fields:
                    item.save(update_fields=update_fields)
            except ValueError:
                messages.error(request, f'سعر البيع للصنف {item.name} غير صحيح.')
                return redirect('cafe_sale_prices')
        messages.success(request, 'تم حفظ أسعار البيع العادية وأسعار Staff بنجاح.')
        return redirect('cafe_item_list')
    return render(request, 'academies/cafe_sale_prices.html', {'items': items})


def _cafeteria_cash_balance(active_branch=None, all_branches=False):
    items = CafeteriaItem.objects.all()
    supplies = CafeteriaCashSupply.objects.all()
    voucher_supplies = FinancialVoucherIncomeAllocation.objects.filter(
        voucher__voucher_type=FinancialVoucher.TYPE_SUPPLY,
        source=FinancialVoucher.SOURCE_CAFETERIA,
    )
    legacy_voucher_supplies = FinancialVoucher.objects.filter(
        voucher_type=FinancialVoucher.TYPE_SUPPLY,
        income_source=FinancialVoucher.SOURCE_CAFETERIA,
        income_allocations__isnull=True,
    )
    if not all_branches:
        items = items.filter(branch=active_branch)
        supplies = supplies.filter(branch=active_branch)
        cafeteria_branch_ids = list(
            CafeteriaItem.objects.exclude(branch__isnull=True)
            .values_list('branch_id', flat=True).distinct()[:2]
        )
        voucher_branch_filter = Q(voucher__branch=active_branch)
        if (
            active_branch and len(cafeteria_branch_ids) == 1
            and cafeteria_branch_ids[0] == active_branch.pk
        ):
            # Older vouchers created while "all branches" was selected have
            # no branch.  They belong to the sole branch that has a cafeteria.
            voucher_branch_filter |= Q(voucher__branch__isnull=True)
        voucher_supplies = voucher_supplies.filter(voucher_branch_filter)
        legacy_branch_filter = Q(branch=active_branch)
        if (
            active_branch and len(cafeteria_branch_ids) == 1
            and cafeteria_branch_ids[0] == active_branch.pk
        ):
            legacy_branch_filter |= Q(branch__isnull=True)
        legacy_voucher_supplies = legacy_voucher_supplies.filter(legacy_branch_filter)

    sales = CafeteriaSale.objects.filter(item__in=items).select_related('item')
    sales_cash_total = sum(
        row.total_amount
        for row in sales.only('quantity', 'unit_price', 'addon_quantity', 'addon_unit_price', 'item__item_type')
    )
    supplied_cash_total = supplies.aggregate(total=Sum('amount'))['total'] or 0
    voucher_supplied_cash_total = voucher_supplies.aggregate(total=Sum('amount'))['total'] or 0
    voucher_supplied_cash_total += legacy_voucher_supplies.aggregate(total=Sum('amount'))['total'] or 0
    if all_branches:
        cash_adjustment_total = Branch.objects.aggregate(
            total=Sum('cafeteria_cash_adjustment')
        )['total'] or 0
    else:
        cash_adjustment_total = (
            active_branch.cafeteria_cash_adjustment if active_branch else 0
        )
    return (
        sales_cash_total - supplied_cash_total - voucher_supplied_cash_total
        + cash_adjustment_total
    )


def _is_cafeteria_purchase_expense_category(category_name):
    """Identify monthly expenses that represent cafeteria stock purchases."""
    normalized = _norm(category_name)
    is_cafeteria = 'كافيتريا' in normalized or 'كافتيريا' in normalized
    is_purchase = 'مشتروات' in normalized or 'مشتريات' in normalized
    return is_cafeteria and is_purchase


def _cafeteria_purchase_expense_rows(expenses):
    return [
        expense for expense in expenses
        if _is_cafeteria_purchase_expense_category(
            expense.category.name if expense.category_id else expense.title
        )
    ]


@login_required
def cafe_inventory(request):
    today = date.today()
    preset = request.GET.get('preset', '').strip()
    sort_by = request.GET.get('sort', 'category').strip()
    if sort_by not in {'best_selling', 'category'}:
        sort_by = 'category'
    if preset == 'today':
        date_from = date_to = today
    elif preset == 'month':
        date_from = today.replace(day=1)
        date_to = today
    else:
        try:
            date_from = date.fromisoformat(request.GET.get('date_from', ''))
        except (TypeError, ValueError):
            date_from = today.replace(day=1)
        try:
            date_to = date.fromisoformat(request.GET.get('date_to', ''))
        except (TypeError, ValueError):
            date_to = today
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    active_branch, all_branches = selected_branch(request)
    items = (
        CafeteriaItem.objects.filter(is_active=True)
        .select_related('category')
        .defer('image_data', 'category__image_data')
        .order_by('category__code', 'code', 'name')
    )
    supplies = CafeteriaCashSupply.objects.all()
    if not all_branches:
        items = items.filter(branch=active_branch)
        supplies = supplies.filter(branch=active_branch)

    item_list = list(items.prefetch_related('recipe_components'))
    item_ids = [item.id for item in item_list]

    def totals_by_item(queryset, key='item_id'):
        return {
            row[key]: row['total'] or 0
            for row in queryset.values(key).annotate(total=Sum('quantity'))
        }

    purchased_before_map = totals_by_item(CafeteriaPurchase.objects.filter(item_id__in=item_ids, purchase_date__lt=date_from))
    sold_before_map = totals_by_item(CafeteriaSale.objects.filter(item_id__in=item_ids, sale_date__lt=date_from))
    purchased_map = totals_by_item(CafeteriaPurchase.objects.filter(item_id__in=item_ids, purchase_date__range=(date_from, date_to)))
    sold_map = totals_by_item(CafeteriaSale.objects.filter(item_id__in=item_ids, sale_date__range=(date_from, date_to)))
    purchased_all_map = totals_by_item(CafeteriaPurchase.objects.filter(item_id__in=item_ids))
    sold_all_map = totals_by_item(CafeteriaSale.objects.filter(item_id__in=item_ids))
    hospitality_all_map = totals_by_item(CafeteriaHospitalityItem.objects.filter(item_id__in=item_ids))
    ingredient_all_map = totals_by_item(
        CafeteriaIngredientUsage.objects.filter(component_id__in=item_ids),
        key='component_id',
    )
    live_stock = {
        item.id: int(
            item.opening_quantity
            + purchased_all_map.get(item.id, 0)
            - sold_all_map.get(item.id, 0)
            - hospitality_all_map.get(item.id, 0)
            - ingredient_all_map.get(item.id, 0)
            + item.stock_adjustment
        )
        for item in item_list
        if item.item_type != CafeteriaItem.TYPE_MIXED
    }
    for item in item_list:
        if item.item_type == CafeteriaItem.TYPE_MIXED:
            recipe = list(item.recipe_components.all())
            live_stock[item.id] = min(
                (live_stock.get(row.component_id, 0) // row.quantity for row in recipe),
                default=0,
            )

    rows = []
    for item in item_list:
        purchased_before = purchased_before_map.get(item.id, 0)
        sold_before = sold_before_map.get(item.id, 0)
        purchased = purchased_map.get(item.id, 0)
        sold = sold_map.get(item.id, 0)
        opening_balance = item.opening_quantity + purchased_before - sold_before
        rows.append({
            'item': item,
            'opening_balance': opening_balance,
            'purchased_quantity': purchased,
            'sold_quantity': sold,
            # The stock adjustment and hospitality movements are part of the
            # live balance, but are not represented by the period movement
            # columns above.  Always use the model's canonical live stock so
            # inventory, sales, and item screens cannot disagree.
            'available_stock': live_stock.get(item.id, 0),
        })

    if sort_by == 'best_selling':
        rows.sort(key=lambda row: (
            -row['sold_quantity'],
            row['item'].category.code if row['item'].category else 0,
            row['item'].code,
            row['item'].name,
        ))
    else:
        rows.sort(key=lambda row: (
            row['item'].category.code if row['item'].category else 0,
            row['item'].category.name if row['item'].category else '',
            row['item'].code,
            row['item'].name,
        ))

    cafeteria_cash = _cafeteria_cash_balance(active_branch, all_branches)

    return render(request, 'academies/cafe_inventory.html', {
        'rows': rows,
        'date_from': date_from,
        'date_to': date_to,
        'preset': preset,
        'sort_by': sort_by,
        'cafeteria_cash': cafeteria_cash,
    })


@login_required
def cafe_daily_sales(request):
    today = date.today()

    try:
        date_from = date.fromisoformat(request.GET.get('date_from', ''))
    except (TypeError, ValueError):
        date_from = today
    try:
        date_to = date.fromisoformat(request.GET.get('date_to', ''))
    except (TypeError, ValueError):
        date_to = today
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    active_branch, all_branches = selected_branch(request)
    sales = (
        CafeteriaSale.objects.filter(sale_date__range=(date_from, date_to))
        .select_related('item__category')
        .defer('item__image_data', 'item__category__image_data')
    )
    categories = CafeteriaCategory.objects.filter(
        items__sales__sale_date__range=(date_from, date_to),
    ).defer('image_data')
    if not all_branches:
        sales = sales.filter(item__branch=active_branch)
        categories = categories.filter(items__branch=active_branch)

    selected_category = request.GET.get('category', '').strip()
    try:
        selected_category_id = int(selected_category)
    except (TypeError, ValueError):
        selected_category_id = None
    if selected_category_id:
        sales = sales.filter(item__category_id=selected_category_id)

    rows_by_item = {}
    type_labels = {
        CafeteriaItem.TYPE_COUNT: 'عددي',
        CafeteriaItem.TYPE_WEIGHT: 'كمي',
        CafeteriaItem.TYPE_MIXED: 'مختلط',
    }
    for sale in sales.iterator(chunk_size=500):
        item = sale.item
        category = item.category
        row = rows_by_item.setdefault(item.pk, {
            'item_name': item.name,
            'item_code': item.code,
            'category_name': category.name if category else 'بدون فئة',
            'category_code': category.code if category else None,
            'item_type': type_labels.get(item.item_type, item.get_item_type_display()),
            'quantity': 0,
            'quantity_unit': 'جرام' if item.item_type == CafeteriaItem.TYPE_WEIGHT else 'وحدة',
            'sale_prices': set(),
            'sale_price_unit': 'جنيه/كجم' if item.item_type == CafeteriaItem.TYPE_WEIGHT else 'جنيه',
            'sale_amount': 0,
        })
        row['quantity'] += int(sale.quantity or 0)
        row['sale_prices'].add(int(sale.unit_price or 0))
        row['sale_amount'] += sale.total_amount

    selected_sort = request.GET.get('sort', '').strip()
    if selected_sort not in {'income_desc', 'income_asc'}:
        selected_sort = ''

    category_sort_key = lambda row: (
        row['category_code'] is None,
        row['category_code'] or 0,
        row['category_name'],
        row['item_code'],
        row['item_name'],
    )
    if selected_sort == 'income_desc':
        rows = sorted(
            rows_by_item.values(),
            key=lambda row: (-row['sale_amount'], category_sort_key(row)),
        )
    elif selected_sort == 'income_asc':
        rows = sorted(
            rows_by_item.values(),
            key=lambda row: (row['sale_amount'], category_sort_key(row)),
        )
    else:
        rows = sorted(rows_by_item.values(), key=category_sort_key)
    for row in rows:
        row['sale_price'] = '، '.join(str(price) for price in sorted(row.pop('sale_prices')))
    total_amount = sum(row['sale_amount'] for row in rows)

    return render(request, 'academies/cafe_daily_sales.html', {
        'today': today,
        'date_from': date_from,
        'date_to': date_to,
        'rows': rows,
        'total_amount': total_amount,
        'categories': categories.distinct().order_by('code', 'name'),
        'selected_category': selected_category_id,
        'selected_sort': selected_sort,
    })

@login_required
def cafe_cash_supply_create(request):
    active_branch, all_branches = selected_branch(request)
    return_to_sales = request.GET.get('next') == 'sales' or request.POST.get('next') == 'sales'
    form = CafeteriaCashSupplyForm(
        request.POST or None,
        initial={'supply_date': date.today()},
    )
    supplies = CafeteriaCashSupply.objects.select_related('branch', 'created_by')
    voucher_supplies = FinancialVoucherIncomeAllocation.objects.select_related(
        'voucher', 'voucher__branch', 'voucher__created_by',
    ).filter(
        voucher__voucher_type=FinancialVoucher.TYPE_SUPPLY,
        source=FinancialVoucher.SOURCE_CAFETERIA,
    )
    if not all_branches:
        supplies = supplies.filter(branch=active_branch)
        cafeteria_branch_ids = list(
            CafeteriaItem.objects.exclude(branch__isnull=True)
            .values_list('branch_id', flat=True).distinct()[:2]
        )
        voucher_branch_filter = Q(voucher__branch=active_branch)
        if (
            active_branch and len(cafeteria_branch_ids) == 1
            and cafeteria_branch_ids[0] == active_branch.pk
        ):
            voucher_branch_filter |= Q(voucher__branch__isnull=True)
        voucher_supplies = voucher_supplies.filter(voucher_branch_filter)
    if request.method == 'POST' and form.is_valid():
        available_cash = _cafeteria_cash_balance(active_branch, all_branches)
        if form.cleaned_data['amount'] > available_cash:
            form.add_error(
                'amount',
                f'مبلغ التوريد أكبر من الكاش المتاح. الكاش المتاح حاليًا: {available_cash:,}',
            )
        else:
            supply = form.save(commit=False)
            supply.branch = None if all_branches else active_branch
            supply.created_by = request.user
            supply.save()
            messages.success(request, 'تم حفظ توريد مبلغ الكافيتريا بنجاح.')
            return redirect('cafe_sale_list' if return_to_sales else 'cafe_inventory')
    supplies = supplies.order_by('-supply_date', '-id')
    supply_rows = [
        {
            'date': supply.supply_date,
            'amount': supply.amount,
            'created_by': supply.created_by,
            'branch': supply.branch,
            'source': 'توريد كافيتريا مباشر',
            'sort_id': supply.pk,
        }
        for supply in supplies
    ]
    supply_rows.extend({
        'date': allocation.voucher.voucher_date,
        'amount': allocation.amount,
        'created_by': allocation.voucher.created_by,
        'branch': allocation.voucher.branch,
        'source': f'أمر توريد مالي {allocation.voucher.voucher_number}',
        'sort_id': allocation.voucher_id,
    } for allocation in voucher_supplies)
    supply_rows.sort(key=lambda row: (row['date'], row['sort_id']), reverse=True)
    return render(request, 'academies/cafe_cash_supply_form.html', {
        'form': form,
        'return_to_sales': return_to_sales,
        'back_url': 'cafe_sale_list' if return_to_sales else 'cafe_inventory',
        'supplies': supplies,
        'supply_rows': supply_rows,
    })


def _cafeteria_operating_expense_queryset(request):
    active_branch, all_branches = selected_branch(request)
    queryset = CafeteriaOperatingExpense.objects.select_related('branch', 'created_by')
    if not all_branches:
        queryset = queryset.filter(branch=active_branch)
    return queryset, active_branch, all_branches


@login_required
def cafe_operating_expense_list(request):
    expenses, _, _ = _cafeteria_operating_expense_queryset(request)
    return render(request, 'academies/cafe_operating_expense_list.html', {
        'expenses': expenses,
        'total': expenses.aggregate(total=Sum('amount'))['total'] or 0,
    })


@login_required
def cafe_operating_expense_create(request):
    expenses, active_branch, all_branches = _cafeteria_operating_expense_queryset(request)
    selected_month = request.GET.get('month') or request.POST.get('month')
    _, _, month_start, month_end, month_value = _month_bounds(selected_month)
    monthly_expenses = expenses.filter(expense_date__range=(month_start, month_end))
    form = CafeteriaOperatingExpenseForm(
        request.POST or None,
        initial={'expense_date': date.today()},
    )
    if request.method == 'POST' and form.is_valid():
        expense = form.save(commit=False)
        expense.branch = None if all_branches else active_branch
        expense.created_by = request.user
        expense.save()
        messages.success(request, 'تم حفظ مصروف تشغيل الكافيتريا بنجاح.')
        return redirect(f"{reverse('cafe_operating_expense_create')}?month={month_value}")
    return render(request, 'academies/cafe_operating_expense_form.html', {
        'form': form,
        'title': 'إضافة مصروف تشغيل الكافيتريا',
        'cancel_url': reverse('cafe_inventory'),
        'expenses': monthly_expenses,
        'expenses_total': monthly_expenses.aggregate(total=Sum('amount'))['total'] or 0,
        'month_value': month_value,
    })


@login_required
def cafe_operating_expense_update(request, pk):
    expenses, _, _ = _cafeteria_operating_expense_queryset(request)
    expense = get_object_or_404(expenses, pk=pk)
    form = CafeteriaOperatingExpenseForm(request.POST or None, instance=expense)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'تم تعديل مصروف تشغيل الكافيتريا بنجاح.')
        return redirect('cafe_operating_expense_list')
    return render(request, 'academies/cafe_operating_expense_form.html', {
        'form': form,
        'title': 'تعديل مصروف تشغيل الكافيتريا',
        'cancel_url': reverse('cafe_operating_expense_list'),
    })


@login_required
def cafe_operating_expense_delete(request, pk):
    expenses, _, _ = _cafeteria_operating_expense_queryset(request)
    expense = get_object_or_404(expenses, pk=pk)
    return _generic_delete(
        request,
        expense,
        'حذف مصروف تشغيل الكافيتريا',
        'cafe_operating_expense_list',
    )


@login_required
def cafe_menu(request):
    groups = []
    for category in CafeteriaCategory.objects.prefetch_related('items').order_by('code', 'name'):
        rows = [
            {'item': item, 'available_quantity': item.stock_quantity, 'low_stock': item.stock_quantity < 5}
            for item in category.items.filter(is_active=True).order_by('code', 'name')
        ]
        if rows:
            groups.append({'category': category, 'label': f'{category.code} - {category.name}', 'rows': rows})
    orphan_rows = [
        {'item': item, 'available_quantity': item.stock_quantity, 'low_stock': item.stock_quantity < 5}
        for item in CafeteriaItem.objects.filter(is_active=True, category__isnull=True).order_by('code', 'name')
    ]
    if orphan_rows:
        groups.append({'category': None, 'label': 'بدون فئة', 'rows': orphan_rows})
    return render(request, 'academies/cafe_menu.html', {'groups': groups})

def _verify_bicchub_cafeteria_token(token):
    if not token:
        return None
    verify_request = Request(
        settings.BICCHUB_CAFETERIA_VERIFY_URL,
        data=json.dumps({'token': token}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(verify_request, timeout=8) as response:
            result = json.loads(response.read().decode('utf-8'))
    except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError):
        logger.exception('Could not verify BICCHub cafeteria employee token.')
        return None
    employee = result.get('employee') if result.get('valid') else None
    employee_id = str((employee or {}).get('employeeId') or '').strip()
    employee_name = str((employee or {}).get('employeeName') or '').strip()
    if not employee_id or not employee_name:
        return None
    return {
        'employee_id': employee_id[:100],
        'name': employee_name[:200],
        'job_title': str(employee.get('jobTitle') or '')[:200],
        'department': str(employee.get('department') or '')[:200],
        'academic_year': str(employee.get('academicYear') or '')[:20],
        'notification_token': str(employee.get('notificationToken') or '')[:2000],
    }


def _notify_bicchub_cafeteria_status(order):
    token = (order.external_notification_token or '').strip()
    if not token or not order.external_employee_id:
        return
    notify_request = Request(
        settings.BICCHUB_CAFETERIA_NOTIFY_URL,
        data=json.dumps({
            'token': token,
            'orderId': order.pk,
            'status': order.status,
        }).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(notify_request, timeout=4) as response:
            if response.status >= 300:
                raise HTTPError(
                    settings.BICCHUB_CAFETERIA_NOTIFY_URL,
                    response.status,
                    'BICCHub rejected cafeteria notification',
                    response.headers,
                    None,
                )
    except (HTTPError, URLError, TimeoutError, OSError):
        logger.warning(
            'Could not notify BICCHub about cafeteria order %s status %s.',
            order.pk,
            order.status,
            exc_info=True,
        )


def cafeteria_external_access(request):
    token = (request.GET.get('token') or '').strip()
    mode = 'history' if request.GET.get('mode') == 'history' else 'new'
    identity = _verify_bicchub_cafeteria_token(token)
    if not identity:
        return render(request, 'academies/cafeteria_external_access_error.html', status=403)
    preserve_internal_login = (
        request.user.is_authenticated
        and not (request.user.username or '').startswith('bicchub_')
    )
    if not preserve_internal_login:
        login(
            request,
            external_cafeteria_user(identity),
            backend='django.contrib.auth.backends.ModelBackend',
        )
    request.session['external_cafeteria_employee'] = identity
    branch = (
        Branch.objects.filter(short_name__iexact='BICC').first()
        or Branch.objects.filter(name__icontains='BICC').first()
        or Branch.objects.first()
    )
    if branch:
        request.session['active_branch_id'] = branch.pk
    access_token = issue_external_cafeteria_access(identity)
    destination = reverse('cafe_order_history' if mode == 'history' else 'cafe_orders')
    return redirect(f"{destination}?{urlencode({'access': access_token})}")


@csrf_exempt
def cafeteria_external_order_status(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'method-not-allowed'}, status=405)
    try:
        payload = json.loads(request.body or b'{}')
    except (TypeError, ValueError, json.JSONDecodeError):
        payload = {}
    identity = _verify_bicchub_cafeteria_token(str(payload.get('token') or '').strip())
    if not identity:
        return JsonResponse({'valid': False, 'error': 'invalid-or-expired-token'}, status=401)
    orders_queryset = CafeteriaStaffOrder.objects.filter(
        external_employee_id=identity['employee_id'],
    )
    notification_token = identity.get('notification_token', '')
    if notification_token:
        orders_queryset.filter(status__in=[
            CafeteriaStaffOrder.STATUS_PENDING,
            CafeteriaStaffOrder.STATUS_PREPARING,
            CafeteriaStaffOrder.STATUS_READY,
        ]).exclude(external_notification_token=notification_token).update(
            external_notification_token=notification_token,
        )
    orders = orders_queryset.prefetch_related('items')[:20]
    return JsonResponse({
        'valid': True,
        'employeeId': identity['employee_id'],
        'orders': [
            {
                'id': order.pk,
                'status': order.status,
                'statusLabel': order.get_status_display(),
                'createdAt': order.created_at.isoformat(),
                'deliveryPlace': order.delivery_place,
                'total': order.total_amount,
                'itemsCount': sum(line.quantity for line in order.items.all()),
            }
            for order in orders
        ],
    })


def _cafeteria_order_language(request):
    requested = (request.GET.get('lang') or request.POST.get('lang') or '').strip().lower()
    if requested in {'ar', 'en'}:
        request.session['cafeteria_order_language'] = requested
    return request.session.get('cafeteria_order_language', 'ar') if request.session.get('cafeteria_order_language') in {'ar', 'en'} else 'ar'


def _cafeteria_order_query(access_token, language):
    params = {'lang': language}
    if access_token:
        params['access'] = access_token
    return urlencode(params)


@login_required
def cafe_orders(request):
    language = _cafeteria_order_language(request)
    card_specs = (
        ('مشروبات ساقعة', 'Cold Drinks', 'academies/images/cafe-cold-drinks.webp', 100),
        ('مشروبات ساخنة', 'Hot Drinks', 'academies/images/cafe-hot-drinks.webp', 200),
        ('سناكس وآيس كريم', 'Snacks & Ice Cream', 'academies/images/cafe-snacks-icecream.webp', 400),
        ('مأكولات', 'Food', 'academies/images/cafe-food.webp', 500),
    )
    categories_by_code = {
        category.code: category
        for category in CafeteriaCategory.objects.filter(
            code__in=[100, 200, 400, 500]
        ).defer('image_data')
    }
    cards = []
    for title_ar, title_en, image, code in card_specs:
        category = categories_by_code.get(code)
        category_url = reverse('cafe_orders')
        if category is not None:
            category_url = reverse('cafe_order_category', args=[category.pk])
        cards.append({
            'title': ((category.name_en or title_en) if language == 'en' else title_ar) if category else (title_en if language == 'en' else title_ar),
            'image': image,
            'url': category_url,
            'category': category,
        })
    access_token = getattr(request, 'external_cafeteria_access', '')
    order_query = _cafeteria_order_query(access_token, language)
    return render(request, 'academies/cafe_orders.html', {
        'cards': cards,
        'order_language': language,
        'is_english': language == 'en',
        'external_access_token': access_token,
        'external_access_query': order_query,
        'language_ar_query': _cafeteria_order_query(access_token, 'ar'),
        'language_en_query': _cafeteria_order_query(access_token, 'en'),
    })


@login_required
def cafe_order_history(request):
    language = _cafeteria_order_language(request)
    identity = request.session.get('external_cafeteria_employee') or {}
    orders = CafeteriaStaffOrder.objects.prefetch_related(Prefetch(
        'items',
        queryset=CafeteriaStaffOrderItem.objects.select_related('item'),
    ))
    if identity.get('employee_id'):
        orders = orders.filter(external_employee_id=identity['employee_id'])
    else:
        orders = orders.filter(requested_by=request.user)
    orders = list(orders[:200])
    status_labels_en = {
        CafeteriaStaffOrder.STATUS_PENDING: 'Submitted',
        CafeteriaStaffOrder.STATUS_PREPARING: 'Preparing',
        CafeteriaStaffOrder.STATUS_READY: 'Ready',
        CafeteriaStaffOrder.STATUS_COMPLETED: 'Delivered',
        CafeteriaStaffOrder.STATUS_CANCELLED: 'Cancelled',
    }
    delivery_labels_en = {
        CafeteriaStaffOrder.PLACE_OFFICE: 'Office',
        CafeteriaStaffOrder.PLACE_CAFETERIA: 'Cafeteria',
    }
    for order in orders:
        order.status_label_en = status_labels_en.get(order.status, order.status)
        order.delivery_label_en = delivery_labels_en.get(order.delivery_place, order.delivery_place)
        for line in order.items.all():
            line.display_name_en = (line.item.name_en if line.item else '') or line.item_name
    access_token = getattr(request, 'external_cafeteria_access', '')
    order_query = _cafeteria_order_query(access_token, language)
    return render(request, 'academies/cafe_order_history.html', {
        'orders': orders,
        'order_language': language,
        'is_english': language == 'en',
        'external_access_token': access_token,
        'external_access_query': order_query,
        'language_ar_query': _cafeteria_order_query(access_token, 'ar'),
        'language_en_query': _cafeteria_order_query(access_token, 'en'),
    })


@login_required
def cafe_order_category(request, pk):
    language = _cafeteria_order_language(request)
    category = get_object_or_404(
        CafeteriaCategory.objects.defer('image_data'),
        pk=pk,
    )
    items = list(
        CafeteriaItem.objects
        .filter(category=category, is_active=True)
        .defer('image_data')
        .order_by('code', 'name')
    )
    for item in items:
        item.order_price = item.sale_price_for(is_staff=True)
        item.available_quantity = item.stock_quantity
    access_token = getattr(request, 'external_cafeteria_access', '')
    order_query = _cafeteria_order_query(access_token, language)
    return render(
        request,
        'academies/cafe_order_mobile.html',
        {
            'category': category,
            'items': items,
            'order_language': language,
            'is_english': language == 'en',
            'external_access_token': access_token,
            'external_access_query': order_query,
            'language_ar_query': _cafeteria_order_query(access_token, 'ar'),
            'language_en_query': _cafeteria_order_query(access_token, 'en'),
        },
    )


@login_required
def cafe_staff_order_submit(request):
    if request.method != 'POST':
        return redirect('cafe_orders')
    language = _cafeteria_order_language(request)
    translate = lambda ar, en: en if language == 'en' else ar
    try:
        raw_rows = json.loads(request.POST.get('order_items', '[]'))
    except (TypeError, json.JSONDecodeError):
        raw_rows = []
    if not isinstance(raw_rows, list) or not raw_rows or len(raw_rows) > 50:
        messages.error(request, translate('أضف صنفًا واحدًا على الأقل قبل تنفيذ الطلب.', 'Add at least one item before submitting the order.'))
        return redirect('cafe_orders')

    delivery_place = request.POST.get('delivery_place', '').strip()
    valid_places = {value for value, _label in CafeteriaStaffOrder.PLACE_CHOICES}
    if delivery_place not in valid_places:
        messages.error(request, translate('اختر مكان استلام الطلب.', 'Choose the pickup location.'))
        return redirect('cafe_orders')

    requested_quantities = {}
    try:
        for row in raw_rows:
            item_id = int(row.get('item_id'))
            quantity = int(row.get('quantity'))
            if quantity < 1 or quantity > 100:
                raise ValueError
            requested_quantities[item_id] = requested_quantities.get(item_id, 0) + quantity
    except (AttributeError, TypeError, ValueError):
        messages.error(request, translate('بيانات الطلب غير صحيحة.', 'The order details are invalid.'))
        return redirect('cafe_orders')

    items = {
        item.pk: item
        for item in CafeteriaItem.objects.filter(
            pk__in=requested_quantities,
            is_active=True,
            category__show_in_sales=True,
        ).exclude(category__name__iexact='الخامات')
    }
    if len(items) != len(requested_quantities):
        messages.error(request, translate('أحد الأصناف لم يعد متاحًا؛ راجع الطلب وحاول مرة أخرى.', 'One of the items is no longer available. Review the order and try again.'))
        return redirect('cafe_orders')
    for item_id, quantity in requested_quantities.items():
        if quantity > items[item_id].stock_quantity:
            item_name = (items[item_id].name_en or items[item_id].name) if language == 'en' else items[item_id].name
            messages.error(request, translate(f'الكمية المطلوبة من {items[item_id].name} غير متاحة حاليًا.', f'The requested quantity of {item_name} is currently unavailable.'))
            return redirect('cafe_orders')

    active_branch, all_branches = selected_branch(request)
    external_identity = request.session.get('external_cafeteria_employee') or {}
    requester_name = external_identity.get('name') or request.user.get_full_name().strip() or request.user.username
    try:
        with transaction.atomic():
            order = CafeteriaStaffOrder.objects.create(
                branch=None if all_branches else active_branch,
                requested_by=request.user,
                requester_name=requester_name,
                requester_job_title=external_identity.get('job_title', ''),
                external_employee_id=external_identity.get('employee_id', ''),
                external_notification_token=external_identity.get('notification_token', ''),
                delivery_place=delivery_place,
                notes=request.POST.get('notes', '').strip()[:2000],
            )
            CafeteriaStaffOrderItem.objects.bulk_create([
                CafeteriaStaffOrderItem(
                    order=order,
                    item=item,
                    item_name=item.name,
                    quantity=requested_quantities[item_id],
                    unit_price=item.sale_price_for(is_staff=True),
                )
                for item_id, item in items.items()
            ])
    except DatabaseError:
        logger.exception(
            'Could not persist cafeteria staff order (user_id=%s, item_ids=%s).',
            request.user.pk,
            sorted(requested_quantities),
        )
        messages.error(
            request,
            translate('تعذر حفظ الطلب مؤقتًا. لم يتم تسجيل أي جزء منه، برجاء المحاولة مرة أخرى.', 'The order could not be saved. Nothing was recorded; please try again.'),
        )
        return redirect('cafe_orders')
    messages.success(request, translate(f'تم إرسال الطلب رقم {order.pk} إلى الكافيتريا بنجاح.', f'Order #{order.pk} was sent to the cafeteria successfully.'))
    access_token = getattr(request, 'external_cafeteria_access', '')
    query = {'ordered': '1'}
    if access_token:
        query['access'] = access_token
    if language == 'en':
        query['lang'] = language
    return redirect(f"{reverse('cafe_orders')}?{urlencode(query)}")


@login_required
def cafe_staff_order_complete(request, pk):
    if request.method != 'POST':
        return redirect('cafe_sale_list')
    if not (is_cafeteria_specialist(request.user) or request.user.is_superuser):
        messages.error(request, 'غير مسموح بتنفيذ هذا الإجراء.')
        return redirect('cafe_sale_list')
    requested_status = request.POST.get('status', CafeteriaStaffOrder.STATUS_COMPLETED)
    transitions = {
        CafeteriaStaffOrder.STATUS_PENDING: {CafeteriaStaffOrder.STATUS_PREPARING, CafeteriaStaffOrder.STATUS_COMPLETED, CafeteriaStaffOrder.STATUS_CANCELLED},
        CafeteriaStaffOrder.STATUS_PREPARING: {CafeteriaStaffOrder.STATUS_READY, CafeteriaStaffOrder.STATUS_CANCELLED},
        CafeteriaStaffOrder.STATUS_READY: {CafeteriaStaffOrder.STATUS_COMPLETED, CafeteriaStaffOrder.STATUS_CANCELLED},
    }
    try:
        with transaction.atomic():
            order = get_object_or_404(CafeteriaStaffOrder.objects.select_for_update(), pk=pk)
            if requested_status not in transitions.get(order.status, set()):
                messages.info(request, 'تم تحديث حالة هذا الأوردر مسبقًا.')
                return redirect('cafe_sale_list')
            if requested_status == CafeteriaStaffOrder.STATUS_COMPLETED:
                lines = list(order.items.select_related('item'))
                for line in lines:
                    if not line.item or line.quantity > line.item.stock_quantity:
                        raise ValueError(f'المخزون غير كاف للصنف {line.item_name}.')
                for line in lines:
                    sale = CafeteriaSale.objects.create(
                        item=line.item,
                        sale_date=timezone.localdate(),
                        quantity=line.quantity,
                        unit_price=line.unit_price,
                        is_staff_sale=True,
                        notes=f'أوردر موظف #{order.pk} - {order.requester_name}',
                    )
                    _sync_cafeteria_ingredient_usage(sale)
                order.completed_at = timezone.now()
            if requested_status == CafeteriaStaffOrder.STATUS_CANCELLED:
                order.cancellation_reason = request.POST.get('cancellation_reason', '').strip()[:500]
            order.status = requested_status
            order.save(update_fields=['status', 'completed_at', 'cancellation_reason'])
            transaction.on_commit(lambda: _notify_bicchub_cafeteria_status(order))
    except ValueError as error:
        messages.error(request, str(error))
        return redirect('cafe_sale_list')
    messages.success(request, f'تم تحديث حالة الأوردر رقم {order.pk} إلى {order.get_status_display()}.')
    return redirect('cafe_sale_list')

def _prepare_recipe_formset(formset, product=None, branch=None):
    queryset = (
        CafeteriaItem.objects.filter(is_active=True, category__name__iexact='الخامات')
        .exclude(item_type=CafeteriaItem.TYPE_MIXED)
        .select_related('category')
        .defer('image_data', 'category__image_data')
        .order_by('category__code', 'code', 'name')
    )
    if branch is not None:
        queryset = queryset.filter(branch=branch)
    if product and product.pk:
        queryset = queryset.exclude(pk=product.pk)
    for recipe_form in formset.forms:
        component_queryset = queryset
        existing_component_id = getattr(recipe_form.instance, 'component_id', None)
        if existing_component_id:
            component_queryset = (
                CafeteriaItem.objects.filter(
                    Q(pk__in=queryset.values('pk')) | Q(pk=existing_component_id)
                )
                .select_related('category')
                .defer('image_data', 'category__image_data')
                .order_by('category__code', 'code', 'name')
            )
        recipe_form.fields['component'].queryset = component_queryset
        recipe_form.fields['component'].label_from_instance = lambda obj: f'{obj.name} ({obj.unit_label})'


def _cafeteria_item_form(request, instance=None):
    item = instance or CafeteriaItem()
    active_branch, all_branches = selected_branch(request)
    form = CafeteriaItemForm(request.POST or None, request.FILES or None, instance=item)
    recipe_formset = CafeteriaRecipeComponentFormSet(request.POST or None, instance=item, prefix='recipe')
    recipe_branch = None if all_branches else active_branch
    _prepare_recipe_formset(recipe_formset, item, recipe_branch)
    if request.method == 'POST' and form.is_valid():
        item = form.save(commit=False)
        recipe_formset.instance = item
        recipes_valid = recipe_formset.is_valid() if item.item_type == CafeteriaItem.TYPE_MIXED else True
        if item.item_type == CafeteriaItem.TYPE_MIXED and recipes_valid:
            active_rows = [
                row for row in recipe_formset.forms
                if row.cleaned_data and not row.cleaned_data.get('DELETE') and row.cleaned_data.get('component')
            ]
            if not active_rows:
                recipe_formset._non_form_errors = recipe_formset.error_class(['أضف مكوّنًا واحدًا على الأقل للصنف المختلط.'])
                recipes_valid = False
        if recipes_valid:
            with transaction.atomic():
                if not all_branches:
                    item.branch = active_branch
                item.save()
                if item.item_type == CafeteriaItem.TYPE_MIXED:
                    recipe_formset.instance = item
                    recipe_formset.save()
                else:
                    item.recipe_components.all().delete()
            messages.success(request, 'تم حفظ صنف الكافيتريا والوصفة بنجاح.')
            return redirect('cafe_item_list')
    return render(request, 'academies/cafe_item_form.html', {
        'form': form,
        'recipe_formset': recipe_formset,
        'title': 'تعديل صنف كافيتريا' if instance else 'إضافة صنف كافيتريا',
    })


@login_required
def cafe_item_create(request):
    return _cafeteria_item_form(request)

@login_required
def cafe_item_update(request, pk):
    item = get_object_or_404(
        CafeteriaItem.objects.defer('image_data'),
        pk=pk,
        is_active=True,
    )
    return _cafeteria_item_form(request, item)

@login_required
def cafe_item_delete(request, pk):
    active_branch, all_branches = selected_branch(request)
    items = CafeteriaItem.objects.filter(is_active=True)
    if not all_branches:
        items = items.filter(branch=active_branch)
    item = get_object_or_404(items, pk=pk)

    archive_details = []
    related_counts = [
        ('حركات البيع المحفوظة', item.sales.count()),
        ('حركات الشراء المحفوظة', item.purchases.count()),
        ('حركات الضيافة المحفوظة', item.hospitality_items.count()),
        ('سجلات استهلاك المكونات', item.ingredient_usages.count()),
    ]
    archive_details.extend(
        f'{label}: {count}' for label, count in related_counts if count
    )
    recipe_count = item.used_in_recipes.count()
    if recipe_count:
        archive_details.append(f'وصفات تستخدم الصنف كمكوّن: {recipe_count}')

    if request.method == 'POST':
        item.is_active = False
        item.save(update_fields=['is_active'])
        messages.success(
            request,
            'تم حذف الصنف من القوائم والحركات الجديدة، مع الاحتفاظ بجميع '
            'المبيعات والمشتريات والحسابات السابقة دون تغيير.',
        )
        return redirect('cafe_item_list')

    return render(request, 'academies/simple_confirm_delete.html', {
        'object': item,
        'title': 'حذف صنف كافيتريا',
        'back_url': 'cafe_item_list',
        'safe_delete_notice': (
            'سيختفي الصنف من القوائم والحركات الجديدة، لكن جميع المعاملات '
            'السابقة ستظل محفوظة داخل الحسابات والتقارير.'
        ),
        'archive_details': archive_details,
    })

@login_required
def cafe_purchase_list(request):
    purchases = list(
        CafeteriaPurchase.objects.select_related('item')
        .order_by('-purchase_date', '-id')
    )
    daily_groups = []
    groups_by_date = {}
    for purchase in purchases:
        group = groups_by_date.get(purchase.purchase_date)
        if group is None:
            group = {
                'date': purchase.purchase_date,
                'purchases': [],
                'movement_count': 0,
                'total_amount': 0,
            }
            groups_by_date[purchase.purchase_date] = group
            daily_groups.append(group)
        group['purchases'].append(purchase)
        group['movement_count'] += 1
        group['total_amount'] += purchase.total_amount
    return render(request, 'academies/cafe_purchase_list.html', {
        'daily_groups': daily_groups,
        'grand_total': sum(group['total_amount'] for group in daily_groups),
    })


def _cafeteria_purchase_form(request, instance=None):
    form = CafeteriaPurchaseForm(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        purchase = form.save()
        if purchase.unit_price != purchase.item.purchase_price:
            purchase.item.purchase_price = purchase.unit_price
            purchase.item.save(update_fields=['purchase_price'])
        messages.success(request, 'تم حفظ حركة شراء الكافيتريا بنجاح.')
        return redirect('cafe_purchase_list')
    item_units_queryset = CafeteriaItem.objects.filter(is_active=True)
    if instance and instance.pk and instance.item_id:
        item_units_queryset = CafeteriaItem.objects.filter(
            Q(is_active=True) | Q(pk=instance.item_id)
        )
    item_units = list(
        item_units_queryset.exclude(item_type=CafeteriaItem.TYPE_MIXED)
        .values('id', 'item_type')
    )
    return render(request, 'academies/cafe_purchase_form.html', {
        'form': form,
        'title': 'تعديل مشتريات أصناف الكافيتريا' if instance else 'إضافة مشتريات أصناف الكافيتريا',
        'item_units': item_units,
    })

@login_required
def cafe_purchase_create(request):
    return _cafeteria_purchase_form(request)

@login_required
def cafe_purchase_update(request, pk):
    return _cafeteria_purchase_form(request, get_object_or_404(CafeteriaPurchase, pk=pk))

@login_required
def cafe_purchase_delete(request, pk):
    return _generic_delete(request, get_object_or_404(CafeteriaPurchase, pk=pk), 'حذف حركة شراء كافيتريا', 'cafe_purchase_list')


@login_required
def cafe_purchase_day_delete(request, purchase_date):
    try:
        selected_date = date.fromisoformat(purchase_date)
    except ValueError:
        raise Http404('تاريخ المشتريات غير صحيح.')
    purchases = CafeteriaPurchase.objects.select_related('item').filter(
        purchase_date=selected_date,
    )
    movement_count = purchases.count()
    if not movement_count:
        messages.error(request, 'لا توجد حركات شراء مسجلة في هذا اليوم.')
        return redirect('cafe_purchase_list')
    total_amount = sum(purchase.total_amount for purchase in purchases)
    if request.method == 'POST':
        purchases.delete()
        messages.success(
            request,
            f'تم حذف يوم {selected_date:%d/%m/%Y} وجميع حركات الشراء الخاصة به وعددها {movement_count}.',
        )
        return redirect('cafe_purchase_list')
    return render(request, 'academies/simple_confirm_delete.html', {
        'object': f'جميع مشتريات يوم {selected_date:%d/%m/%Y}',
        'title': 'حذف يوم مشتريات بالكامل',
        'back_url': 'cafe_purchase_list',
        'safe_delete_notice': (
            'سيتم حذف جميع حركات شراء أصناف الكافيتريا المسجلة في هذا اليوم نهائيًا، '
            'وسيتغير المخزون والكاش والتقارير بناءً على الحركات المتبقية.'
        ),
        'archive_details': [
            f'عدد حركات الشراء التي سيتم حذفها: {movement_count}',
            f'إجمالي قيمة المشتريات التي سيتم حذفها: {total_amount:,} جنيه',
        ],
    })


def _cafeteria_requirements(item, quantity):
    if item.item_type != CafeteriaItem.TYPE_MIXED:
        return {item.id: quantity}
    return {
        row.component_id: row.quantity * quantity
        for row in item.recipe_components.all()
    }


def _sync_cafeteria_ingredient_usage(source):
    source.ingredient_usages.all().delete()
    if source.item.item_type != CafeteriaItem.TYPE_MIXED:
        return
    rows = [
        CafeteriaIngredientUsage(
            component=recipe.component,
            quantity=recipe.quantity * source.quantity,
            sale=source if isinstance(source, CafeteriaSale) else None,
            hospitality_item=source if isinstance(source, CafeteriaHospitalityItem) else None,
        )
        for recipe in source.item.recipe_components.select_related('component').all()
    ]
    CafeteriaIngredientUsage.objects.bulk_create(rows)


def _pending_cafeteria_staff_orders(user, warning_request=None):
    if not (is_cafeteria_specialist(user) or user.is_superuser):
        return []
    try:
        # Only the order snapshot and lines are needed by the floating card.
        # Avoid joining image-heavy branch records on the live polling path.
        return list(
            CafeteriaStaffOrder.objects.filter(status__in=[
                CafeteriaStaffOrder.STATUS_PENDING,
                CafeteriaStaffOrder.STATUS_PREPARING,
                CafeteriaStaffOrder.STATUS_READY,
            ]).prefetch_related('items')[:30]
        )
    except DatabaseError:
        logger.exception(
            'Could not load pending cafeteria staff orders for user_id=%s.',
            user.pk,
        )
        if warning_request is not None:
            messages.warning(
                warning_request,
                'تعذر تحميل الأوردرات الجديدة مؤقتًا، لكن شاشة البيع ما زالت متاحة.',
            )
        return []


@login_required
def cafe_staff_orders_live(request):
    if not (is_cafeteria_specialist(request.user) or request.user.is_superuser):
        return JsonResponse({'error': 'forbidden'}, status=403)
    orders = _pending_cafeteria_staff_orders(request.user)
    response = render(request, 'academies/partials/cafe_incoming_orders.html', {
        'pending_staff_orders': orders,
    })
    response['Cache-Control'] = 'no-store'
    return response


@login_required
def cafe_sale_list(request):
    form = CafeteriaSaleForm(request.POST or None)
    if request.method == 'POST':
        raw_order = request.POST.get('order_items', '').strip()
        checkout_action = request.POST.get('checkout_action', 'sale').strip()
        is_staff_order = request.POST.get('is_staff_order') in ('1', 'true', 'on')
        if raw_order:
            order_token = request.POST.get('order_token', '').strip()
            processed_tokens = request.session.get('processed_cafeteria_order_tokens', [])
            if order_token and order_token in processed_tokens:
                messages.info(request, 'تم تسجيل هذا الأوردر بالفعل، ولم تتم إضافته مرة أخرى.')
                return redirect('cafe_sale_list')
            try:
                order_items = json.loads(raw_order)
            except json.JSONDecodeError:
                order_items = []
            sale_date = request.POST.get('sale_date') or date.today().isoformat()
            notes = request.POST.get('notes', '').strip()
            if not order_items:
                messages.error(request, 'أضف صنف واحد على الأقل قبل Checkout.')
                return redirect('cafe_sale_list')
            prepared_rows = []
            try:
                for row in order_items:
                    item = (
                        CafeteriaItem.objects.filter(pk=row.get('item_id'), is_active=True)
                        .filter(Q(category__show_in_sales=True) | Q(category__isnull=True))
                        .exclude(category__name__iexact='الخامات')
                        .first()
                    )
                    if not item:
                        raise ValueError('Hidden cafeteria item')
                    quantity = max(1, int(row.get('quantity') or 1))
                    unit_price = item.sale_price_for(is_staff_order and checkout_action != 'hospitality')
                    addon = None
                    addon_quantity = 0
                    addon_unit_price = 0
                    addon_id = row.get('addon_id')
                    if addon_id:
                        addon = CafeteriaAddon.objects.filter(pk=addon_id).first()
                        if not addon:
                            raise ValueError('Invalid addon')
                        addon_quantity = max(1, int(row.get('addon_quantity') or 1))
                        addon_unit_price = addon.sale_price
                    prepared_rows.append((
                        item,
                        quantity,
                        unit_price,
                        addon,
                        addon_quantity,
                        addon_unit_price,
                    ))
            except (TypeError, ValueError):
                messages.error(request, 'بيانات الأوردر غير صحيحة.')
                return redirect('cafe_sale_list')
            requested_by_item = {}
            for item, quantity, unit_price, addon, addon_quantity, addon_unit_price in prepared_rows:
                requirements = _cafeteria_requirements(item, quantity)
                if item.item_type == CafeteriaItem.TYPE_MIXED and not requirements:
                    messages.error(request, f'الصنف {item.name} لا توجد له وصفة مكونات.')
                    return redirect('cafe_sale_list')
                for component_id, required in requirements.items():
                    requested_by_item[component_id] = requested_by_item.get(component_id, 0) + required
            for component_id, required in requested_by_item.items():
                component = get_object_or_404(CafeteriaItem, pk=component_id)
                if required > component.stock_quantity:
                    messages.error(request, f'المخزون غير كاف للمكوّن {component.name}. المتاح: {component.stock_quantity} {component.unit_label}.')
                    return redirect('cafe_sale_list')
            board_member = None
            employee_name = ''
            if checkout_action == 'hospitality':
                board_member = Shareholder.objects.filter(pk=request.POST.get('hospitality_board_member')).first()
                employee_name = request.POST.get('hospitality_employee_name', '').strip()
                if not board_member:
                    messages.error(request, 'اختر عضو مجلس الإدارة الخاص بحركة الضيافة.')
                    return redirect('cafe_sale_list')
                if not employee_name:
                    messages.error(request, 'اكتب اسم الموظف الذي استلم الضيافة.')
                    return redirect('cafe_sale_list')

            with transaction.atomic():
                if checkout_action == 'hospitality':
                    hospitality = CafeteriaHospitality.objects.create(
                        board_member=board_member,
                        employee_name=employee_name,
                        hospitality_date=sale_date,
                        created_by=request.user,
                    )
                    for item, quantity, unit_price, addon, addon_quantity, addon_unit_price in prepared_rows:
                        hospitality_item = CafeteriaHospitalityItem.objects.create(
                            hospitality=hospitality,
                            item=item,
                            item_code=item.code,
                            item_name=item.name,
                            quantity=quantity,
                            unit_price=unit_price,
                            addon_name=addon.name if addon else '',
                            addon_quantity=addon_quantity,
                            addon_unit_price=addon_unit_price,
                        )
                        _sync_cafeteria_ingredient_usage(hospitality_item)
                else:
                    for item, quantity, unit_price, addon, addon_quantity, addon_unit_price in prepared_rows:
                        sale = CafeteriaSale.objects.create(
                            item=item,
                            sale_date=sale_date,
                            quantity=quantity,
                            unit_price=unit_price,
                            is_staff_sale=is_staff_order,
                            addon=addon,
                            addon_name=addon.name if addon else '',
                            addon_quantity=addon_quantity,
                            addon_unit_price=addon_unit_price,
                            notes=notes,
                        )
                        _sync_cafeteria_ingredient_usage(sale)
            created_count = len(prepared_rows)
            if order_token:
                request.session['processed_cafeteria_order_tokens'] = (processed_tokens + [order_token])[-30:]
            if checkout_action == 'hospitality':
                messages.success(request, f'تم تسجيل الضيافة وخصم {created_count} صنف من المخزون بنجاح.')
                return redirect('cafe_sale_list')
            messages.success(request, f'تم Checkout للأوردر وحفظ {created_count} صنف بنجاح.')
            return redirect('cafe_sale_list')
        if form.is_valid():
            sale = form.save(commit=False)
            sale.unit_price = sale.item.sale_price_for(sale.is_staff_sale)
            sale.save()
            _sync_cafeteria_ingredient_usage(sale)
            messages.success(request, 'تم تسجيل البيع بنجاح.')
            return redirect('cafe_sale_list')

    today = date.today()
    try:
        history_date = date.fromisoformat(request.GET.get('history_date', ''))
    except (TypeError, ValueError):
        history_date = today
    sales = (
        CafeteriaSale.objects.select_related('item', 'item__category', 'addon')
        .defer('item__image_data', 'item__category__image_data')
        .filter(sale_date=history_date)
        .order_by('-created_at', '-id')
    )
    today_sales = CafeteriaSale.objects.filter(sale_date=today).select_related('item')
    today_total = sum(sale.total_amount for sale in today_sales)
    today_profit = sum(sale.estimated_profit for sale in today_sales)
    category_id = request.GET.get('category', '').strip()
    visible_categories = (
        CafeteriaCategory.objects.filter(show_in_sales=True)
        .defer('image_data')
        .exclude(name__iexact='الخامات')
        .order_by('code', 'name')
    )
    categories = list(visible_categories)
    category_card_images = {
        100: 'academies/images/cafe-cold-drinks.webp',
        200: 'academies/images/cafe-hot-drinks.webp',
        300: 'academies/images/cafe-cold-drinks.webp',
        400: 'academies/images/cafe-snacks-icecream.webp',
        500: 'academies/images/cafe-food.webp',
        600: 'academies/images/cafe-hot-drinks.webp',
    }
    sales_category_cards = [
        {
            'category': category,
            'image': category_card_images.get(
                category.code,
                'academies/images/cafe-food.webp',
            ),
        }
        for category in categories
    ]
    visible_category_ids = {str(category.pk) for category in categories}
    if category_id not in visible_category_ids:
        category_id = ''
    item_queryset = (
        CafeteriaItem.objects.filter(is_active=True).select_related('category')
        .defer('image_data', 'category__image_data')
        .prefetch_related('recipe_components__component')
        .filter(Q(category__show_in_sales=True) | Q(category__isnull=True))
        .exclude(category__name__iexact='الخامات')
        .order_by('category__code', 'code', 'name')
    )
    low_stock_items = [item for item in item_queryset if item.is_low_stock]
    items = []
    for item in item_queryset:
        recipe_components = []
        if item.item_type == CafeteriaItem.TYPE_MIXED:
            for recipe in item.recipe_components.all():
                component = recipe.component
                recipe_components.append({
                    'item_id': component.pk,
                    'name': component.name,
                    'required_quantity': recipe.quantity,
                    'stock_quantity': component.stock_quantity,
                    'unit_label': component.unit_label,
                })
        items.append({
            'id': item.id,
            'code': item.code,
            'name': item.name,
            'category_id': item.category_id,
            'category_name': item.category.name if item.category_id else 'بدون فئة',
            'sale_price': item.sale_price,
            'staff_sale_price': item.staff_sale_price,
            'stock_quantity': item.stock_quantity,
            'item_type': item.item_type,
            'unit_label': item.unit_label,
            'recipe_components': recipe_components,
        })
    pending_staff_orders = _pending_cafeteria_staff_orders(request.user, request)
    return render(request, 'academies/cafe_sale_list.html', {
        'form': form,
        'sales': sales,
        'history_date': history_date,
        'items': items,
        'categories': categories,
        'sales_category_cards': sales_category_cards,
        'selected_category': category_id,
        'today_total': today_total,
        'today_profit': today_profit,
        'today_count': today_sales.count(),
        'low_stock_items': low_stock_items,
        'board_members': Shareholder.objects.all().order_by('name'),
        'addons': list(CafeteriaAddon.objects.all().order_by('name').values('id', 'name', 'sale_price')),
        'order_token': uuid.uuid4().hex,
        'pending_staff_orders': pending_staff_orders,
    })


@login_required
def cafe_order_invoice(request):
    if request.method != 'POST':
        messages.info(request, 'أضف الأصناف إلى الأوردر ثم اضغط على طباعة فاتورة.')
        return redirect('cafe_sale_list')

    active_branch, all_branches = selected_branch(request)
    allowed_items = (
        CafeteriaItem.objects.filter(is_active=True)
        .filter(Q(category__show_in_sales=True) | Q(category__isnull=True))
        .exclude(category__name__iexact='الخامات')
        .select_related('category')
    )
    if not all_branches:
        allowed_items = allowed_items.filter(branch=active_branch)

    try:
        raw_rows = json.loads(request.POST.get('order_items') or '[]')
    except json.JSONDecodeError:
        raw_rows = []

    invoice_rows = []
    invoice_total = 0
    for raw_row in raw_rows:
        try:
            item = allowed_items.get(pk=int(raw_row.get('item_id') or 0))
            quantity = max(1, int(raw_row.get('quantity') or 1))
            unit_price = max(0, int(raw_row.get('unit_price') or 0))
            addon_quantity = max(0, int(raw_row.get('addon_quantity') or 0))
            addon_price = max(0, int(raw_row.get('addon_unit_price') or 0))
        except (CafeteriaItem.DoesNotExist, TypeError, ValueError, AttributeError):
            continue

        item_total = (
            (quantity * unit_price) // 1000
            if item.item_type == CafeteriaItem.TYPE_WEIGHT
            else quantity * unit_price
        )
        line_total = item_total + (addon_quantity * addon_price)
        invoice_rows.append({
            'serial': len(invoice_rows) + 1,
            'name': item.name,
            'addon_name': str(raw_row.get('addon_name') or '').strip(),
            'unit_price': unit_price,
            'quantity': quantity,
            'unit_label': item.unit_label,
            'total': line_total,
        })
        invoice_total += line_total

    if not invoice_rows:
        messages.error(request, 'أضف صنفًا واحدًا على الأقل إلى الأوردر قبل طباعة الفاتورة.')
        return redirect('cafe_sale_list')

    invoice_time = timezone.localtime()
    return render(request, 'academies/cafe_order_invoice.html', {
        'invoice_rows': invoice_rows,
        'invoice_total': invoice_total,
        'invoice_date': invoice_time.date(),
        'invoice_number': f'INV-{invoice_time:%Y%m%d%H%M%S}',
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
    })


@login_required
def cafe_hospitality_list(request):
    active_branch, all_branches = selected_branch(request)
    if request.method == 'POST':
        try:
            member_id = int(request.POST.get('board_member') or 0)
            amount = int(request.POST.get('amount') or 0)
            payment_date = date.fromisoformat(request.POST.get('payment_date') or date.today().isoformat())
        except (TypeError, ValueError):
            messages.error(request, 'بيانات توريد مبلغ الضيافة غير صحيحة.')
            return redirect('cafe_hospitality_list')

        if amount <= 0:
            messages.error(request, 'اكتب مبلغًا ماليًا أكبر من صفر.')
            return redirect('cafe_hospitality_list')

        with transaction.atomic():
            board_member = get_object_or_404(Shareholder.objects.select_for_update(), pk=member_id)
            movement_items = CafeteriaHospitalityItem.objects.select_related('item')
            if not all_branches:
                movement_items = movement_items.filter(item__branch=active_branch)
            movements = list(
                CafeteriaHospitality.objects.select_for_update()
                .filter(board_member=board_member)
                .prefetch_related(Prefetch('items', queryset=movement_items))
            )
            hospitality_total = sum(movement.total_amount for movement in movements)
            payment_qs = CafeteriaHospitalityPayment.objects.select_for_update().filter(
                board_member=board_member,
            )
            if not all_branches:
                payment_qs = payment_qs.filter(sale__item__branch=active_branch)
            supplied_total = payment_qs.aggregate(total=Sum('amount'))['total'] or 0
            outstanding = max(0, hospitality_total - supplied_total)
            if not outstanding:
                messages.error(request, 'لا يوجد مبلغ ضيافة مستحق على هذا الشخص.')
                return redirect('cafe_hospitality_list')
            if amount > outstanding:
                messages.error(request, f'المبلغ المورد أكبر من الرصيد المستحق وقدره {outstanding}.')
                return redirect('cafe_hospitality_list')

            source_line = next(
                (line for movement in movements for line in movement.items.all()),
                None,
            )
            if source_line is None:
                messages.error(request, 'لا توجد أصناف ضيافة مسجلة لهذا الشخص.')
                return redirect('cafe_hospitality_list')

            sale = CafeteriaSale.objects.create(
                item=source_line.item,
                sale_date=payment_date,
                quantity=0,
                unit_price=0,
                hospitality_payment_amount=amount,
                notes=f'توريد مبلغ ضيافة - {board_member.name}',
            )
            CafeteriaHospitalityPayment.objects.create(
                board_member=board_member,
                payment_date=payment_date,
                amount=amount,
                sale=sale,
                created_by=request.user,
            )
        messages.success(request, 'تم توريد مبلغ الضيافة وإضافته إلى مبيعات يوم التوريد دون تغيير المخزون.')
        return redirect('cafe_hospitality_list')

    movement_items = CafeteriaHospitalityItem.objects.select_related('item')
    if not all_branches:
        movement_items = movement_items.filter(item__branch=active_branch)
    movements = (
        CafeteriaHospitality.objects.select_related('board_member')
        .prefetch_related(Prefetch('items', queryset=movement_items))
        .order_by('board_member__name', '-hospitality_date', '-id')
    )
    groups = {}
    for movement in movements:
        movement_lines = list(movement.items.all())
        if not movement_lines:
            continue
        group = groups.setdefault(movement.board_member_id, {
            'board_member': movement.board_member,
            'rows': [],
            'hospitality_total': 0,
            'supplied_total': 0,
            'outstanding': 0,
        })
        for line in movement_lines:
            group['rows'].append({'movement': movement, 'line': line})
            group['hospitality_total'] += line.total_amount

    payment_qs = CafeteriaHospitalityPayment.objects.all()
    if not all_branches:
        payment_qs = payment_qs.filter(sale__item__branch=active_branch)
    payment_totals = {
        row['board_member']: row['total'] or 0
        for row in payment_qs.values('board_member').annotate(total=Sum('amount'))
    }
    for member_id, group in groups.items():
        group['supplied_total'] = payment_totals.get(member_id, 0)
        group['outstanding'] = max(0, group['hospitality_total'] - group['supplied_total'])

    return render(request, 'academies/cafe_hospitality_list.html', {
        'hospitality_groups': list(groups.values()),
        'today_value': date.today().isoformat(),
    })


@login_required
def cafe_sale_create(request):
    form = CafeteriaSaleForm(request.POST or None)
    if form.is_valid():
        sale = form.save(commit=False)
        sale.unit_price = sale.item.sale_price_for(sale.is_staff_sale)
        sale.save()
        _sync_cafeteria_ingredient_usage(sale)
        messages.success(request, 'تم حفظ حركة البيع بنجاح.')
        return redirect('cafe_sale_list')
    return render(request, 'academies/cafe_sale_form.html', {'form': form, 'title': 'إضافة حركة بيع كافيتريا', 'back_url': 'cafe_sale_list', 'items': list(CafeteriaItem.objects.filter(is_active=True).values('id', 'sale_price'))})

@login_required
def cafe_sale_update(request, pk):
    sale_obj = get_object_or_404(CafeteriaSale, pk=pk)
    form = CafeteriaSaleForm(request.POST or None, instance=sale_obj)
    if form.is_valid():
        sale = form.save(commit=False)
        sale.unit_price = sale.item.sale_price_for(sale.is_staff_sale)
        sale.save()
        _sync_cafeteria_ingredient_usage(sale)
        messages.success(request, 'تم تعديل حركة البيع بنجاح.')
        return redirect('cafe_sale_list')
    return render(request, 'academies/cafe_sale_form.html', {'form': form, 'title': 'تعديل حركة بيع كافيتريا', 'back_url': 'cafe_sale_list', 'items': list(CafeteriaItem.objects.filter(Q(is_active=True) | Q(pk=sale_obj.item_id)).values('id', 'sale_price'))})

@login_required
def cafe_sale_delete(request, pk):
    sale = CafeteriaSale.objects.filter(pk=pk).first()
    if sale is None:
        messages.info(request, 'حركة البيع غير موجودة أو تم حذفها بالفعل.')
        return redirect('cafe_sale_list')
    return _generic_delete(request, sale, 'حذف حركة بيع كافيتريا', 'cafe_sale_list')



def _calculate_fixed_income_with_operation_changes(academy, year, month):
    # توزيع الاشتراك الثابت على عدد ساعات التشغيل في الشهر حتى يتم خصم أي ساعة/يوم ملغي من الدخل.
    if academy.subscription_type != 'fixed':
        return academy.monthly_subscription
    monthly_rent = academy.fixed_rent_for_month(year, month)
    from calendar import monthrange
    total_planned = 0
    active_planned = 0
    for day_number in range(1, monthrange(year, month)[1] + 1):
        current = date(year, month, day_number)
        if not (academy.contract_start_date <= current <= academy.contract_end_date):
            continue
        # احسب الجدول الأصلي بدون إلغاءات.
        total_planned += len([o for o in _academy_occurrences_for_date(current, include_cancelled=True) if o['academy'].id == academy.id])
        active_planned += len([o for o in _academy_occurrences_for_date(current) if o['academy'].id == academy.id])
    if total_planned <= 0:
        return monthly_rent
    return int(monthly_rent * active_planned / total_planned)


def _calculate_variable_income_with_operation_changes(academy, year, month):
    # حساب الاشتراك المتغير مع استبعاد الأيام الملغاة وحجوزات الأكاديمية المحذوفة في شاشة التشغيل.
    if academy.subscription_type != 'variable':
        return academy.fixed_rent_for_month(year, month) if academy.subscription_type == 'fixed' else academy.monthly_subscription
    from calendar import monthrange
    rent_value = int(academy.variable_rent_value or 0)
    total_units = 0
    for day_number in range(1, monthrange(year, month)[1] + 1):
        current = date(year, month, day_number)
        if not (academy.contract_start_date <= current <= academy.contract_end_date):
            continue
        if OperationDayCancellation.objects.filter(cancel_date=current).filter(
            Q(branch=academy.branch) | Q(branch__isnull=True)
        ).exists():
            continue
        occs = [o for o in _academy_occurrences_for_date(current) if o['academy'].id == academy.id]
        if academy.variable_rent_type == 'hour':
            total_units += len(occs)
        elif academy.variable_rent_type == 'day' and occs:
            total_units += 1
    return int(rent_value * total_units)


def _facility_rent_for_place(place, rent_type, fallback_value):
    place_norm = _norm(place)
    facility = next((item for item in Facility.objects.all() if _norm(item.name) == place_norm), None)
    if not facility:
        return int(fallback_value or 0)
    if rent_type == 'hour':
        return int(facility.hourly_rent or fallback_value or 0)
    if rent_type == 'day':
        return int(facility.daily_rent or fallback_value or 0)
    return int(fallback_value or 0)


def _variable_rent_context(year, month, academy_ids=None):
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    override_qs = AcademyOperationOverride.objects.filter(booking_date__range=(start, end))
    if academy_ids is not None:
        override_qs = override_qs.filter(academy_id__in=academy_ids)
    overrides = {
        (
            item.academy_id,
            item.booking_date,
            _norm(item.original_place),
            item.original_slot_index,
        ): item
        for item in override_qs
    }
    facilities = {
        _norm(item.name): {
            'hour': int(item.hourly_rent or 0),
            'day': int(item.daily_rent or 0),
        }
        for item in Facility.objects.defer('image_data')
    }
    return {
        'cancelled_dates': set(
            OperationDayCancellation.objects.filter(
                cancel_date__range=(start, end)
            ).values_list('branch_id', 'cancel_date')
        ),
        'overrides': overrides,
        'facilities': facilities,
    }


def _academy_variable_occurrences_for_date(academy, selected_date, context):
    occurrences = []
    detailed_occurrences = _academy_schedule_occurrences_for_date(academy, selected_date)
    if detailed_occurrences:
        source_occurrences = detailed_occurrences
    elif academy.training_schedule_for_date(selected_date):
        source_occurrences = []
    else:
        selected_day_ar = WEEKDAY_AR[selected_date.weekday()]
        source_occurrences = []
        if _contains_value(academy.training_days, selected_day_ar):
            for place in split_values(academy.operation_place):
                for slot in split_values(academy.training_hours):
                    slot_index = _slot_label_to_index(slot)
                    if slot_index is not None:
                        source_occurrences.append({
                            'place': place,
                            'slot_index': slot_index,
                            'original_place': place,
                            'original_slot_index': slot_index,
                            'hourly_rent': 0,
                        })
        extra_days = academy.extra_training_days or academy.training_days
        if academy.has_extra_hours and _contains_value(extra_days, selected_day_ar):
            for place in split_values(academy.extra_training_place):
                for slot in split_values(academy.extra_training_hours):
                    slot_index = _slot_label_to_index(slot)
                    if slot_index is not None:
                        source_occurrences.append({
                            'place': place,
                            'slot_index': slot_index,
                            'original_place': place,
                            'original_slot_index': slot_index,
                            'hourly_rent': 0,
                        })

    for occurrence in source_occurrences:
        override = context['overrides'].get((
            academy.id,
            selected_date,
            _norm(occurrence['original_place']),
            occurrence['original_slot_index'],
        ))
        if override and override.is_deleted:
            continue
        occurrences.append({
            'place': override.new_place if override and override.new_place else occurrence['place'],
            'slot_index': (
                override.new_slot_index
                if override and override.new_slot_index is not None
                else occurrence['slot_index']
            ),
            'hourly_rent': int(occurrence.get('hourly_rent') or 0),
        })
    return occurrences


def _calculate_variable_income_by_facility(academy, year, month, context=None):
    if academy.subscription_type != 'variable':
        return academy.fixed_rent_for_month(year, month) if academy.subscription_type == 'fixed' else int(academy.monthly_subscription or 0)
    if context is None:
        context = _variable_rent_context(year, month, [academy.id])
    fallback_value = int(academy.variable_rent_value or 0)
    total = Decimal(0)
    for day_number in range(1, monthrange(year, month)[1] + 1):
        current = date(year, month, day_number)
        if not (academy.contract_start_date <= current <= academy.contract_end_date):
            continue
        if (
            (academy.branch_id, current) in context['cancelled_dates']
            or (None, current) in context['cancelled_dates']
        ):
            continue
        occs = _academy_variable_occurrences_for_date(academy, current, context)
        if academy.variable_rent_type == 'hour':
            for occ in occs:
                facility = context['facilities'].get(_norm(occ['place']), {})
                hourly_rate = (
                    int(occ.get('hourly_rent') or 0)
                    or int(facility.get('hour') or 0)
                    or fallback_value
                )
                total += Decimal(hourly_rate) / Decimal(2)
        elif academy.variable_rent_type == 'day' and occs:
            for place in sorted({_norm(occ['place']): occ['place'] for occ in occs}.values()):
                facility = context['facilities'].get(_norm(place), {})
                total += int(facility.get('day') or 0) or fallback_value
    return int(total)


def _monthly_academy_operation_counts(year, month, academies):
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    academy_ids = [academy.id for academy in academies]
    cancelled_dates = set(
        OperationDayCancellation.objects.filter(
            cancel_date__range=(start, end)
        ).values_list('branch_id', 'cancel_date')
    )
    deleted_overrides = {
        (item.academy_id, item.booking_date, _norm(item.original_place), item.original_slot_index)
        for item in AcademyOperationOverride.objects.filter(
            academy_id__in=academy_ids,
            booking_date__range=(start, end),
            is_deleted=True,
        )
    }
    total_counts = {}
    active_counts = {}
    active_days = {}
    for day_number in range(1, monthrange(year, month)[1] + 1):
        current = date(year, month, day_number)
        day_ar = WEEKDAY_AR[current.weekday()]
        for academy in academies:
            is_cancelled = (academy.branch_id, current) in cancelled_dates or (None, current) in cancelled_dates
            if not (academy.contract_start_date <= current <= academy.contract_end_date):
                continue
            day_active_count = 0
            detailed_occurrences = _academy_schedule_occurrences_for_date(academy, current)
            if detailed_occurrences:
                for occ in detailed_occurrences:
                    total_counts[academy.id] = total_counts.get(academy.id, 0) + 1
                    deleted_key = (academy.id, current, _norm(occ['original_place']), occ['original_slot_index'])
                    if not is_cancelled and deleted_key not in deleted_overrides:
                        active_counts[academy.id] = active_counts.get(academy.id, 0) + 1
                        day_active_count += 1
                if day_active_count:
                    active_days[academy.id] = active_days.get(academy.id, 0) + 1
                continue
            if academy.training_schedule_for_date(current):
                continue
            occurrence_sources = []
            if _contains_value(academy.training_days, day_ar):
                occurrence_sources.append((academy.operation_place, academy.training_hours))
            extra_days = academy.extra_training_days or academy.training_days
            if academy.has_extra_hours and _contains_value(extra_days, day_ar):
                occurrence_sources.append((academy.extra_training_place, academy.extra_training_hours))
            for places_text, hours_text in occurrence_sources:
                for place in split_values(places_text):
                    for slot in split_values(hours_text):
                        slot_index = _slot_label_to_index(slot)
                        if slot_index is None:
                            continue
                        total_counts[academy.id] = total_counts.get(academy.id, 0) + 1
                        deleted_key = (academy.id, current, _norm(place), slot_index)
                        if not is_cancelled and deleted_key not in deleted_overrides:
                            active_counts[academy.id] = active_counts.get(academy.id, 0) + 1
                            day_active_count += 1
            if day_active_count:
                active_days[academy.id] = active_days.get(academy.id, 0) + 1
    return total_counts, active_counts, active_days


def _academy_month_income_from_counts(
    academy,
    total_counts,
    active_counts,
    active_days,
    year=None,
    month=None,
    variable_rent_context=None,
):
    academy_id = academy.id
    if academy.subscription_type == 'revenue_share':
        saved_subscriptions = AcademyPlayerMonthlySubscription.objects.filter(
            player__academy=academy,
            player__role=AcademyMember.ROLE_PLAYER,
            month=date(year, month, 1),
        ) if year and month else AcademyPlayerMonthlySubscription.objects.none()
        if saved_subscriptions.exists():
            players_total = saved_subscriptions.aggregate(total=Sum('expected_amount'))['total'] or 0
        else:
            # Keep older months working until their per-player subscriptions are saved.
            players_total = academy.members.filter(
                role=AcademyMember.ROLE_PLAYER,
                is_active=True,
            ).aggregate(total=Sum('monthly_subscription'))['total'] or 0
        return int(players_total * (academy.eess_share_percentage or 0) / 100)
    if academy.subscription_type == 'fixed':
        return academy.fixed_rent_for_month(year, month) if year and month else int(academy.monthly_subscription or 0)
    if year and month:
        return _calculate_variable_income_by_facility(
            academy,
            year,
            month,
            context=variable_rent_context,
        )
    rent_value = int(academy.variable_rent_value or 0)
    if academy.variable_rent_type == 'hour':
        return rent_value * active_counts.get(academy_id, 0)
    if academy.variable_rent_type == 'day':
        return rent_value * active_days.get(academy_id, 0)
    return 0


BALL_FIELD_NAMES = ['ملعب كرة القدم #1', 'ملعب كرة القدم #2', 'ملعب الباسكت']


def _is_ball_field_academy(academy):
    places = [academy.operation_place]
    if academy.has_extra_hours:
        places.append(academy.extra_training_place)
    return any(_contains_value(place_text, field_name) for place_text in places for field_name in BALL_FIELD_NAMES)


def _academy_rent_rows(year, month, start, end, branch=None):
    # Report rows never display stored media.  Deferring these BinaryFields is
    # important on the small Render worker: select_related() would otherwise
    # repeat the branch images for every academy and can exhaust its memory.
    queryset = Academy.objects.select_related('branch').defer(
        'logo_data', 'website_image_data', 'manager_photo_data',
        'branch__logo_data', 'branch__image_data',
    ).filter(
            contract_start_date__lte=end,
            contract_end_date__gte=start,
        )
    if branch is not None:
        queryset = queryset.filter(branch=branch)
    academies = list(queryset)
    total_counts, active_counts, active_days = _monthly_academy_operation_counts(year, month, academies)
    variable_rent_context = _variable_rent_context(
        year,
        month,
        [academy.id for academy in academies],
    )
    month_start = date(year, month, 1)
    rows = []
    for academy in academies:
        expected = _academy_month_income_from_counts(
            academy,
            total_counts,
            active_counts,
            active_days,
            year,
            month,
            variable_rent_context=variable_rent_context,
        )
        payment, _ = AcademyMonthlyRentPayment.objects.get_or_create(
            academy=academy,
            month=month_start,
            defaults={'expected_amount': expected},
        )
        update_fields = []
        if payment.expected_amount != expected:
            payment.expected_amount = expected
            update_fields.append('expected_amount')
        # Once finance records payment/supply movements, those entries become the
        # authoritative source for the monthly totals. Do not overwrite them
        # with a player-subscription rollup that can still contain an older zero.
        has_financial_entries = payment.entries.exists()
        if has_financial_entries:
            _sync_rent_payment(payment)
        elif academy.subscription_type == 'revenue_share':
            player_subscriptions = AcademyPlayerMonthlySubscription.objects.filter(
                player__academy=academy,
                player__role=AcademyMember.ROLE_PLAYER,
                month=month_start,
            )
            if player_subscriptions.exists():
                player_totals = player_subscriptions.aggregate(
                    paid=Sum('paid_amount'), supplied=Sum('supplied_amount'),
                )
                player_paid_total = player_totals['paid'] or 0
                player_supplied_total = player_totals['supplied'] or 0
                company_paid = int(player_paid_total * (academy.eess_share_percentage or 0) / 100)
                company_supplied = int(player_supplied_total)
                if payment.paid_amount != company_paid:
                    payment.paid_amount = company_paid
                    update_fields.append('paid_amount')
                if player_subscriptions.filter(supply_is_recorded=True).exists() and payment.supplied_amount != company_supplied:
                    payment.supplied_amount = company_supplied
                    update_fields.append('supplied_amount')
        if update_fields:
            payment.save(update_fields=[*update_fields, 'updated_at'])
        rows.append({
            'academy': academy,
            'payment': payment,
            'expected': int(expected or 0),
            'paid': int(payment.paid_amount or 0),
            'remaining': payment.remaining_amount,
            'supplied': int(payment.supplied_amount or 0),
            'unsupplied': payment.unsupplied_amount,
            'is_paid': payment.is_paid,
            'is_supplied': payment.is_supplied,
            'is_ball_field_academy': _is_ball_field_academy(academy),
        })
    rows.sort(key=lambda row: (row['academy'].branch.display_name if row['academy'].branch_id else '', row['academy'].name))
    return rows


def _posted_amount(request, name):
    raw_value = (request.POST.get(name) or '0').strip()
    try:
        return max(0, int(raw_value or 0))
    except (TypeError, ValueError):
        raise ValueError('أدخل قيمة مالية صحيحة.')


def _posted_date(request, name):
    raw_value = (request.POST.get(name) or '').strip()
    if not raw_value:
        return None
    try:
        return date.fromisoformat(raw_value)
    except ValueError:
        raise ValueError('أدخل تاريخًا صحيحًا.')


def _sync_rent_payment(payment):
    totals = payment.entries.aggregate(paid=Sum('paid_amount'), supplied=Sum('supplied_amount'))
    latest_payment = payment.entries.exclude(payment_date=None).order_by('-payment_date', '-id').first()
    latest_supply = payment.entries.exclude(supplied_date=None).order_by('-supplied_date', '-id').first()
    latest_note = payment.entries.exclude(notes='').order_by('-updated_at', '-id').first()
    values = {
        'paid_amount': totals['paid'] or 0,
        'supplied_amount': totals['supplied'] or 0,
        'payment_date': latest_payment.payment_date if latest_payment else None,
        'supplied_date': latest_supply.supplied_date if latest_supply else None,
        'notes': latest_note.notes if latest_note else '',
    }
    changed_fields = []
    for field_name, value in values.items():
        if getattr(payment, field_name) != value:
            setattr(payment, field_name, value)
            changed_fields.append(field_name)
    if changed_fields:
        payment.save(update_fields=[*changed_fields, 'updated_at'])


def _sync_deposit_plan(plan):
    installments = list(plan.installments.order_by('payment_date', 'id'))
    # Move the old sequence out of the way first so reordering dates never
    # collides with the unique (plan, installment_number) constraint.
    for offset, installment in enumerate(installments, start=1):
        installment.installment_number = 30000 + offset
        installment.save(update_fields=['installment_number', 'updated_at'])
    for number, installment in enumerate(installments, start=1):
        changes = []
        if installment.installment_number != number:
            installment.installment_number = number
            changes.append('installment_number')
        source_date = installment.payment_date or installment.due_month or plan.first_due_month
        expected_month = date(source_date.year, source_date.month, 1)
        if installment.due_month != expected_month:
            installment.due_month = expected_month
            changes.append('due_month')
        if installment.due_amount != installment.paid_amount:
            installment.due_amount = installment.paid_amount
            changes.append('due_amount')
        if changes:
            installment.save(update_fields=changes + ['updated_at'])
    count = len(installments)
    first = installments[0] if installments else None
    plan.installments_count = max(1, count)
    if first:
        source_date = first.payment_date or first.due_month
        plan.first_due_month = date(source_date.year, source_date.month, 1)
    plan.save(update_fields=['installments_count', 'first_due_month', 'updated_at'])


def _add_months(month_date, offset):
    month_index = (month_date.year * 12 + month_date.month - 1) + offset
    return date(month_index // 12, month_index % 12 + 1, 1)


def _academy_deposit_rows(rent_rows, month_start):
    academies = [row['academy'] for row in rent_rows]
    plans = {
        plan.academy_id: plan
        for plan in AcademyDepositPlan.objects.filter(
            academy_id__in=[academy.id for academy in academies]
        ).prefetch_related('installments')
    }
    rows = []
    for academy in academies:
        plan = plans.get(academy.id)
        if not plan and not academy.security_deposit:
            continue
        installments = list(plan.installments.all()) if plan else []
        total = int(plan.total_amount if plan else academy.security_deposit or 0)
        paid = sum(int(item.paid_amount or 0) for item in installments)
        supplied = sum(int(item.supplied_amount or 0) for item in installments)
        remaining = max(0, total - paid)
        unsupplied = max(0, paid - supplied)
        due_this_month = sum(
            int(item.due_amount or 0) for item in installments
            if item.due_month.year == month_start.year and item.due_month.month == month_start.month
        )
        overdue = sum(
            item.remaining_amount for item in installments if item.due_month < month_start
        )
        if not plan:
            status_label, status_class = 'لم يتم إعداد الخطة', 'secondary'
        elif paid >= total and supplied >= paid and total > 0:
            status_label, status_class = 'مسدد ومورد بالكامل', 'success'
        elif paid >= total and unsupplied > 0:
            status_label, status_class = 'مسدد وغير مورد بالكامل', 'info'
        elif overdue > 0:
            status_label, status_class = 'يوجد قسط متأخر', 'danger'
        elif paid > 0:
            status_label, status_class = 'مسدد جزئيًا', 'warning'
        elif plan.first_due_month > month_start:
            status_label, status_class = 'لم يحن موعد السداد', 'secondary'
        else:
            status_label, status_class = 'غير مسدد', 'danger'
        rows.append({
            'academy': academy,
            'plan': plan,
            'total': total,
            'installments_count': len(installments),
            'due_this_month': due_this_month,
            'paid': paid,
            'remaining': remaining,
            'supplied': supplied,
            'unsupplied': unsupplied,
            'overdue': overdue,
            'status_label': status_label,
            'status_class': status_class,
        })
    rows.sort(key=lambda row: (row['academy'].branch.display_name if row['academy'].branch_id else '', row['academy'].name))
    return rows


def _bonus_for_employee(employee, bonus_daily_income_total, cafe_sales_total):
    job = JobTitle.objects.filter(name=employee.job_title).first()
    if not job:
        return 0
    total_bonus = 0
    for tier in job.bonus_tiers.all():
        source_total = bonus_daily_income_total if tier.source_type == BonusTier.SOURCE_DAILY_BOOKING else cafe_sales_total
        if source_total >= tier.from_amount and (not tier.to_amount or source_total <= tier.to_amount):
            total_bonus += int(tier.bonus_amount or 0)
    return total_bonus


def _income_statement_totals(academy_income, daily_booking_income, cafeteria_income, monthly_expenses, daily_expenses, cafeteria_stock_purchases, cafeteria_operating_expenses):
    """Return the canonical totals used by the monthly income report."""
    gross_income = int(academy_income or 0) + int(daily_booking_income or 0) + int(cafeteria_income or 0)
    total_expenses = int(monthly_expenses or 0) + int(daily_expenses or 0) + int(cafeteria_stock_purchases or 0) + int(cafeteria_operating_expenses or 0)
    return {'gross_income': gross_income, 'total_expenses': total_expenses, 'net_profit': gross_income - total_expenses}


def _month_financial_summary(year, month, start, end, branch=None):
    rent_rows = _academy_rent_rows(year, month, start, end, branch)
    academy_income = sum(row['supplied'] for row in rent_rows)
    checkout_qs = DailyBookingCheckout.objects.filter(income_date__range=(start, end))
    sale_qs = CafeteriaSale.objects.filter(sale_date__range=(start, end)).select_related('item')
    purchase_qs = CafeteriaPurchase.objects.filter(purchase_date__range=(start, end)).select_related('item')
    cafe_operating_expense_qs = CafeteriaOperatingExpense.objects.filter(expense_date__range=(start, end))
    monthly_qs = MonthlyExpense.objects.filter(expense_month__range=(start, end))
    daily_qs = DailyExpense.objects.filter(expense_date__range=(start, end))
    operating_qs = OperatingExpense.objects.filter(expense_date__range=(start, end))
    # The payroll screen and its totals contain only employees who have an
    # actual base salary.  Zero-salary employee records remain available in
    # the employees module, but do not create empty payroll rows.
    employee_qs = Employee.objects.filter(salary__gt=0).filter(
        Q(termination_date__isnull=True) | Q(termination_date__gte=start)
    )
    if branch is not None:
        checkout_qs = checkout_qs.filter(booking__branch=branch)
        sale_qs = sale_qs.filter(item__branch=branch)
        purchase_qs = purchase_qs.filter(item__branch=branch)
        cafe_operating_expense_qs = cafe_operating_expense_qs.filter(branch=branch)
        monthly_qs = monthly_qs.filter(branch=branch)
        daily_qs = daily_qs.filter(branch=branch)
        operating_qs = operating_qs.filter(branch=branch)
        employee_qs = employee_qs.filter(branch=branch)
    daily_booking_income = checkout_qs.aggregate(total=Sum('total_amount'))['total'] or 0
    ball_field_academy_income = sum(
        row['paid'] for row in rent_rows if row['is_ball_field_academy']
    )
    daily_income_total = int(daily_booking_income or 0) + int(ball_field_academy_income or 0)
    cafe_sales_total = sum(s.total_amount for s in sale_qs)
    categorized_cafe_purchase_expenses = _cafeteria_purchase_expense_rows(
        monthly_qs.select_related('category')
    )
    categorized_cafe_purchase_total = sum(
        int(expense.amount or 0) for expense in categorized_cafe_purchase_expenses
    )
    cafe_stock_purchase_total = (
        sum(p.total_amount for p in purchase_qs) + categorized_cafe_purchase_total
    )
    cafe_operating_expenses = cafe_operating_expense_qs.aggregate(total=Sum('amount'))['total'] or 0
    cafe_purchase_total = int(cafe_stock_purchase_total or 0) + int(cafe_operating_expenses or 0)
    monthly_expenses = monthly_qs.aggregate(total=Sum('amount'))['total'] or 0
    monthly_general_expenses = int(monthly_expenses or 0) - categorized_cafe_purchase_total
    daily_expenses = daily_qs.aggregate(total=Sum('amount'))['total'] or 0
    operating_expenses = operating_qs.aggregate(total=Sum('amount'))['total'] or 0
    payroll_rows = []
    payroll_total = 0
    adjustment_totals = {}
    for adjustment in PayrollAdjustment.objects.filter(
        employee__in=employee_qs, month=date(year, month, 1),
    ).values('employee_id', 'kind').annotate(total=Sum('amount')):
        adjustment_totals.setdefault(adjustment['employee_id'], {})[adjustment['kind']] = adjustment['total']
    payroll_advances = 0
    for employee in employee_qs.order_by('name'):
        bonus = _bonus_for_employee(employee, int(daily_income_total or 0), int(cafe_sales_total or 0))
        adjustments = adjustment_totals.get(employee.pk, {})
        reward = adjustments.get(PayrollAdjustment.REWARD, 0)
        deduction = adjustments.get(PayrollAdjustment.DEDUCTION, 0)
        advance = adjustments.get(PayrollAdjustment.ADVANCE, 0)
        gross_total = int(employee.salary or 0) + bonus
        total = gross_total + reward - deduction - advance
        payroll_total += total
        payroll_advances += advance
        payroll_rows.append({
            'employee': employee, 'salary': employee.salary, 'bonus': bonus,
            'gross_total': gross_total,
            'reward': reward, 'deduction': deduction, 'advance': advance, 'total': total,
        })
    # Academy income is already included in full here, so gross income must add
    # only daily bookings rather than the bonus daily-income total (which also
    # contains the paid football/basketball academy income).
    # An advance reduces the final amount received, not the cost of wages.
    payroll_expense_total = payroll_total + payroll_advances
    accounts_total_expenses = (
        int(monthly_general_expenses or 0) + int(daily_expenses or 0)
        + int(operating_expenses or 0) + int(cafe_purchase_total or 0)
        + payroll_expense_total
    )
    income_statement = _income_statement_totals(
        academy_income, daily_booking_income, cafe_sales_total,
        monthly_general_expenses, daily_expenses, cafe_stock_purchase_total, cafe_operating_expenses,
    )
    return {
        'rent_rows': rent_rows,
        'academy_income': academy_income,
        'daily_booking_income': daily_booking_income,
        'ball_field_academy_income': ball_field_academy_income,
        'daily_income_total': daily_income_total,
        'cafe_sales_total': cafe_sales_total,
        'cafe_purchase_total': cafe_purchase_total,
        'cafe_stock_purchase_total': cafe_stock_purchase_total,
        'categorized_cafe_purchase_total': categorized_cafe_purchase_total,
        'cafe_operating_expenses': cafe_operating_expenses,
        'monthly_expenses': monthly_expenses,
        'daily_expenses': daily_expenses,
        'operating_expenses': operating_expenses,
        'payroll_rows': payroll_rows,
        'payroll_total': payroll_total,
        'payroll_advances': payroll_advances,
        'payroll_expense_total': payroll_expense_total,
        **income_statement,
        'total_expenses': accounts_total_expenses,
        'income_statement_expenses': income_statement['total_expenses'],
    }


@login_required
def reports_home(request):
    allowed_report_types = _user_allowed_report_types(request.user)
    if not allowed_report_types:
        messages.error(request, 'ليس لديك صلاحية عرض التقارير.')
        return redirect('dashboard')
    year, month, start, end, month_value = _month_bounds(request.GET.get('month'))
    report_type = request.GET.get('report_type', 'company_income')
    report_titles = {
        'company_income': 'إجمالي دخل الشركة',
        'income': 'تقرير الدخل من الأكاديميات والحجز اليومي',
        'daily_booking_monthly': 'تقرير الدخل الشهري من الحجز اليومي',
        'academy_rent_payments': 'تقرير سداد إيجارات الأكاديميات الشهرية',
        'training_place_income': 'تقرير دخل أماكن التدريب',
        'shareholders': 'تقرير المساهمين والنسب والأرباح',
        'employees': 'تقرير الموظفين',
        'payroll': 'تقرير المرتبات الشهرية والبونص',
        'expenses': 'تقرير المصروفات',
        'cafeteria': 'تقرير الكافيتريا والأرباح والمخزون',
        'deposits': 'تقرير مبالغ التأمين للأكاديميات',
        'monthly_expenses': 'تقرير المصروفات الشهرية',
        'daily_expenses': 'تقرير المصروفات اليومية',
        'operating_expenses': 'تقرير مصروفات التشغيل',
        'cafeteria_inventory': 'تقرير مخزون الكافيتريا',
        'cafeteria_sales': 'تقرير مبيعات الكافيتريا',
        'cafeteria_purchases': 'تقرير مشتروات أصناف الكافيتريا',
    }
    if report_type not in report_titles or report_type not in allowed_report_types:
        report_type = allowed_report_types[0]

    allowed_report_options = [(key, report_titles[key]) for key in allowed_report_types if key in report_titles]

    context = {
        'month_value': month_value,
        'report_type': report_type,
        'report_title': report_titles[report_type],
        'allowed_report_options': allowed_report_options,
        'fixed_income': 0,
        'variable_income': 0,
        'revenue_share_income': 0,
        'daily_booking_income': 0,
        'daily_booking_checkout_income': 0,
        'total_academy_income': 0,
        'founding_expenses': 0,
        'monthly_expenses': 0,
        'daily_expenses': 0,
        'operating_expenses': 0,
        'salaries_total': 0,
        'cafe_purchase_total': 0,
        'cafe_sales_total': 0,
        'cafe_profit': 0,
        'net_profit': 0,
        'shareholder_rows': [],
        'employees': [],
        'low_stock_items': [],
        'academy_rows': [],
        'daily_booking_monthly_rows': [],
        'academy_rent_rows': [],
        'academy_rent_expected_total': 0,
        'academy_rent_paid_total': 0,
        'academy_rent_remaining_total': 0,
        'academy_rent_supplied_total': 0,
        'academy_rent_unsupplied_total': 0,
        'training_place_rows': [],
        'company_income_daily_total': 0,
        'company_income_daily_supplied_total': 0,
        'company_income_daily_unsupplied_total': 0,
        'company_income_expected_total': 0,
        'company_income_paid_total': 0,
        'company_income_remaining_total': 0,
        'company_income_supplied_total': 0,
        'company_income_unsupplied_total': 0,
        'company_income_total_due': 0,
        'company_income_rows': [],
        'cafe_sales': [],
        'cafe_purchases': [],
        'deposit_academies': [],
        'security_deposit_total': 0,
    }

    if report_type == 'company_income':
        rent_rows = _academy_rent_rows(year, month, start, end)
        daily_total = DailyBookingCheckout.objects.filter(income_date__range=(start, end)).aggregate(total=Sum('total_amount'))['total'] or 0
        daily_supplied_total = DailyIncomeSupply.objects.filter(supply_date__range=(start, end)).aggregate(total=Sum('amount'))['total'] or 0
        daily_unsupplied_total = max(0, int(daily_total or 0) - int(daily_supplied_total or 0))
        academy_expected_total = sum(row['expected'] for row in rent_rows)
        academy_paid_total = sum(row['paid'] for row in rent_rows)
        academy_remaining_total = sum(row['remaining'] for row in rent_rows)
        academy_supplied_total = sum(row['supplied'] for row in rent_rows)
        academy_unsupplied_total = sum(row['unsupplied'] for row in rent_rows)
        context.update({
            'company_income_rows': rent_rows,
            'company_income_daily_total': daily_total,
            'company_income_daily_supplied_total': daily_supplied_total,
            'company_income_daily_unsupplied_total': daily_unsupplied_total,
            'company_income_expected_total': academy_expected_total,
            'company_income_paid_total': academy_paid_total,
            'company_income_remaining_total': academy_remaining_total,
            'company_income_supplied_total': academy_supplied_total + int(daily_supplied_total or 0),
            'company_income_unsupplied_total': academy_unsupplied_total + daily_unsupplied_total,
            'company_income_total_due': academy_expected_total + int(daily_total or 0),
            'academy_rent_supplied_total': academy_supplied_total,
            'academy_rent_unsupplied_total': academy_unsupplied_total,
        })

    elif report_type == 'income':
        academies = list(Academy.objects.filter(contract_start_date__lte=end, contract_end_date__gte=start))
        total_counts, active_counts, active_days = _monthly_academy_operation_counts(year, month, academies)
        academy_rows = []
        for a in academies:
            if a.subscription_type == 'variable':
                value = _academy_month_income_from_counts(a, total_counts, active_counts, active_days, year, month)
                kind = 'متغير'
                sort_type = 1
            elif a.subscription_type == 'revenue_share':
                value = _academy_month_income_from_counts(a, total_counts, active_counts, active_days, year, month)
                kind = 'نسبة مشاركة'
                sort_type = 2
            else:
                value = _academy_month_income_from_counts(a, total_counts, active_counts, active_days, year, month)
                kind = 'ثابت'
                sort_type = 0
            academy_rows.append({
                'academy': a,
                'activity': a.sport_activity,
                'kind': kind,
                'value': value,
                'sort_type': sort_type,
            })
        academy_rows.sort(key=lambda row: (row['sort_type'], row['activity'] or '', row['academy'].name or ''))
        fixed_income = sum(row['value'] for row in academy_rows if row['sort_type'] == 0)
        variable_income = sum(row['value'] for row in academy_rows if row['sort_type'] == 1)
        revenue_share_income = sum(row['value'] for row in academy_rows if row['sort_type'] == 2)
        daily_booking_income = DailyBookingCheckout.objects.filter(income_date__range=(start, end)).aggregate(total=Sum('total_amount'))['total'] or 0
        context.update({
            'academy_rows': academy_rows,
            'fixed_income': fixed_income,
            'variable_income': variable_income,
            'revenue_share_income': revenue_share_income,
            'daily_booking_income': daily_booking_income,
            'total_academy_income': fixed_income + variable_income + revenue_share_income + daily_booking_income,
        })

    elif report_type == 'academy_rent_payments':
        rent_rows = _academy_rent_rows(year, month, start, end)
        context.update({
            'academy_rent_rows': rent_rows,
            'academy_rent_expected_total': sum(row['expected'] for row in rent_rows),
            'academy_rent_paid_total': sum(row['paid'] for row in rent_rows),
            'academy_rent_remaining_total': sum(row['remaining'] for row in rent_rows),
            'academy_rent_supplied_total': sum(row['supplied'] for row in rent_rows),
            'academy_rent_unsupplied_total': sum(row['unsupplied'] for row in rent_rows),
        })

    elif report_type == 'training_place_income':
        rent_rows = _academy_rent_rows(year, month, start, end)
        place_totals = {}
        for row in rent_rows:
            places = row['academy'].operation_places_list or ['غير محدد']
            share = int(row['expected'] / len(places)) if places else row['expected']
            for place in places:
                place_totals[place] = place_totals.get(place, 0) + share
        context.update({
            'training_place_rows': [
                {'place': place, 'income': income}
                for place, income in sorted(place_totals.items(), key=lambda item: item[0])
            ]
        })

    elif report_type == 'daily_booking_monthly':
        grouped = {
            row['income_date']: row
            for row in DailyBookingCheckout.objects.filter(income_date__range=(start, end))
            .values('income_date')
            .annotate(
                total=Sum('total_amount'),
                advance=Sum('advance_payment'),
                remaining=Sum('remaining_amount'),
                count=Count('id'),
            )
        }
        daily_booking_monthly_rows = []
        daily_booking_checkout_income = 0
        for day_number in range(1, monthrange(year, month)[1] + 1):
            current = date(year, month, day_number)
            row = grouped.get(current, {})
            total = row.get('total') or 0
            daily_booking_checkout_income += int(total)
            daily_booking_monthly_rows.append({
                'date': current,
                'day_name': WEEKDAY_AR[current.weekday()],
                'total': total,
                'advance': row.get('advance') or 0,
                'remaining': row.get('remaining') or 0,
                'count': row.get('count') or 0,
            })
        context.update({
            'daily_booking_monthly_rows': daily_booking_monthly_rows,
            'daily_booking_checkout_income': daily_booking_checkout_income,
        })

    elif report_type in {'expenses', 'monthly_expenses', 'daily_expenses', 'operating_expenses'}:
        daily_expense_rows = DailyExpense.objects.filter(
            expense_date__range=(start, end)
        ).select_related('created_by')
        context.update({
            'monthly_expenses': MonthlyExpense.objects.filter(expense_month__range=(start, end)).aggregate(total=Sum('amount'))['total'] or 0,
            'daily_expenses': DailyExpense.objects.filter(expense_date__range=(start, end)).aggregate(total=Sum('amount'))['total'] or 0,
            'operating_expenses': OperatingExpense.objects.filter(expense_date__range=(start, end)).aggregate(total=Sum('amount'))['total'] or 0,
            'daily_expense_rows': daily_expense_rows,
        })

    elif report_type == 'employees':
        employees = Employee.objects.all()
        context.update({
            'employees': employees,
            'salaries_total': employees.aggregate(total=Sum('salary'))['total'] or 0,
        })

    elif report_type == 'payroll':
        financial_summary = _month_financial_summary(year, month, start, end)
        context.update({
            'payroll_rows': financial_summary['payroll_rows'],
            'payroll_total': financial_summary['payroll_total'],
        })

    elif report_type == 'cafeteria':
        cafe_purchases = CafeteriaPurchase.objects.filter(purchase_date__range=(start, end))
        cafe_sales = CafeteriaSale.objects.filter(sale_date__range=(start, end)).select_related('item')
        categorized_cafe_purchase_expenses = _cafeteria_purchase_expense_rows(
            MonthlyExpense.objects.filter(
                expense_month__range=(start, end)
            ).select_related('category')
        )
        cafe_stock_purchase_total = (
            sum(p.total_amount for p in cafe_purchases)
            + sum(int(expense.amount or 0) for expense in categorized_cafe_purchase_expenses)
        )
        cafe_operating_expenses = CafeteriaOperatingExpense.objects.filter(
            expense_date__range=(start, end)
        ).aggregate(total=Sum('amount'))['total'] or 0
        cafe_purchase_total = int(cafe_stock_purchase_total or 0) + int(cafe_operating_expenses or 0)
        cafe_sales_total = sum(s.total_amount for s in cafe_sales)
        context.update({
            'cafe_purchases': cafe_purchases,
            'cafe_sales': cafe_sales,
            'cafe_purchase_total': cafe_purchase_total,
            'cafe_stock_purchase_total': cafe_stock_purchase_total,
            'cafe_operating_expenses': cafe_operating_expenses,
            'cafe_sales_total': cafe_sales_total,
            'cafe_profit': cafe_sales_total - cafe_purchase_total,
            'low_stock_items': [item for item in CafeteriaItem.objects.filter(is_active=True) if item.is_low_stock],
        })

    elif report_type in {'cafeteria_inventory', 'cafeteria_sales', 'cafeteria_purchases'}:
        context.update({
            'cafe_purchases': CafeteriaPurchase.objects.filter(purchase_date__range=(start, end)),
            'cafe_sales': CafeteriaSale.objects.filter(sale_date__range=(start, end)).select_related('item'),
            'low_stock_items': [item for item in CafeteriaItem.objects.filter(is_active=True) if item.is_low_stock],
        })

    elif report_type == 'deposits':
        deposit_academies = Academy.objects.all().order_by('sport_activity', 'name')
        context.update({
            'deposit_academies': deposit_academies,
            'security_deposit_total': sum(a.security_deposit for a in deposit_academies),
        })

    elif report_type == 'shareholders':
        summary = _month_financial_summary(year, month, start, end)
        net_profit = summary['net_profit']
        context.update({
            'net_profit': net_profit,
            'shareholder_rows': [
                {'shareholder': sh, 'profit_share': int(net_profit * sh.share_percentage / 100)}
                for sh in Shareholder.objects.all()
            ],
        })
    return render(request, 'academies/reports.html', context)


def _voucher_access_or_redirect(request):
    profile = _ensure_user_profile(request.user)
    if (
        request.user.is_superuser or request.user.is_staff or
        profile.can_accounts
    ):
        return None
    messages.error(request, 'ليس لديك صلاحية الحسابات لإدارة أوامر الصرف والتوريد.')
    return redirect('dashboard')


def _voucher_signature_titles():
    titles = set(JobTitle.objects.values_list('name', flat=True))
    titles.update(Employee.objects.exclude(job_title='').values_list('job_title', flat=True))
    return sorted(title for title in titles if title)


def _sports_manager_signature(request):
    """Usernames are registered job titles, not inferred from personal names."""
    title = request.user.username.strip()
    if _norm(title) not in {_norm('المدير الرياضي'), _norm('مدير رياضي')}:
        return None
    name = request.user.get_full_name().strip()
    if not name:
        names = list(Employee.objects.filter(job_title=title).values_list('name', flat=True).distinct())
        name = names[0] if len(names) == 1 else ''
    return title, name


def _request_signature_context(request, titles):
    fixed = _sports_manager_signature(request)
    if fixed:
        title, name = fixed
        return {
            'signature_titles': [title], 'signature_title': title, 'signature_name': name,
            'employee_names_by_title': {title: [name] if name else []},
        }
    requested = request.GET.get('signature_title', '').strip()
    title = requested if requested in titles else (
        'مدير التشغيل' if 'مدير التشغيل' in titles else (titles[0] if titles else 'التوقيع')
    )
    names_by_title = _voucher_aligned_employee_names_by_title()
    names = names_by_title.get(title, [])
    return {
        'signature_titles': titles, 'signature_title': title,
        'signature_name': names[0] if names else '',
        'employee_names_by_title': names_by_title,
    }


def _voucher_employee_names_by_title():
    names_by_title = {}
    for employee in Employee.objects.exclude(job_title='').order_by('name'):
        names_by_title.setdefault(employee.job_title, []).append(employee.name)
    return names_by_title


def _aligned_signature_name(job_title, employee_name):
    """Stretch the second name with Arabic tatweel to align with the job title."""
    job_title = (job_title or '').strip()
    employee_name = (employee_name or '').strip()
    missing = max(len(job_title) - len(employee_name), 0)
    if not employee_name or not missing:
        return employee_name
    parts = employee_name.split()
    target_index = 1 if len(parts) > 1 else 0
    target = parts[target_index]
    insert_at = max(1, len(target) // 2)
    parts[target_index] = target[:insert_at] + ('ـ' * missing) + target[insert_at:]
    return ' '.join(parts)


def _voucher_aligned_employee_names_by_title():
    return {
        title: [_aligned_signature_name(title, name) for name in names]
        for title, names in _voucher_employee_names_by_title().items()
    }


def _financial_voucher_signatories(branch=None):
    """Return the two fixed signatories shown on every financial voucher."""
    roles = [
        ('sports_manager', 'مدير النشاط الرياضي', {
            _norm('مدير النشاط الرياضي'), _norm('المدير الرياضي'), _norm('مدير رياضي'),
        }),
        ('operations_manager', 'مدير التشغيل', {_norm('مدير التشغيل')}),
    ]
    employees = list(Employee.objects.exclude(job_title='').order_by('name'))
    result = {}
    for key, label, aliases in roles:
        employee = None
        if branch:
            employee = next((
                item for item in employees
                if item.branch_id == branch.pk and _norm(item.job_title) in aliases
            ), None)
        employee = employee or next(
            (item for item in employees if _norm(item.job_title) in aliases), None,
        )
        result[key] = {'title': label, 'name': employee.name if employee else ''}
    return result


@login_required
def financial_voucher_list(request):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    selected_type = request.GET.get('type', '').strip()
    vouchers = FinancialVoucher.objects.select_related('created_by', 'expense_category')
    active_branch, all_branches = selected_branch(request)
    if not all_branches:
        vouchers = vouchers.filter(branch=active_branch)
    if selected_type in dict(FinancialVoucher.TYPE_CHOICES):
        vouchers = vouchers.filter(voucher_type=selected_type)

    period_mode = request.GET.get('period_mode', 'all').strip()
    if period_mode not in {'all', 'month', 'range'}:
        period_mode = 'all'
    filter_month = request.GET.get('filter_month', '').strip()
    date_from_value = request.GET.get('date_from', '').strip()
    date_to_value = request.GET.get('date_to', '').strip()
    period_label = 'كل الفترات'
    if period_mode == 'month':
        try:
            filter_month_start = date.fromisoformat(f'{filter_month}-01')
        except (TypeError, ValueError):
            filter_month_start = date.today().replace(day=1)
            filter_month = filter_month_start.strftime('%Y-%m')
        filter_month_end = date(
            filter_month_start.year,
            filter_month_start.month,
            monthrange(filter_month_start.year, filter_month_start.month)[1],
        )
        vouchers = vouchers.filter(voucher_date__range=(filter_month_start, filter_month_end))
        period_label = f'عن شهر {filter_month}'
    elif period_mode == 'range':
        try:
            date_from = date.fromisoformat(date_from_value) if date_from_value else None
        except ValueError:
            date_from = None
            date_from_value = ''
        try:
            date_to = date.fromisoformat(date_to_value) if date_to_value else None
        except ValueError:
            date_to = None
            date_to_value = ''
        if date_from and date_to and date_from > date_to:
            date_from, date_to = date_to, date_from
            date_from_value, date_to_value = date_from.isoformat(), date_to.isoformat()
        if date_from:
            vouchers = vouchers.filter(voucher_date__gte=date_from)
        if date_to:
            vouchers = vouchers.filter(voucher_date__lte=date_to)
        if date_from and date_to:
            period_label = f'من {date_from:%d/%m/%Y} إلى {date_to:%d/%m/%Y}'
        elif date_from:
            period_label = f'من {date_from:%d/%m/%Y}'
        elif date_to:
            period_label = f'حتى {date_to:%d/%m/%Y}'
    voucher_total = vouchers.aggregate(total=Sum('amount'))['total'] or 0
    signature_titles = _voucher_signature_titles()
    requested_signature = request.GET.get('signature_title', '').strip()
    signature_title = requested_signature if requested_signature in signature_titles else (
        'مدير التشغيل' if 'مدير التشغيل' in signature_titles
        else (signature_titles[0] if signature_titles else 'التوقيع')
    )
    employee_names_by_title = _voucher_aligned_employee_names_by_title()
    signature_names = employee_names_by_title.get(signature_title, [])
    return render(request, 'academies/financial_voucher_list.html', {
        'vouchers': vouchers,
        'voucher_total': voucher_total,
        'selected_type': selected_type,
        'period_mode': period_mode,
        'filter_month': filter_month,
        'date_from': date_from_value,
        'date_to': date_to_value,
        'period_label': period_label,
        'signature_titles': signature_titles,
        'signature_title': signature_title,
        'signature_name': signature_names[0] if signature_names else '',
        'employee_names_by_title': employee_names_by_title,
        **_request_signature_context(request, signature_titles),
        'print_date': date.today(),
    })


@login_required
def financial_voucher_create(request, voucher_type):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    type_labels = dict(FinancialVoucher.TYPE_CHOICES)
    if voucher_type not in type_labels:
        messages.error(request, 'نوع الأمر المالي غير صحيح.')
        return redirect('financial_voucher_list')
    active_branch, all_branches = selected_branch(request)
    voucher_branch = None if all_branches else active_branch
    signatories = _financial_voucher_signatories(voucher_branch)
    form = FinancialVoucherForm(
        request.POST or None, initial={'voucher_date': date.today()},
        fixed_signature=(
            signatories['sports_manager']['title'],
            signatories['sports_manager']['name'],
        ),
        voucher_type=voucher_type,
    )
    if form.is_valid():
        voucher = form.save(commit=False)
        voucher.voucher_type = voucher_type
        voucher.created_by = request.user
        if not all_branches:
            voucher.branch = active_branch
        elif (
            voucher_type == FinancialVoucher.TYPE_SUPPLY
            and FinancialVoucher.SOURCE_CAFETERIA in set(form.cleaned_data.get('income_sources') or [])
        ):
            cafeteria_branch_ids = list(
                CafeteriaItem.objects.exclude(branch__isnull=True)
                .values_list('branch_id', flat=True).distinct()[:2]
            )
            if len(cafeteria_branch_ids) == 1:
                voucher.branch_id = cafeteria_branch_ids[0]
        voucher.save()
        form.save_expense_allocations(voucher)
        form.save_academy_allocations(voucher)
        form.save_income_allocations(voucher)
        destination = reverse('financial_voucher_detail', kwargs={'pk': voucher.pk})
        submit_action = request.POST.get('submit_action', 'save')
        if submit_action in {'print', 'pdf'}:
            destination += f'?auto_print=1&pdf={1 if submit_action == "pdf" else 0}'
        return redirect(destination)
    return render(request, 'academies/financial_voucher_form.html', {
        'form': form,
        'voucher_type': voucher_type,
        'title': type_labels[voucher_type],
        'voucher_signatories': signatories,
    })


@login_required
def financial_voucher_update(request, pk):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    voucher = get_object_or_404(FinancialVoucher, pk=pk)
    signatories = _financial_voucher_signatories(voucher.branch)
    form = FinancialVoucherForm(
        request.POST or None,
        instance=voucher,
        voucher_type=voucher.voucher_type,
        fixed_signature=(
            signatories['sports_manager']['title'],
            signatories['sports_manager']['name'],
        ),
    )
    if form.is_valid():
        voucher = form.save()
        form.save_expense_allocations(voucher)
        form.save_academy_allocations(voucher)
        form.save_income_allocations(voucher)
        destination = reverse('financial_voucher_detail', kwargs={'pk': voucher.pk})
        submit_action = request.POST.get('submit_action', 'save')
        if submit_action in {'print', 'pdf'}:
            destination += f'?auto_print=1&pdf={1 if submit_action == "pdf" else 0}'
        return redirect(destination)
    return render(request, 'academies/financial_voucher_form.html', {
        'form': form,
        'voucher_type': voucher.voucher_type,
        'title': f'تعديل {voucher.get_voucher_type_display()}',
        'voucher': voucher,
        'voucher_signatories': signatories,
    })


@login_required
def financial_voucher_delete(request, pk):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    if request.method != 'POST':
        return redirect('financial_voucher_list')
    voucher = get_object_or_404(FinancialVoucher, pk=pk)
    voucher_type = voucher.voucher_type
    voucher_number = voucher.voucher_number
    voucher.delete()
    messages.success(request, f'تم حذف الأمر المالي {voucher_number} بنجاح.')
    return redirect(f"{reverse('financial_voucher_list')}?type={voucher_type}")


@login_required
def financial_voucher_detail(request, pk):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    voucher = get_object_or_404(
        FinancialVoucher.objects.select_related('created_by', 'expense_category').prefetch_related(
            'academy_allocations__academy', 'income_allocations', 'expense_allocations__category'
        ),
        pk=pk,
    )
    return render(request, 'academies/financial_voucher_detail.html', {
        'voucher': voucher,
        'voucher_signatories': _financial_voucher_signatories(voucher.branch),
        'print_date': date.today(),
        'auto_print': request.GET.get('auto_print') == '1',
        'print_as_pdf': request.GET.get('pdf') == '1',
    })


@login_required
def reports_home_v2(request):
    """Focused reports hub containing only the reports used by management."""
    allowed_report_types = _user_allowed_report_types(request.user)
    if not allowed_report_types:
        messages.error(request, 'ليس لديك صلاحية عرض التقارير.')
        return redirect('dashboard')

    active_branch, all_branches = selected_branch(request)
    year, month, month_start, month_end, month_value = _month_bounds(request.GET.get('month'))
    range_mode = request.GET.get('range_mode', 'month')
    start, end = month_start, month_end
    if range_mode == 'custom':
        try:
            custom_start = date.fromisoformat(request.GET.get('date_from', ''))
            custom_end = date.fromisoformat(request.GET.get('date_to', ''))
            if custom_start <= custom_end:
                start, end = custom_start, custom_end
            else:
                range_mode = 'month'
        except (TypeError, ValueError):
            range_mode = 'month'
    period_label = (
        f'من {start.strftime("%d/%m/%Y")} إلى {end.strftime("%d/%m/%Y")}'
        if range_mode == 'custom' else f'عن شهر {month_value}'
    )
    requested_type = request.GET.get('report_type', '').strip()
    requested_section = request.GET.get('section', '').strip()
    legacy_aliases = {
        'shareholders': ('academies', 'summary'),
        'board_members': ('academies', 'summary'),
        'income': ('monthly_income', 'summary'),
        'company_income': ('monthly_income', 'summary'),
        'academy_rent_payments': ('monthly_income', 'summary'),
        'daily_booking_monthly': ('monthly_income', 'summary'),
        'monthly_expenses': ('expenses', 'monthly'),
        'daily_expenses': ('expenses', 'daily'),
        'operating_expenses': ('expenses', 'summary'),
        'cafeteria_inventory': ('cafeteria', 'inventory'),
        'cafeteria_sales': ('cafeteria', 'statistics'),
        'cafeteria_purchases': ('cafeteria', 'inventory'),
    }
    if requested_type in legacy_aliases:
        requested_type, alias_section = legacy_aliases[requested_type]
        requested_section = requested_section or alias_section
    report_type = requested_type if requested_type in allowed_report_types else allowed_report_types[0]

    report_titles = dict(REPORT_TYPE_OPTIONS)
    section_choices = {
        'academies': {'summary', 'staff', 'player'},
        'monthly_income': {'summary', 'expected', 'paid', 'supplied'},
        'expenses': {'summary', 'monthly', 'daily'},
        'cafeteria': {'summary', 'inventory', 'statistics', 'hospitality'},
    }
    if report_type == 'academies' and requested_section in {'coach', 'admin'}:
        requested_section = 'staff'
    section = requested_section if requested_section in section_choices.get(report_type, {'summary'}) else 'summary'
    signature_titles = list(
        Employee.objects.exclude(job_title='')
        .values_list('job_title', flat=True)
        .distinct()
        .order_by('job_title')
    )
    requested_signature = request.GET.get('signature_title', '').strip()
    signature_title = requested_signature if requested_signature in signature_titles else (
        'مدير التشغيل' if 'مدير التشغيل' in signature_titles
        else (signature_titles[0] if signature_titles else 'التوقيع')
    )
    context = {
        'month_value': month_value,
        'range_mode': range_mode,
        'date_from': start.isoformat(),
        'date_to': end.isoformat(),
        'period_label': period_label,
        'report_type': report_type,
        'report_title': report_titles[report_type],
        'allowed_report_options': [(key, report_titles[key]) for key in allowed_report_types],
        'signature_titles': signature_titles,
        'signature_title': signature_title,
        **_request_signature_context(request, signature_titles),
        'section': section,
        'print_date': date.today(),
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
        'employees': [],
        'academy_choices': [],
        'selected_academy': None,
        'selected_academy_row': None,
        'academy_members': [],
        'income_rows': [],
        'monthly_expense_rows': [],
        'daily_expense_rows': [],
        'expense_report_rows': [],
        'expense_category_choices': [],
        'selected_expense_category': '',
        'cafeteria_rows': [],
        'cafeteria_statistics': [],
        'cafeteria_hospitality_groups': [],
        'cafeteria_hospitality_total': 0,
        'security_rows': [],
        'special_source': 'academies',
        'special_source_options': [
            ('academies', 'الأكاديميات الرياضية'),
            ('daily_booking', 'الحجز اليومي'),
            ('cafeteria', 'الكافيتريا'),
        ],
        'special_academy_choices': [],
        'special_selected_academy': None,
        'special_academy_rows': [],
        'special_academy_total': 0,
        'special_daily_rows': [],
        'special_daily_total': 0,
        'special_cafeteria_income_rows': [],
        'special_cafeteria_income_total': 0,
        'special_cafeteria_expense_rows': [],
        'special_cafeteria_expense_total': 0,
    }
    employee_qs = Employee.objects.all()
    booking_checkout_qs = DailyBookingCheckout.objects.all()
    monthly_expense_qs = MonthlyExpense.objects.all()
    daily_expense_qs = DailyExpense.objects.all()
    cafeteria_item_qs = CafeteriaItem.objects.defer('image_data')
    cafeteria_operating_expense_qs = CafeteriaOperatingExpense.objects.all()
    if not all_branches:
        employee_qs = employee_qs.filter(branch=active_branch)
        booking_checkout_qs = booking_checkout_qs.filter(booking__branch=active_branch)
        monthly_expense_qs = monthly_expense_qs.filter(branch=active_branch)
        daily_expense_qs = daily_expense_qs.filter(branch=active_branch)
        cafeteria_item_qs = cafeteria_item_qs.filter(branch=active_branch)
        cafeteria_operating_expense_qs = cafeteria_operating_expense_qs.filter(branch=active_branch)

    if report_type == 'employees':
        context['employees'] = employee_qs

    elif report_type == 'special_report':
        special_source = request.GET.get('special_source', 'academies')
        if special_source not in {'academies', 'daily_booking', 'cafeteria'}:
            special_source = 'academies'
        context['special_source'] = special_source
        context['print_report_title'] = f'التقرير الخاص - {dict(context["special_source_options"])[special_source]}'

        academy_choices = Academy.objects.select_related('branch').defer(
            'logo_data', 'website_image_data', 'manager_photo_data',
            'branch__logo_data', 'branch__image_data',
        ).order_by('name')
        if not all_branches:
            academy_choices = academy_choices.filter(branch=active_branch)
        context['special_academy_choices'] = academy_choices
        try:
            selected_academy_id = int(request.GET.get('special_academy', '') or 0)
        except (TypeError, ValueError):
            selected_academy_id = 0
        selected_academy = academy_choices.filter(pk=selected_academy_id).first() if selected_academy_id else None
        context['special_selected_academy'] = selected_academy

        if special_source == 'academies':
            academy_scope = academy_choices.filter(pk=selected_academy.pk) if selected_academy else academy_choices
            entry_rows = list(
                AcademyRentPaymentEntry.objects.filter(
                    payment__academy__in=academy_scope,
                    payment_date__range=(start, end),
                ).select_related('payment', 'payment__academy').order_by('-payment_date', '-id')
            )
            legacy_rows = list(
                AcademyMonthlyRentPayment.objects.filter(
                    academy__in=academy_scope,
                    payment_date__range=(start, end),
                    entries__isnull=True,
                    paid_amount__gt=0,
                ).select_related('academy').order_by('-payment_date', '-month')
            )
            academy_rows = [
                {
                    'academy': row.payment.academy,
                    'date': row.payment_date,
                    'month': row.payment.month,
                    'amount': row.paid_amount,
                    'supplied': row.supplied_amount,
                    'notes': row.notes,
                }
                for row in entry_rows
            ] + [
                {
                    'academy': row.academy,
                    'date': row.payment_date,
                    'month': row.month,
                    'amount': row.paid_amount,
                    'supplied': row.supplied_amount,
                    'notes': row.notes,
                }
                for row in legacy_rows
            ]
            academy_rows.sort(key=lambda row: row['date'], reverse=True)
            context['special_academy_rows'] = academy_rows
            context['special_academy_total'] = sum(int(row['amount'] or 0) for row in academy_rows)

        elif special_source == 'daily_booking':
            daily_rows = list(
                booking_checkout_qs.filter(income_date__range=(start, end))
                .values('income_date')
                .annotate(daily_income=Sum('total_amount'))
                .order_by('-income_date')
            )
            context['special_daily_rows'] = daily_rows
            context['special_daily_total'] = sum(int(row['daily_income'] or 0) for row in daily_rows)

        elif special_source == 'cafeteria':
            cafeteria_sales = list(
                CafeteriaSale.objects.filter(
                    sale_date__range=(start, end), item__in=cafeteria_item_qs,
                ).select_related('item', 'item__category').only(
                    'sale_date', 'quantity', 'unit_price', 'addon_quantity', 'addon_unit_price',
                    'item__name', 'item__item_type', 'item__category__name',
                ).order_by('-sale_date', '-id')
            )
            cafeteria_purchases = list(
                CafeteriaPurchase.objects.filter(
                    purchase_date__range=(start, end), item__in=cafeteria_item_qs,
                ).select_related('item', 'item__category').only(
                    'purchase_date', 'quantity', 'unit_price', 'notes',
                    'item__name', 'item__item_type', 'item__category__name',
                ).order_by('-purchase_date', '-id')
            )
            cafeteria_operating = list(
                cafeteria_operating_expense_qs.filter(expense_date__range=(start, end))
                .select_related('created_by').order_by('-expense_date', '-id')
            )
            categorized_purchases = list(_cafeteria_purchase_expense_rows(
                monthly_expense_qs.filter(expense_month__range=(start, end)).select_related('category')
            ))
            expense_rows = [
                {
                    'date': row.purchase_date,
                    'kind': 'شراء أصناف',
                    'title': row.item.name,
                    'amount': row.total_amount,
                    'notes': row.notes,
                }
                for row in cafeteria_purchases
            ] + [
                {
                    'date': row.expense_date,
                    'kind': 'مصروف تشغيل',
                    'title': row.title,
                    'amount': row.amount,
                    'notes': '',
                }
                for row in cafeteria_operating
            ] + [
                {
                    'date': row.expense_month,
                    'kind': 'مشتروات مسجلة بالمصروفات',
                    'title': row.category.name if row.category_id else row.title,
                    'amount': row.amount,
                    'notes': row.notes,
                }
                for row in categorized_purchases
            ]
            expense_rows.sort(key=lambda row: row['date'], reverse=True)
            context['special_cafeteria_income_rows'] = cafeteria_sales
            context['special_cafeteria_income_total'] = sum(row.total_amount for row in cafeteria_sales)
            context['special_cafeteria_expense_rows'] = expense_rows
            context['special_cafeteria_expense_total'] = sum(int(row['amount'] or 0) for row in expense_rows)

    elif report_type == 'academies':
        subscription_labels = {
            'fixed': 'قيمة ثابتة',
            'variable': 'قيمة متغيرة',
            'revenue_share': 'نسبة مشاركة',
        }
        academy_choices = Academy.objects.select_related('branch').defer(
            'logo_data', 'website_image_data', 'manager_photo_data',
            'branch__logo_data', 'branch__image_data',
        )
        if not all_branches:
            academy_choices = academy_choices.filter(branch=active_branch)
        context['academy_choices'] = academy_choices
        try:
            selected_academy_id = int(request.GET.get('academy_id', '') or 0)
        except (TypeError, ValueError):
            selected_academy_id = 0
        selected_academy = academy_choices.filter(pk=selected_academy_id).first() if selected_academy_id else None
        if selected_academy:
            context['selected_academy'] = selected_academy
            context['selected_academy_row'] = {
                'academy': selected_academy,
                'subscription_label': subscription_labels.get(selected_academy.subscription_type, selected_academy.subscription_type),
            }
            if section == 'staff':
                context['academy_members'] = selected_academy.members.filter(
                    role__in=[AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN]
                ).order_by('role', 'name')
            elif section == 'player':
                context['academy_members'] = selected_academy.members.filter(role=section).order_by('name')

    elif report_type == 'statistical_analysis':
        analysis_metric_options = [
            ('financial_overview', 'الدخل والمصروفات والربح'),
            ('total_income', 'إجمالي الدخل'),
            ('net_profit', 'إجمالي الربح'),
            ('academies', 'الأكاديميات الرياضية'),
            ('daily_booking', 'الحجز اليومي'),
            ('cafeteria', 'الكافيتريا'),
            ('daily_income_averages', 'متوسطات الدخل اليومي'),
        ]
        valid_metrics = {value for value, _ in analysis_metric_options}
        analysis_metric = request.GET.get('analysis_metric', 'financial_overview')
        if analysis_metric not in valid_metrics:
            analysis_metric = 'total_income'
        training_year = _selected_training_year(request)
        analysis_start, analysis_end = _training_year_bounds(training_year)
        today = timezone.localdate()
        default_analysis_month = today.replace(day=1)
        if not analysis_start <= default_analysis_month <= analysis_end:
            default_analysis_month = analysis_start
        try:
            analysis_month_start = date.fromisoformat(
                f"{request.GET.get('analysis_month', default_analysis_month.strftime('%Y-%m'))}-01"
            )
        except ValueError:
            analysis_month_start = default_analysis_month
        if not analysis_start <= analysis_month_start <= analysis_end:
            analysis_month_start = default_analysis_month
        analysis_month_end = date(
            analysis_month_start.year,
            analysis_month_start.month,
            monthrange(analysis_month_start.year, analysis_month_start.month)[1],
        )
        analysis_month_label = (
            f'{ARABIC_MONTH_NAMES[analysis_month_start.month]} {analysis_month_start.year}'
        )
        month_starts = []
        cursor = analysis_start
        for _ in range(12):
            month_starts.append(cursor)
            cursor = date(
                cursor.year + (1 if cursor.month == 12 else 0),
                1 if cursor.month == 12 else cursor.month + 1,
                1,
            )
        month_indexes = {(month.year, month.month): index for index, month in enumerate(month_starts)}
        series = {
            'academies': [0] * 12,
            'daily_booking': [0] * 12,
            'cafeteria_income': [0] * 12,
            'cafeteria_expenses': [0] * 12,
            'general_expenses': [0] * 12,
        }
        for index, month_start in enumerate(month_starts):
            month_end = date(
                month_start.year, month_start.month,
                monthrange(month_start.year, month_start.month)[1],
            )
            rent_rows = _academy_rent_rows(
                month_start.year, month_start.month, month_start, month_end,
                None if all_branches else active_branch,
            )
            series['academies'][index] = sum(int(row['supplied'] or 0) for row in rent_rows)
        for row in booking_checkout_qs.filter(
            income_date__range=(analysis_start, analysis_end)
        ).values('income_date', 'total_amount'):
            index = month_indexes.get((row['income_date'].year, row['income_date'].month))
            if index is not None:
                series['daily_booking'][index] += int(row['total_amount'] or 0)
        for sale in CafeteriaSale.objects.filter(
            sale_date__range=(analysis_start, analysis_end), item__in=cafeteria_item_qs
        ).select_related('item').defer('item__image_data'):
            index = month_indexes.get((sale.sale_date.year, sale.sale_date.month))
            if index is not None:
                series['cafeteria_income'][index] += int(sale.total_amount or 0)
        for purchase in CafeteriaPurchase.objects.filter(
            purchase_date__range=(analysis_start, analysis_end), item__in=cafeteria_item_qs
        ).select_related('item').defer('item__image_data'):
            index = month_indexes.get((purchase.purchase_date.year, purchase.purchase_date.month))
            if index is not None:
                series['cafeteria_expenses'][index] += int(purchase.total_amount or 0)
        for expense in cafeteria_operating_expense_qs.filter(
            expense_date__range=(analysis_start, analysis_end)
        ):
            index = month_indexes.get((expense.expense_date.year, expense.expense_date.month))
            if index is not None:
                series['cafeteria_expenses'][index] += int(expense.amount or 0)
        for expense in monthly_expense_qs.filter(
            expense_month__range=(analysis_start, analysis_end)
        ).select_related('category'):
            index = month_indexes.get((expense.expense_month.year, expense.expense_month.month))
            if index is not None:
                category_name = expense.category.name if expense.category_id else expense.title
                target = (
                    'cafeteria_expenses'
                    if _is_cafeteria_purchase_expense_category(category_name)
                    else 'general_expenses'
                )
                series[target][index] += int(expense.amount or 0)
        for expense in daily_expense_qs.filter(expense_date__range=(analysis_start, analysis_end)):
            index = month_indexes.get((expense.expense_date.year, expense.expense_date.month))
            if index is not None:
                series['general_expenses'][index] += int(expense.amount or 0)
        series['total_income'] = [
            series['academies'][index] + series['daily_booking'][index] + series['cafeteria_income'][index]
            for index in range(12)
        ]
        series['total_expenses'] = [
            series['general_expenses'][index] + series['cafeteria_expenses'][index]
            for index in range(12)
        ]
        series['net_profit'] = [
            series['total_income'][index] - series['total_expenses'][index]
            for index in range(12)
        ]
        series['cafeteria_profit'] = [
            series['cafeteria_income'][index] - series['cafeteria_expenses'][index]
            for index in range(12)
        ]
        chart_catalog = {
            'financial_overview': [
                {
                    'key': 'financial_income', 'title': 'إجمالي الدخل في كل شهر',
                    'values': series['total_income'], 'color': '#1d4ed8',
                    'background': 'rgba(37,99,235,.68)', 'wide': True,
                },
                {
                    'key': 'financial_expenses', 'title': 'إجمالي المصروفات في كل شهر',
                    'values': series['total_expenses'], 'color': '#b91c1c',
                    'background': 'rgba(239,68,68,.68)', 'wide': True,
                },
                {
                    'key': 'financial_profit', 'title': 'صافي الربح في كل شهر',
                    'values': series['net_profit'], 'color': '#15803d',
                    'background': 'rgba(34,197,94,.68)', 'wide': True,
                },
            ],
            'total_income': [{
                'key': 'total_income', 'title': 'إجمالي الدخل في كل شهر',
                'values': series['total_income'], 'color': '#1d4ed8', 'background': 'rgba(37,99,235,.68)',
            }],
            'net_profit': [{
                'key': 'net_profit', 'title': 'صافي الربح في كل شهر',
                'values': series['net_profit'], 'color': '#15803d', 'background': 'rgba(34,197,94,.68)',
            }],
            'academies': [{
                'key': 'academies', 'title': 'إجمالي دخل الأكاديميات الرياضية في كل شهر',
                'values': series['academies'], 'color': '#6d28d9', 'background': 'rgba(124,58,237,.68)',
            }],
            'daily_booking': [{
                'key': 'daily_booking', 'title': 'إجمالي دخل الحجز اليومي في كل شهر',
                'values': series['daily_booking'], 'color': '#b45309', 'background': 'rgba(245,158,11,.72)',
            }],
            'cafeteria': [
                {
                    'key': 'cafeteria_income', 'title': 'دخل الكافيتريا في كل شهر',
                    'values': series['cafeteria_income'], 'color': '#0369a1', 'background': 'rgba(14,165,233,.7)',
                },
                {
                    'key': 'cafeteria_expenses', 'title': 'مصروفات الكافيتريا في كل شهر',
                    'values': series['cafeteria_expenses'], 'color': '#b91c1c', 'background': 'rgba(239,68,68,.68)',
                },
                {
                    'key': 'cafeteria_profit', 'title': 'ربح الكافيتريا في كل شهر',
                    'values': series['cafeteria_profit'], 'color': '#047857', 'background': 'rgba(16,185,129,.7)',
                },
            ],
        }
        analysis_charts = chart_catalog.get(analysis_metric, [])
        daily_average_rows = []
        cafeteria_daily_average = 0
        booking_daily_average = 0
        daily_average_has_values = False
        if analysis_metric == 'daily_income_averages':
            effective_month_end = min(analysis_month_end, today)
            eligible_dates = []
            if effective_month_end >= analysis_month_start:
                eligible_dates = [
                    analysis_month_start + timedelta(days=offset)
                    for offset in range((effective_month_end - analysis_month_start).days + 1)
                ]
            cafeteria_by_date = {day: 0 for day in eligible_dates}
            booking_by_date = {day: 0 for day in eligible_dates}
            cafeteria_sales = CafeteriaSale.objects.none()
            if eligible_dates:
                cafeteria_sales = CafeteriaSale.objects.filter(
                    sale_date__range=(analysis_month_start, effective_month_end),
                    item__in=cafeteria_item_qs,
                ).select_related('item').defer('item__image_data')
            for sale in cafeteria_sales:
                cafeteria_by_date[sale.sale_date] += int(sale.total_amount or 0)
            if eligible_dates:
                for row in booking_checkout_qs.filter(
                    income_date__range=(analysis_month_start, effective_month_end)
                ).values('income_date').annotate(total=Sum('total_amount')):
                    booking_by_date[row['income_date']] += int(row['total'] or 0)
            eligible_day_count = len(eligible_dates)
            if eligible_day_count:
                cafeteria_daily_average = round(sum(cafeteria_by_date.values()) / eligible_day_count, 2)
                booking_daily_average = round(sum(booking_by_date.values()) / eligible_day_count, 2)
            weekday_indexes = [5, 6, 0, 1, 2, 3, 4]
            for weekday_index in weekday_indexes:
                matching_dates = [day for day in eligible_dates if day.weekday() == weekday_index]
                matching_count = len(matching_dates)
                daily_average_rows.append({
                    'day_name': WEEKDAY_AR[weekday_index],
                    'cafeteria_average': round(
                        sum(cafeteria_by_date[day] for day in matching_dates) / matching_count, 2
                    ) if matching_count else 0,
                    'booking_average': round(
                        sum(booking_by_date[day] for day in matching_dates) / matching_count, 2
                    ) if matching_count else 0,
                })
            daily_average_has_values = bool(
                sum(cafeteria_by_date.values()) or sum(booking_by_date.values())
            )
        cafeteria_items_requested = (
            analysis_metric == 'cafeteria'
            and request.GET.get('cafeteria_items') == '1'
        )
        cafeteria_items_has_values = False
        if cafeteria_items_requested:
            item_income = {}
            item_sales = CafeteriaSale.objects.filter(
                sale_date__range=(analysis_month_start, analysis_month_end),
                item__in=cafeteria_item_qs,
            ).select_related('item', 'item__category').defer(
                'item__image_data', 'item__category__image_data',
            )
            for sale in item_sales:
                item = sale.item
                row = item_income.setdefault(item.pk, {
                    'name': item.name,
                    'category_code': item.category.code,
                    'item_code': item.code,
                    'income': 0,
                })
                row['income'] += int(sale.total_amount or 0)
            sold_items = sorted(
                item_income.values(),
                key=lambda row: (
                    -row['income'], row['category_code'], row['item_code'], row['name']
                ),
            )
            cafeteria_items_has_values = bool(sold_items)
            analysis_charts.append({
                'key': 'cafeteria_items_income',
                'title': f'دخل الأصناف المباعة خلال {analysis_month_label}',
                'values': [row['income'] for row in sold_items],
                'labels': [row['name'] for row in sold_items],
                'labels_script_id': 'analysis-cafeteria-items-labels',
                'color': '#6d28d9',
                'background': 'rgba(124,58,237,.72)',
                'total_label': 'إجمالي الشهر',
                'kicker': analysis_month_label,
                'wide': True,
                'item_chart': True,
                'min_width': max(900, len(sold_items) * 90),
            })
        for chart in analysis_charts:
            chart['total'] = sum(chart['values'])
            chart['script_id'] = f"analysis-{chart['key']}-values"
        context.update({
            'period_label': f'العام التدريبي {training_year}',
            'print_report_title': (
                'التحليل المالي — الدخل والمصروفات وصافي الربح'
                if analysis_metric == 'financial_overview' else report_titles[report_type]
            ),
            'analysis_metric': analysis_metric,
            'analysis_metric_options': analysis_metric_options,
            'analysis_training_year': training_year,
            'analysis_training_year_choices': TRAINING_YEAR_CHOICES,
            'analysis_month': analysis_month_start.strftime('%Y-%m'),
            'analysis_month_min': analysis_start.strftime('%Y-%m'),
            'analysis_month_max': analysis_end.strftime('%Y-%m'),
            'analysis_month_label': analysis_month_label,
            'cafeteria_daily_average': cafeteria_daily_average,
            'booking_daily_average': booking_daily_average,
            'daily_average_rows': daily_average_rows,
            'daily_average_has_values': daily_average_has_values,
            'cafeteria_items_requested': cafeteria_items_requested,
            'cafeteria_items_has_values': cafeteria_items_has_values,
            'analysis_labels': [
                f'{ARABIC_MONTH_NAMES[month.month]} {month.year}' for month in month_starts
            ],
            'analysis_charts': analysis_charts,
            'analysis_has_values': any(any(chart['values']) for chart in analysis_charts),
        })
    elif report_type == 'monthly_income':
        monthly_rent_rows = []
        if range_mode == 'custom':
            payment_qs = AcademyMonthlyRentPayment.objects.select_related(
                'academy', 'academy__branch',
            ).defer(
                'academy__logo_data', 'academy__website_image_data',
                'academy__manager_photo_data', 'academy__branch__logo_data',
                'academy__branch__image_data',
            ).filter(
                supplied_amount__gt=0,
                supplied_date__range=(start, end),
            )
            if not all_branches:
                payment_qs = payment_qs.filter(academy__branch=active_branch)
            for payment in payment_qs:
                monthly_rent_rows.append({
                    'academy': payment.academy,
                    'payment': payment,
                    'expected': int(payment.expected_amount or 0),
                    'paid': int(payment.paid_amount or 0),
                    'remaining': payment.remaining_amount,
                    'supplied': int(payment.supplied_amount or 0),
                    'unsupplied': payment.unsupplied_amount,
                })
        else:
            cursor = date(start.year, start.month, 1)
            last_month = date(end.year, end.month, 1)
            while cursor <= last_month:
                cursor_end = date(cursor.year, cursor.month, monthrange(cursor.year, cursor.month)[1])
                monthly_rent_rows.extend(_academy_rent_rows(
                    cursor.year, cursor.month, cursor, cursor_end,
                    None if all_branches else active_branch,
                ))
                cursor = date(cursor.year + (1 if cursor.month == 12 else 0), 1 if cursor.month == 12 else cursor.month + 1, 1)
        rows_by_academy = {}
        for monthly_row in monthly_rent_rows:
            academy_id = monthly_row['academy'].id
            if academy_id not in rows_by_academy:
                rows_by_academy[academy_id] = {
                    'academy': monthly_row['academy'], 'expected': 0, 'paid': 0,
                    'remaining': 0, 'supplied': 0, 'unsupplied': 0, 'supplied_date': None,
                }
            row = rows_by_academy[academy_id]
            for field in ('expected', 'paid', 'remaining', 'supplied', 'unsupplied'):
                row[field] += int(monthly_row[field] or 0)
            supplied_date = monthly_row['payment'].supplied_date
            if supplied_date and (not row['supplied_date'] or supplied_date > row['supplied_date']):
                row['supplied_date'] = supplied_date
        rows = sorted(rows_by_academy.values(), key=lambda row: row['academy'].name)
        daily_booking_rows = list(
            booking_checkout_qs.filter(income_date__range=(start, end))
            .values('income_date')
            .annotate(total_amount=Sum('total_amount'))
            .order_by('income_date')
        )
        for booking_row in daily_booking_rows:
            booking_row['day_name'] = WEEKDAY_AR[booking_row['income_date'].weekday()]
        cafeteria_income_by_date = {}
        for sale in CafeteriaSale.objects.filter(
            sale_date__range=(start, end), item__in=cafeteria_item_qs
        ).select_related('item').defer('item__image_data'):
            cafeteria_income_by_date[sale.sale_date] = cafeteria_income_by_date.get(sale.sale_date, 0) + sale.total_amount
        cafeteria_income_rows = [
            {'date': sale_date, 'day_name': WEEKDAY_AR[sale_date.weekday()], 'amount': amount}
            for sale_date, amount in sorted(cafeteria_income_by_date.items())
        ]
        expense_rows = []
        categorized_cafeteria_purchase_expenses = []
        for expense in monthly_expense_qs.filter(
            expense_month__range=(start, end)
        ).select_related('category'):
            category_name = expense.category.name if expense.category_id else expense.title
            if _is_cafeteria_purchase_expense_category(category_name):
                categorized_cafeteria_purchase_expenses.append(expense)
            expense_rows.append({
                'type': 'مصروف شهري', 'date': expense.expense_month,
                'title': category_name, 'created_by': '-',
                'amount': expense.amount, 'notes': expense.notes,
            })
        for expense in daily_expense_qs.filter(
            expense_date__range=(start, end)
        ).select_related('created_by'):
            expense_rows.append({
                'type': 'مصروف يومي', 'date': expense.expense_date,
                'title': expense.title,
                'created_by': (
                    expense.created_by.get_full_name().strip()
                    or expense.created_by.username
                ) if expense.created_by_id else '-',
                'amount': expense.amount, 'notes': expense.notes,
            })
        cafeteria_purchase_details = list(CafeteriaPurchase.objects.filter(
            purchase_date__range=(start, end), item__in=cafeteria_item_qs
        ).select_related('item').defer('item__image_data'))
        cafeteria_operating_expense_details = list(
            cafeteria_operating_expense_qs.filter(
                expense_date__range=(start, end)
            ).select_related('created_by')
        )
        expense_rows.sort(key=lambda item: (item['date'], item['title']))
        expense_category_groups = {}
        for expense_row in expense_rows:
            category_name = expense_row['title'] or 'بدون فئة'
            group = expense_category_groups.setdefault(category_name, {
                'category_name': category_name,
                'amount': 0,
                'details': [],
            })
            group['amount'] += int(expense_row['amount'] or 0)
            group['details'].append(expense_row)
        expense_category_rows = sorted(
            expense_category_groups.values(),
            key=lambda item: item['category_name'],
        )
        categorized_cafeteria_purchase_total = sum(
            int(expense.amount or 0) for expense in categorized_cafeteria_purchase_expenses
        )
        cafeteria_stock_purchase_total = (
            sum(purchase.total_amount for purchase in cafeteria_purchase_details)
            + categorized_cafeteria_purchase_total
        )
        cafeteria_operating_expense_total = sum(
            int(expense.amount or 0) for expense in cafeteria_operating_expense_details
        )
        academy_income_total = sum(row['supplied'] for row in rows)
        daily_booking_total = sum(row['total_amount'] or 0 for row in daily_booking_rows)
        cafeteria_income_total = sum(row['amount'] or 0 for row in cafeteria_income_rows)
        income_statement = _income_statement_totals(
            academy_income_total, daily_booking_total, cafeteria_income_total,
            sum(row['amount'] or 0 for row in expense_rows) - categorized_cafeteria_purchase_total, 0,
            cafeteria_stock_purchase_total, cafeteria_operating_expense_total,
        )
        context.update({
            'income_rows': rows,
            'income_expected_total': sum(row['expected'] for row in rows),
            'income_paid_total': sum(row['paid'] for row in rows),
            'income_remaining_total': sum(row['remaining'] for row in rows),
            'income_supplied_total': sum(row['supplied'] for row in rows),
            'income_unsupplied_total': sum(row['unsupplied'] for row in rows),
            'income_daily_booking_rows': daily_booking_rows,
            'income_daily_booking_total': daily_booking_total,
            'income_cafeteria_rows': cafeteria_income_rows,
            'income_cafeteria_total': cafeteria_income_total,
            'income_expense_rows': expense_rows,
            'income_expense_category_rows': expense_category_rows,
            'income_expenses_grouped': True,
            'income_cafeteria_purchase_details': cafeteria_purchase_details,
            'income_categorized_cafeteria_purchase_expenses': categorized_cafeteria_purchase_expenses,
            'income_cafeteria_operating_expense_details': cafeteria_operating_expense_details,
            'income_cafeteria_stock_purchase_total': cafeteria_stock_purchase_total,
            'income_cafeteria_operating_expense_total': cafeteria_operating_expense_total,
            'income_expenses_total': income_statement['total_expenses'],
            'income_academy_total': academy_income_total,
            'income_total': income_statement['gross_income'],
            'income_net_total': income_statement['net_profit'],
        })

    elif report_type == 'expenses':
        expense_category_choices = ExpenseCategory.objects.order_by('name')
        try:
            selected_expense_category_id = int(request.GET.get('expense_category', '') or 0)
        except (TypeError, ValueError):
            selected_expense_category_id = 0
        selected_expense_category = expense_category_choices.filter(
            pk=selected_expense_category_id
        ).first() if selected_expense_category_id else None
        monthly_rows_qs = monthly_expense_qs.filter(expense_month__range=(start, end))
        daily_rows_qs = daily_expense_qs.filter(expense_date__range=(start, end))
        if selected_expense_category:
            monthly_rows_qs = monthly_rows_qs.filter(
                Q(category=selected_expense_category)
                | Q(category__isnull=True, title=selected_expense_category.name)
            )
            daily_rows_qs = daily_rows_qs.filter(title=selected_expense_category.name)
        monthly_rows = list(monthly_rows_qs.select_related('category'))
        daily_rows = list(daily_rows_qs.select_related('created_by'))
        monthly_total = sum(int(row.amount or 0) for row in monthly_rows)
        daily_total = sum(int(row.amount or 0) for row in daily_rows)
        expense_report_rows = [
            {
                'date': row.expense_month,
                'category_name': row.category.name if row.category_id else row.title,
                'amount': row.amount,
                'created_by': '-',
                'notes': row.notes,
            }
            for row in monthly_rows
        ] + [
            {
                'date': row.expense_date,
                'category_name': row.title,
                'amount': row.amount,
                'created_by': row.created_by_display,
                'notes': row.notes,
            }
            for row in daily_rows
        ]
        expense_report_rows.sort(key=lambda row: row['date'], reverse=True)
        context.update({
            'monthly_expense_rows': monthly_rows,
            'daily_expense_rows': daily_rows,
            'expense_report_rows': expense_report_rows,
            'expense_category_choices': expense_category_choices,
            'selected_expense_category': str(selected_expense_category_id or ''),
            'monthly_expenses_total': monthly_total,
            'daily_expenses_total': daily_total,
            'all_expenses_total': int(monthly_total) + int(daily_total),
        })

    elif report_type == 'cafeteria':
        purchases = list(CafeteriaPurchase.objects.filter(
            purchase_date__range=(start, end), item__in=cafeteria_item_qs
        ).select_related('item').defer('item__image_data'))
        sales = list(CafeteriaSale.objects.filter(
            sale_date__range=(start, end), item__in=cafeteria_item_qs
        ).select_related('item').defer('item__image_data'))
        categorized_cafeteria_purchase_expenses = _cafeteria_purchase_expense_rows(
            monthly_expense_qs.filter(
                expense_month__range=(start, end)
            ).select_related('category')
        )
        stock_purchase_total = (
            sum(row.total_amount for row in purchases)
            + sum(int(expense.amount or 0) for expense in categorized_cafeteria_purchase_expenses)
        )
        cafeteria_operating_expenses = list(cafeteria_operating_expense_qs.filter(
            expense_date__range=(start, end)
        ).select_related('created_by'))
        cafeteria_operating_expense_total = sum(
            int(expense.amount or 0) for expense in cafeteria_operating_expenses
        )
        purchase_total = int(stock_purchase_total or 0) + int(cafeteria_operating_expense_total or 0)
        sales_total = sum(row.total_amount for row in sales)
        cash_supplies = CafeteriaCashSupply.objects.filter(supply_date__range=(start, end))
        if not all_branches:
            cash_supplies = cash_supplies.filter(branch=active_branch)
        supplied_total = cash_supplies.aggregate(total=Sum('amount'))['total'] or 0
        purchased_quantities = {}
        sold_quantities = {}
        revenue_by_item = {}
        profit_by_item = {}
        for purchase in purchases:
            purchased_quantities[purchase.item_id] = purchased_quantities.get(purchase.item_id, 0) + purchase.quantity
        for sale in sales:
            sold_quantities[sale.item_id] = sold_quantities.get(sale.item_id, 0) + sale.quantity
            if sale.hospitality_payment_amount:
                continue
            revenue_by_item[sale.item_id] = revenue_by_item.get(sale.item_id, 0) + sale.total_amount
            profit_by_item[sale.item_id] = profit_by_item.get(sale.item_id, 0) + sale.estimated_profit
        cafeteria_rows = []
        for item in cafeteria_item_qs.select_related('category').defer('category__image_data'):
            revenue = revenue_by_item.get(item.id, 0)
            profit = profit_by_item.get(item.id, 0)
            cafeteria_rows.append({
                'item': item,
                'purchased': purchased_quantities.get(item.id, 0),
                'sold': sold_quantities.get(item.id, 0),
                'remaining': item.stock_quantity,
                'revenue': revenue,
                'profit': profit,
                'profit_percentage': round((profit / revenue) * 100, 1) if revenue else 0,
            })
        hospitality_qs = CafeteriaHospitality.objects.filter(
            hospitality_date__range=(start, end)
        ).select_related('board_member', 'created_by').prefetch_related(
            Prefetch(
                'items',
                queryset=CafeteriaHospitalityItem.objects.select_related('item').defer(
                    'item__image_data',
                ),
            )
        ).order_by('board_member__name', 'hospitality_date', 'id')
        hospitality_groups = {}
        hospitality_total = 0
        for movement in hospitality_qs:
            movement_lines = [
                line for line in movement.items.all()
                if all_branches or line.item.branch_id == active_branch.id
            ]
            if not movement_lines:
                continue
            movement_total = sum(line.total_amount for line in movement_lines)
            group = hospitality_groups.setdefault(movement.board_member_id, {
                'member': movement.board_member,
                'movements': [],
                'total': 0,
            })
            group['movements'].append({
                'movement': movement,
                'lines': movement_lines,
                'total': movement_total,
            })
            group['total'] += movement_total
            hospitality_total += movement_total

        cafeteria_sort_choices = [
            ('category', 'حسب الفئة'),
            ('best_selling', 'الأكثر مبيعًا'),
            ('barista', 'أصناف الباريستا'),
        ]
        cafeteria_sort = request.GET.get('cafeteria_sort', 'best_selling')
        valid_cafeteria_sorts = {value for value, _label in cafeteria_sort_choices}
        if cafeteria_sort not in valid_cafeteria_sorts:
            cafeteria_sort = 'best_selling'
        if cafeteria_sort == 'category':
            cafeteria_statistics = sorted(cafeteria_rows, key=lambda row: (
                row['item'].category.code if row['item'].category else 10 ** 9,
                row['item'].category.name if row['item'].category else '',
                row['item'].code,
                row['item'].name,
            ))
            cafeteria_statistics_title = 'إحصائيات الأصناف مرتبة حسب الفئة'
        elif cafeteria_sort == 'barista':
            cafeteria_statistics = sorted(
                (
                    row for row in cafeteria_rows
                    if row['item'].category
                    and row['item'].category.name.strip() == 'باريستا'
                ),
                key=lambda row: (-row['sold'], row['item'].name),
            )
            cafeteria_statistics_title = 'إحصائيات أصناف الباريستا مرتبة حسب الأكثر مبيعًا'
        else:
            cafeteria_statistics = sorted(
                cafeteria_rows,
                key=lambda row: (-row['sold'], row['item'].name),
            )
            cafeteria_statistics_title = 'إحصائيات الأصناف مرتبة حسب الأكثر مبيعًا'

        context.update({
            'cafeteria_purchase_total': purchase_total,
            'cafeteria_stock_purchase_total': stock_purchase_total,
            'cafeteria_operating_expense_total': cafeteria_operating_expense_total,
            'cafeteria_purchase_details': purchases,
            'cafeteria_categorized_purchase_expenses': categorized_cafeteria_purchase_expenses,
            'cafeteria_operating_expense_details': cafeteria_operating_expenses,
            'cafeteria_sales_total': sales_total,
            'cafeteria_net_profit': sales_total - purchase_total,
            'cafeteria_supplied_total': supplied_total,
            'cafeteria_rows': cafeteria_rows,
            'cafeteria_statistics': cafeteria_statistics,
            'cafeteria_sort': cafeteria_sort,
            'cafeteria_sort_choices': cafeteria_sort_choices,
            'cafeteria_statistics_title': cafeteria_statistics_title,
            'cafeteria_hospitality_groups': list(hospitality_groups.values()),
            'cafeteria_hospitality_total': hospitality_total,
        })

    elif report_type == 'security_log':
        security_rows = SecurityMovement.objects.select_related(
            'branch', 'academy', 'member', 'recorded_by'
        ).defer(
            'branch__logo_data', 'branch__image_data',
            'academy__logo_data', 'academy__website_image_data',
            'academy__manager_photo_data', 'member__photo_data',
        ).filter(recorded_at__date__range=(start, end))
        if not all_branches:
            security_rows = security_rows.filter(branch=active_branch)
        movement_filter = request.GET.get('movement', '')
        if movement_filter in {SecurityMovement.MOVEMENT_ENTRY, SecurityMovement.MOVEMENT_EXIT}:
            security_rows = security_rows.filter(movement_type=movement_filter)
        security_rows = list(security_rows)
        for row in security_rows:
            row.day_name = WEEKDAY_AR[timezone.localtime(row.recorded_at).weekday()]
        context.update({
            'security_rows': security_rows,
            'security_movement_filter': movement_filter,
            'security_movement_choices': SecurityMovement.MOVEMENT_CHOICES,
        })

    return render(request, 'academies/reports_v2.html', context)


@login_required
def settings_home(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return render(request, 'academies/settings_home.html', {
        'users_count': User.objects.count(),
        'jobs_count': JobTitle.objects.count(),
        'bonus_count': BonusTier.objects.count(),
        'branches_count': Branch.objects.count(),
        'facilities_count': Facility.objects.count(),
        'sports_media_count': SportActivityMedia.objects.count(),
        'activities_count': Activity.objects.count(),
        'expense_categories_count': ExpenseCategory.objects.count(),
        'allocated_amount_categories_count': AllocatedAmountCategory.objects.count(),
    })


@login_required
def expense_category_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return render(request, 'academies/expense_category_list.html', {
        'categories': ExpenseCategory.objects.all(),
    })


@login_required
def expense_category_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, ExpenseCategoryForm, 'إضافة فئة مصروف', 'expense_category_list')


@login_required
def expense_category_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(
        request,
        ExpenseCategoryForm,
        'تعديل فئة مصروف',
        'expense_category_list',
        get_object_or_404(ExpenseCategory, pk=pk),
    )


@login_required
def expense_category_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    category = get_object_or_404(ExpenseCategory, pk=pk)
    if request.method == 'POST':
        if category.expenses.exists():
            messages.error(request, 'لا يمكن حذف الفئة لأنها مستخدمة في مصروفات مسجلة.')
        else:
            category.delete()
            messages.success(request, 'تم حذف فئة المصروف بنجاح.')
        return redirect('expense_category_list')
    return render(request, 'academies/simple_confirm_delete.html', {
        'object': category,
        'title': 'حذف فئة مصروف',
        'back_url': 'expense_category_list',
    })


@login_required
def allocated_amount_category_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return render(request, 'academies/allocated_amount_category_list.html', {
        'categories': AllocatedAmountCategory.objects.all(),
    })


@login_required
def allocated_amount_category_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, AllocatedAmountCategoryForm, 'إضافة فئة مبلغ مخصص', 'allocated_amount_category_list')


@login_required
def allocated_amount_category_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, AllocatedAmountCategoryForm, 'تعديل فئة مبلغ مخصص', 'allocated_amount_category_list', get_object_or_404(AllocatedAmountCategory, pk=pk))


@login_required
def allocated_amount_category_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    category = get_object_or_404(AllocatedAmountCategory, pk=pk)
    if request.method == 'POST':
        if category.transactions.exists():
            messages.error(request, 'لا يمكن حذف الفئة لأنها مستخدمة في حركات مسجلة.')
        else:
            category.delete()
            messages.success(request, 'تم حذف فئة المبلغ المخصص بنجاح.')
        return redirect('allocated_amount_category_list')
    return render(request, 'academies/simple_confirm_delete.html', {'object': category, 'title': 'حذف فئة مبلغ مخصص', 'back_url': 'allocated_amount_category_list'})


@login_required
def company_management_home(request):
    if not (request.user.is_superuser or request.user.is_staff):
        profile = _ensure_user_profile(request.user)
        if not profile.can_shareholders:
            messages.error(request, 'ليس لديك صلاحية عرض المساهمين.')
            return redirect('dashboard')
    return redirect('shareholder_list')


def _treasury_income_details(voucher, source, allocation=None, academy=None):
    if academy is not None:
        return f'نوع المبلغ: {voucher.get_academy_payment_kind_display()}'
    if allocation is not None and source == FinancialVoucher.SOURCE_DAILY_BOOKING:
        date_from = (
            allocation.daily_booking_date_from
        )
        date_to = (
            allocation.daily_booking_date_to
        )
        if date_from and date_to:
            return f'فترة الحجز اليومي من {date_from:%d/%m/%Y} إلى {date_to:%d/%m/%Y}'
        return 'توريد دخل الحجز اليومي'
    if allocation is not None and source == FinancialVoucher.SOURCE_CAFETERIA:
        date_from = allocation.daily_booking_date_from
        date_to = allocation.daily_booking_date_to
        if date_from and date_to:
            return f'فترة دخل الكافيتريا من {date_from:%d/%m/%Y} إلى {date_to:%d/%m/%Y}'
        return 'توريد إيراد الكافيتريا'
    if allocation is not None and source == FinancialVoucher.SOURCE_SPORTS_ACADEMIES:
        return f'نوع المبلغ: {voucher.get_academy_payment_kind_display()}'

    # السجلات القديمة لا تحتوي دائمًا على تفاصيل منفصلة لكل مصدر؛ نعرض بيانها
    # المحفوظ كما هو، بينما السجلات الحديثة أعلاه تعرض بيان كل مصدر فقط.
    statement = (voucher.statement or '').strip()
    if statement:
        return statement
    if source == FinancialVoucher.SOURCE_DAILY_BOOKING:
        date_from = voucher.daily_booking_date_from
        date_to = voucher.daily_booking_date_to
        if date_from and date_to:
            return f'فترة الحجز اليومي من {date_from:%d/%m/%Y} إلى {date_to:%d/%m/%Y}'
        return 'توريد دخل الحجز اليومي'
    if source == FinancialVoucher.SOURCE_CAFETERIA:
        return 'توريد إيراد الكافيتريا'
    if source == FinancialVoucher.SOURCE_SPORTS_ACADEMIES:
        return f'نوع المبلغ: {voucher.get_academy_payment_kind_display()}'
    return '-'


def _treasury_supply_rows(vouchers, academy_names=()):
    rows = []
    for voucher in vouchers:
        academy_allocations = list(voucher.academy_allocations.all())
        income_allocations = list(voucher.income_allocations.all())
        for allocation in academy_allocations:
            rows.append({
                'voucher': voucher,
                'date': voucher.voucher_date,
                'source': allocation.academy.name,
                'details': _treasury_income_details(
                    voucher,
                    FinancialVoucher.SOURCE_SPORTS_ACADEMIES,
                    academy=allocation.academy,
                ),
                'amount': allocation.amount,
            })
        for allocation in income_allocations:
            if (
                allocation.source == FinancialVoucher.SOURCE_SPORTS_ACADEMIES
                and academy_allocations
            ):
                continue
            rows.append({
                'voucher': voucher,
                'date': voucher.voucher_date,
                'source': allocation.get_source_display(),
                'details': _treasury_income_details(
                    voucher, allocation.source, allocation=allocation,
                ),
                'amount': allocation.amount,
            })
        if not academy_allocations and not income_allocations:
            legacy_source = voucher.income_source
            source_label = voucher.get_income_source_display() or 'غير محدد'
            if legacy_source == FinancialVoucher.SOURCE_SPORTS_ACADEMIES:
                statement_key = (voucher.statement or '').casefold()
                matched_academies = [
                    name for name in academy_names if name.casefold() in statement_key
                ]
                source_label = '، '.join(matched_academies) or 'دخل الأكاديميات الرياضية'
            rows.append({
                'voucher': voucher,
                'date': voucher.voucher_date,
                'source': source_label,
                'details': _treasury_income_details(voucher, legacy_source),
                'amount': voucher.amount,
            })
    return rows


def _treasury_group_rows(rows):
    groups = {}
    for row in rows:
        item_name = row.get('source') or 'غير محدد'
        group = groups.setdefault(item_name, {
            'name': item_name,
            'rows': [],
            'total': 0,
        })
        group['rows'].append(row)
        group['total'] += int(row.get('amount') or 0)
    return list(groups.values())


def _treasury_disbursement_rows(vouchers):
    rows = []
    for voucher in vouchers:
        allocations = list(voucher.expense_allocations.all())
        if allocations:
            for allocation in allocations:
                details = f'{allocation.category.name}: {allocation.amount:,} جنيه'
                if allocation.period_date_from and allocation.period_date_to:
                    details += (
                        f' — عن الفترة من {allocation.period_date_from:%d/%m/%Y}'
                        f' إلى {allocation.period_date_to:%d/%m/%Y}'
                    )
                rows.append({
                    'voucher': voucher,
                    'date': voucher.voucher_date,
                    'source': allocation.category.name,
                    'details': details,
                    'amount': allocation.amount,
                })
        else:
            rows.append({
                'voucher': voucher,
                'date': voucher.voucher_date,
                'source': voucher.expense_category.name if voucher.expense_category else 'غير محدد',
                'details': voucher.statement or '-',
                'amount': voucher.amount,
            })
    return rows


@login_required
def treasury_register(request):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    selected_tab = request.GET.get('tab', FinancialVoucher.TYPE_SUPPLY)
    if selected_tab not in {FinancialVoucher.TYPE_SUPPLY, FinancialVoucher.TYPE_DISBURSEMENT}:
        selected_tab = FinancialVoucher.TYPE_SUPPLY
    year, month, start, end, month_value = _month_bounds(request.GET.get('month'))
    active_branch, all_branches = selected_branch(request)
    vouchers = FinancialVoucher.objects.select_related(
        'created_by', 'reviewed_by', 'expense_category',
    ).prefetch_related(
        'academy_allocations__academy', 'income_allocations', 'expense_allocations__category',
    ).filter(
        voucher_type=selected_tab,
        voucher_date__range=(start, end),
    )
    if not all_branches:
        vouchers = vouchers.filter(branch=active_branch)
    vouchers = list(vouchers.order_by('-voucher_date', '-id'))
    academy_names = Academy.objects.order_by('-name').values_list('name', flat=True)
    if not all_branches:
        academy_names = academy_names.filter(branch=active_branch)
    return render(request, 'academies/treasury_register.html', {
        'selected_tab': selected_tab,
        'month_value': month_value,
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
        'supply_rows': _treasury_supply_rows(vouchers, academy_names) if selected_tab == FinancialVoucher.TYPE_SUPPLY else [],
        'disbursement_rows': vouchers if selected_tab == FinancialVoucher.TYPE_DISBURSEMENT else [],
    })


@login_required
def treasury_monthly_report(request):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    today = date.today()
    report_type = request.GET.get('report_type', FinancialVoucher.TYPE_SUPPLY)
    if report_type not in {
        FinancialVoucher.TYPE_SUPPLY,
        FinancialVoucher.TYPE_DISBURSEMENT,
        'treasury',
    }:
        report_type = FinancialVoucher.TYPE_SUPPLY

    period_mode = request.GET.get('period_mode', 'month')
    if period_mode not in {'month', 'year', 'custom'}:
        period_mode = 'month'

    _, _, month_start, month_end, month_value = _month_bounds(request.GET.get('month'))
    try:
        selected_year = int(request.GET.get('year', today.year))
        if selected_year < 2000 or selected_year > 2100:
            raise ValueError
    except (TypeError, ValueError):
        selected_year = today.year

    date_from_value = request.GET.get('date_from', month_start.isoformat())
    date_to_value = request.GET.get('date_to', month_end.isoformat())
    if period_mode == 'year':
        start, end = date(selected_year, 1, 1), date(selected_year, 12, 31)
    elif period_mode == 'custom':
        try:
            start = date.fromisoformat(date_from_value)
            end = date.fromisoformat(date_to_value)
        except (TypeError, ValueError):
            start, end = month_start, month_end
            date_from_value, date_to_value = start.isoformat(), end.isoformat()
        if start > end:
            start, end = end, start
            date_from_value, date_to_value = start.isoformat(), end.isoformat()
    else:
        start, end = month_start, month_end

    active_branch, all_branches = selected_branch(request)
    vouchers = FinancialVoucher.objects.select_related(
        'created_by', 'reviewed_by', 'expense_category',
    ).filter(voucher_date__range=(start, end))
    if not all_branches:
        vouchers = vouchers.filter(branch=active_branch)
    vouchers = list(vouchers.order_by('-voucher_date', '-id'))

    supply_vouchers = [
        voucher for voucher in vouchers
        if voucher.voucher_type == FinancialVoucher.TYPE_SUPPLY
    ]
    disbursement_vouchers = [
        voucher for voucher in vouchers
        if voucher.voucher_type == FinancialVoucher.TYPE_DISBURSEMENT
    ]
    supply_rows = [{
        'voucher': voucher,
        'date': voucher.voucher_date,
        'details': voucher.statement or voucher.get_income_source_display() or 'أمر توريد مبلغ مالي',
        'amount': voucher.amount,
    } for voucher in supply_vouchers]
    disbursement_rows = [{
        'voucher': voucher,
        'date': voucher.voucher_date,
        'details': voucher.statement or (
            voucher.expense_category.name if voucher.expense_category else 'أمر صرف مبلغ مالي'
        ),
        'amount': voucher.amount,
    } for voucher in disbursement_vouchers]
    supply_total = sum(int(voucher.amount or 0) for voucher in supply_vouchers)
    disbursement_total = sum(int(voucher.amount or 0) for voucher in disbursement_vouchers)
    return render(request, 'academies/treasury_reports.html', {
        'report_type': report_type,
        'period_mode': period_mode,
        'month_value': month_value,
        'selected_year': selected_year,
        'date_from_value': date_from_value,
        'date_to_value': date_to_value,
        'period_start': start,
        'period_end': end,
        'year_choices': range(today.year - 7, today.year + 2),
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
        'supply_rows': supply_rows,
        'disbursement_rows': disbursement_rows,
        'supply_total': supply_total,
        'disbursement_total': disbursement_total,
        'treasury_balance': supply_total - disbursement_total,
        'print_date': today,
    })


@login_required
def academy_deposit_voucher_report(request):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    _, _, start, end, month_value = _month_bounds(request.GET.get('month'))
    active_branch, all_branches = selected_branch(request)
    rows = FinancialVoucherAcademyAllocation.objects.select_related(
        'voucher', 'academy', 'academy__branch', 'voucher__created_by',
    ).filter(
        voucher__voucher_type=FinancialVoucher.TYPE_SUPPLY,
        voucher__academy_payment_kind=FinancialVoucher.ACADEMY_PAYMENT_DEPOSIT,
        voucher__voucher_date__range=(start, end),
    )
    if not all_branches:
        rows = rows.filter(
            Q(voucher__branch=active_branch)
            | Q(voucher__branch__isnull=True, academy__branch=active_branch)
        )
    rows = rows.order_by('-voucher__voucher_date', '-voucher_id', 'academy__name')
    return render(request, 'academies/academy_deposit_voucher_report.html', {
        'rows': rows,
        'deposit_total': rows.aggregate(total=Sum('amount'))['total'] or 0,
        'month_value': month_value,
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
    })


@login_required
def allocated_amount_register(request):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    today = date.today()
    try:
        selected_year = int(request.GET.get('year', today.year))
        selected_month = int(request.GET.get('month', today.month))
        if selected_month not in range(1, 13):
            raise ValueError
    except (TypeError, ValueError):
        selected_year, selected_month = today.year, today.month
    selected_tab = request.GET.get('tab', AllocatedAmountTransaction.TYPE_SUPPLY)
    if selected_tab not in {AllocatedAmountTransaction.TYPE_SUPPLY, AllocatedAmountTransaction.TYPE_DISBURSEMENT}:
        selected_tab = AllocatedAmountTransaction.TYPE_SUPPLY
    active_branch, all_branches = selected_branch(request)
    period_rows = AllocatedAmountTransaction.objects.filter(
        transaction_date__year=selected_year,
        transaction_date__month=selected_month,
    )
    if not all_branches:
        period_rows = period_rows.filter(branch=active_branch)
    totals = period_rows.values('transaction_type').annotate(total=Sum('amount'))
    totals_by_type = {row['transaction_type']: row['total'] or 0 for row in totals}
    rows = period_rows.select_related('category', 'academy', 'created_by').filter(
        transaction_type=selected_tab,
    )
    rows = rows.order_by('-transaction_date', '-id')
    return render(request, 'academies/allocated_amount_register.html', {
        'rows': rows,
        'register_total': rows.aggregate(total=Sum('amount'))['total'] or 0,
        'supply_total': totals_by_type.get(AllocatedAmountTransaction.TYPE_SUPPLY, 0),
        'disbursement_total': totals_by_type.get(AllocatedAmountTransaction.TYPE_DISBURSEMENT, 0),
        'selected_tab': selected_tab,
        'selected_year': selected_year,
        'selected_month': selected_month,
        'year_choices': range(today.year - 5, today.year + 2),
        'month_choices': [(number, ARABIC_MONTH_NAMES[number]) for number in range(1, 13)],
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
        'print_date': today,
    })


@login_required
def allocated_amount_transaction_create(request, transaction_type):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    labels = dict(AllocatedAmountTransaction.TYPE_CHOICES)
    if transaction_type not in labels:
        raise Http404
    active_branch, all_branches = selected_branch(request)
    form = AllocatedAmountTransactionForm(
        request.POST or None,
        initial={'transaction_date': date.today()},
        transaction_type=transaction_type,
        branch=active_branch,
        all_branches=all_branches,
    )
    if request.method == 'POST' and form.is_valid():
        transaction = form.save(commit=False)
        transaction.transaction_type = transaction_type
        transaction.created_by = request.user
        if not all_branches:
            transaction.branch = active_branch
        transaction.save()
        messages.success(request, f'تم حفظ أمر {labels[transaction_type]} بنجاح.')
        query = urlencode({
            'tab': transaction_type,
            'year': transaction.transaction_date.year,
            'month': transaction.transaction_date.month,
            'branch_id': 'all' if all_branches else active_branch.pk,
        })
        return redirect(f'{reverse("allocated_amount_register")}?{query}')
    return render(request, 'academies/allocated_amount_form.html', {
        'form': form,
        'transaction_type': transaction_type,
        'title': f'أمر {labels[transaction_type]}',
        'voucher_signatories': _financial_voucher_signatories(None if all_branches else active_branch),
    })


@login_required
def allocated_amount_transaction_update(request, pk):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    transaction_obj = get_object_or_404(AllocatedAmountTransaction, pk=pk)
    active_branch, all_branches = selected_branch(request)
    if not all_branches and transaction_obj.branch_id != active_branch.pk:
        raise Http404
    form = AllocatedAmountTransactionForm(
        request.POST or None,
        instance=transaction_obj,
        transaction_type=transaction_obj.transaction_type,
        branch=transaction_obj.branch or active_branch,
        all_branches=all_branches,
    )
    if request.method == 'POST' and form.is_valid():
        transaction_obj = form.save()
        messages.success(request, 'تم تعديل حركة المبلغ المخصص بنجاح.')
        query = urlencode({
            'tab': transaction_obj.transaction_type,
            'year': transaction_obj.transaction_date.year,
            'month': transaction_obj.transaction_date.month,
            'branch_id': 'all' if all_branches else active_branch.pk,
        })
        return redirect(f'{reverse("allocated_amount_register")}?{query}')
    return render(request, 'academies/allocated_amount_form.html', {
        'form': form,
        'transaction_type': transaction_obj.transaction_type,
        'title': f'تعديل {transaction_obj.get_transaction_type_display()}',
        'voucher_signatories': _financial_voucher_signatories(
            transaction_obj.branch or (None if all_branches else active_branch)
        ),
    })


@login_required
def allocated_amount_transaction_delete(request, pk):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    transaction_obj = get_object_or_404(AllocatedAmountTransaction, pk=pk)
    active_branch, all_branches = selected_branch(request)
    if not all_branches and transaction_obj.branch_id != active_branch.pk:
        raise Http404
    if request.method == 'POST':
        query = urlencode({
            'tab': transaction_obj.transaction_type,
            'year': transaction_obj.transaction_date.year,
            'month': transaction_obj.transaction_date.month,
            'branch_id': 'all' if all_branches else active_branch.pk,
        })
        transaction_obj.delete()
        messages.success(request, 'تم حذف حركة المبلغ المخصص بنجاح.')
        return redirect(f'{reverse("allocated_amount_register")}?{query}')
    return render(request, 'academies/simple_confirm_delete.html', {
        'object': transaction_obj,
        'title': 'حذف توريد مبلغ مخصص',
        'back_url': 'allocated_amount_register',
    })


@login_required
def treasury_review(request, pk):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    if request.method != 'POST':
        return redirect('treasury_register')
    voucher = get_object_or_404(FinancialVoucher, pk=pk)
    if not voucher.reviewed_at:
        voucher.reviewed_at = timezone.now()
        voucher.reviewed_by = request.user
        voucher.save(update_fields=['reviewed_at', 'reviewed_by', 'updated_at'])
        messages.success(request, f'تمت مراجعة الأمر المالي {voucher.voucher_number}.')
    query = urlencode({
        'tab': request.POST.get('tab', voucher.voucher_type),
        'month': request.POST.get('month', voucher.voucher_date.strftime('%Y-%m')),
        'branch_id': request.POST.get('branch_id', 'all'),
    })
    return redirect(f'{reverse("treasury_register")}?{query}')


@login_required
def accounts_home(request):
    profile = _ensure_user_profile(request.user)
    is_accounts_admin = bool(request.user.is_superuser or request.user.is_staff)
    saved_accounts_buttons = (profile.button_permissions or {}).get('accounts')
    legacy_accounts_buttons = bool(saved_accounts_buttons and 'طباعة' in saved_accounts_buttons)
    newly_managed_accounts_buttons = {
        'الخزينة', 'المكافآت', 'الخصومات', 'السلف', 'تصدير PDF لمرتبات الموظفين',
        'المبالغ المخصصة',
    }

    def accounts_button_allowed(button_name):
        if is_accounts_admin:
            return True
        if not profile.can_accounts:
            return False
        if not saved_accounts_buttons:
            # Existing accounts users predate the detailed button permissions.
            return True
        if 'عرض الحسابات' in saved_accounts_buttons:
            # Preserve the former two-option permissions after this upgrade.
            if button_name == 'تصدير PDF':
                return 'تصدير PDF' in saved_accounts_buttons
            return True
        if legacy_accounts_buttons and button_name in newly_managed_accounts_buttons:
            # Profiles saved before these controls became individually configurable
            # used the old Print option. Keep their existing access until next save.
            return True
        if (
            button_name == 'المبالغ المخصصة'
            and 'سجل أوامر الصرف والتوريد' in saved_accounts_buttons
        ):
            return True
        if button_name == 'المبالغ المخصصة' and 'تقرير مبالغ التأمين' in saved_accounts_buttons:
            return True
        return button_name in saved_accounts_buttons

    can_view_financial_summary = bool(
        is_accounts_admin or
        profile.can_accounts or profile.can_access_any_report()
    )
    can_view_expenses = bool(
        is_accounts_admin or profile.can_general_expenses or
        accounts_button_allowed('المصروفات') or
        accounts_button_allowed('المصروفات العامة')
    )
    can_view_treasury = accounts_button_allowed('الخزينة')
    can_view_allocated_amounts = accounts_button_allowed('المبالغ المخصصة')
    can_view_payroll_section = accounts_button_allowed('مرتبات الموظفين والبونص')
    can_view_rewards = accounts_button_allowed('المكافآت')
    can_view_deductions = accounts_button_allowed('الخصومات')
    can_view_advances = accounts_button_allowed('السلف')
    can_export_payroll = (
        can_view_financial_summary and
        accounts_button_allowed('تصدير PDF لمرتبات الموظفين')
    )
    can_view_payroll_actions = bool(
        can_view_rewards or can_view_deductions or can_view_advances or can_export_payroll
    )
    if not (can_view_financial_summary or can_view_expenses):
        messages.error(request, 'ليس لديك صلاحية الحسابات.')
        return redirect('dashboard')
    year, month, start, end, month_value = _month_bounds(request.GET.get('month'))
    active_branch, all_branches = selected_branch(request)
    summary = _month_financial_summary(
        year, month, start, end, None if all_branches else active_branch
    ) if can_view_financial_summary else None
    signature_titles = _voucher_signature_titles()
    requested_signature = request.GET.get('signature_title', '').strip()
    signature_title = requested_signature if requested_signature in signature_titles else (
        'مدير التشغيل' if 'مدير التشغيل' in signature_titles
        else (signature_titles[0] if signature_titles else 'التوقيع')
    )
    employee_names_by_title = _voucher_aligned_employee_names_by_title()
    signature_names = employee_names_by_title.get(signature_title, [])
    payroll_signatories = _financial_voucher_signatories(
        None if all_branches else active_branch
    )
    return render(request, 'academies/accounts_home.html', {
        'month_value': month_value,
        'summary': summary,
        'can_view_financial_summary': can_view_financial_summary,
        'can_view_expenses': can_view_expenses,
        'can_create_disbursement': accounts_button_allowed('أمر صرف مبلغ مالي'),
        'can_create_supply': accounts_button_allowed('أمر توريد مبلغ مالي'),
        'can_view_voucher_register': accounts_button_allowed('سجل أوامر الصرف والتوريد'),
        'can_export_accounts': can_view_financial_summary and accounts_button_allowed('تصدير PDF'),
        'can_view_treasury': can_view_treasury,
        'can_view_allocated_amounts': can_view_allocated_amounts,
        'can_view_payroll_section': can_view_payroll_section,
        'can_view_rewards': can_view_rewards,
        'can_view_deductions': can_view_deductions,
        'can_view_advances': can_view_advances,
        'can_export_payroll': can_export_payroll,
        'can_view_payroll_actions': can_view_payroll_actions,
        'signature_titles': signature_titles,
        'signature_title': signature_title,
        'signature_name': signature_names[0] if signature_names else '',
        'employee_names_by_title': employee_names_by_title,
        'payroll_signatories': payroll_signatories,
        **_request_signature_context(request, signature_titles),
        'print_date': date.today(),
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
    })


@login_required
def payroll_adjustments(request, kind, pk=None):
    denied = _voucher_access_or_redirect(request)
    if denied:
        return denied
    titles = dict(PayrollAdjustment.KIND_CHOICES)
    if kind not in titles:
        raise Http404
    active_branch, all_branches = selected_branch(request)
    employees = Employee.objects.all()
    if not all_branches:
        employees = employees.filter(branch=active_branch)
    movements = PayrollAdjustment.objects.filter(kind=kind, employee__in=employees).select_related('employee')
    movement = get_object_or_404(movements, pk=pk) if pk is not None else None
    branch_context = 'all' if all_branches else str(active_branch.pk)
    _, _, month_date, _, month_value = _month_bounds(request.GET.get('month'))
    base_url = reverse('payroll_adjustments', args=[kind])
    if request.method == 'POST' and request.POST.get('action') == 'delete':
        if movement is None:
            raise Http404
        deleted_month = movement.month.strftime('%Y-%m')
        movement.delete()
        messages.success(request, 'تم حذف الحركة وإعادة احتساب المرتب.')
        return redirect(f'{base_url}?month={deleted_month}&branch_id={branch_context}')
    form = PayrollAdjustmentForm(
        request.POST or None, instance=movement, employees=employees,
        initial={} if movement else {'month': month_date},
    )
    if request.method == 'POST' and form.is_valid():
        record = form.save(commit=False)
        record.kind = kind
        if not record.pk:
            record.created_by = request.user
        record.save()
        messages.success(request, 'تم حفظ الحركة وإعادة احتساب مرتب الشهر المحدد.')
        return redirect(f'{base_url}?month={record.month:%Y-%m}&branch_id={branch_context}')
    return render(request, 'academies/payroll_adjustments.html', {
        'title': titles[kind], 'kind': kind, 'form': form, 'movement': movement,
        'movements': movements.filter(month=month_date), 'month_value': month_value,
        'branch_context': branch_context,
    })


@login_required
def payroll_receipt(request, employee_id):
    profile = _ensure_user_profile(request.user)
    if not (
        request.user.is_superuser or request.user.is_staff or
        profile.can_accounts or profile.can_access_any_report()
    ):
        messages.error(request, 'ليس لديك صلاحية عرض المرتبات.')
        return redirect('dashboard')

    year, month, start, end, month_value = _month_bounds(request.GET.get('month'))
    active_branch, all_branches = selected_branch(request)
    employee_qs = Employee.objects.all()
    if not all_branches and active_branch is not None:
        employee_qs = employee_qs.filter(branch=active_branch)
    employee = get_object_or_404(employee_qs, pk=employee_id)
    summary = _month_financial_summary(
        year, month, start, end, None if all_branches else active_branch
    )
    payroll_row = next(
        (row for row in summary['payroll_rows'] if row['employee'].pk == employee.pk),
        None,
    )
    if payroll_row is None:
        raise Http404

    from .number_words import egyptian_pounds_in_words
    amount = int(payroll_row['total'] or 0)
    if amount < 0:
        messages.error(request, 'صافي المرتب سالب؛ راجع الخصومات والسلف قبل إصدار إقرار الاستلام.')
        return redirect(f"{reverse('accounts_home')}?month={month_value}")
    return render(request, 'academies/payroll_receipt.html', {
        'employee': employee,
        'payroll_row': payroll_row,
        'amount_formatted': f'{amount:,}',
        'amount_in_words': egyptian_pounds_in_words(amount),
        'month_value': month_value,
        'month_label': f'{ARABIC_MONTH_NAMES[month]} {year}',
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
    })


@login_required
def branding_settings(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    setting = AppSetting.current()
    form = AppSettingForm(request.POST or None, request.FILES or None, instance=setting)
    if form.is_valid():
        form.save()
        messages.success(request, 'تم حفظ اسم البرنامج واللوجو.')
        return redirect('settings_home')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'هوية البرنامج واللوجو', 'back_url': 'settings_home'})


@login_required
def website_settings(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    # Do not download the full hero/about image blobs just to render their
    # upload controls.  A save without a new upload also leaves the deferred
    # image columns untouched, preserving the current files.
    setting, _ = WebsiteSetting.objects.defer(
        'hero_image_data',
        'about_image_data',
    ).get_or_create(pk=1)
    form = WebsiteSettingForm(request.POST or None, request.FILES or None, instance=setting)
    if form.is_valid():
        form.save()
        messages.success(request, 'تم حفظ بيانات الموقع الإلكتروني.')
        return redirect('website_settings')
    return render(request, 'academies/simple_form.html', {
        'form': form,
        'title': 'إعدادات الموقع الإلكتروني',
        'back_url': 'settings_home',
    })


@login_required
def branch_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    q = request.GET.get('q', '').strip()
    branches = Branch.objects.all()
    if q:
        branches = branches.filter(Q(name__icontains=q) | Q(location__icontains=q) | Q(notes__icontains=q))
    return render(request, 'academies/branch_list.html', {'branches': branches, 'q': q})


@login_required
def branch_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _branch_form(request, Branch(), 'إضافة فرع')


@login_required
def branch_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _branch_form(request, get_object_or_404(Branch, pk=pk), 'تعديل فرع')


def _branch_form(request, branch, title):
    form = BranchForm(request.POST or None, request.FILES or None, instance=branch)
    gallery_formset = BranchGalleryImageFormSet(
        request.POST or None,
        request.FILES or None,
        instance=branch,
        prefix='gallery',
    )
    if request.method == 'POST' and form.is_valid() and gallery_formset.is_valid():
        with transaction.atomic():
            branch = form.save()
            gallery_formset.instance = branch
            gallery_formset.save()
        messages.success(request, 'تم حفظ بيانات الفرع وصوره بنجاح.')
        return redirect('branch_list')
    return render(request, 'academies/branch_form.html', {
        'form': form,
        'gallery_formset': gallery_formset,
        'title': title,
    })


@login_required
def branch_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_delete(request, get_object_or_404(Branch, pk=pk), 'حذف فرع', 'branch_list')


@login_required
def facility_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    q = request.GET.get('q', '').strip()
    facilities = Facility.objects.select_related('branch').prefetch_related('gallery_images').all()
    if q:
        facilities = facilities.filter(Q(name__icontains=q) | Q(branch__name__icontains=q) | Q(notes__icontains=q))
    return render(request, 'academies/facility_list.html', {'facilities': facilities, 'q': q})


@login_required
def facility_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _facility_form(request, Facility(), 'إضافة ملعب / صالة')


@login_required
def facility_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _facility_form(request, get_object_or_404(Facility, pk=pk), 'تعديل ملعب / صالة')


def _facility_form(request, facility, title):
    form = FacilityForm(request.POST or None, request.FILES or None, instance=facility)
    gallery_formset = FacilityGalleryImageFormSet(
        request.POST or None,
        request.FILES or None,
        instance=facility,
        prefix='gallery',
    )
    if request.method == 'POST' and form.is_valid() and gallery_formset.is_valid():
        with transaction.atomic():
            facility = form.save(commit=False)
            active_branch, all_branches = selected_branch(request)
            if not all_branches:
                facility.branch = active_branch
            facility.save()
            gallery_formset.instance = facility
            gallery_formset.save()
        messages.success(request, 'تم حفظ بيانات الملعب / الصالة وصوره بنجاح.')
        return redirect('facility_list')
    return render(request, 'academies/facility_form.html', {
        'form': form,
        'gallery_formset': gallery_formset,
        'title': title,
    })

@login_required
def facility_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_delete(request, get_object_or_404(Facility, pk=pk), 'حذف ملعب / صالة', 'facility_list')


@login_required
def sport_media_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    q = request.GET.get('q', '').strip()
    sports_media = SportActivityMedia.objects.all()
    if q:
        sports_media = sports_media.filter(Q(name__icontains=q) | Q(description__icontains=q))
    return render(request, 'academies/sport_media_list.html', {'sports_media': sports_media, 'q': q})


@login_required
def sport_media_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, SportActivityMediaForm, 'إضافة صورة رياضة / نشاط', 'sport_media_list')


@login_required
def sport_media_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, SportActivityMediaForm, 'تعديل صورة رياضة / نشاط', 'sport_media_list', get_object_or_404(SportActivityMedia, pk=pk))


@login_required
def sport_media_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_delete(request, get_object_or_404(SportActivityMedia, pk=pk), 'حذف صورة رياضة / نشاط', 'sport_media_list')


@login_required
def activity_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    q = request.GET.get('q', '').strip()
    activities = Activity.objects.all()
    if q:
        activities = activities.filter(Q(name__icontains=q) | Q(training_places__icontains=q) | Q(notes__icontains=q))
    return render(request, 'academies/activity_list.html', {'activities': activities, 'q': q})


@login_required
def activity_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, ActivityForm, 'إضافة نشاط متاح', 'activity_list')


@login_required
def activity_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_form(request, ActivityForm, 'تعديل نشاط متاح', 'activity_list', get_object_or_404(Activity, pk=pk))


@login_required
def activity_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    return _generic_delete(request, get_object_or_404(Activity, pk=pk), 'حذف نشاط متاح', 'activity_list')


@login_required
def academy_member_list(request, academy_id):
    academy = get_object_or_404(Academy, pk=academy_id)
    role = request.GET.get('role', '').strip()
    members = academy.members.all()
    if role in {AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN}:
        role = 'staff'
    if role == 'staff':
        members = members.filter(role__in=[AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN])
    elif role == AcademyMember.ROLE_PLAYER:
        members = members.filter(role=role)
    else:
        role = ''
    return render(request, 'academies/academy_member_list.html', {
        'academy': academy,
        'members': members,
        'role': role,
        'role_label': {'staff': 'مدربو وإداريو', 'player': 'لاعبو'}.get(role, 'أعضاء'),
        'role_singular': {'staff': 'مدرب أو إداري', 'player': 'لاعب'}.get(role, 'عضو'),
    })


def _training_group_month(value):
    today = date.today()
    try:
        selected = date.fromisoformat(f'{value}-01')
    except (TypeError, ValueError):
        selected = date(today.year, today.month, 1)
    return selected, selected.strftime('%Y-%m')


@login_required
def academy_training_group_list(request, academy_id):
    academy = get_object_or_404(Academy, pk=academy_id)
    selected_month, month_value = _training_group_month(request.GET.get('month'))
    rows = [
        {
            'group': group,
            'sessions_count': group.sessions_count_in_month(selected_month.year, selected_month.month),
            'players_count': group.player_assignments.count(),
        }
        for group in academy.training_groups.prefetch_related('player_assignments').all()
    ]
    return render(request, 'academies/academy_training_group_list.html', {
        'academy': academy, 'rows': rows, 'month_value': month_value,
    })


@login_required
def academy_training_group_create(request, academy_id):
    academy = get_object_or_404(Academy, pk=academy_id)
    form = AcademyTrainingGroupForm(request.POST or None, academy=academy)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'تمت إضافة المجموعة بنجاح.')
        return redirect('academy_training_group_list', academy_id=academy.pk)
    return render(request, 'academies/academy_training_group_form.html', {
        'academy': academy, 'form': form, 'title': 'إضافة مجموعة',
    })


@login_required
def academy_training_group_update(request, academy_id, pk):
    academy = get_object_or_404(Academy, pk=academy_id)
    group = get_object_or_404(AcademyTrainingGroup, pk=pk, academy=academy)
    form = AcademyTrainingGroupForm(request.POST or None, instance=group, academy=academy)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'تم تعديل المجموعة بنجاح.')
        return redirect('academy_training_group_list', academy_id=academy.pk)
    return render(request, 'academies/academy_training_group_form.html', {
        'academy': academy, 'group': group, 'form': form, 'title': 'تعديل مجموعة',
    })


@login_required
def academy_training_group_delete(request, academy_id, pk):
    academy = get_object_or_404(Academy, pk=academy_id)
    group = get_object_or_404(AcademyTrainingGroup, pk=pk, academy=academy)
    if request.method != 'POST':
        raise Http404
    group.delete()
    messages.success(request, 'تم حذف المجموعة. لم يتم حذف أي لاعب من الأكاديمية.')
    return redirect('academy_training_group_list', academy_id=academy.pk)


@login_required
def academy_training_group_players(request, academy_id, pk):
    academy = get_object_or_404(Academy, pk=academy_id)
    group = get_object_or_404(AcademyTrainingGroup, pk=pk, academy=academy)
    if request.method == 'POST' and request.POST.get('action') == 'remove':
        assignment = get_object_or_404(
            AcademyTrainingGroupPlayer, pk=request.POST.get('assignment_id'), group=group,
        )
        assignment.delete()
        messages.success(request, 'تم رفع تسكين اللاعب من هذه المجموعة.')
        return redirect('academy_training_group_players', academy_id=academy.pk, pk=group.pk)
    form = AcademyTrainingGroupPlayerForm(
        request.POST or None, academy=academy, group=group,
    )
    if request.method == 'POST' and form.is_valid() and form.assign():
        messages.success(request, f"تم تسكين {len(form.cleaned_data['player'])} لاعب في المجموعة بنجاح.")
        return redirect('academy_training_group_players', academy_id=academy.pk, pk=group.pk)
    return render(request, 'academies/academy_training_group_players.html', {
        'academy': academy, 'group': group, 'form': form,
        'assignments': group.player_assignments.select_related('player').all(),
    })


@login_required
def academy_training_group_attendance(request, academy_id, pk):
    academy = get_object_or_404(Academy, pk=academy_id)
    group = get_object_or_404(AcademyTrainingGroup, pk=pk, academy=academy)
    month_source = request.POST.get('month') if request.method == 'POST' else request.GET.get('month')
    selected_month, month_value = _training_group_month(month_source)
    training_weekdays = {int(day) for day in group.training_days}
    training_dates = [
        date(selected_month.year, selected_month.month, day_number)
        for day_number in range(1, monthrange(selected_month.year, selected_month.month)[1] + 1)
        if date(selected_month.year, selected_month.month, day_number).weekday() in training_weekdays
    ]
    players = list(
        AcademyMember.objects.filter(
            group_assignments__group=group,
            academy=academy,
            role=AcademyMember.ROLE_PLAYER,
        ).distinct().order_by('-is_active', 'name', 'id')
    )

    if request.method == 'POST':
        with transaction.atomic():
            for player in players:
                for training_date in training_dates:
                    AcademyTrainingAttendance.objects.update_or_create(
                        group=group,
                        player=player,
                        attendance_date=training_date,
                        defaults={
                            'is_present': f'present_{player.pk}_{training_date:%Y-%m-%d}' in request.POST,
                        },
                    )
        messages.success(request, f'تم حفظ حضور وغياب مجموعة {group.name} عن {ARABIC_MONTH_NAMES[selected_month.month]} {selected_month.year}.')
        return redirect(
            f"{reverse('academy_training_group_attendance', args=[academy.pk, group.pk])}?month={month_value}"
        )

    attendance_values = {
        (record.player_id, record.attendance_date): record.is_present
        for record in AcademyTrainingAttendance.objects.filter(
            group=group,
            player__in=players,
            attendance_date__year=selected_month.year,
            attendance_date__month=selected_month.month,
        )
    }
    subscriptions = {
        subscription.player_id: subscription
        for subscription in AcademyPlayerMonthlySubscription.objects.filter(
            player__in=players,
            month=selected_month,
        )
    }
    rows = []
    for player in players:
        subscription = subscriptions.get(player.pk)
        expected_amount = (
            int(subscription.expected_amount or 0)
            if subscription
            else int(player.monthly_subscription or 0)
        )
        paid_amount = int(subscription.paid_amount or 0) if subscription else 0
        rows.append({
            'player': player,
            'is_paid': bool(subscription and subscription.is_paid),
            'remaining_amount': max(0, expected_amount - paid_amount),
            'attendance': [
                {
                    'date': training_date,
                    'field_name': f'present_{player.pk}_{training_date:%Y-%m-%d}',
                    'is_present': attendance_values.get((player.pk, training_date), False),
                }
                for training_date in training_dates
            ],
        })
    return render(request, 'academies/academy_training_group_attendance.html', {
        'academy': academy,
        'group': group,
        'month_value': month_value,
        'month_label': f'{ARABIC_MONTH_NAMES[selected_month.month]} {selected_month.year}',
        'training_date_headers': [
            {'date': training_date, 'weekday': WEEKDAY_AR[training_date.weekday()]}
            for training_date in training_dates
        ],
        'rows': rows,
    })


@login_required
def academy_player_subscriptions(request, academy_id, restricted_portal=False):
    academy = get_object_or_404(Academy, pk=academy_id)
    today = date.today()

    def positive_int(value, default):
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return default

    selected_year = positive_int(
        request.POST.get('year') if request.method == 'POST' else request.GET.get('year'),
        today.year,
    )
    selected_month = positive_int(
        request.POST.get('month') if request.method == 'POST' else request.GET.get('month'),
        today.month,
    )
    if selected_year < 2000 or selected_year > 2100:
        selected_year = today.year
    if selected_month < 1 or selected_month > 12:
        selected_month = today.month
    month_date = date(selected_year, selected_month, 1)
    source = request.POST if request.method == 'POST' else request.GET
    group_id = positive_int(source.get('group'), 0)
    subscription_group = get_object_or_404(academy.training_groups, pk=group_id) if group_id else None

    players_queryset = academy.members.filter(role=AcademyMember.ROLE_PLAYER)
    if subscription_group:
        players_queryset = players_queryset.filter(group_assignments__group=subscription_group).distinct()
    all_players = list(players_queryset.order_by('-is_active', 'name', 'id'))

    def subscription_redirect_url():
        group_query = f'&group={subscription_group.pk}' if subscription_group else ''
        if restricted_portal:
            return (
                f"{reverse('restricted_academy_portal')}?section=subscriptions"
                f"{group_query}&year={selected_year}&month={selected_month}"
            )
        return (
            f"{reverse('academy_player_subscriptions', args=[academy.pk])}"
            f'?year={selected_year}&month={selected_month}{group_query}'
        )
    players_by_id = {player.pk: player for player in all_players}

    if request.method == 'POST':
        default_amount = positive_int(request.POST.get('default_amount'), 0)
        saved_count = 0
        with transaction.atomic():
            for raw_player_id in request.POST.getlist('player_id'):
                player_id = positive_int(raw_player_id, 0)
                player = players_by_id.get(player_id)
                if not player:
                    continue
                current = AcademyPlayerMonthlySubscription.objects.filter(
                    player=player,
                    month=month_date,
                ).first()
                current_expected = (
                    current.expected_amount
                    if current
                    else int(player.monthly_subscription or 0)
                )
                current_paid = current.paid_amount if current else 0
                current_supplied = current.supplied_amount if current else 0
                current_supply_is_recorded = current.supply_is_recorded if current else False
                expected_amount = positive_int(
                    request.POST.get(f'expected_{player_id}'),
                    default_amount if default_amount else current_expected,
                )
                paid_amount = positive_int(
                    request.POST.get(f'paid_{player_id}'),
                    current_paid,
                )
                supplied_amount = positive_int(
                    request.POST.get(f'supplied_{player_id}'),
                    current_supplied,
                ) if academy.subscription_type == 'revenue_share' else current_supplied
                if supplied_amount > paid_amount:
                    transaction.set_rollback(True)
                    messages.error(
                        request,
                        f'المبلغ المورد للاعب {player.name} لا يمكن أن يزيد عن المبلغ المسدد.',
                    )
                    return redirect(subscription_redirect_url())
                AcademyPlayerMonthlySubscription.objects.update_or_create(
                    player=player,
                    month=month_date,
                    defaults={
                        'expected_amount': expected_amount,
                        'paid_amount': paid_amount,
                        'supplied_amount': supplied_amount,
                        'supply_is_recorded': current_supply_is_recorded or (
                            academy.subscription_type == 'revenue_share' and f'supplied_{player_id}' in request.POST
                        ),
                    },
                )
                saved_count += 1
            if academy.subscription_type == 'revenue_share':
                subscription_queryset = AcademyPlayerMonthlySubscription.objects.filter(
                    player__academy=academy,
                    player__role=AcademyMember.ROLE_PLAYER,
                    month=month_date,
                )
                subscription_totals = subscription_queryset.aggregate(
                    expected=Sum('expected_amount'),
                    paid=Sum('paid_amount'),
                    supplied=Sum('supplied_amount'),
                )
                company_percentage = max(0, min(100, int(academy.eess_share_percentage or 0)))
                company_expected = int((subscription_totals['expected'] or 0) * company_percentage / 100)
                company_paid = int((subscription_totals['paid'] or 0) * company_percentage / 100)
                company_supplied = int(subscription_totals['supplied'] or 0)
                payment, _ = AcademyMonthlyRentPayment.objects.get_or_create(
                    academy=academy,
                    month=month_date,
                )
                payment.expected_amount = company_expected
                payment.paid_amount = company_paid
                payment_fields = ['expected_amount', 'paid_amount', 'updated_at']
                if subscription_queryset.filter(supply_is_recorded=True).exists():
                    if payment.supplied_amount != company_supplied:
                        payment.supplied_date = today if company_supplied else None
                    payment.supplied_amount = company_supplied
                    payment_fields.extend(['supplied_amount', 'supplied_date'])
                payment.save(update_fields=payment_fields)
        messages.success(request, f'تم حفظ اشتراكات {saved_count} لاعب لشهر {selected_month:02d}/{selected_year}.')
        return redirect(subscription_redirect_url())

    subscriptions = {
        subscription.player_id: subscription
        for subscription in AcademyPlayerMonthlySubscription.objects.filter(
            player__academy=academy,
            player__role=AcademyMember.ROLE_PLAYER,
            month=month_date,
        )
    }
    all_rows = []
    for player in all_players:
        subscription = subscriptions.get(player.pk)
        expected_amount = (
            int(subscription.expected_amount or 0)
            if subscription
            else int(player.monthly_subscription or 0)
        )
        paid_amount = int(subscription.paid_amount or 0) if subscription else 0
        supplied_amount = int(subscription.supplied_amount or 0) if subscription else 0
        remaining_amount = max(0, expected_amount - paid_amount)
        all_rows.append({
            'player': player,
            'expected_amount': expected_amount,
            'paid_amount': paid_amount,
            'supplied_amount': supplied_amount,
            'remaining_amount': remaining_amount,
            'is_paid': expected_amount > 0 and paid_amount >= expected_amount,
        })

    totals = {
        'expected': sum(row['expected_amount'] for row in all_rows),
        'paid': sum(row['paid_amount'] for row in all_rows),
        'supplied': sum(row['supplied_amount'] for row in all_rows),
        'remaining': sum(row['remaining_amount'] for row in all_rows),
    }
    subscribed_rows = [row for row in all_rows if row['expected_amount'] > 0]
    player_counts = {
        'subscribed': len(subscribed_rows),
        'paid': sum(row['is_paid'] for row in subscribed_rows),
        'unpaid': sum(not row['is_paid'] for row in subscribed_rows),
    }
    search = request.GET.get('q', '').strip()
    payment_status = request.GET.get('status', '').strip()
    if payment_status not in {'paid', 'due'}:
        payment_status = ''
    rows = all_rows
    if search:
        rows = [row for row in rows if search.casefold() in row['player'].name.casefold()]
    if payment_status == 'paid':
        rows = [row for row in rows if row['is_paid']]
    elif payment_status == 'due':
        rows = [row for row in rows if row['remaining_amount'] > 0]

    default_amount = next(
        (row['expected_amount'] for row in all_rows if row['expected_amount'] > 0),
        0,
    )
    stored_years = list(
        AcademyPlayerMonthlySubscription.objects.filter(player__academy=academy)
        .values_list('month__year', flat=True)
        .distinct()
    )
    year_choices = sorted(set([
        *stored_years,
        *range(today.year - 2, today.year + 3),
        selected_year,
    ]))
    month_choices = [
        (1, 'يناير'), (2, 'فبراير'), (3, 'مارس'), (4, 'أبريل'),
        (5, 'مايو'), (6, 'يونيو'), (7, 'يوليو'), (8, 'أغسطس'),
        (9, 'سبتمبر'), (10, 'أكتوبر'), (11, 'نوفمبر'), (12, 'ديسمبر'),
    ]
    is_revenue_share = academy.subscription_type == 'revenue_share'
    company_share_percentage = max(0, min(100, int(academy.eess_share_percentage or 0)))
    company_share_amount = int(totals['expected'] * company_share_percentage / 100)
    academy_share_amount = totals['expected'] - company_share_amount
    displayed_paid_total = sum(row['paid_amount'] for row in rows)
    return render(request, 'academies/academy_player_subscriptions.html', {
        'academy': academy,
        'subscription_group': subscription_group,
        'restricted_subscription_portal': restricted_portal,
        'rows': rows,
        'totals': totals,
        'selected_year': selected_year,
        'selected_month': selected_month,
        'selected_month_label': ARABIC_MONTH_NAMES[selected_month],
        'displayed_paid_total': displayed_paid_total,
        'year_choices': year_choices,
        'month_choices': month_choices,
        'search': search,
        'payment_status': payment_status,
        'default_amount': default_amount,
        'is_revenue_share': is_revenue_share,
        'player_counts': player_counts,
        'company_share_percentage': company_share_percentage,
        'company_share_amount': company_share_amount,
        'academy_share_percentage': 100 - company_share_percentage,
        'academy_share_amount': academy_share_amount,
    })


@login_required
def academy_member_excel_template(request, academy_id):
    get_object_or_404(Academy, pk=academy_id)
    role = request.GET.get('role', '').strip()
    if role not in {'staff', AcademyMember.ROLE_PLAYER}:
        messages.error(request, 'اختر شاشة المدربين والإداريين أو شاشة اللاعبين أولًا.')
        return redirect('academy_list')
    filename = 'academy_staff_import_template.xlsx' if role == 'staff' else 'academy_players_import_template.xlsx'
    template_path = Path(__file__).resolve().parent / 'excel_templates' / filename
    if not template_path.exists():
        raise Http404
    response = HttpResponse(
        template_path.read_bytes(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
def academy_member_excel_import(request, academy_id):
    academy = get_object_or_404(Academy, pk=academy_id)
    role = request.POST.get('role', '').strip()
    destination = f'/academies/{academy.id}/members/?role={role}'
    if request.method != 'POST' or role not in {'staff', AcademyMember.ROLE_PLAYER}:
        messages.error(request, 'طلب الاستيراد غير صحيح.')
        return redirect('academy_list')
    excel_file = request.FILES.get('excel_file')
    if not excel_file:
        messages.error(request, 'اختر ملف Excel للاستيراد.')
        return redirect(destination)
    if not excel_file.name.lower().endswith('.xlsx'):
        messages.error(request, 'صيغة الملف غير مدعومة. استخدم ملف XLSX.')
        return redirect(destination)
    if excel_file.size > 5 * 1024 * 1024:
        messages.error(request, 'حجم ملف Excel يجب ألا يتجاوز 5 ميجابايت.')
        return redirect(destination)
    try:
        rows = parse_academy_members_xlsx(excel_file, role)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect(destination)
    if not rows:
        messages.warning(request, 'لم يحتوي الملف على صفوف بيانات قابلة للاستيراد.')
        return redirect(destination)
    members = [AcademyMember(academy=academy, **row) for row in rows]
    with transaction.atomic():
        AcademyMember.objects.bulk_create(members)
    unnamed_count = sum(member.name.startswith('بدون اسم - صف ') for member in members)
    messages.success(request, f'تم استيراد {len(members)} عضو بنجاح.')
    if unnamed_count:
        messages.warning(
            request,
            f'تم قبول {unnamed_count} صف بدون اسم، ويمكن استكمال أسمائها من زر تعديل.',
        )
    return redirect(destination)


@login_required
def academy_member_create(request, academy_id):
    academy = get_object_or_404(Academy, pk=academy_id)
    role = request.GET.get('role', '').strip()
    if role in {AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN}:
        role = 'staff'
    if role not in {'staff', AcademyMember.ROLE_PLAYER}:
        messages.error(request, 'اختر نوع العضو من شاشة الأكاديمية.')
        return redirect(f'/academies/{academy.id}/members/')
    form = AcademyMemberForm(request.POST or None, request.FILES or None, fixed_role=role)
    if form.is_valid():
        member = form.save(commit=False)
        member.academy = academy
        member.save()
        destination = f'/academies/{academy.id}/members/?role={role}'
        if request.POST.get('submit_action') == 'generate_qr':
            destination += f'&qr_member={member.pk}'
        return redirect(destination)
    role_singular = {'staff': 'مدرب أو إداري', 'player': 'لاعب'}[role]
    return render(request, 'academies/academy_member_form.html', {
        'form': form, 'title': f'إضافة {role_singular} - {academy.name}',
        'back_url_path': f'/academies/{academy.id}/members/?role={role}',
        'member_role': role,
    })


@login_required
def academy_member_update(request, academy_id, pk):
    academy = get_object_or_404(Academy, pk=academy_id)
    member = get_object_or_404(AcademyMember, pk=pk, academy=academy)
    destination_role = 'staff' if member.role in {AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN} else member.role
    form = AcademyMemberForm(request.POST or None, request.FILES or None, instance=member, fixed_role=destination_role)
    if form.is_valid():
        member = form.save()
        destination = f'/academies/{academy.id}/members/?role={destination_role}'
        if request.POST.get('submit_action') == 'generate_qr':
            destination += f'&qr_member={member.pk}'
        return redirect(destination)
    return render(request, 'academies/academy_member_form.html', {
        'form': form, 'title': f'تعديل {member.get_role_display()} - {academy.name}',
        'back_url_path': f'/academies/{academy.id}/members/?role={destination_role}',
        'member': member, 'member_role': member.role,
    })


@login_required
def academy_member_qr(request, academy_id, pk):
    import qrcode
    from qrcode.image.svg import SvgPathImage

    member = get_object_or_404(AcademyMember.objects.select_related('academy'), pk=pk, academy_id=academy_id)
    details = [
        'EESS Management System',
        f'الأكاديمية: {member.academy.name}',
        f'النوع: {member.get_role_display()}',
        f'الاسم: {member.name}',
    ]
    if member.role in {AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN} and member.job_title:
        details.append(f'الوظيفة: {member.job_title}')
    if member.role == AcademyMember.ROLE_PLAYER and member.birth_date:
        details.append(f'تاريخ الميلاد: {member.birth_date:%d/%m/%Y}')
    details.append(f'المعرف: {member.qr_token}')
    qr = qrcode.QRCode(version=None, box_size=8, border=2)
    qr.add_data('\n'.join(details))
    qr.make(fit=True)
    image = qr.make_image(image_factory=SvgPathImage)
    output = BytesIO()
    image.save(output)
    response = HttpResponse(output.getvalue(), content_type='image/svg+xml')
    response['Cache-Control'] = 'private, max-age=3600'
    return response


@login_required
def academy_id_cards(request):
    if not _can_access_reports(request.user):
        messages.error(request, 'ليس لديك صلاحية عرض كروت التعارف.')
        return redirect('dashboard')

    academy_choices = Academy.objects.select_related('branch').order_by('name')
    try:
        academy_id = int(request.GET.get('academy_id', '') or 0)
    except (TypeError, ValueError):
        academy_id = 0
    academy = academy_choices.filter(pk=academy_id).first() if academy_id else None
    card_group = request.GET.get('card_group', '').strip()
    if card_group not in {'staff', 'player'}:
        card_group = ''
    members = AcademyMember.objects.none()
    if academy and card_group == 'staff':
        members = academy.members.filter(
            role__in=[AcademyMember.ROLE_COACH, AcademyMember.ROLE_ADMIN]
        ).order_by('role', 'name')
    elif academy and card_group == 'player':
        members = academy.members.filter(role=AcademyMember.ROLE_PLAYER).order_by('name')

    app_settings = AppSetting.objects.first()
    company_name = app_settings.company_name if app_settings else 'Egyptian English Sports Services'
    company_short_name = (
        app_settings.company_short_name.strip()
        if app_settings and app_settings.company_short_name and app_settings.company_short_name.strip()
        else _company_short_name(company_name)
    )
    return render(request, 'academies/academy_id_cards.html', {
        'academy_choices': academy_choices,
        'academy': academy,
        'members': members,
        'card_group': card_group,
        'training_year_choices': TRAINING_YEAR_CHOICES,
        'training_year': _selected_training_year(request),
        'company_short_name': company_short_name,
        'app_settings': app_settings,
    })


@login_required
def academy_member_delete(request, academy_id, pk):
    academy = get_object_or_404(Academy, pk=academy_id)
    member = get_object_or_404(AcademyMember, pk=pk, academy=academy)
    if request.method == 'POST':
        member.delete()
        return redirect('academy_member_list', academy_id=academy.id)
    return render(request, 'academies/simple_confirm_delete.html', {'object': member, 'title': 'حذف عضو أكاديمية', 'back_url_path': f'/academies/{academy.id}/members/'})


@login_required
def academy_rent_payments(request):
    if not _can_access_academy_rent(request.user):
        messages.error(request, 'ليس لديك صلاحية عرض الإيجارات الشهرية.')
        return redirect('dashboard')
    year, month, start, end, month_value = _month_bounds(request.GET.get('month'))
    active_branch, all_branches = selected_branch(request)
    rows = _academy_rent_rows(year, month, start, end, None if all_branches else active_branch)
    for row in rows:
        row['entries_count'] = row['payment'].entries.count()
    booking_income_qs = DailyBookingCheckout.objects.filter(income_date__range=(start, end))
    if not all_branches:
        booking_income_qs = booking_income_qs.filter(booking__branch=active_branch)
    totals = {
        'expected': sum(row['expected'] for row in rows),
        'paid': sum(row['paid'] for row in rows),
        'ball_field_paid': sum(row['paid'] for row in rows if row['is_ball_field_academy']),
        'daily_booking_income': booking_income_qs.aggregate(total=Sum('total_amount'))['total'] or 0,
        'remaining': sum(row['remaining'] for row in rows),
        'supplied': sum(row['supplied'] for row in rows),
        'unsupplied': sum(row['unsupplied'] for row in rows),
    }
    deposit_rows = _academy_deposit_rows(rows, date(year, month, 1))
    deposit_totals = {
        'expected': sum(row['total'] for row in deposit_rows),
        'due_this_month': sum(row['due_this_month'] for row in deposit_rows),
        'paid': sum(row['paid'] for row in deposit_rows),
        'remaining': sum(row['remaining'] for row in deposit_rows),
        'supplied': sum(row['supplied'] for row in deposit_rows),
        'unsupplied': sum(row['unsupplied'] for row in deposit_rows),
        'overdue_academies': sum(1 for row in deposit_rows if row['overdue'] > 0),
    }
    return render(request, 'academies/academy_rent_payments.html', {
        'rows': rows,
        'totals': totals,
        'deposit_rows': deposit_rows,
        'deposit_totals': deposit_totals,
        'month_value': month_value,
        'active_branch': active_branch,
        'active_branch_is_all': all_branches,
    })


@login_required
def academy_rent_payment_entries(request, payment_id):
    if not _can_access_academy_rent(request.user):
        messages.error(request, 'ليس لديك صلاحية إدارة دفعات إيجارات الأكاديميات.')
        return redirect('dashboard')
    payment = get_object_or_404(
        AcademyMonthlyRentPayment.objects.select_related('academy', 'academy__branch'),
        pk=payment_id,
    )
    if payment.entries.exists():
        _sync_rent_payment(payment)
    action = request.POST.get('action', '') if request.method == 'POST' else ''

    if action == 'delete_entry':
        entry = get_object_or_404(AcademyRentPaymentEntry, pk=request.POST.get('entry_id'), payment=payment)
        entry.delete()
        _sync_rent_payment(payment)
        messages.success(request, 'تم حذف الحركة المالية وإعادة حساب الإجماليات.')
        return redirect(f"{request.path}?month={payment.month:%Y-%m}")

    if action in {'add_entry', 'save_entries'}:
        prepared = []
        errors = []
        source_entries = [None] if action == 'add_entry' else list(payment.entries.all())
        for entry in source_entries:
            prefix = 'new_' if entry is None else f'entry_{entry.id}_'
            try:
                paid_amount = _posted_amount(request, prefix + 'paid_amount')
                supplied_amount = _posted_amount(request, prefix + 'supplied_amount')
                payment_date = _posted_date(request, prefix + 'payment_date')
                supplied_date = _posted_date(request, prefix + 'supplied_date')
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if paid_amount == 0 and supplied_amount == 0:
                errors.append('أدخل مبلغًا مسددًا أو مبلغًا موردًا للحركة.')
            if paid_amount and not payment_date:
                errors.append('تاريخ السداد مطلوب عند تسجيل مبلغ مسدد.')
            if supplied_amount and not supplied_date:
                errors.append('تاريخ التوريد مطلوب عند تسجيل مبلغ مورد.')
            prepared.append({
                'entry': entry,
                'paid_amount': paid_amount,
                'payment_date': payment_date,
                'supplied_amount': supplied_amount,
                'supplied_date': supplied_date,
                'notes': (request.POST.get(prefix + 'notes') or '').strip(),
            })

        if not errors:
            if action == 'add_entry':
                current_paid = payment.entries.aggregate(total=Sum('paid_amount'))['total'] or 0
                current_supplied = payment.entries.aggregate(total=Sum('supplied_amount'))['total'] or 0
                total_paid = current_paid + prepared[0]['paid_amount']
                total_supplied = current_supplied + prepared[0]['supplied_amount']
            else:
                total_paid = sum(item['paid_amount'] for item in prepared)
                total_supplied = sum(item['supplied_amount'] for item in prepared)
            if total_paid > payment.expected_amount:
                errors.append(
                    f'إجمالي المسدد ({total_paid}) لا يمكن أن يتجاوز المستحق ({payment.expected_amount}).'
                )
            if total_supplied > total_paid:
                errors.append(f'إجمالي المورد ({total_supplied}) لا يمكن أن يتجاوز إجمالي المسدد ({total_paid}).')

        if errors:
            for error in dict.fromkeys(errors):
                messages.error(request, error)
        else:
            with transaction.atomic():
                for item in prepared:
                    entry = item.pop('entry')
                    if entry is None:
                        AcademyRentPaymentEntry.objects.create(
                            payment=payment, recorded_by=request.user, **item
                        )
                    else:
                        for field_name, value in item.items():
                            setattr(entry, field_name, value)
                        entry.recorded_by = request.user
                        entry.save()
                _sync_rent_payment(payment)
            messages.success(
                request,
                'تمت إضافة الدفعة بنجاح.' if action == 'add_entry' else 'تم حفظ تعديلات الحركات المالية.',
            )
        return redirect(f"{request.path}?month={payment.month:%Y-%m}")

    return render(request, 'academies/academy_rent_payment_entries.html', {
        'payment': payment,
        'entries': payment.entries.select_related('recorded_by').all(),
        'back_month': request.GET.get('month', payment.month.strftime('%Y-%m')),
    })


@login_required
def academy_deposit_plan(request, academy_id):
    if not _can_access_academy_rent(request.user):
        messages.error(request, 'ليس لديك صلاحية إدارة تأمينات الأكاديميات.')
        return redirect('dashboard')
    academy = get_object_or_404(Academy.objects.select_related('branch'), pk=academy_id)
    plan = AcademyDepositPlan.objects.filter(academy=academy).prefetch_related('installments').first()
    action = request.POST.get('action', '') if request.method == 'POST' else ''
    initial = None
    if not plan:
        initial = {
            'total_amount': academy.security_deposit or 0,
        }
    form = AcademyDepositPlanForm(
        request.POST if action == 'save_plan' else None,
        instance=plan,
        initial=initial,
    )

    if request.method == 'POST' and action == 'save_plan':
        if form.is_valid():
            paid_total = plan.paid_total if plan else 0
            if form.cleaned_data['total_amount'] < paid_total:
                form.add_error('total_amount', f'المبلغ لا يمكن أن يقل عن إجمالي المسدد ({paid_total}).')
        if form.is_valid():
            with transaction.atomic():
                saved_plan = form.save(commit=False)
                saved_plan.academy = academy
                if not saved_plan.pk:
                    saved_plan.created_by = request.user
                    saved_plan.first_due_month = date(
                        academy.contract_start_date.year, academy.contract_start_date.month, 1
                    )
                    saved_plan.installments_count = 1
                saved_plan.save()
                academy.security_deposit = saved_plan.total_amount
                academy.save(update_fields=['security_deposit'])
            messages.success(request, 'تم حفظ إجمالي مبلغ التأمين بنجاح.')
            return redirect('academy_deposit_plan', academy_id=academy.id)

    if request.method == 'POST' and action == 'add_installment':
        if not plan:
            messages.error(request, 'احفظ إجمالي مبلغ التأمين أولًا.')
            return redirect('academy_deposit_plan', academy_id=academy.id)
        errors = []
        try:
            paid_amount = _posted_amount(request, 'new_paid_amount')
            supplied_amount = _posted_amount(request, 'new_supplied_amount')
            payment_date = _posted_date(request, 'new_payment_date')
            supplied_date = _posted_date(request, 'new_supplied_date')
        except ValueError as exc:
            errors.append(str(exc))
            paid_amount = supplied_amount = 0
            payment_date = supplied_date = None
        if paid_amount <= 0:
            errors.append('قيمة القسط يجب أن تكون أكبر من صفر.')
        if not payment_date:
            errors.append('تاريخ سداد القسط مطلوب.')
        if supplied_amount > paid_amount:
            errors.append('المبلغ المورد لا يمكن أن يتجاوز قيمة القسط المسدد.')
        if supplied_amount and not supplied_date:
            errors.append('تاريخ التوريد مطلوب عند تسجيل مبلغ مورد.')
        if plan.paid_total + paid_amount > plan.total_amount:
            errors.append(f'القسط يتجاوز المبلغ المتبقي من التأمين ({plan.remaining_amount}).')
        if errors:
            for error in dict.fromkeys(errors):
                messages.error(request, error)
            return redirect('academy_deposit_plan', academy_id=academy.id)
        with transaction.atomic():
            AcademyDepositInstallment.objects.create(
                plan=plan,
                installment_number=plan.installments.count() + 1,
                due_month=date(payment_date.year, payment_date.month, 1),
                due_amount=paid_amount,
                paid_amount=paid_amount,
                payment_date=payment_date,
                supplied_amount=supplied_amount,
                supplied_date=supplied_date,
                notes=(request.POST.get('new_notes') or '').strip(),
                paid_recorded_by=request.user,
                supplied_recorded_by=request.user if supplied_amount else None,
            )
            _sync_deposit_plan(plan)
        messages.success(request, 'تمت إضافة قسط التأمين وإعادة حساب المتبقي.')
        return redirect('academy_deposit_plan', academy_id=academy.id)

    if request.method == 'POST' and action == 'delete_installment':
        if not plan:
            return redirect('academy_deposit_plan', academy_id=academy.id)
        installment = get_object_or_404(
            AcademyDepositInstallment, pk=request.POST.get('installment_id'), plan=plan
        )
        installment.delete()
        _sync_deposit_plan(plan)
        messages.success(request, 'تم حذف القسط وإعادة حساب المتبقي.')
        return redirect('academy_deposit_plan', academy_id=academy.id)

    if request.method == 'POST' and action == 'save_installments':
        if not plan:
            return redirect('academy_deposit_plan', academy_id=academy.id)
        prepared, errors = [], []
        for installment in plan.installments.all():
            prefix = f'installment_{installment.id}_'
            try:
                paid_amount = _posted_amount(request, prefix + 'paid_amount')
                supplied_amount = _posted_amount(request, prefix + 'supplied_amount')
                payment_date = _posted_date(request, prefix + 'payment_date')
                supplied_date = _posted_date(request, prefix + 'supplied_date')
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if paid_amount <= 0:
                errors.append(f'قيمة القسط {installment.installment_number} يجب أن تكون أكبر من صفر.')
            if not payment_date:
                errors.append(f'تاريخ سداد القسط {installment.installment_number} مطلوب.')
            if supplied_amount > paid_amount:
                errors.append(f'المورد في القسط {installment.installment_number} أكبر من المسدد.')
            if supplied_amount and not supplied_date:
                errors.append(f'تاريخ توريد القسط {installment.installment_number} مطلوب.')
            prepared.append((
                installment, paid_amount, payment_date, supplied_amount, supplied_date,
                (request.POST.get(prefix + 'notes') or '').strip(),
            ))
        total_paid = sum(item[1] for item in prepared)
        total_supplied = sum(item[3] for item in prepared)
        if total_paid > plan.total_amount:
            errors.append(f'إجمالي الأقساط ({total_paid}) يتجاوز مبلغ التأمين ({plan.total_amount}).')
        if total_supplied > total_paid:
            errors.append('إجمالي المورد لا يمكن أن يتجاوز إجمالي المسدد.')
        if errors:
            for error in dict.fromkeys(errors):
                messages.error(request, error)
            return redirect('academy_deposit_plan', academy_id=academy.id)
        with transaction.atomic():
            for installment, paid_amount, payment_date, supplied_amount, supplied_date, notes in prepared:
                installment.due_amount = paid_amount
                installment.paid_amount = paid_amount
                installment.payment_date = payment_date
                installment.due_month = date(payment_date.year, payment_date.month, 1)
                installment.supplied_amount = supplied_amount
                installment.supplied_date = supplied_date
                installment.notes = notes
                installment.paid_recorded_by = request.user
                if supplied_amount:
                    installment.supplied_recorded_by = request.user
                installment.save()
            _sync_deposit_plan(plan)
        messages.success(request, 'تم حفظ تعديلات أقساط التأمين.')
        return redirect('academy_deposit_plan', academy_id=academy.id)

    installments = list(plan.installments.select_related('paid_recorded_by', 'supplied_recorded_by')) if plan else []
    return render(request, 'academies/academy_deposit_plan.html', {
        'academy': academy,
        'plan': plan,
        'form': form,
        'installments': installments,
        'back_month': request.GET.get('month', ''),
    })

@login_required
def job_title_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    q = request.GET.get('q', '').strip()
    jobs = JobTitle.objects.all()
    if q:
        jobs = jobs.filter(Q(name__icontains=q) | Q(notes__icontains=q))
    return render(request, 'academies/job_title_list.html', {'jobs': jobs, 'q': q})

@login_required
def job_title_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    form = JobTitleForm(request.POST or None)
    if form.is_valid():
        form.save()
        return redirect('job_title_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'إضافة وظيفة متاحة', 'back_url': 'job_title_list'})

@login_required
def job_title_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    job = get_object_or_404(JobTitle, pk=pk)
    form = JobTitleForm(request.POST or None, instance=job)
    if form.is_valid():
        form.save()
        Employee.objects.filter(job_title=job.name).update(salary=job.base_salary)
        return redirect('job_title_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'تعديل وظيفة متاحة', 'back_url': 'job_title_list'})

@login_required
def job_title_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    job = get_object_or_404(JobTitle, pk=pk)
    if request.method == 'POST':
        job.delete()
        return redirect('job_title_list')
    return render(request, 'academies/simple_confirm_delete.html', {'object': job, 'title': 'حذف وظيفة متاحة', 'back_url': 'job_title_list'})

@login_required
def bonus_tier_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    tiers = BonusTier.objects.select_related('job_title').all()
    return render(request, 'academies/bonus_tier_list.html', {'tiers': tiers})

@login_required
def bonus_tier_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    form = BonusTierForm(request.POST or None)
    if form.is_valid():
        form.save()
        return redirect('bonus_tier_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'إضافة شريحة بونص', 'back_url': 'bonus_tier_list'})

@login_required
def bonus_tier_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    tier = get_object_or_404(BonusTier, pk=pk)
    form = BonusTierForm(request.POST or None, instance=tier)
    if form.is_valid():
        form.save()
        return redirect('bonus_tier_list')
    return render(request, 'academies/simple_form.html', {'form': form, 'title': 'تعديل شريحة بونص', 'back_url': 'bonus_tier_list'})

@login_required
def bonus_tier_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية الإعدادات.')
        return redirect('dashboard')
    tier = get_object_or_404(BonusTier, pk=pk)
    if request.method == 'POST':
        tier.delete()
        return redirect('bonus_tier_list')
    return render(request, 'academies/simple_confirm_delete.html', {'object': tier, 'title': 'حذف شريحة بونص', 'back_url': 'bonus_tier_list'})


@login_required
def user_list(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية إدارة المستخدمين.')
        return redirect('dashboard')
    q = request.GET.get('q', '').strip()
    users = User.objects.all().order_by('username')
    if q:
        users = users.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(email__icontains=q))
    for u in users:
        _ensure_user_profile(u)
    return render(request, 'academies/user_list.html', {'users': users, 'q': q})


def _permission_detail_context(profile=None):
    saved_buttons = (getattr(profile, 'button_permissions', {}) or {}) if profile else {}
    saved_reports = (getattr(profile, 'report_permissions', {}) or {}) if profile else {}
    modules = []
    for module in SIDEBAR_PERMISSION_MODULES:
        item = module.copy()
        selected = set(saved_buttons.get(module['key'], []))
        item['button_options'] = [
            {'name': button, 'checked': button in selected}
            for button in module['buttons']
        ]
        modules.append(item)
    return {
        'permission_modules': modules,
        'report_type_options': [
            {'key': key, 'label': label, 'checked': bool(
                saved_reports.get(key)
                or (key == 'academies' and (saved_reports.get('board_members') or saved_reports.get('shareholders')))
                or (profile and getattr(profile, REPORT_PERMISSION_FIELDS.get(key, ''), False))
                or (key == 'academies' and profile and profile.can_report_shareholders)
            )}
            for key, label in REPORT_TYPE_OPTIONS
        ],
    }


def _apply_permission_details_from_post(profile, post_data):
    button_permissions = {}
    for module in SIDEBAR_PERMISSION_MODULES:
        selected_buttons = post_data.getlist(f'buttons_{module["key"]}')
        button_permissions[module['key']] = selected_buttons
    profile.button_permissions = button_permissions
    profile.report_permissions = {
        report_key: (f'report_{report_key}' in post_data)
        for report_key, _ in REPORT_TYPE_OPTIONS
    }

@login_required
def user_create(request):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية إدارة المستخدمين.')
        return redirect('dashboard')
    form = EESSUserForm(request.POST or None)
    permission_form = EESSPermissionForm(request.POST or None)
    if form.is_valid() and permission_form.is_valid():
        user = form.save()
        profile = permission_form.save(commit=False)
        profile.user = user
        _apply_permission_details_from_post(profile, request.POST)
        profile.save()
        messages.success(request, 'تم إضافة المستخدم وتحديد صلاحياته.')
        return redirect('user_list')
    context = {'form': form, 'permission_form': permission_form, 'title': 'إضافة مستخدم'}
    context.update(_permission_detail_context())
    return render(request, 'academies/user_form.html', context)

@login_required
def user_update(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية إدارة المستخدمين.')
        return redirect('dashboard')
    user = get_object_or_404(User, pk=pk)
    profile = _ensure_user_profile(user)
    form = EESSUserUpdateForm(request.POST or None, instance=user)
    permission_form = EESSPermissionForm(request.POST or None, instance=profile)
    if form.is_valid() and permission_form.is_valid():
        form.save()
        saved_profile = permission_form.save(commit=False)
        _apply_permission_details_from_post(saved_profile, request.POST)
        saved_profile.save()
        messages.success(request, 'تم تعديل المستخدم وصلاحياته.')
        return redirect('user_list')
    context = {'form': form, 'permission_form': permission_form, 'title': 'تعديل مستخدم'}
    context.update(_permission_detail_context(profile))
    return render(request, 'academies/user_form.html', context)

@login_required
def user_delete(request, pk):
    if not _can_manage_users(request.user):
        messages.error(request, 'ليس لديك صلاحية إدارة المستخدمين.')
        return redirect('dashboard')
    user = get_object_or_404(User, pk=pk)
    if request.method == 'POST':
        if user == request.user:
            messages.error(request, 'لا يمكن حذف المستخدم الحالي.')
        else:
            user.delete()
            messages.success(request, 'تم حذف المستخدم.')
        return redirect('user_list')
    return render(request, 'academies/simple_confirm_delete.html', {'object': user, 'title': 'حذف مستخدم', 'back_url': 'user_list'})
