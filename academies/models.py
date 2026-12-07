from calendar import monthrange
from decimal import Decimal
import base64
import datetime
import json
import uuid
from django.db import models
from django.contrib.auth.models import User
from .constants import WEEKDAY_AR


def split_values(value):
    if not value:
        return []
    return [item.strip() for item in str(value).split(',') if item.strip()]


def image_data_uri(data, content_type=''):
    if not data:
        return ''
    encoded = base64.b64encode(bytes(data)).decode('ascii')
    return f'data:{content_type or "image/jpeg"};base64,{encoded}'


class AppSetting(models.Model):
    program_name = models.CharField(max_length=200, default='EESS Management System', verbose_name='اسم البرنامج')
    company_name = models.CharField(max_length=250, default='Egyptian English Sports Services', verbose_name='اسم الشركة باللغة الإنجليزية')
    company_short_name = models.CharField(max_length=100, blank=True, default='EESS', verbose_name='الاسم المختصر للشركة')
    company_name_ar = models.CharField(max_length=250, blank=True, default='', verbose_name='اسم الشركة باللغة العربية')
    company_logo = models.FileField(upload_to='branding/', blank=True, verbose_name='لوجو الشركة')
    main_screen_image = models.FileField(upload_to='branding/', blank=True, verbose_name='صورة الشاشة الرئيسية')
    company_logo_data = models.BinaryField(null=True, blank=True, editable=False)
    company_logo_content_type = models.CharField(max_length=100, blank=True, editable=False)
    company_logo_name = models.CharField(max_length=255, blank=True, editable=False)
    main_screen_image_data = models.BinaryField(null=True, blank=True, editable=False)
    main_screen_image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    main_screen_image_name = models.CharField(max_length=255, blank=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'إعدادات البرنامج'
        verbose_name_plural = 'إعدادات البرنامج'

    def __str__(self):
        return self.program_name

    @property
    def company_logo_data_uri(self):
        return image_data_uri(self.company_logo_data, self.company_logo_content_type)

    @property
    def main_screen_image_data_uri(self):
        return image_data_uri(self.main_screen_image_data, self.main_screen_image_content_type)

    @classmethod
    def current(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class WebsiteSetting(models.Model):
    hero_title_ar = models.CharField(max_length=250, default='نصنع أبطال المستقبل', verbose_name='العنوان الرئيسي بالعربية')
    hero_title_en = models.CharField(max_length=250, default="Building Tomorrow's Champions", verbose_name='العنوان الرئيسي بالإنجليزية')
    hero_text = models.TextField(blank=True, verbose_name='النص التعريفي الرئيسي')
    hero_text_en = models.TextField(blank=True, verbose_name='النص التعريفي الرئيسي بالإنجليزية')
    about_title = models.CharField(max_length=250, default='رياضة باحترافية.. مستقبل بلا حدود', verbose_name='عنوان نبذة الشركة')
    about_title_en = models.CharField(max_length=250, blank=True, verbose_name='عنوان نبذة الشركة بالإنجليزية')
    about_text = models.TextField(blank=True, verbose_name='نبذة عن الشركة')
    about_text_en = models.TextField(blank=True, verbose_name='نبذة عن الشركة بالإنجليزية')
    hero_image = models.FileField(upload_to='website/', blank=True, verbose_name='صورة الواجهة الرئيسية')
    about_image = models.FileField(upload_to='website/', blank=True, verbose_name='صورة قسم نبذة عنا')
    phone = models.CharField(max_length=60, blank=True, verbose_name='رقم الهاتف')
    email = models.EmailField(blank=True, verbose_name='البريد الإلكتروني')
    address = models.CharField(max_length=300, blank=True, verbose_name='العنوان')
    address_en = models.CharField(max_length=300, blank=True, verbose_name='العنوان بالإنجليزية')
    whatsapp = models.CharField(max_length=60, blank=True, verbose_name='رقم واتساب')
    location_url = models.URLField(max_length=1000, blank=True, verbose_name='رابط موقع الشركة على الخريطة')
    facebook_url = models.URLField(blank=True, verbose_name='رابط فيسبوك')
    instagram_url = models.URLField(blank=True, verbose_name='رابط إنستجرام')
    youtube_url = models.URLField(blank=True, verbose_name='رابط يوتيوب')
    footer_text = models.CharField(max_length=300, blank=True, verbose_name='نص أسفل الموقع')
    footer_text_en = models.CharField(max_length=300, blank=True, verbose_name='نص أسفل الموقع بالإنجليزية')
    is_published = models.BooleanField(default=True, verbose_name='نشر الموقع للزوار')
    hero_image_data = models.BinaryField(null=True, blank=True, editable=False)
    hero_image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    hero_image_name = models.CharField(max_length=255, blank=True, editable=False)
    about_image_data = models.BinaryField(null=True, blank=True, editable=False)
    about_image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    about_image_name = models.CharField(max_length=255, blank=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'إعدادات الموقع الإلكتروني'
        verbose_name_plural = 'إعدادات الموقع الإلكتروني'

    def __str__(self):
        return 'إعدادات الموقع الإلكتروني'

    @property
    def hero_image_data_uri(self):
        return image_data_uri(self.hero_image_data, self.hero_image_content_type)

    @property
    def about_image_data_uri(self):
        return image_data_uri(self.about_image_data, self.about_image_content_type)

    @classmethod
    def current(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Branch(models.Model):
    security_closing_time = models.TimeField(null=True, blank=True, verbose_name='موعد انتهاء العمل — تنبيه الزوار للأمن')
    security_arrival_lead_minutes = models.PositiveSmallIntegerField(default=30, verbose_name='إظهار اللاعبين قبل التدريب بالدقائق')
    cafeteria_cash_adjustment = models.IntegerField(
        default=0,
        editable=False,
        verbose_name='تسوية رصيد كاش الكافيتريا',
    )
    name = models.CharField(max_length=200, verbose_name='اسم الفرع')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='اسم الفرع بالإنجليزية للموقع')
    short_name = models.CharField(max_length=100, blank=True, verbose_name='الاسم المختصر للفرع')
    location = models.CharField(max_length=250, blank=True, verbose_name='الموقع')
    location_en = models.CharField(max_length=250, blank=True, verbose_name='الموقع بالإنجليزية')
    logo = models.FileField(upload_to='branches/logos/', blank=True, verbose_name='لوجو الفرع')
    image = models.FileField(upload_to='branches/images/', blank=True, verbose_name='صورة الفرع الرئيسية')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    website_description = models.TextField(blank=True, verbose_name='نبذة الفرع على الموقع')
    website_description_en = models.TextField(blank=True, verbose_name='نبذة الفرع بالإنجليزية على الموقع')
    is_published_on_website = models.BooleanField(default=True, verbose_name='إظهار الفرع على الموقع')
    logo_data = models.BinaryField(null=True, blank=True, editable=False)
    logo_content_type = models.CharField(max_length=100, blank=True, editable=False)
    logo_name = models.CharField(max_length=255, blank=True, editable=False)
    image_data = models.BinaryField(null=True, blank=True, editable=False)
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'فرع'
        verbose_name_plural = 'الأفرع'

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return self.short_name.strip() if self.short_name and self.short_name.strip() else self.name

    @property
    def logo_data_uri(self):
        return image_data_uri(self.logo_data, self.logo_content_type)

    @property
    def image_data_uri(self):
        return image_data_uri(self.image_data, self.image_content_type)


class BranchGalleryImage(models.Model):
    branch = models.ForeignKey(
        Branch,
        on_delete=models.CASCADE,
        related_name='gallery_images',
        verbose_name='الفرع',
    )
    image = models.FileField(upload_to='branches/gallery/', verbose_name='الصورة الإضافية')
    caption = models.CharField(max_length=250, verbose_name='شرح الصورة (سطر واحد)')
    image_data = models.BinaryField(null=True, blank=True, editable=False)
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'صورة إضافية للفرع'
        verbose_name_plural = 'صور الفرع الإضافية'

    def __str__(self):
        return f'{self.branch.display_name} - {self.caption}'

    @property
    def image_data_uri(self):
        return image_data_uri(self.image_data, self.image_content_type)


class Facility(models.Model):
    FACILITY_TYPES = [
        ('field', 'ملعب'),
        ('hall', 'صالة رياضية'),
        ('other', 'أخرى'),
    ]
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name='facilities', verbose_name='الفرع')
    name = models.CharField(max_length=200, verbose_name='اسم الملعب / الصالة')
    facility_type = models.CharField(max_length=20, choices=FACILITY_TYPES, default='field', verbose_name='النوع')
    hourly_rent = models.PositiveIntegerField(default=0, verbose_name='قيمة إيجار الساعة')
    daily_rent = models.PositiveIntegerField(default=0, verbose_name='قيمة إيجار اليوم')
    image = models.FileField(upload_to='facilities/', blank=True, verbose_name='الصورة')
    image_data = models.BinaryField(null=True, blank=True, editable=False)
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['branch__name', 'name']
        verbose_name = 'ملعب / صالة'
        verbose_name_plural = 'الملاعب والصالات'

    def __str__(self):
        return f'{self.branch} - {self.name}'


class FacilityGalleryImage(models.Model):
    facility = models.ForeignKey(
        Facility,
        on_delete=models.CASCADE,
        related_name='gallery_images',
        verbose_name='الملعب / الصالة',
    )
    image = models.FileField(upload_to='facilities/gallery/', verbose_name='الصورة')
    caption = models.CharField(max_length=250, verbose_name='التعليق أسفل الصورة')
    image_data = models.BinaryField(null=True, blank=True, editable=False)
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'صورة ملعب / صالة'
        verbose_name_plural = 'صور الملاعب والصالات'

    def __str__(self):
        return f'{self.facility} - {self.caption}'

    @property
    def image_data_uri(self):
        return image_data_uri(self.image_data, self.image_content_type)


class SportActivityMedia(models.Model):
    name = models.CharField(max_length=200, verbose_name='اسم الرياضة / النشاط')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='اسم الرياضة / النشاط بالإنجليزية')
    image = models.FileField(upload_to='sports/', blank=True, verbose_name='الصورة')
    description = models.TextField(blank=True, verbose_name='وصف مختصر')
    description_en = models.TextField(blank=True, verbose_name='الوصف المختصر بالإنجليزية')
    is_active = models.BooleanField(default=True, verbose_name='نشط')
    image_data = models.BinaryField(null=True, blank=True, editable=False)
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'صورة رياضة / نشاط'
        verbose_name_plural = 'صور الرياضات والأنشطة'

    def __str__(self):
        return self.name

    @property
    def image_data_uri(self):
        return image_data_uri(self.image_data, self.image_content_type)


class Activity(models.Model):
    INCOME_FIXED = 'fixed'
    INCOME_VARIABLE = 'variable'
    INCOME_REVENUE_SHARE = 'revenue_share'
    INCOME_CHOICES = [
        (INCOME_FIXED, 'قيمة ثابتة'),
        (INCOME_VARIABLE, 'قيمة متغيرة حسب الأيام والساعات'),
        (INCOME_REVENUE_SHARE, 'نسبة مشاركة من اشتراكات اللاعبين'),
    ]
    name = models.CharField(max_length=200, unique=True, verbose_name='اسم النشاط')
    training_places = models.CharField(max_length=500, blank=True, verbose_name='أماكن التدريب المتاحة')
    income_type = models.CharField(max_length=30, choices=INCOME_CHOICES, default=INCOME_FIXED, verbose_name='نوع الدخل')
    eess_share_percentage = models.PositiveIntegerField(default=0, verbose_name='نسبة EESS من الاشتراكات %')
    is_active = models.BooleanField(default=True, verbose_name='نشط')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'نشاط متاح'
        verbose_name_plural = 'الأنشطة المتاحة'

    def __str__(self):
        return self.name

    @property
    def training_places_list(self):
        return split_values(self.training_places)


class Academy(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='academies', verbose_name='الفرع')
    name = models.CharField(max_length=200, verbose_name='اسم الأكاديمية')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='اسم الأكاديمية بالإنجليزية للموقع')
    logo_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات لوجو الأكاديمية')
    logo_content_type = models.CharField(max_length=100, blank=True, editable=False, verbose_name='نوع ملف لوجو الأكاديمية')
    logo_name = models.CharField(max_length=255, blank=True, editable=False, verbose_name='اسم ملف لوجو الأكاديمية')
    website_image_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات صورة الأكاديمية للموقع')
    website_image_content_type = models.CharField(max_length=100, blank=True, editable=False, verbose_name='نوع صورة الأكاديمية للموقع')
    website_image_name = models.CharField(max_length=255, blank=True, editable=False, verbose_name='اسم صورة الأكاديمية للموقع')
    sport_activity = models.CharField(max_length=150, verbose_name='النشاط الرياضي')
    sport_activity_en = models.CharField(max_length=150, blank=True, verbose_name='النشاط الرياضي بالإنجليزية للموقع')
    company_name = models.CharField(max_length=200, verbose_name='اسم الشركة')
    manager_name = models.CharField(max_length=200, verbose_name='اسم مدير الأكاديمية')
    manager_name_en = models.CharField(max_length=200, blank=True, verbose_name='اسم مدير الأكاديمية بالإنجليزية')
    manager_national_id = models.CharField(max_length=50, blank=True, verbose_name='الرقم القومي لمدير الأكاديمية')
    manager_phone = models.CharField(max_length=50, verbose_name='رقم الهاتف')
    manager_photo_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات صورة مدير الأكاديمية')
    manager_photo_content_type = models.CharField(max_length=100, blank=True, editable=False, verbose_name='نوع صورة مدير الأكاديمية')
    manager_photo_name = models.CharField(max_length=255, blank=True, editable=False, verbose_name='اسم صورة مدير الأكاديمية')
    manager_bio = models.TextField(blank=True, verbose_name='نبذة عن مدير الأكاديمية')
    manager_bio_en = models.TextField(blank=True, verbose_name='نبذة عن مدير الأكاديمية بالإنجليزية')
    operation_place = models.CharField(max_length=500, verbose_name='مكان التدريب')
    contract_start_date = models.DateField(verbose_name='بداية التعاقد')
    contract_end_date = models.DateField(verbose_name='نهاية التعاقد')
    subscription_type = models.CharField(max_length=20, default='fixed', verbose_name='نوع الاشتراك')
    monthly_subscription = models.PositiveIntegerField(default=0, verbose_name='قيمة الاشتراك الثابت')
    fixed_monthly_rents = models.JSONField(default=dict, blank=True, verbose_name='قيم الإيجار الشهري الثابت')
    variable_rent_type = models.CharField(max_length=20, blank=True, verbose_name='نوع القيمة المتغيرة')
    variable_rent_value = models.PositiveIntegerField(default=0, verbose_name='قيمة الإيجار')
    eess_share_percentage = models.PositiveIntegerField(default=0, verbose_name='نسبة EESS من اشتراكات اللاعبين %')
    security_deposit = models.PositiveIntegerField(default=0, verbose_name='مبلغ التأمين')
    training_days = models.CharField(max_length=250, blank=True, verbose_name='أيام التدريب')
    training_hours = models.TextField(blank=True, verbose_name='ساعات التدريب الأساسية')
    training_schedule = models.JSONField(default=list, blank=True, verbose_name='جدول التدريب التفصيلي')
    training_schedule_effective_date = models.DateField(
        null=True, blank=True, verbose_name='تاريخ تطبيق جدول التدريب الحالي',
    )
    training_schedule_history = models.JSONField(
        default=list, blank=True, verbose_name='سجل جداول التدريب السابقة',
    )
    has_extra_hours = models.BooleanField(default=False, verbose_name='إضافة ساعات تدريب إضافية')
    extra_training_days = models.CharField(max_length=250, blank=True, verbose_name='أيام التدريب الإضافية')
    extra_training_place = models.CharField(max_length=500, blank=True, verbose_name='مكان التدريب الإضافي')
    extra_training_hours = models.TextField(blank=True, verbose_name='ساعات التدريب الإضافية')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    website_description = models.TextField(blank=True, verbose_name='نبذة الأكاديمية على الموقع')
    website_description_en = models.TextField(blank=True, verbose_name='نبذة الأكاديمية بالإنجليزية على الموقع')
    is_published_on_website = models.BooleanField(default=True, verbose_name='إظهار الأكاديمية على الموقع')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'أكاديمية'
        verbose_name_plural = 'الأكاديميات'

    def __str__(self):
        return self.name

    @property
    def operation_places_list(self):
        return split_values(self.operation_place)

    @property
    def logo_data_uri(self):
        if not self.logo_data:
            return ''
        content_type = self.logo_content_type or 'image/png'
        encoded = base64.b64encode(bytes(self.logo_data)).decode('ascii')
        return f'data:{content_type};base64,{encoded}'

    @property
    def training_hours_list(self):
        return split_values(self.training_hours)

    @property
    def training_days_list(self):
        return split_values(self.training_days)

    def training_schedule_for_date(self, selected_date):
        """Return the schedule version effective on a specific calendar date."""
        versions = []
        for item in self.training_schedule_history or []:
            if not isinstance(item, dict) or not isinstance(item.get('schedule'), list):
                continue
            try:
                effective_date = datetime.date.fromisoformat(str(item.get('effective_date') or ''))
            except (TypeError, ValueError):
                continue
            versions.append((effective_date, item['schedule']))
        current_effective = self.training_schedule_effective_date or self.contract_start_date
        versions.append((current_effective, self.training_schedule or []))
        eligible = [item for item in versions if item[0] <= selected_date]
        if eligible:
            return max(eligible, key=lambda item: item[0])[1]
        return min(versions, key=lambda item: item[0])[1] if versions else []

    def training_schedules_between(self, start_date, end_date):
        dates = {start_date}
        for item in self.training_schedule_history or []:
            if not isinstance(item, dict):
                continue
            try:
                effective_date = datetime.date.fromisoformat(str(item.get('effective_date') or ''))
            except (TypeError, ValueError):
                continue
            if start_date <= effective_date <= end_date:
                dates.add(effective_date)
        current_effective = self.training_schedule_effective_date or self.contract_start_date
        if start_date <= current_effective <= end_date:
            dates.add(current_effective)
        schedules = []
        seen = set()
        for selected_date in sorted(dates):
            schedule = self.training_schedule_for_date(selected_date)
            marker = json.dumps(schedule, ensure_ascii=False, sort_keys=True)
            if marker not in seen:
                seen.add(marker)
                schedules.append(schedule)
        return schedules

    @property
    def extra_training_hours_list(self):
        return split_values(self.extra_training_hours)

    def training_days_count_in_month(self, year, month):
        days = set(split_values(self.training_days))
        if not days:
            return 0
        count = 0
        for day_number in range(1, monthrange(year, month)[1] + 1):
            current = datetime.date(year, month, day_number)
            if WEEKDAY_AR[current.weekday()] in days:
                count += 1
        return count

    def extra_training_days_count_in_month(self, year, month):
        days = set(split_values(self.extra_training_days))
        if not days:
            days = set(split_values(self.training_days))
        if not days:
            return 0
        count = 0
        for day_number in range(1, monthrange(year, month)[1] + 1):
            current = datetime.date(year, month, day_number)
            if WEEKDAY_AR[current.weekday()] in days:
                count += 1
        return count

    def calculate_variable_monthly_rent(self, year, month):
        if self.subscription_type != 'variable':
            return self.fixed_rent_for_month(year, month) if self.subscription_type == 'fixed' else self.monthly_subscription

        rent_value = Decimal(self.variable_rent_value or 0)
        base_days_count = self.training_days_count_in_month(year, month)
        extra_days_count = self.extra_training_days_count_in_month(year, month) if self.has_extra_hours else 0

        if self.variable_rent_type == 'hour':
            base_slots_count = len(self.training_hours_list)
            extra_slots_count = len(self.extra_training_hours_list) if self.has_extra_hours else 0
            base_total = base_days_count * base_slots_count
            extra_total = extra_days_count * extra_slots_count
            return int(rent_value * Decimal(base_total + extra_total))

        if self.variable_rent_type == 'day':
            # في حالة إيجار اليوم، يتم حساب الأيام الأساسية، وتضاف الأيام الإضافية فقط إذا كانت مختلفة عن الأيام الأساسية.
            base_days = set(split_values(self.training_days))
            extra_days = set(split_values(self.extra_training_days)) if self.has_extra_hours else set()
            if extra_days and extra_days != base_days:
                return int(rent_value * Decimal(base_days_count + extra_days_count))
            return int(rent_value * Decimal(base_days_count))

        return 0

    def fixed_rent_for_month(self, year, month):
        if self.subscription_type != 'fixed':
            return int(self.monthly_subscription or 0)
        value = (self.fixed_monthly_rents or {}).get(str(int(month)))
        if value is None:
            return int(self.monthly_subscription or 0)
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return int(self.monthly_subscription or 0)

    @property
    def fixed_rent_total(self):
        if self.fixed_monthly_rents:
            return sum(self.fixed_rent_for_month(2000, month) for month in range(1, 13))
        return int(self.monthly_subscription or 0) * 12


class AcademyMember(models.Model):
    ROLE_COACH = 'coach'
    ROLE_ADMIN = 'admin'
    ROLE_PLAYER = 'player'
    ROLE_CHOICES = [
        (ROLE_COACH, 'مدرب'),
        (ROLE_ADMIN, 'إداري'),
        (ROLE_PLAYER, 'لاعب'),
    ]
    academy = models.ForeignKey(Academy, on_delete=models.CASCADE, related_name='members', verbose_name='الأكاديمية')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, verbose_name='النوع')
    name = models.CharField(max_length=200, verbose_name='الاسم')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='الاسم بالإنجليزية للموقع')
    phone = models.CharField(max_length=50, blank=True, verbose_name='رقم الهاتف')
    national_id = models.CharField(max_length=50, blank=True, verbose_name='الرقم القومي')
    job_title = models.CharField(max_length=200, blank=True, verbose_name='الوظيفة')
    job_title_en = models.CharField(max_length=200, blank=True, verbose_name='الوظيفة بالإنجليزية للموقع')
    birth_date = models.DateField(null=True, blank=True, verbose_name='تاريخ الميلاد')
    monthly_subscription = models.PositiveIntegerField(default=0, verbose_name='الاشتراك الشهري للاعب')
    photo_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات الصورة')
    photo_content_type = models.CharField(max_length=100, blank=True, editable=False, verbose_name='نوع ملف الصورة')
    photo_name = models.CharField(max_length=255, blank=True, editable=False, verbose_name='اسم ملف الصورة')
    qr_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, verbose_name='معرف QR')
    is_active = models.BooleanField(default=True, verbose_name='نشط')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    website_bio = models.TextField(blank=True, verbose_name='نبذة المدرب على الموقع')
    website_bio_en = models.TextField(blank=True, verbose_name='نبذة المدرب بالإنجليزية على الموقع')
    is_published_on_website = models.BooleanField(default=True, verbose_name='إظهار العضو على الموقع')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['academy__name', 'role', 'name']
        verbose_name = 'عضو أكاديمية'
        verbose_name_plural = 'مدربين وإداريين ولاعبين الأكاديميات'

    def __str__(self):
        return f'{self.name} - {self.academy}'

    @property
    def photo_data_uri(self):
        if not self.photo_data:
            return ''
        content_type = self.photo_content_type or 'image/jpeg'
        encoded = base64.b64encode(bytes(self.photo_data)).decode('ascii')
        return f'data:{content_type};base64,{encoded}'


class AcademyTrainingGroup(models.Model):
    academy = models.ForeignKey(
        Academy, on_delete=models.CASCADE, related_name='training_groups', verbose_name='الأكاديمية',
    )
    name = models.CharField(max_length=200, verbose_name='اسم المجموعة')
    training_days = models.JSONField(default=list, verbose_name='أيام التدريب')
    training_times = models.JSONField(default=dict, blank=True, verbose_name='مواعيد التدريب')
    players = models.ManyToManyField(
        AcademyMember, through='AcademyTrainingGroupPlayer', related_name='training_groups',
        verbose_name='اللاعبون',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['academy__name', 'name', 'id']
        constraints = [
            models.UniqueConstraint(fields=['academy', 'name'], name='unique_academy_training_group_name'),
        ]
        verbose_name = 'مجموعة تدريب'
        verbose_name_plural = 'مجموعات التدريب'

    @property
    def training_days_display(self):
        labels = dict((number, label) for number, label in WEEKDAY_AR.items())
        return '، '.join(labels.get(int(day), str(day)) for day in self.training_days)

    @property
    def training_schedule_display(self):
        parts = []
        for day in self.training_days:
            day_number = int(day)
            timing = self.training_times.get(str(day_number), {})
            label = WEEKDAY_AR.get(day_number, str(day_number))
            if timing.get('start') and timing.get('end'):
                parts.append(f"{label}: {timing['start']} - {timing['end']}")
            else:
                parts.append(label)
        return '، '.join(parts)

    def sessions_count_in_month(self, year, month):
        selected_days = {int(day) for day in self.training_days}
        return sum(
            1 for day_number in range(1, monthrange(year, month)[1] + 1)
            if datetime.date(year, month, day_number).weekday() in selected_days
        )

    def __str__(self):
        return f'{self.name} - {self.academy}'


class AcademyTrainingGroupPlayer(models.Model):
    group = models.ForeignKey(
        AcademyTrainingGroup, on_delete=models.CASCADE, related_name='player_assignments',
        verbose_name='المجموعة',
    )
    player = models.ForeignKey(
        AcademyMember, on_delete=models.CASCADE, related_name='group_assignments',
        limit_choices_to={'role': AcademyMember.ROLE_PLAYER}, verbose_name='اللاعب',
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['player__name', 'id']
        constraints = [
            models.UniqueConstraint(fields=['group', 'player'], name='unique_player_in_training_group'),
        ]
        verbose_name = 'تسكين لاعب في مجموعة'
        verbose_name_plural = 'تسكين اللاعبين في المجموعات'

    def __str__(self):
        return f'{self.player} - {self.group}'


class AcademyTrainingAttendance(models.Model):
    group = models.ForeignKey(
        AcademyTrainingGroup, on_delete=models.CASCADE, related_name='attendance_records',
        verbose_name='المجموعة',
    )
    player = models.ForeignKey(
        AcademyMember, on_delete=models.CASCADE, related_name='training_attendance_records',
        limit_choices_to={'role': AcademyMember.ROLE_PLAYER}, verbose_name='اللاعب',
    )
    attendance_date = models.DateField(verbose_name='تاريخ التدريب')
    is_present = models.BooleanField(default=False, verbose_name='حاضر')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['attendance_date', 'player__name', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['group', 'player', 'attendance_date'],
                name='unique_group_player_attendance_date',
            ),
        ]
        verbose_name = 'حضور لاعب'
        verbose_name_plural = 'حضور وغياب اللاعبين'

    def __str__(self):
        return f'{self.player} - {self.group} - {self.attendance_date:%Y-%m-%d}'


class AcademyPlayerMonthlySubscription(models.Model):
    player = models.ForeignKey(
        AcademyMember,
        on_delete=models.CASCADE,
        related_name='monthly_subscriptions',
        limit_choices_to={'role': AcademyMember.ROLE_PLAYER},
        verbose_name='اللاعب',
    )
    month = models.DateField(verbose_name='الشهر')
    expected_amount = models.PositiveIntegerField(default=0, verbose_name='مبلغ الاشتراك')
    paid_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المسدد')
    supplied_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المورد للشركة')
    supply_is_recorded = models.BooleanField(default=False, verbose_name='تم تسجيل المبلغ المورد')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['player', 'month'],
                name='unique_player_monthly_subscription',
            ),
            models.CheckConstraint(
                condition=models.Q(supplied_amount__lte=models.F('paid_amount')),
                name='player_sub_supply_lte_paid',
            ),
        ]
        ordering = ['month', 'player__name']
        verbose_name = 'اشتراك شهري للاعب'
        verbose_name_plural = 'الاشتراكات الشهرية للاعبين'

    @property
    def remaining_amount(self):
        return max(0, int(self.expected_amount or 0) - int(self.paid_amount or 0))

    @property
    def is_paid(self):
        return int(self.expected_amount or 0) > 0 and int(self.paid_amount or 0) >= int(self.expected_amount or 0)

    @property
    def unsupplied_amount(self):
        return max(0, int(self.paid_amount or 0) - int(self.supplied_amount or 0))

    def __str__(self):
        return f'{self.player} - {self.month:%Y-%m}'


class SecurityMovement(models.Model):
    MOVEMENT_ENTRY = 'entry'
    MOVEMENT_EXIT = 'exit'
    MOVEMENT_CHOICES = [
        (MOVEMENT_ENTRY, 'دخول'),
        (MOVEMENT_EXIT, 'خروج'),
    ]
    PERSON_STAFF = 'staff'
    PERSON_PLAYER = 'player'
    PERSON_PARENT = 'parent'
    PERSON_EMPLOYEE = 'employee'
    PERSON_VISITOR = 'visitor'
    PERSON_CHOICES = [
        (PERSON_PLAYER, 'لاعب'),
        (PERSON_STAFF, 'مدرب / إداري'),
        (PERSON_PARENT, 'ولي أمر'),
        (PERSON_EMPLOYEE, 'موظف'),
        (PERSON_VISITOR, 'زائر'),
    ]
    SOURCE_MANUAL = 'manual'
    SOURCE_QR = 'qr'
    SOURCE_VISITOR = 'visitor'
    SOURCE_CHOICES = [
        (SOURCE_MANUAL, 'اختيار من القائمة'),
        (SOURCE_QR, 'QR Code'),
        (SOURCE_VISITOR, 'زائر'),
    ]

    branch = models.ForeignKey(
        Branch, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='security_movements', verbose_name='الفرع',
    )
    academy = models.ForeignKey(
        Academy, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='security_movements', verbose_name='الأكاديمية',
    )
    member = models.ForeignKey(
        AcademyMember, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='security_movements', verbose_name='الشخص المسجل',
    )
    academy_name = models.CharField(max_length=200, blank=True, verbose_name='اسم الأكاديمية وقت التسجيل')
    person_name = models.CharField(max_length=200, verbose_name='الاسم')
    person_type = models.CharField(max_length=20, choices=PERSON_CHOICES, verbose_name='الفئة')
    movement_type = models.CharField(max_length=10, choices=MOVEMENT_CHOICES, verbose_name='الحركة')
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default=SOURCE_MANUAL, verbose_name='طريقة التسجيل')
    recorded_at = models.DateTimeField(auto_now_add=True, verbose_name='وقت التسجيل')
    recorded_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='security_movements_recorded', verbose_name='سجل بواسطة',
    )
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    visit_token = models.UUIDField(null=True, blank=True, db_index=True)
    employee = models.ForeignKey('Employee', null=True, blank=True, on_delete=models.SET_NULL)
    contact_phone = models.CharField(max_length=50, blank=True, verbose_name='الهاتف')
    national_id = models.CharField(max_length=14, blank=True, verbose_name='الرقم القومي')
    visit_reason = models.CharField(max_length=300, blank=True, verbose_name='سبب الزيارة')
    host_name = models.CharField(max_length=200, blank=True, verbose_name='الشخص المطلوب مقابلته')
    receiver_name = models.CharField(max_length=200, blank=True, verbose_name='اسم المستلم')
    receiver_relation = models.CharField(max_length=100, blank=True, verbose_name='صلة المستلم باللاعب')

    class Meta:
        ordering = ['-recorded_at', '-id']
        verbose_name = 'حركة أمن'
        verbose_name_plural = 'سجل الأمن'

    def __str__(self):
        return f'{self.get_movement_type_display()} - {self.person_name}'


class SecurityMovementCorrection(models.Model):
    movement = models.ForeignKey(SecurityMovement, on_delete=models.PROTECT, related_name='corrections')
    reason = models.CharField(max_length=500)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    corrected_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    corrected_at = models.DateTimeField(auto_now_add=True)


class AcademyPlayerReceiver(models.Model):
    player = models.ForeignKey(AcademyMember, on_delete=models.CASCADE, related_name='authorized_receivers')
    name = models.CharField(max_length=200, verbose_name='اسم المستلم المصرح له')
    relation = models.CharField(max_length=100, verbose_name='صلة القرابة')
    phone = models.CharField(max_length=50, blank=True, verbose_name='الهاتف')
    is_active = models.BooleanField(default=True)



class Customer(models.Model):
    customer_code = models.CharField(max_length=50, unique=True, verbose_name='كود العميل')
    customer_name = models.CharField(max_length=200, verbose_name='اسم العميل')
    customer_phone = models.CharField(max_length=50, unique=True, verbose_name='رقم الموبايل')
    national_id = models.CharField(max_length=50, blank=True, verbose_name='الرقم القومي')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['customer_name']
        verbose_name = 'عميل'
        verbose_name_plural = 'العملاء'

    def __str__(self):
        return f'{self.customer_name} - {self.customer_code}'

    @staticmethod
    def next_code():
        last = Customer.objects.order_by('-id').first()
        next_id = (last.id + 1) if last else 1
        code = f'C{next_id:05d}'
        while Customer.objects.filter(customer_code=code).exists():
            next_id += 1
            code = f'C{next_id:05d}'
        return code


class DailyBooking(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='daily_bookings', verbose_name='الفرع')
    customer_code = models.CharField(max_length=50, blank=True, verbose_name='كود العميل')
    venue = models.CharField(max_length=100, verbose_name='مكان الحجز')
    booking_date = models.DateField(verbose_name='تاريخ الحجز')
    start_time = models.CharField(max_length=50, verbose_name='من الساعة')
    end_time = models.CharField(max_length=50, verbose_name='إلى الساعة')
    customer_name = models.CharField(max_length=200, verbose_name='اسم العميل')
    customer_phone = models.CharField(max_length=50, verbose_name='رقم الموبايل')
    national_id = models.CharField(max_length=50, blank=True, verbose_name='الرقم القومي')
    players_count = models.PositiveIntegerField(default=1, verbose_name='عدد اللاعبين')
    amount = models.PositiveIntegerField(default=0, verbose_name='قيمة إيجار الساعة')
    advance_payment = models.PositiveIntegerField(default=0, verbose_name='مقدم الحجز')
    total_amount = models.PositiveIntegerField(default=0, verbose_name='إجمالي قيمة الحجز')
    remaining_amount = models.PositiveIntegerField(default=0, verbose_name='المتبقي')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-booking_date', 'start_time']
        verbose_name = 'حجز يومي'
        verbose_name_plural = 'الحجز اليومي'

    def __str__(self):
        return f'{self.customer_name} - {self.venue} - {self.booking_date}'


class DailyBookingCheckout(models.Model):
    booking = models.OneToOneField(DailyBooking, on_delete=models.CASCADE, related_name='checkout', verbose_name='الحجز اليومي')
    income_date = models.DateField(verbose_name='تاريخ الدخل اليومي')
    customer_name = models.CharField(max_length=200, verbose_name='اسم العميل')
    customer_phone = models.CharField(max_length=50, verbose_name='رقم الموبايل')
    venue = models.CharField(max_length=100, verbose_name='مكان الحجز')
    booking_date = models.DateField(verbose_name='تاريخ الحجز')
    start_time = models.CharField(max_length=50, verbose_name='من الساعة')
    end_time = models.CharField(max_length=50, verbose_name='إلى الساعة')
    total_amount = models.PositiveIntegerField(default=0, verbose_name='إجمالي قيمة الحجز')
    advance_payment = models.PositiveIntegerField(default=0, verbose_name='مقدم الحجز')
    remaining_amount = models.PositiveIntegerField(default=0, verbose_name='المتبقي')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='وقت عمل Checkout')

    class Meta:
        ordering = ['-income_date', 'start_time', 'customer_name']
        verbose_name = 'دخل يومي من Checkout'
        verbose_name_plural = 'الدخل اليومي من Checkout'

    def __str__(self):
        return f'{self.customer_name} - {self.income_date} - {self.total_amount}'


class DailyIncomeSupply(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='daily_income_supplies', verbose_name='الفرع')
    supply_date = models.DateField(verbose_name='تاريخ التوريد')
    amount = models.PositiveIntegerField(default=0, verbose_name='مبلغ التوريد')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-supply_date']
        verbose_name = 'توريد دخل يومي'
        verbose_name_plural = 'توريدات الدخل اليومي'

    def __str__(self):
        return f'{self.supply_date} - {self.amount}'


class FinancialVoucher(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='financial_vouchers', verbose_name='الفرع')
    TYPE_DISBURSEMENT = 'disbursement'
    TYPE_SUPPLY = 'supply'
    TYPE_CHOICES = [
        (TYPE_DISBURSEMENT, 'أمر صرف مبلغ مالي'),
        (TYPE_SUPPLY, 'أمر توريد مبلغ مالي'),
    ]
    SOURCE_SPORTS_ACADEMIES = 'sports_academies'
    SOURCE_DAILY_BOOKING = 'daily_booking'
    SOURCE_CAFETERIA = 'cafeteria'
    ACADEMY_PAYMENT_RENT = 'monthly_rent'
    ACADEMY_PAYMENT_DEPOSIT = 'deposit'
    ACADEMY_PAYMENT_KIND_CHOICES = [
        (ACADEMY_PAYMENT_RENT, 'إيجار شهري'),
        (ACADEMY_PAYMENT_DEPOSIT, 'مبلغ تأمين'),
    ]
    INCOME_SOURCE_CHOICES = [
        (SOURCE_SPORTS_ACADEMIES, 'الأكاديميات الرياضية'),
        (SOURCE_DAILY_BOOKING, 'الحجز اليومي'),
        (SOURCE_CAFETERIA, 'دخل الكافيتريا'),
    ]

    voucher_type = models.CharField(max_length=20, choices=TYPE_CHOICES, verbose_name='نوع الأمر')
    sequence_number = models.PositiveIntegerField(editable=False, verbose_name='المسلسل حسب نوع الأمر')
    amount = models.PositiveIntegerField(verbose_name='قيمة المبلغ')
    expense_category = models.ForeignKey(
        'ExpenseCategory',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='financial_vouchers',
        verbose_name='بند الصرف',
    )
    academy_payment_kind = models.CharField(
        max_length=20,
        choices=ACADEMY_PAYMENT_KIND_CHOICES,
        default=ACADEMY_PAYMENT_RENT,
        verbose_name='نوع مبلغ الأكاديميات الرياضية',
    )
    income_source = models.CharField(
        max_length=30,
        choices=INCOME_SOURCE_CHOICES,
        blank=True,
        verbose_name='مصدر الدخل',
    )
    daily_booking_date_from = models.DateField(
        null=True, blank=True, verbose_name='الحجز اليومي من تاريخ',
    )
    daily_booking_date_to = models.DateField(
        null=True, blank=True, verbose_name='الحجز اليومي إلى تاريخ',
    )
    statement = models.TextField(verbose_name='السبب / البيان')
    voucher_date = models.DateField(verbose_name='التاريخ')
    signature_title = models.CharField(max_length=150, verbose_name='مسمى وظيفة التوقيع')
    signature_name = models.CharField(max_length=200, blank=True, verbose_name='اسم الموظف الموقّع')
    created_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='financial_vouchers', verbose_name='أنشئ بواسطة',
    )
    reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ مراجعة الخزينة')
    reviewed_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='reviewed_financial_vouchers', verbose_name='تمت المراجعة بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-voucher_date', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['voucher_type', 'sequence_number'],
                name='unique_financial_voucher_sequence_by_type',
            ),
        ]
        verbose_name = 'أمر صرف أو توريد مالي'
        verbose_name_plural = 'أوامر الصرف والتوريد المالية'

    def save(self, *args, **kwargs):
        if not self.sequence_number:
            last_number = self.__class__.objects.filter(
                voucher_type=self.voucher_type,
            ).aggregate(
                maximum=models.Max('sequence_number'),
            )['maximum'] or 0
            self.sequence_number = last_number + 1
        super().save(*args, **kwargs)

    @property
    def voucher_number(self):
        prefix = 'ص' if self.voucher_type == self.TYPE_DISBURSEMENT else 'ت'
        return f'{prefix}-{self.sequence_number:05d}' if self.sequence_number else f'{prefix}-جديد'

    @property
    def amount_in_words(self):
        from .number_words import egyptian_pounds_in_words
        return egyptian_pounds_in_words(self.amount)

    @property
    def day_name(self):
        return WEEKDAY_AR[self.voucher_date.weekday()]

    @property
    def signer_name(self):
        if self.signature_name:
            return self.signature_name
        employee = Employee.objects.filter(job_title=self.signature_title).order_by('name').first()
        return employee.name if employee else ''

    def __str__(self):
        return f'{self.get_voucher_type_display()} - {self.voucher_number}'


class FinancialVoucherAcademyAllocation(models.Model):
    voucher = models.ForeignKey(
        FinancialVoucher,
        on_delete=models.CASCADE,
        related_name='academy_allocations',
        verbose_name='أمر التوريد',
    )
    academy = models.ForeignKey(
        Academy,
        on_delete=models.PROTECT,
        related_name='financial_voucher_allocations',
        verbose_name='الأكاديمية',
    )
    amount = models.PositiveIntegerField(verbose_name='المبلغ المالي')

    class Meta:
        ordering = ['academy__name', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['voucher', 'academy'],
                name='unique_academy_per_financial_voucher',
            ),
        ]
        verbose_name = 'تفصيل أكاديمية في أمر توريد'
        verbose_name_plural = 'تفاصيل الأكاديميات في أوامر التوريد'

    @property
    def amount_in_words(self):
        from .number_words import egyptian_pounds_in_words
        return egyptian_pounds_in_words(self.amount)

    def __str__(self):
        return f'{self.academy.name} - {self.amount}'


class FinancialVoucherIncomeAllocation(models.Model):
    voucher = models.ForeignKey(
        FinancialVoucher,
        on_delete=models.CASCADE,
        related_name='income_allocations',
        verbose_name='أمر التوريد',
    )
    source = models.CharField(
        max_length=30,
        choices=FinancialVoucher.INCOME_SOURCE_CHOICES,
        verbose_name='مصدر الدخل',
    )
    amount = models.PositiveIntegerField(verbose_name='المبلغ المالي')
    daily_booking_date_from = models.DateField(
        null=True, blank=True, verbose_name='الحجز اليومي من تاريخ',
    )
    daily_booking_date_to = models.DateField(
        null=True, blank=True, verbose_name='الحجز اليومي إلى تاريخ',
    )

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['voucher', 'source'],
                name='unique_income_source_per_financial_voucher',
            ),
        ]
        verbose_name = 'مصدر دخل في أمر توريد'
        verbose_name_plural = 'مصادر الدخل في أوامر التوريد'

    @property
    def amount_in_words(self):
        from .number_words import egyptian_pounds_in_words
        return egyptian_pounds_in_words(self.amount)

    def __str__(self):
        return f'{self.get_source_display()} - {self.amount}'


class FinancialVoucherExpenseAllocation(models.Model):
    voucher = models.ForeignKey(
        FinancialVoucher,
        on_delete=models.CASCADE,
        related_name='expense_allocations',
        verbose_name='أمر الصرف',
    )
    category = models.ForeignKey(
        'ExpenseCategory',
        on_delete=models.PROTECT,
        related_name='financial_voucher_allocations',
        verbose_name='بند الصرف',
    )
    amount = models.PositiveIntegerField(verbose_name='المبلغ المالي')
    period_date_from = models.DateField(
        null=True, blank=True, verbose_name='بداية فترة المصروف',
    )
    period_date_to = models.DateField(
        null=True, blank=True, verbose_name='نهاية فترة المصروف',
    )

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['voucher', 'category'],
                name='unique_expense_category_per_financial_voucher',
            ),
        ]
        verbose_name = 'بند في أمر صرف'
        verbose_name_plural = 'بنود أوامر الصرف'

    def __str__(self):
        return f'{self.category.name} - {self.amount}'


class AcademyMonthlyRentPayment(models.Model):
    academy = models.ForeignKey(Academy, on_delete=models.CASCADE, related_name='monthly_rent_payments', verbose_name='الأكاديمية')
    month = models.DateField(verbose_name='الشهر')
    expected_amount = models.PositiveIntegerField(default=0, verbose_name='الإيجار المستحق')
    paid_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المسدد')
    supplied_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المورد للشركة')
    payment_date = models.DateField(null=True, blank=True, verbose_name='تاريخ السداد')
    supplied_date = models.DateField(null=True, blank=True, verbose_name='تاريخ التوريد')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('academy', 'month')
        ordering = ['month', 'academy__name']
        verbose_name = 'سداد إيجار أكاديمية شهري'
        verbose_name_plural = 'سدادات إيجارات الأكاديميات الشهرية'

    @property
    def remaining_amount(self):
        return max(0, int(self.expected_amount or 0) - int(self.paid_amount or 0))

    @property
    def unsupplied_amount(self):
        return max(0, int(self.paid_amount or 0) - int(self.supplied_amount or 0))

    @property
    def is_paid(self):
        return int(self.paid_amount or 0) >= int(self.expected_amount or 0)

    @property
    def is_supplied(self):
        return int(self.supplied_amount or 0) >= int(self.paid_amount or 0) and int(self.paid_amount or 0) > 0

    def __str__(self):
        return f'{self.academy} - {self.month:%Y-%m}'


class AcademyRentPaymentEntry(models.Model):
    payment = models.ForeignKey(
        AcademyMonthlyRentPayment,
        on_delete=models.CASCADE,
        related_name='entries',
        verbose_name='سداد إيجار الشهر',
    )
    paid_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المسدد')
    payment_date = models.DateField(null=True, blank=True, verbose_name='تاريخ السداد')
    supplied_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المورد')
    supplied_date = models.DateField(null=True, blank=True, verbose_name='تاريخ التوريد')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    recorded_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='recorded_academy_rent_entries',
        verbose_name='مسجل الحركة',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['payment_date', 'created_at', 'id']
        verbose_name = 'دفعة إيجار أكاديمية'
        verbose_name_plural = 'دفعات إيجارات الأكاديميات'

    @property
    def unsupplied_amount(self):
        return max(0, int(self.paid_amount or 0) - int(self.supplied_amount or 0))

    def __str__(self):
        return f'{self.payment} - {self.paid_amount}'


class AcademyDepositPlan(models.Model):
    academy = models.OneToOneField(
        Academy, on_delete=models.CASCADE, related_name='deposit_plan', verbose_name='الأكاديمية'
    )
    total_amount = models.PositiveIntegerField(default=0, verbose_name='إجمالي مبلغ التأمين')
    installments_count = models.PositiveSmallIntegerField(default=1, verbose_name='عدد الأقساط')
    first_due_month = models.DateField(verbose_name='شهر استحقاق أول قسط')
    notes = models.TextField(blank=True, verbose_name='ملاحظات الخطة')
    created_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='created_deposit_plans', verbose_name='أنشأها',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['academy__name']
        verbose_name = 'خطة تأمين أكاديمية'
        verbose_name_plural = 'خطط تأمين الأكاديميات'

    @property
    def paid_total(self):
        return self.installments.aggregate(total=models.Sum('paid_amount'))['total'] or 0

    @property
    def supplied_total(self):
        return self.installments.aggregate(total=models.Sum('supplied_amount'))['total'] or 0

    @property
    def remaining_amount(self):
        return max(0, int(self.total_amount or 0) - int(self.paid_total or 0))

    @property
    def unsupplied_amount(self):
        return max(0, int(self.paid_total or 0) - int(self.supplied_total or 0))

    def __str__(self):
        return f'{self.academy} - {self.total_amount}'


class AcademyDepositInstallment(models.Model):
    plan = models.ForeignKey(
        AcademyDepositPlan, on_delete=models.CASCADE, related_name='installments', verbose_name='خطة التأمين'
    )
    installment_number = models.PositiveSmallIntegerField(verbose_name='رقم القسط')
    due_month = models.DateField(verbose_name='شهر الاستحقاق')
    due_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المستحق')
    paid_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المسدد')
    payment_date = models.DateField(null=True, blank=True, verbose_name='تاريخ السداد')
    supplied_amount = models.PositiveIntegerField(default=0, verbose_name='المبلغ المورد')
    supplied_date = models.DateField(null=True, blank=True, verbose_name='تاريخ التوريد')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    paid_recorded_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='recorded_deposit_payments', verbose_name='مسجل السداد',
    )
    supplied_recorded_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='recorded_deposit_supplies', verbose_name='مسجل التوريد',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('plan', 'installment_number')
        ordering = ['due_month', 'installment_number']
        verbose_name = 'قسط تأمين أكاديمية'
        verbose_name_plural = 'أقساط تأمين الأكاديميات'

    @property
    def remaining_amount(self):
        return max(0, int(self.due_amount or 0) - int(self.paid_amount or 0))

    @property
    def unsupplied_amount(self):
        return max(0, int(self.paid_amount or 0) - int(self.supplied_amount or 0))

    def __str__(self):
        return f'{self.plan.academy} - قسط {self.installment_number}'


class OperationDayCancellation(models.Model):
    branch = models.ForeignKey(
        Branch,
        on_delete=models.CASCADE,
        related_name='operation_day_cancellations',
        null=True,
        blank=True,
        verbose_name='الفرع',
    )
    cancel_date = models.DateField(verbose_name='تاريخ إلغاء التشغيل')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-cancel_date']
        verbose_name = 'إلغاء حجوزات يوم'
        verbose_name_plural = 'إلغاء حجوزات الأيام'
        constraints = [
            models.UniqueConstraint(fields=['branch', 'cancel_date'], name='unique_operation_cancellation_per_branch'),
        ]

    def __str__(self):
        return f'إلغاء حجوزات يوم {self.cancel_date}'


class AcademyOperationOverride(models.Model):
    academy = models.ForeignKey(Academy, on_delete=models.CASCADE, related_name='operation_overrides', verbose_name='الأكاديمية')
    booking_date = models.DateField(verbose_name='تاريخ التشغيل')
    original_place = models.CharField(max_length=100, verbose_name='مكان التدريب الأصلي')
    original_slot_index = models.PositiveIntegerField(verbose_name='ساعة التدريب الأصلية')
    new_place = models.CharField(max_length=100, blank=True, verbose_name='مكان التدريب الجديد')
    new_slot_index = models.PositiveIntegerField(null=True, blank=True, verbose_name='ساعة التدريب الجديدة')
    is_deleted = models.BooleanField(default=False, verbose_name='تم حذف الحجز')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('academy', 'booking_date', 'original_place', 'original_slot_index')
        ordering = ['-booking_date', 'academy__name']
        verbose_name = 'تعديل تشغيل أكاديمية'
        verbose_name_plural = 'تعديلات تشغيل الأكاديميات'

    def __str__(self):
        status = 'حذف' if self.is_deleted else 'تعديل'
        return f'{status} {self.academy.name} - {self.booking_date}'


class UserPermission(models.Model):
    can_dashboard = models.BooleanField(default=False, verbose_name='لوحة التحكم')
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='eess_permissions', verbose_name='المستخدم')
    academy_only = models.BooleanField(default=False, verbose_name='قصر الدخول على أكاديمية واحدة فقط')
    security_only = models.BooleanField(default=False, verbose_name='الأمن فقط')
    security_branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, verbose_name='فرع حساب الأمن')
    restricted_academy = models.ForeignKey(Academy, null=True, blank=True, on_delete=models.SET_NULL, verbose_name='الأكاديمية المسموح بها')
    academy_sections = models.JSONField(default=list, blank=True, verbose_name='الأقسام المسموح بعرضها داخل الأكاديمية')
    can_academies = models.BooleanField(default=False, verbose_name='الأكاديميات')
    can_daily_booking = models.BooleanField(default=False, verbose_name='الحجز اليومي')
    can_daily_income = models.BooleanField(default=False, verbose_name='الدخل اليومي / الشهري')
    can_academy_rent = models.BooleanField(default=False, verbose_name='إيجارات الأكاديميات')
    can_operation = models.BooleanField(default=False, verbose_name='التشغيل')
    can_security = models.BooleanField(default=False, verbose_name='الأمن')
    can_shareholders = models.BooleanField(default=False, verbose_name='المساهمين')
    can_employees = models.BooleanField(default=False, verbose_name='الموظفين')
    can_general_expenses = models.BooleanField(default=False, verbose_name='المصروفات العامة')
    can_accounts = models.BooleanField(default=False, verbose_name='الحسابات')
    can_cafeteria = models.BooleanField(default=False, verbose_name='الكافيتريا')
    can_reports = models.BooleanField(default=False, verbose_name='التقارير')
    can_settings = models.BooleanField(default=False, verbose_name='الإعدادات')
    can_report_income = models.BooleanField(default=False, verbose_name='تقرير الدخل')
    can_report_shareholders = models.BooleanField(default=False, verbose_name='تقرير المساهمين والأرباح')
    can_report_employees = models.BooleanField(default=False, verbose_name='تقرير الموظفين')
    can_report_payroll = models.BooleanField(default=False, verbose_name='تقرير المرتبات والبونص')
    can_report_expenses = models.BooleanField(default=False, verbose_name='تقرير المصروفات')
    can_report_cafeteria = models.BooleanField(default=False, verbose_name='تقرير الكافيتريا')
    can_report_deposits = models.BooleanField(default=False, verbose_name='تقرير مبالغ التأمين')
    can_users = models.BooleanField(default=False, verbose_name='إدارة المستخدمين')
    button_permissions = models.JSONField(default=dict, blank=True, verbose_name='صلاحيات أزرار الموديولات')
    report_permissions = models.JSONField(default=dict, blank=True, verbose_name='صلاحيات أنواع التقارير')

    def can_access_any_report(self):
        return bool(
            any((self.report_permissions or {}).values()) or
            self.can_reports or self.can_security or self.can_report_income or self.can_report_shareholders or
            self.can_report_employees or self.can_report_payroll or self.can_report_expenses or
            self.can_report_cafeteria or self.can_report_deposits
        )

    class Meta:
        verbose_name = 'صلاحيات مستخدم'
        verbose_name_plural = 'صلاحيات المستخدمين'

    def __str__(self):
        return f'صلاحيات {self.user.username}'


class Shareholder(models.Model):
    SALARY_FIXED = 'fixed'
    SALARY_VARIABLE = 'variable'
    SALARY_TYPE_CHOICES = [
        (SALARY_FIXED, 'مرتب ثابت'),
        (SALARY_VARIABLE, 'مرتب متغير'),
    ]

    name = models.CharField(max_length=200, verbose_name='اسم المساهم')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='الاسم بالإنجليزية للموقع')
    national_id = models.CharField(max_length=50, blank=True, verbose_name='الرقم القومي')
    phone = models.CharField(max_length=50, blank=True, verbose_name='رقم الهاتف')
    email = models.EmailField(blank=True, verbose_name='البريد الإلكتروني')
    share_percentage = models.PositiveIntegerField(default=0, verbose_name='نسبة المساهمة %')
    address = models.TextField(blank=True, verbose_name='العنوان')
    job_title = models.CharField(max_length=200, blank=True, verbose_name='الوظيفة / الصفة بمجلس الإدارة')
    job_title_en = models.CharField(max_length=200, blank=True, verbose_name='الوظيفة / الصفة بالإنجليزية للموقع')
    has_monthly_salary = models.BooleanField(default=False, verbose_name='مرتب شهري')
    monthly_salary_type = models.CharField(
        max_length=10, blank=True, choices=SALARY_TYPE_CHOICES, verbose_name='نوع المرتب الشهري',
    )
    fixed_monthly_salary = models.PositiveIntegerField(
        default=0, verbose_name='قيمة المرتب الشهري الثابت',
    )
    website_bio = models.TextField(blank=True, verbose_name='نبذة عضو مجلس الإدارة')
    website_bio_en = models.TextField(blank=True, verbose_name='نبذة عضو مجلس الإدارة بالإنجليزية')
    photo_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات الصورة')
    photo_content_type = models.CharField(max_length=100, blank=True, editable=False, verbose_name='نوع ملف الصورة')
    photo_name = models.CharField(max_length=255, blank=True, editable=False, verbose_name='اسم ملف الصورة')
    is_published_on_website = models.BooleanField(default=True, verbose_name='إظهار العضو على الموقع')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'مساهم'
        verbose_name_plural = 'المساهمين'

    def __str__(self):
        return self.name

    @property
    def photo_data_uri(self):
        if not self.photo_data:
            return ''
        content_type = self.photo_content_type or 'image/jpeg'
        encoded = base64.b64encode(bytes(self.photo_data)).decode('ascii')
        return f'data:{content_type};base64,{encoded}'


class ShareholderProfitWithdrawal(models.Model):
    shareholder = models.ForeignKey(
        Shareholder, on_delete=models.PROTECT, related_name='profit_withdrawals',
        verbose_name='اسم المساهم',
    )
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name='المبلغ المالي',
    )
    withdrawal_date = models.DateField(verbose_name='تاريخ الصرف')
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='shareholder_profit_withdrawals', verbose_name='سجل بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-withdrawal_date', '-created_at']
        verbose_name = 'صرف من نصيب مساهم'
        verbose_name_plural = 'مصروفات أنصبة المساهمين'

    def __str__(self):
        return f'{self.shareholder} - {self.amount}'




class JobTitle(models.Model):
    name = models.CharField(max_length=150, unique=True, verbose_name='اسم الوظيفة')
    base_salary = models.PositiveIntegerField(default=0, verbose_name='أساسي المرتب')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'وظيفة متاحة'
        verbose_name_plural = 'الوظائف المتاحة'

    def __str__(self):
        return self.name


class BonusTier(models.Model):
    SOURCE_DAILY_BOOKING = 'daily_booking'
    SOURCE_CAFETERIA = 'cafeteria'
    SOURCE_CHOICES = [
        (SOURCE_DAILY_BOOKING, 'الدخل اليومي'),
        (SOURCE_CAFETERIA, 'دخل الكافيتريا'),
    ]
    job_title = models.ForeignKey(JobTitle, on_delete=models.CASCADE, related_name='bonus_tiers', verbose_name='الوظيفة')
    source_type = models.CharField(max_length=30, choices=SOURCE_CHOICES, default=SOURCE_DAILY_BOOKING, verbose_name='نوع الدخل')
    from_amount = models.PositiveIntegerField(default=0, verbose_name='من قيمة')
    to_amount = models.PositiveIntegerField(default=0, verbose_name='حتى قيمة')
    bonus_amount = models.PositiveIntegerField(default=0, verbose_name='قيمة البونص')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['job_title__name', 'source_type', 'from_amount']
        verbose_name = 'شريحة بونص'
        verbose_name_plural = 'شرائح البونص'

    def __str__(self):
        return f'{self.job_title} - {self.get_source_type_display()} - {self.from_amount} : {self.to_amount}'


class Employee(models.Model):
    TERMINATION_RESIGNATION = 'resignation'
    TERMINATION_DISMISSAL = 'dismissal'
    TERMINATION_DEATH = 'death'
    TERMINATION_REASON_CHOICES = [
        (TERMINATION_RESIGNATION, 'استقالة'),
        (TERMINATION_DISMISSAL, 'إقالة'),
        (TERMINATION_DEATH, 'وفاة'),
    ]

    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='employees', verbose_name='الفرع')
    name = models.CharField(max_length=200, verbose_name='اسم الموظف')
    national_id = models.CharField(max_length=50, blank=True, verbose_name='الرقم القومي')
    phone = models.CharField(max_length=50, blank=True, verbose_name='رقم الهاتف')
    email = models.EmailField(blank=True, verbose_name='البريد الإلكتروني')
    job_title = models.CharField(max_length=150, blank=True, verbose_name='الوظيفة')
    salary = models.PositiveIntegerField(default=0, verbose_name='الراتب')
    hire_date = models.DateField(null=True, blank=True, verbose_name='تاريخ التعيين')
    address = models.TextField(blank=True, verbose_name='العنوان')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    termination_reason = models.CharField(max_length=20, choices=TERMINATION_REASON_CHOICES, blank=True, verbose_name='سبب إنهاء العمل')
    termination_date = models.DateField(null=True, blank=True, verbose_name='تاريخ إنهاء العمل')
    termination_notes = models.TextField(blank=True, verbose_name='ملاحظات إنهاء العمل')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'موظف'
        verbose_name_plural = 'الموظفين'

    def __str__(self):
        return self.name

    @property
    def is_terminated(self):
        return bool(self.termination_reason and self.termination_date)



class PayrollAdjustment(models.Model):
    REWARD = 'reward'
    DEDUCTION = 'deduction'
    ADVANCE = 'advance'
    KIND_CHOICES = [(REWARD, 'المكافآت'), (DEDUCTION, 'الخصومات'), (ADVANCE, 'السلف')]
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='payroll_adjustments', verbose_name='الموظف')
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, verbose_name='نوع الحركة')
    month = models.DateField(verbose_name='الشهر والسنة')
    amount = models.PositiveIntegerField(verbose_name='المبلغ')
    reason = models.CharField(max_length=500, verbose_name='السبب')
    created_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name='payroll_adjustments')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-month', '-created_at', '-pk']
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='payroll_adjustment_positive_amount'),
            models.CheckConstraint(condition=models.Q(kind__in=['reward', 'deduction', 'advance']), name='payroll_adjustment_valid_kind'),
        ]
        indexes = [models.Index(fields=['month', 'employee'], name='payroll_month_employee_idx')]
        verbose_name = 'حركة مرتب'
        verbose_name_plural = 'حركات المرتبات'

    def __str__(self):
        return f'{self.employee} - {self.get_kind_display()} - {self.month:%Y-%m}'


class FoundingExpense(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='founding_expenses', verbose_name='الفرع')
    title = models.CharField(max_length=200, verbose_name='بيان مصروف التأسيس')
    expense_date = models.DateField(verbose_name='تاريخ المصروف')
    amount = models.PositiveIntegerField(default=0, verbose_name='القيمة')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-expense_date', 'title']
        verbose_name = 'مصروف تأسيس'
        verbose_name_plural = 'مصروفات التأسيس'

    def __str__(self):
        return f'{self.title} - {self.amount}'


class ExpenseCategory(models.Model):
    name = models.CharField(max_length=200, unique=True, verbose_name='اسم فئة المصروف')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'فئة مصروف'
        verbose_name_plural = 'فئات المصاريف'

    def __str__(self):
        return self.name


class AllocatedAmountCategory(models.Model):
    name = models.CharField(max_length=200, unique=True, verbose_name='اسم فئة المبلغ المخصص')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'فئة مبلغ مخصص'
        verbose_name_plural = 'فئات المبالغ المخصصة'

    def __str__(self):
        return self.name


class AllocatedAmountTransaction(models.Model):
    TYPE_SUPPLY = 'supply'
    TYPE_DISBURSEMENT = 'disbursement'
    TYPE_CHOICES = [
        (TYPE_SUPPLY, 'توريد مبلغ مخصص'),
        (TYPE_DISBURSEMENT, 'صرف مبلغ مخصص'),
    ]

    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='allocated_amount_transactions', verbose_name='الفرع')
    transaction_type = models.CharField(max_length=20, choices=TYPE_CHOICES, verbose_name='نوع الحركة')
    income_source = models.CharField(
        max_length=30,
        choices=FinancialVoucher.INCOME_SOURCE_CHOICES,
        blank=True,
        verbose_name='مصدر الدخل',
    )
    academy = models.ForeignKey(
        Academy,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='allocated_amount_transactions',
        verbose_name='الأكاديمية الرياضية',
    )
    category = models.ForeignKey(AllocatedAmountCategory, on_delete=models.PROTECT, related_name='transactions', verbose_name='فئة المبلغ المخصص')
    amount = models.PositiveIntegerField(verbose_name='المبلغ المالي')
    transaction_date = models.DateField(verbose_name='التاريخ')
    statement = models.TextField(blank=True, verbose_name='البيان')
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='allocated_amount_transactions_created', verbose_name='أنشئ بواسطة')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-transaction_date', '-id']
        verbose_name = 'حركة مبلغ مخصص'
        verbose_name_plural = 'حركات المبالغ المخصصة'

    @property
    def amount_in_words(self):
        from .number_words import egyptian_pounds_in_words
        return egyptian_pounds_in_words(self.amount)

    def __str__(self):
        return f'{self.get_transaction_type_display()} - {self.category} - {self.amount}'


class MonthlyExpense(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='monthly_expenses', verbose_name='الفرع')
    category = models.ForeignKey(ExpenseCategory, null=True, blank=True, on_delete=models.PROTECT, related_name='expenses', verbose_name='فئة المصروف')
    title = models.CharField(max_length=200, verbose_name='بيان المصروف الشهري')
    expense_month = models.DateField(verbose_name='شهر المصروف')
    amount = models.PositiveIntegerField(default=0, verbose_name='القيمة')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-expense_month', 'title']
        verbose_name = 'مصروف شهري'
        verbose_name_plural = 'المصروفات الشهرية'

    def __str__(self):
        return f'{self.title} - {self.amount}'


class DailyExpense(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='daily_expenses', verbose_name='الفرع')
    title = models.CharField(max_length=200, verbose_name='بيان المصروف اليومي')
    expense_date = models.DateField(verbose_name='تاريخ المصروف')
    amount = models.PositiveIntegerField(default=0, verbose_name='القيمة')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='daily_expenses_created',
        verbose_name='أدخل بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-expense_date', 'title']
        verbose_name = 'مصروف يومي'
        verbose_name_plural = 'المصروفات اليومية'

    def __str__(self):
        return f'{self.title} - {self.amount}'

    @property
    def created_by_display(self):
        if not self.created_by_id:
            return '-'
        return self.created_by.get_full_name().strip() or self.created_by.username


class OperatingExpense(models.Model):
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='operating_expenses', verbose_name='الفرع')
    title = models.CharField(max_length=200, verbose_name='بيان مصروف التشغيل')
    expense_date = models.DateField(verbose_name='تاريخ المصروف')
    amount = models.PositiveIntegerField(default=0, verbose_name='قيمة المصروف')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-expense_date', 'title']
        verbose_name = 'مصروف تشغيل'
        verbose_name_plural = 'مصروفات التشغيل'

    def __str__(self):
        return f'{self.title} - {self.amount}'


class CafeteriaCategory(models.Model):
    code = models.PositiveIntegerField(unique=True, verbose_name='كود الفئة')
    name = models.CharField(max_length=200, unique=True, verbose_name='اسم الفئة')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='اسم الفئة باللغة الإنجليزية')
    image_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات صورة الفئة')
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    show_in_sales = models.BooleanField(default=True, verbose_name='الظهور في حركات البيع')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['code', 'name']
        verbose_name = 'فئة صنف كافيتريا'
        verbose_name_plural = 'فئات أصناف الكافيتريا'

    def __str__(self):
        return f'{self.code} - {self.name}'


    @property
    def image_data_uri(self):
        return image_data_uri(self.image_data, self.image_content_type)


class CafeteriaItem(models.Model):
    TYPE_COUNT = 'count'
    TYPE_WEIGHT = 'weight'
    TYPE_MIXED = 'mixed'
    ITEM_TYPE_CHOICES = [
        (TYPE_COUNT, 'عددي'),
        (TYPE_WEIGHT, 'كمي (بالوزن)'),
        (TYPE_MIXED, 'مختلط (وصفة)'),
    ]

    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL, related_name='cafeteria_items', verbose_name='الفرع')
    category = models.ForeignKey(CafeteriaCategory, null=True, blank=True, on_delete=models.SET_NULL, related_name='items', verbose_name='فئة الصنف')
    code = models.PositiveIntegerField(default=0, verbose_name='كود الصنف')
    name = models.CharField(max_length=200, verbose_name='اسم الصنف')
    name_en = models.CharField(max_length=200, blank=True, verbose_name='اسم الصنف باللغة الإنجليزية')
    image_data = models.BinaryField(null=True, blank=True, editable=False, verbose_name='بيانات صورة الصنف')
    image_content_type = models.CharField(max_length=100, blank=True, editable=False)
    image_name = models.CharField(max_length=255, blank=True, editable=False)
    item_type = models.CharField(
        max_length=10,
        choices=ITEM_TYPE_CHOICES,
        default=TYPE_COUNT,
        verbose_name='نوع الصنف',
    )
    opening_quantity = models.PositiveIntegerField(default=0, verbose_name='رصيد افتتاحي')
    stock_adjustment = models.IntegerField(default=0, verbose_name='تسوية المخزون')
    purchase_price = models.PositiveIntegerField(default=0, verbose_name='سعر الشراء')
    sale_price = models.PositiveIntegerField(default=0, verbose_name='سعر البيع')
    staff_sale_price = models.PositiveIntegerField(default=0, verbose_name='سعر البيع Staff')
    is_active = models.BooleanField(default=True, verbose_name='صنف نشط')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['category__code', 'code', 'name']
        verbose_name = 'صنف كافيتريا'
        verbose_name_plural = 'أصناف الكافيتريا'

    def __str__(self):
        return f'{self.code} - {self.name}' if self.code else self.name

    @property
    def image_data_uri(self):
        return image_data_uri(self.image_data, self.image_content_type)

    def sale_price_for(self, is_staff=False):
        if is_staff and self.staff_sale_price > 0:
            return self.staff_sale_price
        return self.sale_price

    @property
    def purchased_quantity(self):
        return self.purchases.aggregate(total=models.Sum('quantity'))['total'] or 0

    @property
    def sold_quantity(self):
        return self.sales.aggregate(total=models.Sum('quantity'))['total'] or 0

    @property
    def hospitality_quantity(self):
        return self.hospitality_items.aggregate(total=models.Sum('quantity'))['total'] or 0

    @property
    def ingredient_quantity(self):
        return self.ingredient_usages.aggregate(total=models.Sum('quantity'))['total'] or 0

    @property
    def stock_quantity(self):
        if self.item_type == self.TYPE_MIXED:
            components = list(self.recipe_components.select_related('component').all())
            if not components:
                return 0
            return min(component.component.stock_quantity // component.quantity for component in components)
        return int(
            self.opening_quantity
            + self.purchased_quantity
            - self.sold_quantity
            - self.hospitality_quantity
            - self.ingredient_quantity
            + self.stock_adjustment
        )

    @property
    def unit_label(self):
        return 'جرام' if self.item_type == self.TYPE_WEIGHT else ('حصة' if self.item_type == self.TYPE_MIXED else 'قطعة')

    @property
    def price_unit_label(self):
        return 'للكيلوجرام' if self.item_type == self.TYPE_WEIGHT else ('للحصة' if self.item_type == self.TYPE_MIXED else 'للقطعة')

    @property
    def base_unit_cost(self):
        if self.item_type == self.TYPE_WEIGHT:
            return Decimal(self.purchase_price or 0) / Decimal('1000')
        if self.item_type == self.TYPE_MIXED:
            return sum(
                (row.component.base_unit_cost * row.quantity for row in self.recipe_components.select_related('component').all()),
                Decimal('0'),
            )
        return Decimal(self.purchase_price or 0)

    def amount_for_quantity(self, quantity, price):
        amount = Decimal(quantity or 0) * Decimal(price or 0)
        if self.item_type == self.TYPE_WEIGHT:
            amount /= Decimal('1000')
        return int(amount)

    @property
    def alert_limit(self):
        base_quantity = self.opening_quantity + self.purchased_quantity
        if base_quantity <= 0:
            return 0
        return max(1, int(base_quantity / 4))

    @property
    def is_low_stock(self):
        return self.alert_limit > 0 and self.stock_quantity < self.alert_limit


class CafeteriaRecipeComponent(models.Model):
    product = models.ForeignKey(
        CafeteriaItem,
        on_delete=models.CASCADE,
        related_name='recipe_components',
        verbose_name='الصنف المختلط',
    )
    component = models.ForeignKey(
        CafeteriaItem,
        on_delete=models.PROTECT,
        related_name='used_in_recipes',
        verbose_name='المكوّن',
    )
    quantity = models.PositiveIntegerField(verbose_name='الكمية المستخدمة في الحصة')

    class Meta:
        ordering = ['id']
        unique_together = [('product', 'component')]
        verbose_name = 'مكوّن وصفة كافيتريا'
        verbose_name_plural = 'مكونات وصفات الكافيتريا'

    def __str__(self):
        return f'{self.product.name}: {self.component.name} ({self.quantity} {self.component.unit_label})'


class CafeteriaPurchase(models.Model):
    item = models.ForeignKey(CafeteriaItem, on_delete=models.PROTECT, related_name='purchases', verbose_name='الصنف')
    purchase_date = models.DateField(verbose_name='تاريخ الشراء')
    quantity = models.PositiveIntegerField(default=1, verbose_name='الكمية')
    unit_price = models.PositiveIntegerField(default=0, verbose_name='سعر شراء الوحدة')
    supplier = models.CharField(max_length=200, blank=True, verbose_name='المورد')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-purchase_date']
        verbose_name = 'حركة شراء كافيتريا'
        verbose_name_plural = 'حركات شراء الكافيتريا'

    @property
    def total_amount(self):
        return self.item.amount_for_quantity(self.quantity, self.unit_price)

    def __str__(self):
        return f'{self.item} - {self.quantity}'


class CafeteriaAddon(models.Model):
    name = models.CharField(max_length=200, unique=True, verbose_name='اسم الإضافة')
    sale_price = models.PositiveIntegerField(default=0, verbose_name='سعر البيع')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'إضافة كافيتريا'
        verbose_name_plural = 'إضافات الكافيتريا'

    def __str__(self):
        return self.name


class CafeteriaSale(models.Model):
    item = models.ForeignKey(CafeteriaItem, on_delete=models.PROTECT, related_name='sales', verbose_name='الصنف')
    sale_date = models.DateField(verbose_name='تاريخ البيع')
    quantity = models.PositiveIntegerField(default=1, verbose_name='الكمية')
    unit_price = models.PositiveIntegerField(default=0, verbose_name='سعر بيع الوحدة')
    is_staff_sale = models.BooleanField(default=False, verbose_name='بيع Staff')
    addon = models.ForeignKey(
        CafeteriaAddon,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='sales',
        verbose_name='الإضافة',
    )
    addon_name = models.CharField(max_length=200, blank=True, verbose_name='اسم الإضافة وقت البيع')
    addon_quantity = models.PositiveIntegerField(default=0, verbose_name='كمية الإضافة')
    addon_unit_price = models.PositiveIntegerField(default=0, verbose_name='سعر الإضافة وقت البيع')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    hospitality_payment_amount = models.PositiveIntegerField(
        default=0,
        verbose_name='قيمة توريد الضيافة',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-sale_date']
        verbose_name = 'حركة بيع كافيتريا'
        verbose_name_plural = 'حركات بيع الكافيتريا'

    @property
    def total_amount(self):
        if self.hospitality_payment_amount:
            return int(self.hospitality_payment_amount)
        item_total = self.item.amount_for_quantity(self.quantity, self.unit_price)
        addon_total = (self.addon_quantity or 0) * (self.addon_unit_price or 0)
        return int(item_total + addon_total)

    @property
    def estimated_profit(self):
        if self.hospitality_payment_amount:
            return int(self.hospitality_payment_amount)
        item_revenue = self.item.amount_for_quantity(self.quantity, self.unit_price)
        item_cost = self.item.base_unit_cost * Decimal(self.quantity or 0)
        item_profit = Decimal(item_revenue) - item_cost
        addon_revenue = (self.addon_quantity or 0) * (self.addon_unit_price or 0)
        return int(item_profit + addon_revenue)

    def __str__(self):
        return f'{self.item} - {self.quantity}'


class CafeteriaStaffOrder(models.Model):
    PLACE_OFFICE = 'office'
    PLACE_CAFETERIA = 'cafeteria'
    PLACE_CHOICES = [
        (PLACE_OFFICE, 'المكتب'),
        (PLACE_CAFETERIA, 'الكافيتريا'),
    ]
    STATUS_PENDING = 'pending'
    STATUS_PREPARING = 'preparing'
    STATUS_READY = 'ready'
    STATUS_COMPLETED = 'completed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'تم الإرسال'),
        (STATUS_PREPARING, 'جاري التجهيز'),
        (STATUS_READY, 'جاهز'),
        (STATUS_COMPLETED, 'تم التسليم'),
        (STATUS_CANCELLED, 'ملغي'),
    ]

    branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_staff_orders',
        verbose_name='الفرع',
    )
    requested_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_staff_orders',
        verbose_name='مقدم الطلب',
    )
    requester_name = models.CharField(max_length=200, verbose_name='اسم مقدم الطلب')
    requester_job_title = models.CharField(max_length=200, blank=True, verbose_name='المسمى الوظيفي')
    external_employee_id = models.CharField(max_length=100, blank=True, db_index=True, verbose_name='رقم موظف BICCHub')
    external_notification_token = models.TextField(blank=True, verbose_name='رمز تنبيه BICCHub')
    delivery_place = models.CharField(
        max_length=20,
        choices=PLACE_CHOICES,
        default=PLACE_CAFETERIA,
        verbose_name='مكان الاستلام',
    )
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    cancellation_reason = models.CharField(max_length=500, blank=True, verbose_name='سبب الإلغاء')
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
        verbose_name='الحالة',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name = 'طلب موظف من الكافيتريا'
        verbose_name_plural = 'طلبات الموظفين من الكافيتريا'

    @property
    def total_amount(self):
        return sum(line.total_amount for line in self.items.all())

    def __str__(self):
        return f'طلب #{self.pk} - {self.requester_name}'


class CafeteriaStaffOrderItem(models.Model):
    order = models.ForeignKey(
        CafeteriaStaffOrder,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='الطلب',
    )
    item = models.ForeignKey(
        CafeteriaItem,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='staff_order_items',
        verbose_name='الصنف',
    )
    item_name = models.CharField(max_length=200, verbose_name='اسم الصنف وقت الطلب')
    quantity = models.PositiveIntegerField(default=1, verbose_name='الكمية')
    unit_price = models.PositiveIntegerField(default=0, verbose_name='السعر وقت الطلب')

    class Meta:
        ordering = ['id']
        verbose_name = 'صنف طلب موظف'
        verbose_name_plural = 'أصناف طلبات الموظفين'

    @property
    def total_amount(self):
        return int((self.quantity or 0) * (self.unit_price or 0))

    def __str__(self):
        return f'{self.item_name} × {self.quantity}'


class CafeteriaHospitality(models.Model):
    board_member = models.ForeignKey(
        Shareholder,
        on_delete=models.PROTECT,
        related_name='cafeteria_hospitality_movements',
        verbose_name='عضو مجلس الإدارة',
    )
    employee_name = models.CharField(max_length=200, verbose_name='اسم الموظف المستلم')
    hospitality_date = models.DateField(default=datetime.date.today, verbose_name='تاريخ الضيافة')
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_hospitality_movements',
        verbose_name='سجل بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-hospitality_date', '-id']
        verbose_name = 'حركة ضيافة كافيتريا'
        verbose_name_plural = 'حركات ضيافة الكافيتريا'

    @property
    def total_amount(self):
        return sum(line.total_amount for line in self.items.all())

    def __str__(self):
        return f'{self.board_member} - {self.hospitality_date}'


class CafeteriaHospitalityItem(models.Model):
    hospitality = models.ForeignKey(
        CafeteriaHospitality,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='حركة الضيافة',
    )
    item = models.ForeignKey(
        CafeteriaItem,
        on_delete=models.PROTECT,
        related_name='hospitality_items',
        verbose_name='الصنف',
    )
    item_code = models.PositiveIntegerField(default=0, verbose_name='كود الصنف وقت الحركة')
    item_name = models.CharField(max_length=200, verbose_name='اسم الصنف وقت الحركة')
    quantity = models.PositiveIntegerField(default=1, verbose_name='الكمية')
    unit_price = models.PositiveIntegerField(default=0, verbose_name='سعر البيع وقت الحركة')
    addon_name = models.CharField(max_length=200, blank=True, verbose_name='اسم الإضافة وقت الحركة')
    addon_quantity = models.PositiveIntegerField(default=0, verbose_name='كمية الإضافة')
    addon_unit_price = models.PositiveIntegerField(default=0, verbose_name='سعر الإضافة وقت الحركة')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        verbose_name = 'صنف حركة ضيافة'
        verbose_name_plural = 'أصناف حركات الضيافة'

    @property
    def total_amount(self):
        item_total = self.item.amount_for_quantity(self.quantity, self.unit_price)
        addon_total = (self.addon_quantity or 0) * (self.addon_unit_price or 0)
        return int(item_total + addon_total)

    def __str__(self):
        return f'{self.item_name} - {self.quantity}'


class CafeteriaHospitalityPayment(models.Model):
    board_member = models.ForeignKey(
        Shareholder,
        on_delete=models.PROTECT,
        related_name='cafeteria_hospitality_payments',
        verbose_name='الشخص',
    )
    payment_date = models.DateField(default=datetime.date.today, verbose_name='تاريخ التوريد')
    amount = models.PositiveIntegerField(verbose_name='المبلغ المورد')
    sale = models.OneToOneField(
        CafeteriaSale,
        on_delete=models.CASCADE,
        related_name='hospitality_payment',
        verbose_name='حركة المبيعات المرتبطة',
    )
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_hospitality_payments_created',
        verbose_name='سجل بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-payment_date', '-id']
        verbose_name = 'توريد مبلغ ضيافة'
        verbose_name_plural = 'توريدات مبالغ الضيافة'

    def __str__(self):
        return f'{self.board_member} - {self.payment_date} - {self.amount}'


class CafeteriaIngredientUsage(models.Model):
    component = models.ForeignKey(
        CafeteriaItem,
        on_delete=models.PROTECT,
        related_name='ingredient_usages',
        verbose_name='المكوّن المستهلك',
    )
    sale = models.ForeignKey(
        CafeteriaSale,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='ingredient_usages',
        verbose_name='حركة البيع',
    )
    hospitality_item = models.ForeignKey(
        CafeteriaHospitalityItem,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='ingredient_usages',
        verbose_name='حركة الضيافة',
    )
    quantity = models.PositiveIntegerField(verbose_name='الكمية المستهلكة')

    class Meta:
        verbose_name = 'استهلاك مكوّن كافيتريا'
        verbose_name_plural = 'استهلاك مكونات الكافيتريا'

    def __str__(self):
        return f'{self.component.name} - {self.quantity} {self.component.unit_label}'


class CafeteriaCashSupply(models.Model):
    branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_cash_supplies',
        verbose_name='الفرع',
    )
    supply_date = models.DateField(default=datetime.date.today, verbose_name='تاريخ التوريد')
    amount = models.PositiveIntegerField(verbose_name='مبلغ التوريد')
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_cash_supplies',
        verbose_name='سجل بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-supply_date', '-id']
        verbose_name = 'توريد مبلغ كافيتريا'
        verbose_name_plural = 'توريدات مبالغ الكافيتريا'

    def __str__(self):
        return f'{self.supply_date} - {self.amount}'


class CafeteriaOperatingExpense(models.Model):
    branch = models.ForeignKey(
        Branch,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_operating_expenses',
        verbose_name='الفرع',
    )
    expense_date = models.DateField(default=datetime.date.today, verbose_name='تاريخ المصروف')
    title = models.CharField(max_length=200, verbose_name='بيان المصروف')
    amount = models.PositiveIntegerField(verbose_name='قيمة المصروفات')
    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cafeteria_operating_expenses_created',
        verbose_name='سُجل بواسطة',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-expense_date', '-id']
        verbose_name = 'مصروف تشغيل كافيتريا'
        verbose_name_plural = 'مصاريف تشغيل الكافيتريا'

    def __str__(self):
        return f'{self.expense_date} - {self.title} - {self.amount}'
