import json
from datetime import date
from io import BytesIO
from pathlib import Path
from decimal import Decimal
from django import forms
from django.forms import inlineformset_factory, BaseInlineFormSet
from django.db.models import Q
from django.core.files.uploadedfile import UploadedFile, SimpleUploadedFile
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm, UsernameField
from .models import Academy, DailyBooking, Customer, Shareholder, ShareholderProfitWithdrawal, Employee, FoundingExpense, ExpenseCategory, AllocatedAmountCategory, AllocatedAmountTransaction, MonthlyExpense, DailyExpense, OperatingExpense, CafeteriaCategory, CafeteriaItem, CafeteriaRecipeComponent, CafeteriaPurchase, CafeteriaAddon, CafeteriaSale, CafeteriaCashSupply, CafeteriaOperatingExpense, UserPermission, AcademyOperationOverride, JobTitle, BonusTier, AppSetting, WebsiteSetting, Branch, BranchGalleryImage, Facility, FacilityGalleryImage, SportActivityMedia, Activity, AcademyMember, AcademyMonthlyRentPayment, AcademyDepositPlan, DailyIncomeSupply, FinancialVoucher, FinancialVoucherAcademyAllocation, FinancialVoucherIncomeAllocation, FinancialVoucherExpenseAllocation
from .constants import (
    OPERATION_PLACE_CHOICES, OPERATION_SCREEN_PLACES, TRAINING_DAY_CHOICES,
    TIME_CHOICES, TIME_INDEX, SPORT_ACTIVITY_CHOICES, TRAINING_SLOT_CHOICES,
    SUBSCRIPTION_TYPE_CHOICES, VARIABLE_RENT_TYPE_CHOICES, WEEKDAY_AR,
)

from PIL import Image, ImageOps, UnidentifiedImageError


def _resize_image_upload(upload, max_size=(1600, 1600)):
    """Normalize an uploaded image as an efficient WebP without cropping it."""
    if not isinstance(upload, UploadedFile):
        return upload
    try:
        upload.seek(0)
        with Image.open(upload) as source:
            source.seek(0)
            image = ImageOps.exif_transpose(source)
            image.thumbnail(max_size, Image.Resampling.LANCZOS)
            output = BytesIO()
            stem = Path(upload.name or 'image').stem
            has_alpha = image.mode in {'RGBA', 'LA'} or (
                image.mode == 'P' and 'transparency' in image.info
            )
            normalized = image.convert('RGBA' if has_alpha else 'RGB')
            normalized.save(output, format='WEBP', quality=84, method=6, exact=True)
            content_type, filename = 'image/webp', f'{stem}.webp'
    except (UnidentifiedImageError, OSError, ValueError):
        raise forms.ValidationError('ملف الصورة غير صالح. اختر صورة JPG أو PNG أو WEBP أو GIF سليمة.')
    upload.seek(0)
    return SimpleUploadedFile(filename, output.getvalue(), content_type=content_type)


def split_values(value):
    if not value:
        return []
    return [item.strip() for item in str(value).split(',') if item.strip()]


def _store_uploaded_image(instance, upload, field_prefix):
    # On an edit form Django returns the existing FieldFile when the user did
    # not choose a replacement.  That old path may no longer exist on Render's
    # ephemeral disk, while the durable bytes are safely stored in Neon.
    # Only touch the binary columns for a genuinely new browser upload.
    if not isinstance(upload, UploadedFile):
        return
    upload.seek(0)
    setattr(instance, f'{field_prefix}_data', upload.read())
    setattr(instance, f'{field_prefix}_content_type', getattr(upload, 'content_type', '') or 'image/jpeg')
    setattr(instance, f'{field_prefix}_name', upload.name)
    upload.seek(0)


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


def _slot_index(slot_label):
    if not slot_label:
        return None
    start = slot_label.split(' - ', 1)[0].strip() if ' - ' in slot_label else slot_label
    if start in TIME_INDEX:
        return TIME_INDEX[start]
    start_n = _norm(start)
    for time_label, idx in TIME_INDEX.items():
        if _norm(time_label) == start_n:
            return idx
    return None


def _range_indexes(start_time, end_time):
    start = TIME_INDEX.get(start_time)
    end = TIME_INDEX.get(end_time)
    if start is None or end is None or end <= start:
        return []
    return list(range(start, end))


def _time_ranges_overlap(first_start, first_end, second_start, second_end):
    """Use half-open ranges so touching bookings are not treated as overlapping."""
    first_start_idx = TIME_INDEX.get(first_start)
    first_end_idx = TIME_INDEX.get(first_end)
    second_start_idx = TIME_INDEX.get(second_start)
    second_end_idx = TIME_INDEX.get(second_end)
    if None in (first_start_idx, first_end_idx, second_start_idx, second_end_idx):
        return False
    return first_start_idx < second_end_idx and second_start_idx < first_end_idx


def _slot_labels_from_range(start_time, end_time):
    return [
        f'{TIME_CHOICES[idx][0]} - {TIME_CHOICES[idx + 1][0]}'
        for idx in _range_indexes(start_time, end_time)
        if 0 <= idx < len(TIME_CHOICES) - 1
    ]


def _format_conflict_slots(indexes):
    labels = []
    for idx in sorted(set(indexes)):
        if 0 <= idx < len(TIME_CHOICES) - 1:
            labels.append(f'{TIME_CHOICES[idx][0]} - {TIME_CHOICES[idx + 1][0]}')
    return '، '.join(labels) if labels else 'غير محدد'


def _schedule_entries(name, places, days, hours, source_label):
    entries = []
    slot_indexes = []
    for slot in hours:
        idx = _slot_index(slot)
        if idx is not None:
            slot_indexes.append(idx)
    for place in places:
        for day in days:
            entries.append({
                'name': name,
                'place': place,
                'day': day,
                'slots': set(slot_indexes),
                'source': source_label,
            })
    return entries


def _entries_from_detailed_schedule(schedule_rows, academy_name, subscription_type, selected_places=None):
    entries = []
    if subscription_type == 'fixed':
        for row in schedule_rows or []:
            place = row.get('place')
            day = row.get('day')
            slots = set(_range_indexes(row.get('start_time'), row.get('end_time')))
            if place and day and slots:
                entries.append({
                    'name': academy_name,
                    'place': place,
                    'day': day,
                    'slots': slots,
                    'source': 'جدول الإيجار الثابت',
                })
        all_days = [value for value, _ in TRAINING_DAY_CHOICES]
        all_slots = set(range(len(TIME_CHOICES) - 1))
        detailed_places = {entry['place'] for entry in entries}
        for place in selected_places or []:
            if place in detailed_places:
                continue
            for day in all_days:
                entries.append({'name': academy_name, 'place': place, 'day': day, 'slots': all_slots, 'source': 'إيجار ثابت'})
        return entries
    for row in schedule_rows or []:
        place = row.get('place')
        day = row.get('day')
        slots = set(_range_indexes(row.get('start_time'), row.get('end_time')))
        if place and day and slots:
            entries.append({'name': academy_name, 'place': place, 'day': day, 'slots': slots, 'source': 'جدول تفصيلي'})
    return entries


def _academy_schedule_conflict_messages(cleaned_data, instance=None):
    schedule_rows = cleaned_data.get('parsed_training_schedule') or []
    subscription_type = cleaned_data.get('subscription_type')
    places = cleaned_data.get('operation_place') or []
    days = cleaned_data.get('training_days') or []
    hours = cleaned_data.get('training_hours') or []
    start_date = cleaned_data.get('contract_start_date')
    application_date = cleaned_data.get('schedule_effective_date')
    if application_date and start_date and application_date > start_date:
        start_date = application_date
    end_date = cleaned_data.get('contract_end_date')
    if not start_date or not end_date:
        return []

    academy_name = cleaned_data.get('name') or 'الأكاديمية الجديدة'
    wanted_entries = _entries_from_detailed_schedule(schedule_rows, academy_name, subscription_type, places)
    if not wanted_entries and places and days and hours:
        wanted_entries = _schedule_entries(academy_name, places, days, hours, 'التدريب الأساسي')
        if cleaned_data.get('has_extra_hours'):
            extra_days = cleaned_data.get('extra_training_days') or days
            wanted_entries.extend(_schedule_entries(
                academy_name,
                cleaned_data.get('extra_training_place') or [],
                extra_days,
                cleaned_data.get('extra_training_hours') or [],
                'التدريب الإضافي',
            ))
    if not wanted_entries:
        return []

    messages = []
    existing_academies = Academy.objects.filter(contract_start_date__lte=end_date, contract_end_date__gte=start_date)
    if instance and instance.pk:
        existing_academies = existing_academies.exclude(pk=instance.pk)
    for academy in existing_academies:
        existing_entries = []
        for existing_schedule in academy.training_schedules_between(start_date, end_date):
            schedule_places = list(dict.fromkeys(
                row.get('place') for row in existing_schedule
                if isinstance(row, dict) and row.get('place')
            )) or academy.operation_places_list
            existing_entries.extend(_entries_from_detailed_schedule(
                existing_schedule,
                academy.name,
                academy.subscription_type,
                schedule_places,
            ))
        if not existing_entries:
            existing_entries = _schedule_entries(
                academy.name,
                academy.operation_places_list,
                academy.training_days_list,
                academy.training_hours_list,
                'التدريب الأساسي',
            )
            if academy.has_extra_hours:
                existing_entries.extend(_schedule_entries(
                    academy.name,
                    split_values(academy.extra_training_place),
                    split_values(academy.extra_training_days) or academy.training_days_list,
                    academy.extra_training_hours_list,
                    'التدريب الإضافي',
                ))
        for wanted in wanted_entries:
            for existing in existing_entries:
                overlap = wanted['slots'] & existing['slots']
                if _norm(wanted['place']) == _norm(existing['place']) and wanted['day'] == existing['day'] and overlap:
                    messages.append(
                        f"يوجد تداخل مع أكاديمية {academy.name}: المكان {wanted['place']}، اليوم {wanted['day']}، "
                        f"الساعات {_format_conflict_slots(overlap)} ({existing['source']})."
                    )

    bookings = DailyBooking.objects.filter(booking_date__range=(start_date, end_date))
    for booking in bookings:
        day_ar = WEEKDAY_AR.get(booking.booking_date.weekday(), '')
        booking_slots = set(_range_indexes(booking.start_time, booking.end_time))
        if not booking_slots:
            continue
        for wanted in wanted_entries:
            overlap = wanted['slots'] & booking_slots
            if _norm(wanted['place']) == _norm(booking.venue) and wanted['day'] == day_ar and overlap:
                messages.append(
                    f"يوجد تداخل مع حجز يومي باسم {booking.customer_name}: التاريخ {booking.booking_date}، "
                    f"المكان {booking.venue}، اليوم {day_ar}، الساعات {_format_conflict_slots(overlap)}."
                )
    return list(dict.fromkeys(messages))




def _academy_slot_conflicts(academy, booking_date, venue, wanted_start, wanted_end, selected_day_ar):
    """Return True when the academy still occupies any wanted slot after operation-screen overrides.

    This respects one-day deletions/edits made from شاشة التشغيل. If an academy hour was
    deleted for that date, the hour becomes available for daily bookings. If it was moved,
    conflict is checked against the moved venue/hour, not the original one.
    """
    wanted_slots = set(_range_indexes(wanted_start, wanted_end))
    if not wanted_slots:
        return ''

    source_occurrences = []
    schedule = academy.training_schedule_for_date(booking_date)
    if academy.subscription_type == 'fixed':
        detailed_rows = [
            row for row in schedule
            if row.get('place') and row.get('day') and _range_indexes(
                row.get('start_time'), row.get('end_time')
            )
        ]
        detailed_places = {row.get('place') for row in detailed_rows}
        for row in detailed_rows:
            if row.get('day') != selected_day_ar:
                continue
            place = row.get('place')
            for idx in _range_indexes(row.get('start_time'), row.get('end_time')):
                source_occurrences.append((place, idx, 'base'))
        schedule_places = {
            row.get('place') for row in schedule
            if isinstance(row, dict) and row.get('place')
        } or set(academy.operation_places_list)
        for place in schedule_places - detailed_places:
            for idx in range(len(TIME_CHOICES) - 1):
                source_occurrences.append((place, idx, 'base'))
    elif schedule:
        for row in schedule:
            if row.get('day') != selected_day_ar:
                continue
            place = row.get('place')
            for idx in _range_indexes(row.get('start_time'), row.get('end_time')):
                source_occurrences.append((place, idx, 'base'))
    else:
        if _contains_value(academy.training_days, selected_day_ar):
            for place in split_values(academy.operation_place):
                for slot in split_values(academy.training_hours):
                    idx = _slot_index(slot)
                    if idx is not None:
                        source_occurrences.append((place, idx, 'base'))
        extra_days = academy.extra_training_days or academy.training_days
        if academy.has_extra_hours and _contains_value(extra_days, selected_day_ar):
            for place in split_values(academy.extra_training_place):
                for slot in split_values(academy.extra_training_hours):
                    idx = _slot_index(slot)
                    if idx is not None:
                        source_occurrences.append((place, idx, 'extra'))

    override_map = {
        (_norm(item.original_place), item.original_slot_index): item
        for item in AcademyOperationOverride.objects.filter(
            academy=academy,
            booking_date=booking_date,
        )
    }
    for original_place, original_idx, conflict_type in source_occurrences:
        override = override_map.get((_norm(original_place), original_idx))
        if override and override.is_deleted:
            continue
        final_place = override.new_place if override and override.new_place else original_place
        final_idx = (
            override.new_slot_index
            if override and override.new_slot_index is not None
            else original_idx
        )
        if _norm(final_place) == _norm(venue) and final_idx in wanted_slots:
            return conflict_type
    return ''


FIXED_RENT_MONTHS = [
    (7, 'يوليو'), (8, 'أغسطس'), (9, 'سبتمبر'), (10, 'أكتوبر'),
    (11, 'نوفمبر'), (12, 'ديسمبر'), (1, 'يناير'), (2, 'فبراير'),
    (3, 'مارس'), (4, 'أبريل'), (5, 'مايو'), (6, 'يونيو'),
]


class AcademyForm(forms.ModelForm):
    branch = forms.ModelChoiceField(
        label='فرع التعاقد',
        queryset=Branch.objects.none(),
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    logo = forms.FileField(
        label='لوجو الأكاديمية',
        required=False,
        widget=forms.ClearableFileInput(attrs={
            'class': 'form-control',
            'accept': 'image/jpeg,image/png,image/webp,image/gif',
        }),
    )
    website_image = forms.FileField(
        label='صورة الأكاديمية على الموقع', required=False,
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp,image/gif'}),
    )
    manager_photo = forms.FileField(
        label='صورة مدير الأكاديمية', required=False,
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp,image/gif'}),
    )
    delete_logo = forms.BooleanField(
        label='حذف اللوجو الحالي', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'btn-check', 'autocomplete': 'off'}),
    )
    delete_website_image = forms.BooleanField(
        label='حذف صورة الأكاديمية الحالية', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'btn-check', 'autocomplete': 'off'}),
    )
    delete_manager_photo = forms.BooleanField(
        label='حذف صورة مدير الأكاديمية الحالية', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'btn-check', 'autocomplete': 'off'}),
    )
    training_schedule_data = forms.CharField(required=False, widget=forms.HiddenInput(attrs={'id': 'id_training_schedule_data'}))
    schedule_effective_date = forms.DateField(
        label='تاريخ التطبيق', required=False,
        widget=forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}),
    )
    sport_activity = forms.ChoiceField(
        label='النشاط الرياضي',
        choices=[('', 'اختر النشاط الرياضي')] + SPORT_ACTIVITY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    operation_place = forms.MultipleChoiceField(
        label='مكان التدريب',
        choices=OPERATION_PLACE_CHOICES,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '7'}),
        required=False,
    )
    subscription_type = forms.ChoiceField(
        label='نوع الاشتراك الشهري',
        choices=SUBSCRIPTION_TYPE_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_subscription_type'}),
    )
    variable_rent_type = forms.ChoiceField(
        label='اختيار القيمة المتغيرة',
        choices=[('', 'اختر نوع القيمة')] + VARIABLE_RENT_TYPE_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select variable-field'}),
    )
    variable_rent_value = forms.IntegerField(
        label='قيمة إيجار افتراضية',
        required=False,
        min_value=0,
        widget=forms.NumberInput(attrs={'class': 'form-control variable-field', 'step': '1'}),
    )
    training_days = forms.MultipleChoiceField(
        label='أيام التدريب',
        choices=TRAINING_DAY_CHOICES,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '7'}),
        required=False,
    )
    training_hours = forms.MultipleChoiceField(
        label='ساعات التدريب الأساسية',
        choices=TRAINING_SLOT_CHOICES,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '8'}),
        required=False,
    )
    has_extra_hours = forms.BooleanField(
        label='إضافة ساعات تدريب إضافية',
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'id_has_extra_hours'}),
    )
    extra_training_days = forms.MultipleChoiceField(
        label='أيام التدريب الإضافية',
        choices=TRAINING_DAY_CHOICES,
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '6'}),
    )
    extra_training_place = forms.MultipleChoiceField(
        label='مكان التدريب الإضافي',
        choices=OPERATION_PLACE_CHOICES,
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '6'}),
    )
    extra_training_hours = forms.MultipleChoiceField(
        label='ساعات التدريب الإضافية',
        choices=TRAINING_SLOT_CHOICES,
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '6'}),
    )

    class Meta:
        model = Academy
        fields = [
            'branch', 'name', 'name_en', 'logo', 'website_image', 'sport_activity', 'sport_activity_en', 'company_name', 'manager_name', 'manager_name_en', 'manager_national_id', 'manager_phone', 'manager_photo', 'manager_bio', 'manager_bio_en',
            'operation_place', 'contract_start_date', 'contract_end_date', 'subscription_type',
            'variable_rent_type', 'variable_rent_value', 'eess_share_percentage', 'security_deposit', 'training_days', 'training_hours',
            'has_extra_hours', 'extra_training_days', 'extra_training_place', 'extra_training_hours', 'notes',
            'website_description', 'website_description_en', 'is_published_on_website'
        ]
        widgets = {
            'branch': forms.Select(attrs={'class': 'form-select'}),
            'contract_start_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}),
            'contract_end_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date', 'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
            'website_description': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
            'website_description_en': forms.Textarea(attrs={'rows': 4, 'class': 'form-control', 'dir': 'ltr'}),
            'manager_bio': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
            'manager_bio_en': forms.Textarea(attrs={'rows': 4, 'class': 'form-control', 'dir': 'ltr'}),
            'is_published_on_website': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'eess_share_percentage': forms.NumberInput(attrs={'class': 'form-control share-field', 'step': '1', 'min': '0', 'max': '100'}),
            'security_deposit': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._original_training_schedule = json.loads(json.dumps(self.instance.training_schedule or []))
        self._original_schedule_history = json.loads(json.dumps(self.instance.training_schedule_history or []))
        self._original_schedule_effective_date = self.instance.training_schedule_effective_date
        self._original_contract_start_date = self.instance.contract_start_date
        self.fields['schedule_effective_date'].initial = (
            self.instance.training_schedule_effective_date
            or self.instance.contract_start_date
            or date.today()
        )
        saved_fixed_rents = self.instance.fixed_monthly_rents if self.instance and self.instance.pk else {}
        legacy_fixed_rent = int(self.instance.monthly_subscription or 0) if self.instance and self.instance.pk else None
        for month_number, month_label in FIXED_RENT_MONTHS:
            initial_value = saved_fixed_rents.get(str(month_number))
            if initial_value is None and legacy_fixed_rent is not None:
                initial_value = legacy_fixed_rent
            self.fields[f'fixed_rent_{month_number}'] = forms.IntegerField(
                label=month_label, required=False, min_value=0, initial=initial_value,
                widget=forms.NumberInput(attrs={
                    'class': 'form-control fixed-rent-input', 'step': '1', 'min': '0',
                    'data-month': month_number,
                }),
            )
        self.fields['branch'].queryset = Branch.objects.all().order_by('name')
        activity_names = list(Activity.objects.filter(is_active=True).values_list('name', flat=True).order_by('name'))
        static_names = [value for value, _ in SPORT_ACTIVITY_CHOICES]
        choices = []
        for name in activity_names + static_names:
            if name and name not in [value for value, _ in choices]:
                choices.append((name, name))
        if self.instance and self.instance.pk and self.instance.sport_activity and self.instance.sport_activity not in [value for value, _ in choices]:
            choices.insert(0, (self.instance.sport_activity, self.instance.sport_activity))
        self.fields['sport_activity'].choices = [('', 'اختر النشاط الرياضي')] + choices
        for name, field in self.fields.items():
            css_class = field.widget.attrs.get('class', '')
            if name in {'has_extra_hours', 'is_published_on_website'} or name.startswith('delete_'):
                continue
            if 'form-control' not in css_class and 'form-select' not in css_class:
                field.widget.attrs['class'] = (css_class + ' form-control').strip()
        if self.instance and self.instance.pk:
            self.fields['operation_place'].initial = split_values(self.instance.operation_place)
            self.fields['training_days'].initial = split_values(self.instance.training_days)
            self.fields['training_hours'].initial = split_values(self.instance.training_hours)
            self.fields['extra_training_days'].initial = split_values(getattr(self.instance, 'extra_training_days', ''))
            self.fields['extra_training_place'].initial = split_values(self.instance.extra_training_place)
            self.fields['extra_training_hours'].initial = split_values(self.instance.extra_training_hours)
            self.fields['has_extra_hours'].initial = bool(self.instance.has_extra_hours)
            self.fields['training_schedule_data'].initial = json.dumps(self._initial_schedule_rows(), ensure_ascii=False)

    @property
    def fixed_rent_fields(self):
        return [
            {'month': month_number, 'label': month_label, 'field': self[f'fixed_rent_{month_number}']}
            for month_number, month_label in FIXED_RENT_MONTHS
        ]

    @property
    def fixed_rent_total_value(self):
        if self.is_bound:
            total = 0
            for month_number, _label in FIXED_RENT_MONTHS:
                try:
                    total += max(0, int(self.data.get(f'fixed_rent_{month_number}') or 0))
                except (TypeError, ValueError):
                    continue
            return total
        if self.instance and self.instance.pk:
            return self.instance.fixed_rent_total
        return 0

    def _initial_schedule_rows(self):
        if self.instance and self.instance.pk and self.instance.training_schedule:
            return self.instance.training_schedule
        rows = []
        for place in split_values(getattr(self.instance, 'operation_place', '')):
            for day in split_values(getattr(self.instance, 'training_days', '')):
                for slot in split_values(getattr(self.instance, 'training_hours', '')):
                    if ' - ' not in slot:
                        continue
                    start_time, end_time = [part.strip() for part in slot.split(' - ', 1)]
                    rows.append({'place': place, 'day': day, 'start_time': start_time, 'end_time': end_time, 'hourly_rent': self.instance.variable_rent_value or 0})
        return rows

    def clean_logo(self):
        logo = self.cleaned_data.get('logo')
        if not logo:
            return logo
        allowed_types = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}
        if getattr(logo, 'content_type', '') not in allowed_types:
            raise forms.ValidationError('اختر صورة بصيغة JPG أو PNG أو WEBP أو GIF.')
        if logo.size > 5 * 1024 * 1024:
            raise forms.ValidationError('حجم لوجو الأكاديمية يجب ألا يتجاوز 5 ميجابايت.')
        return _resize_image_upload(logo, (800, 800))

    def _clean_public_image(self, field_name, label):
        image = self.cleaned_data.get(field_name)
        if not image:
            return image
        allowed_types = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}
        if getattr(image, 'content_type', '') not in allowed_types:
            raise forms.ValidationError(f'اختر {label} بصيغة JPG أو PNG أو WEBP أو GIF.')
        if image.size > 5 * 1024 * 1024:
            raise forms.ValidationError(f'حجم {label} يجب ألا يتجاوز 5 ميجابايت.')
        sizes = {'website_image': (1600, 1100), 'manager_photo': (1000, 1400)}
        return _resize_image_upload(image, sizes.get(field_name, (1600, 1600)))

    def clean_website_image(self):
        return self._clean_public_image('website_image', 'صورة الأكاديمية')

    def clean_manager_photo(self):
        return self._clean_public_image('manager_photo', 'صورة مدير الأكاديمية')

    def clean(self):
        cleaned_data = super().clean()
        subscription_type = cleaned_data.get('subscription_type')
        variable_rent_type = cleaned_data.get('variable_rent_type')
        variable_rent_value = cleaned_data.get('variable_rent_value')
        schedule_effective_date = cleaned_data.get('schedule_effective_date')
        contract_start_date = cleaned_data.get('contract_start_date')
        contract_end_date = cleaned_data.get('contract_end_date')
        if not schedule_effective_date:
            schedule_effective_date = (
                self._original_schedule_effective_date or contract_start_date or date.today()
            )
            cleaned_data['schedule_effective_date'] = schedule_effective_date
        if schedule_effective_date and contract_start_date and schedule_effective_date < contract_start_date:
            self.add_error('schedule_effective_date', 'تاريخ التطبيق لا يمكن أن يسبق بداية التعاقد.')
        if schedule_effective_date and contract_end_date and schedule_effective_date > contract_end_date:
            self.add_error('schedule_effective_date', 'تاريخ التطبيق لا يمكن أن يتجاوز نهاية التعاقد.')
        raw_schedule = cleaned_data.get('training_schedule_data') or '[]'
        try:
            parsed_rows = json.loads(raw_schedule)
        except json.JSONDecodeError:
            parsed_rows = []
        parsed_rows = [row for row in parsed_rows if isinstance(row, dict)]
        selected_places = []
        selected_days = []
        selected_hours = []
        normalized_rows = []
        if subscription_type == 'fixed':
            fixed_rents = {}
            has_new_fixed_values = any(
                f'fixed_rent_{month}' in self.data for month, _label in FIXED_RENT_MONTHS
            )
            legacy_value = self.data.get('monthly_subscription') if self.is_bound else None
            for month_number, month_label in FIXED_RENT_MONTHS:
                field_name = f'fixed_rent_{month_number}'
                value = cleaned_data.get(field_name)
                if not has_new_fixed_values and legacy_value not in (None, ''):
                    try:
                        value = max(0, int(legacy_value))
                    except (TypeError, ValueError):
                        value = None
                if value is None:
                    self.add_error(field_name, f'أدخل قيمة إيجار شهر {month_label}.')
                else:
                    fixed_rents[str(month_number)] = int(value)
            cleaned_data['fixed_monthly_rents'] = fixed_rents
            for row in parsed_rows:
                place = row.get('place')
                if place and place not in selected_places:
                    selected_places.append(place)
                day = row.get('day')
                start_time = row.get('start_time')
                end_time = row.get('end_time')
                slots = _range_indexes(start_time, end_time)
                if not (place and day and slots):
                    continue
                normalized_rows.append({
                    'place': place,
                    'day': day,
                    'start_time': start_time,
                    'end_time': end_time,
                    'hourly_rent': 0,
                })
                if day not in selected_days:
                    selected_days.append(day)
                for label in _slot_labels_from_range(start_time, end_time):
                    if label not in selected_hours:
                        selected_hours.append(label)
            if not selected_places:
                selected_places = cleaned_data.get('operation_place') or []
            if not selected_places:
                raise forms.ValidationError('اختر مكان تدريب واحد على الأقل للأكاديمية الثابتة.')
        elif subscription_type in {'variable', 'revenue_share'}:
            requires_hourly_rent = subscription_type == 'variable'
            if requires_hourly_rent and not variable_rent_type:
                cleaned_data['variable_rent_type'] = 'hour'
            for row in parsed_rows:
                place = row.get('place')
                day = row.get('day')
                start_time = row.get('start_time')
                end_time = row.get('end_time')
                hourly_rent = row.get('hourly_rent') if requires_hourly_rent else 0
                slots = _range_indexes(start_time, end_time)
                try:
                    hourly_rent = max(0, int(hourly_rent or 0))
                except (TypeError, ValueError):
                    hourly_rent = 0
                if not (place and day and slots):
                    continue
                if requires_hourly_rent and hourly_rent <= 0:
                    raise forms.ValidationError(f'أدخل قيمة إيجار الساعة للمكان {place} يوم {day}.')
                normalized_rows.append({'place': place, 'day': day, 'start_time': start_time, 'end_time': end_time, 'hourly_rent': hourly_rent})
                if place not in selected_places:
                    selected_places.append(place)
                if day not in selected_days:
                    selected_days.append(day)
                for label in _slot_labels_from_range(start_time, end_time):
                    if label not in selected_hours:
                        selected_hours.append(label)
            if not normalized_rows:
                required_details = '، وقيمة إيجار الساعة' if requires_hourly_rent else ''
                raise forms.ValidationError(f'أضف جدول تدريب واحد على الأقل: مكان التدريب، اليوم، من الساعة، إلى الساعة{required_details}.')
        if subscription_type == 'fixed':
            detailed_places = {row['place'] for row in normalized_rows}
            cleaned_data['parsed_training_schedule'] = normalized_rows + [
                {'place': place} for place in selected_places if place not in detailed_places
            ]
        else:
            cleaned_data['parsed_training_schedule'] = normalized_rows
        cleaned_data['operation_place'] = selected_places
        if subscription_type in {'fixed', 'variable', 'revenue_share'}:
            cleaned_data['training_days'] = selected_days
            cleaned_data['training_hours'] = selected_hours
        if subscription_type == 'variable':
            cleaned_data['variable_rent_value'] = variable_rent_value or 0
        if cleaned_data.get('has_extra_hours'):
            if not cleaned_data.get('extra_training_place'):
                raise forms.ValidationError('اختر مكان التدريب الإضافي.')
            if not cleaned_data.get('extra_training_hours'):
                raise forms.ValidationError('اختر ساعات التدريب الإضافية.')
            if not cleaned_data.get('extra_training_days'):
                cleaned_data['extra_training_days'] = cleaned_data.get('training_days') or []
        conflict_messages = _academy_schedule_conflict_messages(cleaned_data, self.instance)
        if conflict_messages:
            raise forms.ValidationError('لا يمكن حفظ الأكاديمية بسبب تداخل في مواعيد التدريب: ' + ' '.join(conflict_messages))
        return cleaned_data

    def save(self, commit=True):
        academy = super().save(commit=False)
        for field_name in ('logo', 'website_image', 'manager_photo'):
            if self.cleaned_data.get(f'delete_{field_name}'):
                setattr(academy, f'{field_name}_data', None)
                setattr(academy, f'{field_name}_content_type', '')
                setattr(academy, f'{field_name}_name', '')
        logo = self.cleaned_data.get('logo')
        if logo:
            academy.logo_data = logo.read()
            academy.logo_content_type = getattr(logo, 'content_type', '') or 'image/png'
            academy.logo_name = logo.name
        for field_name in ('website_image', 'manager_photo'):
            uploaded = self.cleaned_data.get(field_name)
            if uploaded:
                setattr(academy, f'{field_name}_data', uploaded.read())
                setattr(academy, f'{field_name}_content_type', getattr(uploaded, 'content_type', '') or 'image/jpeg')
                setattr(academy, f'{field_name}_name', uploaded.name)
        academy.operation_place = ', '.join(self.cleaned_data.get('operation_place', []))
        academy.training_days = ', '.join(self.cleaned_data.get('training_days', []))
        academy.training_hours = ', '.join(self.cleaned_data.get('training_hours', []))
        new_schedule = self.cleaned_data.get('parsed_training_schedule', [])
        effective_date = self.cleaned_data.get('schedule_effective_date') or academy.contract_start_date
        schedule_changed = (
            new_schedule != self._original_training_schedule
            or effective_date != self._original_schedule_effective_date
        )
        if academy.pk and schedule_changed:
            cutoff = effective_date.isoformat()
            history = [
                item for item in self._original_schedule_history
                if isinstance(item, dict) and str(item.get('effective_date') or '') < cutoff
            ]
            old_effective = self._original_schedule_effective_date or self._original_contract_start_date
            if self._original_training_schedule and old_effective and old_effective < effective_date:
                old_key = old_effective.isoformat()
                history = [item for item in history if item.get('effective_date') != old_key]
                history.append({
                    'effective_date': old_key,
                    'schedule': self._original_training_schedule,
                })
            academy.training_schedule_history = sorted(
                history, key=lambda item: str(item.get('effective_date') or '')
            )
        elif not academy.pk:
            academy.training_schedule_history = []
        academy.training_schedule = new_schedule
        academy.training_schedule_effective_date = effective_date
        academy.has_extra_hours = bool(self.cleaned_data.get('has_extra_hours'))
        if academy.has_extra_hours:
            academy.extra_training_days = ', '.join(self.cleaned_data.get('extra_training_days', []))
            academy.extra_training_place = ', '.join(self.cleaned_data.get('extra_training_place', []))
            academy.extra_training_hours = ', '.join(self.cleaned_data.get('extra_training_hours', []))
        else:
            academy.extra_training_days = ''
            academy.extra_training_place = ''
            academy.extra_training_hours = ''
        if academy.subscription_type == 'fixed':
            academy.fixed_monthly_rents = self.cleaned_data.get('fixed_monthly_rents', {})
            academy.monthly_subscription = int(academy.fixed_monthly_rents.get('7', 0))
            academy.variable_rent_type = ''
            academy.variable_rent_value = 0
            academy.eess_share_percentage = 0
        if academy.subscription_type == 'variable':
            academy.fixed_monthly_rents = {}
            academy.eess_share_percentage = 0
        if academy.subscription_type == 'revenue_share':
            academy.monthly_subscription = 0
            academy.fixed_monthly_rents = {}
            academy.variable_rent_type = ''
            academy.variable_rent_value = 0
        if commit:
            academy.save()
        return academy


class ActivityForm(forms.ModelForm):
    training_places = forms.MultipleChoiceField(
        label='أماكن التدريب المتاحة',
        choices=OPERATION_PLACE_CHOICES,
        widget=forms.SelectMultiple(attrs={'class': 'form-select multi-select', 'size': '7'}),
        required=False,
    )

    class Meta:
        model = Activity
        fields = ['name', 'training_places', 'income_type', 'eess_share_percentage', 'is_active', 'notes']
        widgets = {
            'income_type': forms.Select(attrs={'class': 'form-select'}),
            'eess_share_percentage': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'max': '100'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['training_places'].initial = split_values(self.instance.training_places)
        for name, field in self.fields.items():
            if name in {'is_active', 'is_published_on_website'}:
                continue
            css = field.widget.attrs.get('class', '')
            if field.widget.__class__.__name__ == 'Select':
                field.widget.attrs['class'] = 'form-select'
            elif 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()

    def save(self, commit=True):
        activity = super().save(commit=False)
        activity.training_places = ', '.join(self.cleaned_data.get('training_places', []))
        if activity.income_type != Activity.INCOME_REVENUE_SHARE:
            activity.eess_share_percentage = 0
        if commit:
            activity.save()
        return activity


class AcademyMemberForm(forms.ModelForm):
    photo = forms.FileField(
        label='إضافة صورة', required=False,
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp,image/gif'}),
    )
    delete_photo = forms.BooleanField(
        label='حذف الصورة الحالية', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'btn-check', 'autocomplete': 'off'}),
    )

    class Meta:
        model = AcademyMember
        fields = ['role', 'name', 'name_en', 'phone', 'national_id', 'job_title', 'job_title_en', 'birth_date', 'photo', 'is_active', 'notes', 'website_bio', 'website_bio_en', 'is_published_on_website']
        widgets = {
            'role': forms.Select(attrs={'class': 'form-select'}),
            'birth_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),

            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
            'website_bio': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
            'website_bio_en': forms.Textarea(attrs={'rows': 4, 'class': 'form-control', 'dir': 'ltr'}),
            'is_published_on_website': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, fixed_role=None, **kwargs):
        self.fixed_role = fixed_role
        super().__init__(*args, **kwargs)
        if self.fixed_role in dict(AcademyMember.ROLE_CHOICES):
            self.fields.pop('role', None)
        elif self.fixed_role == 'staff':
            self.fields['role'].label = 'النوع'
            self.fields['role'].choices = [
                (AcademyMember.ROLE_COACH, 'مدرب'),
                (AcademyMember.ROLE_ADMIN, 'إداري'),
            ]
        effective_role = (
            self.instance.role
            if self.fixed_role == 'staff' and self.instance and self.instance.pk
            else self.fixed_role or (self.instance.role if self.instance and self.instance.pk else '')
        )
        if effective_role == AcademyMember.ROLE_PLAYER:
            self.fields.pop('job_title', None)
            self.fields.pop('job_title_en', None)
        else:
            self.fields.pop('birth_date', None)
            self.fields.pop('monthly_subscription', None)
        for name, field in self.fields.items():
            if name in {'is_active', 'is_published_on_website'} or name == 'delete_photo':
                continue
            css = field.widget.attrs.get('class', '')
            if field.widget.__class__.__name__ == 'Select':
                field.widget.attrs['class'] = 'form-select'
            elif 'form-control' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()

    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        if not photo:
            return photo
        allowed_types = {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}
        if getattr(photo, 'content_type', '') not in allowed_types:
            raise forms.ValidationError('اختر صورة بصيغة JPG أو PNG أو WEBP أو GIF.')
        if photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError('حجم الصورة يجب ألا يتجاوز 5 ميجابايت.')
        return _resize_image_upload(photo, (1000, 1400))

    def save(self, commit=True):
        member = super().save(commit=False)
        if self.fixed_role in dict(AcademyMember.ROLE_CHOICES):
            member.role = self.fixed_role
        if member.role != AcademyMember.ROLE_PLAYER:
            member.monthly_subscription = 0
            member.birth_date = None
        else:
            member.job_title = ''
        if self.cleaned_data.get('delete_photo'):
            member.photo_data = None
            member.photo_content_type = ''
            member.photo_name = ''
        photo = self.cleaned_data.get('photo')
        if photo:
            member.photo_data = photo.read()
            member.photo_content_type = getattr(photo, 'content_type', '') or 'image/jpeg'
            member.photo_name = photo.name
        if commit:
            member.save()
        return member


class AppSettingForm(forms.ModelForm):
    class Meta:
        model = AppSetting
        fields = ['program_name', 'company_name', 'company_short_name', 'company_name_ar', 'company_logo', 'main_screen_image']
        widgets = {
            'program_name': forms.TextInput(attrs={'class': 'form-control'}),
            'company_name': forms.TextInput(attrs={'class': 'form-control'}),
            'company_short_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'مثال: EESS'}),
            'company_name_ar': forms.TextInput(attrs={'class': 'form-control'}),
            'company_logo': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'main_screen_image': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == 'is_published_on_website':
                continue
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
        if self.instance and self.instance.pk:
            if self.instance.company_logo:
                self.fields['company_logo'].help_text = 'لوجو الشركة الحالي محفوظ تلقائيًا. اختر ملفًا فقط إذا أردت استبداله.'
            if self.instance.main_screen_image:
                self.fields['main_screen_image'].help_text = 'الصورة الحالية محفوظة تلقائيًا. اختر ملفًا فقط إذا أردت استبدالها.'

    def clean_company_logo(self):
        return _resize_image_upload(self.cleaned_data.get('company_logo'), (1000, 1000))

    def clean_main_screen_image(self):
        return _resize_image_upload(self.cleaned_data.get('main_screen_image'), (1920, 1400))

    def save(self, commit=True):
        setting = super().save(commit=False)
        _store_uploaded_image(setting, self.cleaned_data.get('company_logo'), 'company_logo')
        _store_uploaded_image(setting, self.cleaned_data.get('main_screen_image'), 'main_screen_image')
        if commit:
            setting.save()
        return setting


class WebsiteSettingForm(forms.ModelForm):
    class Meta:
        model = WebsiteSetting
        fields = [
            'hero_title_ar', 'hero_title_en', 'hero_text', 'hero_text_en', 'hero_image',
            'about_title', 'about_title_en', 'about_text', 'about_text_en', 'about_image',
            'phone', 'email', 'address', 'address_en', 'whatsapp', 'location_url',
            'facebook_url', 'instagram_url', 'youtube_url',
            'footer_text', 'footer_text_en', 'is_published',
        ]
        widgets = {
            'hero_text': forms.Textarea(attrs={'rows': 4}),
            'hero_text_en': forms.Textarea(attrs={'rows': 4, 'dir': 'ltr'}),
            'about_text': forms.Textarea(attrs={'rows': 6}),
            'about_text_en': forms.Textarea(attrs={'rows': 6, 'dir': 'ltr'}),
            'hero_image': forms.FileInput(attrs={'accept': 'image/*'}),
            'about_image': forms.FileInput(attrs={'accept': 'image/*'}),
            'location_url': forms.URLInput(attrs={
                'dir': 'ltr',
                'placeholder': 'https://maps.google.com/...',
            }),
            'is_published': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == 'is_published':
                continue
            field.widget.attrs['class'] = 'form-control'
        if self.instance and self.instance.pk:
            if self.instance.hero_image:
                self.fields['hero_image'].help_text = 'الصورة الحالية محفوظة؛ اختر ملفًا فقط لاستبدالها.'
            if self.instance.about_image:
                self.fields['about_image'].help_text = 'الصورة الحالية محفوظة؛ اختر ملفًا فقط لاستبدالها.'
        self.fields['location_url'].help_text = 'ألصق رابط موقع الشركة من Google Maps ليظهر للزوار في قسم التواصل.'

    def clean_hero_image(self):
        return _resize_image_upload(self.cleaned_data.get('hero_image'), (1920, 1400))

    def clean_about_image(self):
        return _resize_image_upload(self.cleaned_data.get('about_image'), (1600, 1600))

    def save(self, commit=True):
        setting = super().save(commit=False)
        _store_uploaded_image(setting, self.cleaned_data.get('hero_image'), 'hero_image')
        _store_uploaded_image(setting, self.cleaned_data.get('about_image'), 'about_image')
        if commit:
            setting.save()
        return setting


class DailyIncomeSupplyForm(forms.ModelForm):
    class Meta:
        model = DailyIncomeSupply
        fields = ['supply_date', 'amount', 'notes']
        labels = {
            'supply_date': 'تاريخ التوريد',
            'amount': 'المبلغ المورد',
            'notes': 'ملاحظات',
        }
        widgets = {
            'supply_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'min': 1, 'step': 1, 'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
        }


class BranchForm(forms.ModelForm):
    security_arrival_lead_minutes = forms.IntegerField(
        required=False, min_value=0, max_value=1440, initial=30,
        label='إظهار اللاعبين قبل التدريب بالدقائق',
    )

    def clean_security_arrival_lead_minutes(self):
        value = self.cleaned_data.get('security_arrival_lead_minutes')
        return self.instance.security_arrival_lead_minutes if value is None else value

    class Meta:
        model = Branch
        fields = ['name', 'name_en', 'short_name', 'security_closing_time', 'security_arrival_lead_minutes', 'location', 'location_en', 'logo', 'image', 'notes', 'website_description', 'website_description_en', 'is_published_on_website']
        widgets = {
            'security_closing_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'logo': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'image': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
            'website_description': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
            'website_description_en': forms.Textarea(attrs={'rows': 4, 'class': 'form-control', 'dir': 'ltr'}),
            'is_published_on_website': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == 'is_published_on_website':
                continue
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
        if self.instance and self.instance.pk:
            if self.instance.logo:
                self.fields['logo'].help_text = 'لوجو الفرع الحالي محفوظ تلقائيًا. اختر ملفًا فقط إذا أردت استبداله.'
            if self.instance.image:
                self.fields['image'].help_text = 'صورة الفرع الحالية محفوظة تلقائيًا. اختر ملفًا فقط إذا أردت استبدالها.'

    def save(self, commit=True):
        branch = super().save(commit=False)
        logo = _resize_image_upload(self.cleaned_data.get('logo'))
        image = _resize_image_upload(self.cleaned_data.get('image'))
        if isinstance(logo, UploadedFile):
            branch.logo = logo
        if isinstance(image, UploadedFile):
            branch.image = image
        _store_uploaded_image(branch, logo, 'logo')
        _store_uploaded_image(branch, image, 'image')
        if commit:
            branch.save()
        return branch


class BranchGalleryImageForm(forms.ModelForm):
    class Meta:
        model = BranchGalleryImage
        fields = ['image', 'caption']
        widgets = {
            'image': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/jpeg,image/png,image/webp,image/gif',
            }),
            'caption': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': 250,
                'placeholder': 'اكتب شرحًا مختصرًا من سطر واحد للصورة',
            }),
        }

    def clean(self):
        cleaned = super().clean()
        image = cleaned.get('image')
        caption = (cleaned.get('caption') or '').strip()
        if image and not caption:
            self.add_error('caption', 'اكتب شرحًا مختصرًا للصورة.')
        if caption and not image and not self.instance.pk:
            self.add_error('image', 'اختر صورة لهذا الشرح.')
        return cleaned

    def save(self, commit=True):
        gallery_image = super().save(commit=False)
        image = _resize_image_upload(self.cleaned_data.get('image'))
        if isinstance(image, UploadedFile):
            gallery_image.image = image
        _store_uploaded_image(gallery_image, image, 'image')
        if commit:
            gallery_image.save()
        return gallery_image


BranchGalleryImageFormSet = inlineformset_factory(
    Branch,
    BranchGalleryImage,
    form=BranchGalleryImageForm,
    extra=1,
    can_delete=True,
)


class FacilityForm(forms.ModelForm):
    class Meta:
        model = Facility
        fields = ['branch', 'name', 'facility_type', 'hourly_rent', 'daily_rent', 'image', 'notes']
        widgets = {
            'branch': forms.Select(attrs={'class': 'form-select'}),
            'facility_type': forms.Select(attrs={'class': 'form-select'}),
            'hourly_rent': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'daily_rent': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'image': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if field.widget.__class__.__name__ == 'Select':
                field.widget.attrs['class'] = 'form-select'
            elif 'form-control' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
        if self.instance and self.instance.pk:
            if self.instance.image_name:
                self.fields['image'].help_text = 'الصورة الأساسية محفوظة دائمًا. اختر ملفًا فقط لاستبدالها.'
            elif self.instance.image:
                self.fields['image'].help_text = 'ملف الصورة القديمة غير متاح على الخادم؛ أعد رفع الصورة مرة واحدة لحفظها دائمًا.'

    def save(self, commit=True):
        facility = super().save(commit=False)
        image = _resize_image_upload(self.cleaned_data.get('image'))
        if isinstance(image, UploadedFile):
            facility.image = image
        _store_uploaded_image(facility, image, 'image')
        if commit:
            facility.save()
        return facility


class FacilityGalleryImageForm(forms.ModelForm):
    class Meta:
        model = FacilityGalleryImage
        fields = ['image', 'caption']
        widgets = {
            'image': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/jpeg,image/png,image/webp,image/gif',
            }),
            'caption': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': 250,
                'placeholder': 'اكتب التعليق الذي سيظهر أسفل الصورة في الموقع',
            }),
        }

    def clean(self):
        cleaned = super().clean()
        image = cleaned.get('image')
        caption = (cleaned.get('caption') or '').strip()
        if image and not caption:
            self.add_error('caption', 'اكتب تعليقًا للصورة.')
        if caption and not image and not self.instance.pk:
            self.add_error('image', 'اختر صورة لهذا التعليق.')
        return cleaned

    def save(self, commit=True):
        gallery_image = super().save(commit=False)
        image = _resize_image_upload(self.cleaned_data.get('image'))
        if isinstance(image, UploadedFile):
            gallery_image.image = image
        _store_uploaded_image(gallery_image, image, 'image')
        if commit:
            gallery_image.save()
        return gallery_image


FacilityGalleryImageFormSet = inlineformset_factory(
    Facility,
    FacilityGalleryImage,
    form=FacilityGalleryImageForm,
    extra=1,
    can_delete=True,
)

class SportActivityMediaForm(forms.ModelForm):
    name = forms.ChoiceField(
        label='اسم الرياضة / النشاط',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = SportActivityMedia
        fields = ['name', 'name_en', 'image', 'description', 'description_en', 'is_active']
        widgets = {
            'name_en': forms.TextInput(attrs={
                'class': 'form-control',
                'dir': 'ltr',
                'placeholder': 'Example: Football',
            }),
            'image': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'image/jpeg,image/png,image/webp,image/gif',
            }),
            'description': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
            'description_en': forms.Textarea(attrs={'rows': 3, 'class': 'form-control', 'dir': 'ltr'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        activity_names = set(
            Activity.objects.filter(is_active=True)
            .exclude(name='')
            .values_list('name', flat=True)
        )
        activity_names.update(
            Academy.objects.exclude(sport_activity='')
            .values_list('sport_activity', flat=True)
        )
        activity_names.update(
            value for value, _label in SPORT_ACTIVITY_CHOICES if value
        )
        activity_names.update(
            SportActivityMedia.objects.exclude(name='')
            .values_list('name', flat=True)
        )
        if self.instance and self.instance.pk and self.instance.name:
            activity_names.add(self.instance.name)
        selected_name = (
            self.data.get('name')
            if self.is_bound
            else (self.instance.name if self.instance and self.instance.pk else '')
        )
        self.fields['name'].choices = [
            ('', 'اختر الرياضة / النشاط')
        ] + [(name, name) for name in sorted(activity_names)]
        self.fields['name'].initial = selected_name
        self.fields['image'].help_text = (
            'اختر صورة بصيغة JPG أو PNG أو WEBP أو GIF.'
            if not (self.instance and self.instance.pk and self.instance.image)
            else 'الصورة الحالية محفوظة؛ اختر ملفًا فقط إذا أردت استبدالها.'
        )
        for name, field in self.fields.items():
            if name == 'is_active':
                continue
            if name == 'name':
                field.widget.attrs['class'] = 'form-select'
                continue
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        duplicate = SportActivityMedia.objects.filter(name__iexact=name)
        if self.instance and self.instance.pk:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise forms.ValidationError(
                'تم إنشاء قسم صور لهذه الرياضة / النشاط من قبل؛ استخدم زر تعديل.'
            )
        return name

    def clean_image(self):
        return _resize_image_upload(self.cleaned_data.get('image'), (1600, 1200))

    def save(self, commit=True):
        item = super().save(commit=False)
        _store_uploaded_image(item, self.cleaned_data.get('image'), 'image')
        if commit:
            item.save()
        return item


class AcademyMonthlyRentPaymentForm(forms.ModelForm):
    class Meta:
        model = AcademyMonthlyRentPayment
        fields = ['paid_amount', 'payment_date', 'supplied_amount', 'supplied_date', 'notes']
        widgets = {
            'paid_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'payment_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'supplied_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'supplied_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'notes': forms.TextInput(attrs={'class': 'form-control'}),
        }


class AcademyDepositPlanForm(forms.ModelForm):
    class Meta:
        model = AcademyDepositPlan
        fields = ['total_amount', 'notes']
        widgets = {
            'total_amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def clean_total_amount(self):
        amount = self.cleaned_data.get('total_amount') or 0
        if amount <= 0:
            raise forms.ValidationError('أدخل مبلغ تأمين أكبر من صفر.')
        return amount


class FinancialVoucherForm(forms.ModelForm):
    income_sources = forms.MultipleChoiceField(
        label='مصادر الدخل',
        choices=FinancialVoucher.INCOME_SOURCE_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    daily_booking_amount = forms.IntegerField(
        label='مبلغ الحجز اليومي', required=False, min_value=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
    )
    cafeteria_amount = forms.IntegerField(
        label='مبلغ دخل الكافيتريا', required=False, min_value=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
    )
    cafeteria_date_from = forms.DateField(
        label='دخل الكافيتريا من تاريخ', required=False,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    cafeteria_date_to = forms.DateField(
        label='دخل الكافيتريا إلى تاريخ', required=False,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    academies = forms.ModelMultipleChoiceField(
        label='اسم الأكاديمية',
        queryset=Academy.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-select', 'size': '7'}),
    )
    academy_allocations = forms.CharField(required=False, widget=forms.HiddenInput())
    expense_allocations = forms.CharField(required=False, widget=forms.HiddenInput())
    signature_title = forms.ChoiceField(
        label='مسمى وظيفة التوقيع',
        choices=[],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    signature_name = forms.CharField(
        label='اسم الموظف الموقّع',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'readonly': 'readonly'}),
    )

    class Meta:
        model = FinancialVoucher
        fields = [
            'daily_booking_date_from', 'daily_booking_date_to',
            'expense_category', 'amount', 'statement', 'voucher_date',
            'signature_title', 'signature_name',
        ]
        widgets = {
            'daily_booking_date_from': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'daily_booking_date_to': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'expense_category': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
            'statement': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
            'voucher_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

    def __init__(self, *args, **kwargs):
        self.fixed_signature = kwargs.pop('fixed_signature', None)
        self.voucher_type = kwargs.pop('voucher_type', None) or (
            self.instance.voucher_type if self.instance and self.instance.pk else ''
        )
        super().__init__(*args, **kwargs)
        self.fields['academies'].queryset = Academy.objects.order_by('name')
        if self.voucher_type == FinancialVoucher.TYPE_SUPPLY:
            self.fields['amount'].label = 'إجمالي المبلغ المالي'
            self.fields['amount'].required = False
            self.fields['amount'].widget.attrs['readonly'] = 'readonly'
            self.fields.pop('statement', None)
            self.fields.pop('expense_category', None)
        else:
            self.fields['amount'].label = 'إجمالي المبلغ المالي'
            self.fields['amount'].required = False
            self.fields['amount'].widget.attrs['readonly'] = 'readonly'
            self.fields['statement'].required = False
            self.fields['statement'].widget.attrs['readonly'] = 'readonly'
            self.fields['expense_category'].required = False
            self.fields['expense_category'].empty_label = 'اختر بند الصرف'
            self.fields.pop('income_sources', None)
            self.fields.pop('daily_booking_amount', None)
            self.fields.pop('cafeteria_amount', None)
            self.fields.pop('cafeteria_date_from', None)
            self.fields.pop('cafeteria_date_to', None)
            self.fields.pop('daily_booking_date_from', None)
            self.fields.pop('daily_booking_date_to', None)
            self.fields.pop('academies', None)
            self.fields.pop('academy_allocations', None)
        if self.instance and self.instance.pk and self.voucher_type == FinancialVoucher.TYPE_DISBURSEMENT:
            allocations = list(self.instance.expense_allocations.select_related('category'))
            if allocations:
                self.fields['expense_allocations'].initial = json.dumps([
                    {
                        'category_id': row.category_id,
                        'amount': row.amount,
                        'date_from': row.period_date_from.isoformat() if row.period_date_from else '',
                        'date_to': row.period_date_to.isoformat() if row.period_date_to else '',
                    }
                    for row in allocations
                ])
            elif self.instance.expense_category_id:
                self.fields['expense_allocations'].initial = json.dumps([{
                    'category_id': self.instance.expense_category_id,
                    'amount': self.instance.amount,
                    'date_from': '',
                    'date_to': '',
                }])
        if self.instance and self.instance.pk and self.voucher_type == FinancialVoucher.TYPE_SUPPLY:
            income_rows = list(self.instance.income_allocations.all())
            if income_rows:
                self.fields['income_sources'].initial = [row.source for row in income_rows]
                for row in income_rows:
                    if row.source == FinancialVoucher.SOURCE_DAILY_BOOKING:
                        self.fields['daily_booking_amount'].initial = row.amount
                        self.fields['daily_booking_date_from'].initial = row.daily_booking_date_from
                        self.fields['daily_booking_date_to'].initial = row.daily_booking_date_to
                    elif row.source == FinancialVoucher.SOURCE_CAFETERIA:
                        self.fields['cafeteria_amount'].initial = row.amount
                        self.fields['cafeteria_date_from'].initial = row.daily_booking_date_from
                        self.fields['cafeteria_date_to'].initial = row.daily_booking_date_to
            elif self.instance.income_source:
                self.fields['income_sources'].initial = [self.instance.income_source]
                if self.instance.income_source == FinancialVoucher.SOURCE_DAILY_BOOKING:
                    self.fields['daily_booking_amount'].initial = self.instance.amount
                elif self.instance.income_source == FinancialVoucher.SOURCE_CAFETERIA:
                    self.fields['cafeteria_amount'].initial = self.instance.amount
            allocations = list(self.instance.academy_allocations.select_related('academy'))
            self.fields['academies'].initial = [row.academy_id for row in allocations]
            self.fields['academy_allocations'].initial = json.dumps([
                {'academy_id': row.academy_id, 'amount': row.amount}
                for row in allocations
            ])
        titles = set(JobTitle.objects.values_list('name', flat=True))
        titles.update(Employee.objects.exclude(job_title='').values_list('job_title', flat=True))
        current_title = self.instance.signature_title if self.instance and self.instance.pk else ''
        if current_title:
            titles.add(current_title)
        self.fields['signature_title'].choices = [('', 'اختر مسمى وظيفة التوقيع')] + [
            (title, title) for title in sorted(title for title in titles if title)
        ]
        self.employee_names_by_title = {}
        for employee in Employee.objects.exclude(job_title='').order_by('name'):
            self.employee_names_by_title.setdefault(employee.job_title, []).append(employee.name)
        if self.instance and self.instance.pk and self.instance.signature_name:
            self.fields['signature_name'].initial = self.instance.signature_name
        if self.fixed_signature:
            title, name = self.fixed_signature
            self.fields['signature_title'].choices = [(title, title)]
            self.initial.update(signature_title=title, signature_name=name)
            self.fields['signature_title'].disabled = True
            self.fields['signature_name'].disabled = True
            self.employee_names_by_title = {title: [name] if name else []}

    def clean_signature_name(self):
        if self.fixed_signature:
            return self.fixed_signature[1]
        title = self.cleaned_data.get('signature_title', '')
        submitted_name = (self.cleaned_data.get('signature_name') or '').strip()
        if (
            self.instance and self.instance.pk
            and title == self.instance.signature_title
            and submitted_name == self.instance.signature_name
        ):
            return submitted_name
        employee_names = list(
            Employee.objects.filter(job_title=title).order_by('name').values_list('name', flat=True)
        )
        if submitted_name in employee_names:
            return submitted_name
        return employee_names[0] if employee_names else ''

    def clean_amount(self):
        amount = self.cleaned_data.get('amount') or 0
        if self.voucher_type in {
            FinancialVoucher.TYPE_SUPPLY, FinancialVoucher.TYPE_DISBURSEMENT,
        }:
            return amount
        if amount <= 0:
            raise forms.ValidationError('قيمة المبلغ يجب أن تكون أكبر من صفر.')
        return amount

    def clean(self):
        cleaned = super().clean()
        if self.voucher_type == FinancialVoucher.TYPE_DISBURSEMENT:
            return self._clean_expense_allocations(cleaned)
        if self.voucher_type != FinancialVoucher.TYPE_SUPPLY:
            return cleaned
        sources = set(cleaned.get('income_sources') or [])
        if not sources:
            self.add_error('income_sources', 'اختر مصدر دخل واحدًا على الأقل.')
        if FinancialVoucher.SOURCE_DAILY_BOOKING in sources:
            date_from = cleaned.get('daily_booking_date_from')
            date_to = cleaned.get('daily_booking_date_to')
            daily_amount = cleaned.get('daily_booking_amount') or 0
            if daily_amount <= 0:
                self.add_error('daily_booking_amount', 'أدخل مبلغ الحجز اليومي.')
            if not date_from:
                self.add_error('daily_booking_date_from', 'اختر تاريخ بداية فترة الحجز اليومي.')
            if not date_to:
                self.add_error('daily_booking_date_to', 'اختر تاريخ نهاية فترة الحجز اليومي.')
            if date_from and date_to and date_from > date_to:
                self.add_error('daily_booking_date_to', 'تاريخ النهاية يجب ألا يسبق تاريخ البداية.')
        else:
            cleaned['daily_booking_date_from'] = None
            cleaned['daily_booking_date_to'] = None
            cleaned['daily_booking_amount'] = None
        if FinancialVoucher.SOURCE_CAFETERIA not in sources:
            cleaned['cafeteria_amount'] = None
            cleaned['cafeteria_date_from'] = None
            cleaned['cafeteria_date_to'] = None
        elif (cleaned.get('cafeteria_amount') or 0) <= 0:
            self.add_error('cafeteria_amount', 'أدخل مبلغ دخل الكافيتريا.')
        else:
            cafeteria_date_from = cleaned.get('cafeteria_date_from')
            cafeteria_date_to = cleaned.get('cafeteria_date_to')
            if not cafeteria_date_from:
                self.add_error('cafeteria_date_from', 'اختر تاريخ بداية فترة دخل الكافيتريا.')
            if not cafeteria_date_to:
                self.add_error('cafeteria_date_to', 'اختر تاريخ نهاية فترة دخل الكافيتريا.')
            if cafeteria_date_from and cafeteria_date_to and cafeteria_date_from > cafeteria_date_to:
                self.add_error('cafeteria_date_to', 'تاريخ النهاية يجب ألا يسبق تاريخ البداية.')
        if FinancialVoucher.SOURCE_SPORTS_ACADEMIES not in sources:
            self.cleaned_academy_allocations = []
        else:
            selected_academies = cleaned.get('academies')
            selected_ids = {academy.pk for academy in selected_academies} if selected_academies else set()
            try:
                raw_allocations = json.loads(cleaned.get('academy_allocations') or '[]')
            except (TypeError, ValueError, json.JSONDecodeError):
                raw_allocations = []
            allocations = []
            seen_ids = set()
            for row in raw_allocations if isinstance(raw_allocations, list) else []:
                try:
                    academy_id = int(row.get('academy_id'))
                    amount = int(row.get('amount'))
                except (AttributeError, TypeError, ValueError):
                    continue
                if academy_id in selected_ids and academy_id not in seen_ids and amount > 0:
                    allocations.append({'academy_id': academy_id, 'amount': amount})
                    seen_ids.add(academy_id)
            if not selected_ids:
                self.add_error('academies', 'اختر أكاديمية واحدة على الأقل.')
            elif seen_ids != selected_ids:
                self.add_error('academy_allocations', 'أدخل مبلغًا ماليًا صحيحًا لكل أكاديمية مختارة.')
            self.cleaned_academy_allocations = allocations
        total = sum(row['amount'] for row in getattr(self, 'cleaned_academy_allocations', []))
        total += cleaned.get('daily_booking_amount') or 0
        total += cleaned.get('cafeteria_amount') or 0
        if total <= 0 and sources:
            self.add_error('amount', 'إجمالي المبلغ يجب أن يكون أكبر من صفر.')
        cleaned['amount'] = total
        return cleaned

    def _clean_expense_allocations(self, cleaned):
        using_legacy_fields = False
        try:
            raw_rows = json.loads(cleaned.get('expense_allocations') or '[]')
        except (TypeError, ValueError, json.JSONDecodeError):
            raw_rows = []
        if not isinstance(raw_rows, list):
            raw_rows = []
        category_ids = []
        parsed_rows = []
        seen_ids = set()
        for raw in raw_rows:
            try:
                category_id = int(raw.get('category_id'))
                amount = int(raw.get('amount'))
            except (AttributeError, TypeError, ValueError):
                continue
            if category_id <= 0 or amount <= 0 or category_id in seen_ids:
                continue
            category_ids.append(category_id)
            parsed_rows.append({
                'category_id': category_id,
                'amount': amount,
                'date_from': raw.get('date_from') or '',
                'date_to': raw.get('date_to') or '',
            })
            seen_ids.add(category_id)

        # يدعم الطلبات القديمة والاختبارات التي ترسل بندًا واحدًا بالطريقة السابقة.
        if not parsed_rows and cleaned.get('expense_category') and (cleaned.get('amount') or 0) > 0:
            using_legacy_fields = True
            parsed_rows = [{
                'category_id': cleaned['expense_category'].pk,
                'amount': cleaned['amount'],
                'date_from': '',
                'date_to': '',
            }]
            category_ids = [cleaned['expense_category'].pk]

        categories = {
            category.pk: category
            for category in ExpenseCategory.objects.filter(pk__in=category_ids)
        }
        valid_rows = []
        statement_lines = []
        for row in parsed_rows:
            category = categories.get(row['category_id'])
            if not category:
                continue
            is_cafeteria_purchase = (
                'مشتروات' in category.name and 'كافيتريا' in category.name
            )
            date_from = None
            date_to = None
            if is_cafeteria_purchase:
                try:
                    date_from = date.fromisoformat(row['date_from']) if row['date_from'] else None
                    date_to = date.fromisoformat(row['date_to']) if row['date_to'] else None
                except ValueError:
                    date_from = date_to = None
                if not date_from or not date_to:
                    self.add_error('expense_allocations', 'اختر تاريخ بداية ونهاية فترة مشتروات أصناف الكافيتريا.')
                    continue
                if date_from > date_to:
                    self.add_error('expense_allocations', 'تاريخ نهاية فترة مشتروات الكافيتريا يجب ألا يسبق تاريخ البداية.')
                    continue
            valid_rows.append({
                'category_id': category.pk,
                'category_name': category.name,
                'amount': row['amount'],
                'date_from': date_from,
                'date_to': date_to,
            })
            line = f'{category.name}: {row["amount"]:,} جنيه'
            if date_from and date_to:
                line += f' — عن الفترة من {date_from:%d/%m/%Y} إلى {date_to:%d/%m/%Y}'
            statement_lines.append(line)

        if not valid_rows:
            self.add_error('expense_allocations', 'أضف بند صرف واحدًا على الأقل وحدد المبلغ المالي لكل بند.')
            return cleaned
        self.cleaned_expense_allocations = valid_rows
        cleaned['expense_category'] = categories.get(valid_rows[0]['category_id'])
        cleaned['amount'] = sum(row['amount'] for row in valid_rows)
        if not using_legacy_fields:
            cleaned['statement'] = '\n'.join(statement_lines)
        return cleaned

    def save_expense_allocations(self, voucher):
        voucher.expense_allocations.all().delete()
        if voucher.voucher_type != FinancialVoucher.TYPE_DISBURSEMENT:
            return
        FinancialVoucherExpenseAllocation.objects.bulk_create([
            FinancialVoucherExpenseAllocation(
                voucher=voucher,
                category_id=row['category_id'],
                amount=row['amount'],
                period_date_from=row['date_from'],
                period_date_to=row['date_to'],
            )
            for row in getattr(self, 'cleaned_expense_allocations', [])
        ])

    def save_academy_allocations(self, voucher):
        voucher.academy_allocations.all().delete()
        if FinancialVoucher.SOURCE_SPORTS_ACADEMIES in set(self.cleaned_data.get('income_sources') or []):
            FinancialVoucherAcademyAllocation.objects.bulk_create([
                FinancialVoucherAcademyAllocation(
                    voucher=voucher,
                    academy_id=row['academy_id'],
                    amount=row['amount'],
                )
                for row in getattr(self, 'cleaned_academy_allocations', [])
            ])

    def save_income_allocations(self, voucher):
        voucher.income_allocations.all().delete()
        if voucher.voucher_type != FinancialVoucher.TYPE_SUPPLY:
            return
        sources = list(self.cleaned_data.get('income_sources') or [])
        academy_total = sum(row['amount'] for row in getattr(self, 'cleaned_academy_allocations', []))
        rows = []
        for source in sources:
            if source == FinancialVoucher.SOURCE_SPORTS_ACADEMIES:
                amount = academy_total
            elif source == FinancialVoucher.SOURCE_DAILY_BOOKING:
                amount = self.cleaned_data.get('daily_booking_amount') or 0
            else:
                amount = self.cleaned_data.get('cafeteria_amount') or 0
            rows.append(FinancialVoucherIncomeAllocation(
                voucher=voucher,
                source=source,
                amount=amount,
                daily_booking_date_from=(
                    self.cleaned_data.get('daily_booking_date_from')
                    if source == FinancialVoucher.SOURCE_DAILY_BOOKING
                    else self.cleaned_data.get('cafeteria_date_from')
                    if source == FinancialVoucher.SOURCE_CAFETERIA else None
                ),
                daily_booking_date_to=(
                    self.cleaned_data.get('daily_booking_date_to')
                    if source == FinancialVoucher.SOURCE_DAILY_BOOKING
                    else self.cleaned_data.get('cafeteria_date_to')
                    if source == FinancialVoucher.SOURCE_CAFETERIA else None
                ),
            ))
        FinancialVoucherIncomeAllocation.objects.bulk_create(rows)
        voucher.income_source = sources[0] if sources else ''
        voucher.daily_booking_date_from = self.cleaned_data.get('daily_booking_date_from')
        voucher.daily_booking_date_to = self.cleaned_data.get('daily_booking_date_to')
        voucher.amount = self.cleaned_data.get('amount') or 0
        voucher.save(update_fields=[
            'income_source', 'daily_booking_date_from', 'daily_booking_date_to', 'amount', 'updated_at',
        ])


class DailyBookingForm(forms.ModelForm):
    customer_code = forms.CharField(
        label='كود العميل',
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'id': 'id_customer_code', 'placeholder': 'يتم إنشاؤه تلقائيًا أو اكتب كود عميل سابق'}),
    )
    booking_dates = forms.CharField(
        label='تواريخ الحجز',
        required=False,
        widget=forms.HiddenInput(attrs={'id': 'id_booking_dates'}),
    )
    booking_date_times = forms.CharField(
        label='توقيتات التواريخ',
        required=False,
        widget=forms.HiddenInput(attrs={'id': 'id_booking_date_times'}),
    )
    venue = forms.ChoiceField(
        label='مكان الحجز',
        choices=[('', 'اختر مكان الحجز')] + [(x, x) for x in OPERATION_SCREEN_PLACES],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    start_time = forms.ChoiceField(
        label='من الساعة',
        required=False,
        choices=[('', 'اختر الساعة')] + TIME_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    end_time = forms.ChoiceField(
        label='إلى الساعة',
        required=False,
        choices=[('', 'اختر الساعة')] + TIME_CHOICES,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = DailyBooking
        fields = ['customer_code', 'customer_name', 'customer_phone', 'national_id', 'players_count', 'amount', 'advance_payment', 'total_amount', 'remaining_amount', 'venue', 'booking_date', 'booking_dates', 'booking_date_times', 'start_time', 'end_time', 'notes']
        widgets = {
            'booking_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control', 'id': 'id_booking_date'}),
            'total_amount': forms.NumberInput(attrs={'class': 'form-control calc-field', 'readonly': 'readonly', 'style': 'background:#fff3cd;border:2px solid #ffc107;font-weight:bold;'}),
            'remaining_amount': forms.NumberInput(attrs={'class': 'form-control calc-field', 'readonly': 'readonly', 'style': 'background:#fff3cd;border:2px solid #ffc107;font-weight:bold;'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        self.branch = kwargs.pop('branch', None)
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            css_class = field.widget.attrs.get('class', '')
            if 'form-control' not in css_class and 'form-select' not in css_class and field.widget.__class__.__name__ != 'HiddenInput':
                field.widget.attrs['class'] = (css_class + ' form-control').strip()
        if self.instance and self.instance.pk:
            self.fields['booking_dates'].initial = self.instance.booking_date.isoformat()
            self.fields['booking_date_times'].initial = f'{self.instance.booking_date.isoformat()}|{self.instance.start_time}|{self.instance.end_time}'

    def _selected_dates(self, cleaned_data):
        from datetime import date as date_class
        dates_text = cleaned_data.get('booking_dates') or ''
        selected_dates = []
        for part in str(dates_text).split(','):
            part = part.strip()
            if not part:
                continue
            try:
                selected_dates.append(date_class.fromisoformat(part))
            except Exception:
                pass
        if cleaned_data.get('booking_date') and cleaned_data.get('booking_date') not in selected_dates:
            selected_dates.append(cleaned_data.get('booking_date'))
        # حذف التكرارات مع الحفاظ على الترتيب
        unique_dates = []
        for d in selected_dates:
            if d not in unique_dates:
                unique_dates.append(d)
        return unique_dates

    def _selected_date_times(self, cleaned_data):
        """يرجع قائمة من (التاريخ، من، إلى). عند تاريخ واحد يستخدم توقيت الشاشة الرئيسي، وعند أكثر من تاريخ يستخدم توقيت كل تاريخ."""
        import json
        selected_dates = self._selected_dates(cleaned_data)
        main_start = cleaned_data.get('start_time')
        main_end = cleaned_data.get('end_time')
        raw = cleaned_data.get('booking_date_times') or ''
        parsed = []
        if raw:
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = []
        by_date = {}
        for item in parsed:
            if not isinstance(item, dict):
                continue
            d = str(item.get('date') or '').strip()
            if d:
                by_date[d] = (item.get('start_time') or main_start, item.get('end_time') or main_end)
        result = []
        for d in selected_dates:
            key = d.isoformat()
            start, end = by_date.get(key, (main_start, main_end))
            result.append((d, start, end))
        return result

    def _hours_count(self, start_time, end_time):
        try:
            start_idx = TIME_INDEX.get(start_time, 0)
            end_idx = TIME_INDEX.get(end_time, 0)
            return Decimal(max(0, end_idx - start_idx)) / Decimal(2)
        except Exception:
            return Decimal(0)

    def clean(self):
        cleaned_data = super().clean()
        venue = cleaned_data.get('venue')
        selected_dates = self._selected_dates(cleaned_data)
        selected_date_times = self._selected_date_times(cleaned_data)
        if selected_dates:
            cleaned_data['booking_date'] = selected_dates[0]
        if not selected_dates:
            raise forms.ValidationError('اختر تاريخًا واحدًا على الأقل للحجز.')
        for booking_date, st, et in selected_date_times:
            if not st or not et:
                raise forms.ValidationError(f'اختر توقيت الحجز ليوم {booking_date}.')
            if TIME_INDEX.get(et, 0) <= TIME_INDEX.get(st, 0):
                raise forms.ValidationError(f'ساعة النهاية يجب أن تكون بعد ساعة البداية ليوم {booking_date}.')

        hourly_rate = cleaned_data.get('amount') or 0
        advance = cleaned_data.get('advance_payment') or 0
        total_hours = sum(self._hours_count(st, et) for _, st, et in selected_date_times)
        cleaned_data['total_amount'] = int(Decimal(hourly_rate) * total_hours)
        cleaned_data['remaining_amount'] = max(0, cleaned_data['total_amount'] - int(advance))

        if venue and selected_date_times:
            conflict_messages = []
            from .constants import WEEKDAY_AR
            for booking_date, st, et in selected_date_times:
                wanted_slots = set(_range_indexes(st, et))
                daily_bookings = DailyBooking.objects.filter(venue=venue, booking_date=booking_date)
                if self.instance and self.instance.pk:
                    daily_bookings = daily_bookings.exclude(pk=self.instance.pk)
                for booking in daily_bookings:
                    booking_slots = set(_range_indexes(booking.start_time, booking.end_time))
                    if wanted_slots & booking_slots:
                        conflict_messages.append(f'{booking_date}: محجوز مسبقًا كحجز يومي باسم: {booking.customer_name}.')

                selected_day_ar = WEEKDAY_AR[booking_date.weekday()]
                academies = Academy.objects.filter(contract_start_date__lte=booking_date, contract_end_date__gte=booking_date)
                for academy in academies:
                    conflict_type = _academy_slot_conflicts(academy, booking_date, venue, st, et, selected_day_ar)
                    if conflict_type == 'base':
                        conflict_messages.append(f'{booking_date}: التوقيت محجوز لأكاديمية: {academy.name}.')
                    elif conflict_type == 'extra':
                        conflict_messages.append(f'{booking_date}: التوقيت محجوز كساعات إضافية لأكاديمية: {academy.name}.')
            if conflict_messages:
                raise forms.ValidationError(' لا يمكن تسجيل الحجز: ' + ' '.join(dict.fromkeys(conflict_messages)))
        return cleaned_data

    def save(self, commit=True):
        booking = super().save(commit=False)
        code = (self.cleaned_data.get('customer_code') or '').strip()
        phone = (self.cleaned_data.get('customer_phone') or '').strip()
        name = (self.cleaned_data.get('customer_name') or '').strip()
        national_id = (self.cleaned_data.get('national_id') or '').strip()
        customer = None
        if phone:
            customer = Customer.objects.filter(customer_phone=phone).first()
        if not customer and code:
            customer = Customer.objects.filter(customer_code=code).first()
        if not customer:
            customer = Customer(customer_code=code or Customer.next_code(), customer_phone=phone)
        customer.customer_name = name
        customer.customer_phone = phone
        customer.national_id = national_id
        if commit:
            customer.save()
        booking.customer_code = customer.customer_code
        if self.branch is not None:
            booking.branch = self.branch
        booking.total_amount = self.cleaned_data.get('total_amount') or booking.total_amount or 0
        booking.remaining_amount = self.cleaned_data.get('remaining_amount') or 0
        if commit:
            booking.save()
        return booking

    def save_all(self):
        # حفظ حجز واحد عند التعديل، أو حفظ عدة حجوزات عند الإضافة من نفس الشاشة.
        is_update = bool(self.instance and self.instance.pk)
        selected_date_times = self._selected_date_times(self.cleaned_data)
        first_booking = self.save(commit=True)
        # تأكد أن الحجز الأول يأخذ توقيت أول تاريخ والقيمة المحسوبة لهذا اليوم.
        if selected_date_times:
            first_date, first_start, first_end = selected_date_times[0]
            first_hours = self._hours_count(first_start, first_end)
            first_booking.booking_date = first_date
            first_booking.start_time = first_start
            first_booking.end_time = first_end
            first_booking.total_amount = int(Decimal(first_booking.amount or 0) * first_hours)
            first_booking.remaining_amount = max(0, int(first_booking.total_amount or 0) - int(first_booking.advance_payment or 0))
            first_booking.save()
        if is_update:
            return [first_booking]
        created = [first_booking]
        for booking_date, start_time, end_time in selected_date_times[1:]:
            hours_count = self._hours_count(start_time, end_time)
            total_amount = int(Decimal(first_booking.amount or 0) * hours_count)
            clone = DailyBooking.objects.create(
                branch=first_booking.branch,
                customer_code=first_booking.customer_code,
                customer_name=first_booking.customer_name,
                customer_phone=first_booking.customer_phone,
                national_id=first_booking.national_id,
                players_count=first_booking.players_count,
                amount=first_booking.amount,
                advance_payment=0,
                total_amount=total_amount,
                remaining_amount=total_amount,
                venue=first_booking.venue,
                booking_date=booking_date,
                start_time=start_time,
                end_time=end_time,
                notes=first_booking.notes,
            )
            created.append(clone)
        return created


class ShareholderForm(forms.ModelForm):
    fixed_salary = forms.BooleanField(
        label='مرتب ثابت', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    variable_salary = forms.BooleanField(
        label='مرتب متغير', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    photo = forms.FileField(
        label='صورة عضو مجلس الإدارة',
        required=False,
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/jpeg,image/png,image/webp'}),
    )

    class Meta:
        model = Shareholder
        fields = [
            'name', 'name_en', 'national_id', 'phone', 'email', 'share_percentage',
            'address', 'job_title', 'job_title_en', 'has_monthly_salary',
            'fixed_salary', 'variable_salary', 'fixed_monthly_salary', 'photo',
            'website_bio', 'website_bio_en', 'is_published_on_website', 'notes',
        ]
        widgets = {
            'address': forms.Textarea(attrs={'rows': 2, 'class': 'form-control'}),
            'website_bio': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
            'website_bio_en': forms.Textarea(attrs={'rows': 4, 'class': 'form-control', 'dir': 'ltr'}),
            'is_published_on_website': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
            'share_percentage': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'has_monthly_salary': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'fixed_monthly_salary': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '1', 'min': '1', 'inputmode': 'numeric',
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fixed_monthly_salary'].required = False
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                continue
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
        if self.instance and self.instance.pk and self.instance.photo_data:
            self.fields['photo'].help_text = 'الصورة الحالية محفوظة؛ اختر ملفًا فقط لاستبدالها.'
        if self.instance and self.instance.pk:
            self.fields['fixed_salary'].initial = (
                self.instance.monthly_salary_type == Shareholder.SALARY_FIXED
            )
            self.fields['variable_salary'].initial = (
                self.instance.monthly_salary_type == Shareholder.SALARY_VARIABLE
            )

    def clean(self):
        cleaned = super().clean()
        has_salary = cleaned.get('has_monthly_salary', False)
        fixed_salary = cleaned.get('fixed_salary', False)
        variable_salary = cleaned.get('variable_salary', False)
        fixed_amount = cleaned.get('fixed_monthly_salary') or 0
        if has_salary and fixed_salary == variable_salary:
            raise forms.ValidationError(
                'عند تفعيل مرتب شهري يجب اختيار نوع واحد فقط: مرتب ثابت أو مرتب متغير.'
            )
        if has_salary and fixed_salary and fixed_amount <= 0:
            self.add_error('fixed_monthly_salary', 'أدخل قيمة المرتب الشهري الثابت.')
        if not has_salary:
            cleaned['fixed_salary'] = False
            cleaned['variable_salary'] = False
            cleaned['fixed_monthly_salary'] = 0
        elif variable_salary:
            cleaned['fixed_monthly_salary'] = 0
        return cleaned

    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        if photo and photo.size > 5 * 1024 * 1024:
            raise forms.ValidationError('حجم الصورة يجب ألا يتجاوز 5 ميجابايت.')
        return _resize_image_upload(photo, (1200, 1600))

    def save(self, commit=True):
        shareholder = super().save(commit=False)
        if not shareholder.has_monthly_salary:
            shareholder.monthly_salary_type = ''
            shareholder.fixed_monthly_salary = 0
        elif self.cleaned_data.get('fixed_salary'):
            shareholder.monthly_salary_type = Shareholder.SALARY_FIXED
        else:
            shareholder.monthly_salary_type = Shareholder.SALARY_VARIABLE
            shareholder.fixed_monthly_salary = 0
        photo = self.cleaned_data.get('photo')
        if photo:
            shareholder.photo_data = photo.read()
            shareholder.photo_content_type = getattr(photo, 'content_type', '') or 'image/jpeg'
            shareholder.photo_name = photo.name
        if commit:
            shareholder.save()
        return shareholder


class ShareholderProfitWithdrawalForm(forms.ModelForm):
    class Meta:
        model = ShareholderProfitWithdrawal
        fields = ['shareholder', 'amount', 'withdrawal_date']
        widgets = {
            'shareholder': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '0.01', 'step': '0.01'}),
            'withdrawal_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

    def clean_amount(self):
        amount = self.cleaned_data['amount']
        if amount <= 0:
            raise forms.ValidationError('المبلغ المالي يجب أن يكون أكبر من صفر.')
        return amount


class EmployeeForm(forms.ModelForm):
    branch = forms.ModelChoiceField(
        label='اسم الفرع',
        queryset=Branch.objects.none(),
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    job_title = forms.ChoiceField(label='الوظيفة', required=False, choices=[], widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_job_title'}))

    class Meta:
        model = Employee
        fields = ['branch', 'name', 'national_id', 'phone', 'email', 'job_title', 'salary', 'hire_date', 'address', 'notes']
        widgets = {
            'hire_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'address': forms.Textarea(attrs={'rows': 2, 'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
            'salary': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0', 'id': 'id_salary'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['branch'].queryset = Branch.objects.all().order_by('name')
        jobs = list(JobTitle.objects.all())
        self.fields['job_title'].choices = [('', 'اختر من الوظائف المسجلة')] + [(job.name, f'{job.name} - أساسي المرتب {job.base_salary}') for job in jobs]
        self.fields['name'].required = True
        self.fields['salary'].required = False
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()

    def clean(self):
        cleaned = super().clean()
        job_name = cleaned.get('job_title')
        salary = cleaned.get('salary')
        if job_name and (salary is None or salary == 0):
            job = JobTitle.objects.filter(name=job_name).first()
            if job:
                cleaned['salary'] = job.base_salary
        return cleaned


class EmployeeTerminationForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = ['termination_reason', 'termination_date', 'termination_notes']
        widgets = {
            'termination_reason': forms.Select(attrs={'class': 'form-select', 'id': 'id_termination_reason'}),
            'termination_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'termination_notes': forms.Textarea(attrs={'rows': 4, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['termination_reason'].required = True
        self.fields['termination_date'].required = True
        self.fields['termination_reason'].choices = [('', 'اختر سبب إنهاء العمل')] + list(Employee.TERMINATION_REASON_CHOICES)



class JobTitleForm(forms.ModelForm):
    class Meta:
        model = JobTitle
        fields = ['name', 'base_salary', 'notes']
        labels = {'name': 'اسم الوظيفة', 'base_salary': 'أساسي المرتب', 'notes': 'ملاحظات'}
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'base_salary': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }


class BonusTierForm(forms.ModelForm):
    class Meta:
        model = BonusTier
        fields = ['job_title', 'source_type', 'from_amount', 'to_amount', 'bonus_amount', 'notes']
        widgets = {
            'job_title': forms.Select(attrs={'class': 'form-select'}),
            'source_type': forms.Select(attrs={'class': 'form-select'}),
            'from_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'to_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'bonus_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def clean(self):
        cleaned = super().clean()
        from_amount = cleaned.get('from_amount') or 0
        to_amount = cleaned.get('to_amount') or 0
        if to_amount and to_amount < from_amount:
            raise forms.ValidationError('قيمة حتى يجب أن تكون أكبر من أو تساوي قيمة من.')
        return cleaned


class FoundingExpenseForm(forms.ModelForm):
    class Meta:
        model = FoundingExpense
        fields = ['title', 'expense_date', 'amount', 'notes']
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()


class ExpenseCategoryForm(forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ['name', 'notes']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }


class AllocatedAmountCategoryForm(forms.ModelForm):
    class Meta:
        model = AllocatedAmountCategory
        fields = ['name', 'notes']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }


class AllocatedAmountTransactionForm(forms.ModelForm):
    income_source = forms.ChoiceField(
        label='مصدر الدخل',
        choices=FinancialVoucher.INCOME_SOURCE_CHOICES,
        required=False,
        widget=forms.RadioSelect,
    )

    class Meta:
        model = AllocatedAmountTransaction
        fields = ['income_source', 'academy', 'category', 'amount', 'transaction_date', 'statement']
        widgets = {
            'academy': forms.Select(attrs={'class': 'form-select'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
            'transaction_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'statement': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
        }

    def __init__(self, *args, transaction_type=None, branch=None, all_branches=False, **kwargs):
        super().__init__(*args, **kwargs)
        if transaction_type == AllocatedAmountTransaction.TYPE_SUPPLY:
            self.fields['income_source'].required = True
            academies = Academy.objects.all().order_by('name')
            if branch is not None and not all_branches:
                academies = academies.filter(Q(branch=branch) | Q(branch__isnull=True))
            self.fields['academy'].queryset = academies
            self.fields['academy'].required = False
            self.fields['academy'].empty_label = 'اختر الأكاديمية الرياضية'
        else:
            self.fields.pop('income_source', None)
            self.fields.pop('academy', None)

    def clean(self):
        cleaned = super().clean()
        if 'income_source' not in self.fields:
            return cleaned
        if cleaned.get('income_source') == FinancialVoucher.SOURCE_SPORTS_ACADEMIES:
            if not cleaned.get('academy'):
                self.add_error('academy', 'اختر الأكاديمية الرياضية.')
        else:
            cleaned['academy'] = None
            self.instance.academy = None
        return cleaned

    def clean_amount(self):
        amount = self.cleaned_data.get('amount') or 0
        if amount <= 0:
            raise forms.ValidationError('المبلغ المالي يجب أن يكون أكبر من صفر.')
        return amount


class MonthlyExpenseForm(forms.ModelForm):
    class Meta:
        model = MonthlyExpense
        fields = ['expense_month', 'category', 'amount', 'notes']
        labels = {'expense_month': 'تاريخ المصروف'}
        widgets = {
            'expense_month': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()

    def save(self, commit=True):
        expense = super().save(commit=False)
        expense.title = expense.category.name
        if commit:
            expense.save()
        return expense


class DailyExpenseForm(forms.ModelForm):
    class Meta:
        model = DailyExpense
        fields = ['title', 'expense_date', 'amount', 'notes']
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()


class OperatingExpenseForm(forms.ModelForm):
    class Meta:
        model = OperatingExpense
        fields = ['title', 'expense_date', 'amount', 'notes']
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()


def _validate_cafeteria_image(image):
    if not image:
        return image
    if image.size > 5 * 1024 * 1024:
        raise forms.ValidationError('حجم الصورة يجب ألا يتجاوز 5 ميجابايت.')
    content_type = (getattr(image, 'content_type', '') or '').lower()
    if not content_type.startswith('image/'):
        raise forms.ValidationError('اختر ملف صورة صالحًا.')
    return _resize_image_upload(image, (1600, 1600))


class CafeteriaCategoryForm(forms.ModelForm):
    image = forms.FileField(
        label='صورة الفئة',
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': 'image/jpeg,image/png,image/webp,image/gif',
        }),
    )

    class Meta:
        model = CafeteriaCategory
        fields = ['code', 'name', 'name_en', 'image', 'show_in_sales', 'notes']
        widgets = {
            'code': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '1'}),
            'name_en': forms.TextInput(attrs={'class': 'form-control', 'dir': 'ltr'}),
            'show_in_sales': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == 'show_in_sales':
                continue
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
        if self.instance and self.instance.pk and self.instance.image_name:
            self.fields['image'].help_text = 'الصورة الحالية محفوظة؛ اختر ملفًا فقط لاستبدالها.'

    def clean_image(self):
        return _validate_cafeteria_image(self.cleaned_data.get('image'))

    def save(self, commit=True):
        category = super().save(commit=False)
        image = self.cleaned_data.get('image')
        if image:
            category.image_data = image.read()
            category.image_content_type = getattr(image, 'content_type', '') or 'image/jpeg'
            category.image_name = image.name
        if commit:
            category.save()
        return category


class CafeteriaItemForm(forms.ModelForm):
    image = forms.FileField(
        label='صورة الصنف',
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': 'image/jpeg,image/png,image/webp,image/gif',
        }),
    )

    class Meta:
        model = CafeteriaItem
        fields = [
            'category', 'code', 'name', 'name_en', 'image', 'item_type',
            'opening_quantity', 'purchase_price', 'sale_price', 'notes',
        ]
        widgets = {
            'category': forms.Select(attrs={'class': 'form-select'}),
            'item_type': forms.Select(attrs={'class': 'form-select'}),
            'code': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '1'}),
            'name_en': forms.TextInput(attrs={'class': 'form-control', 'dir': 'ltr'}),
            'opening_quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'purchase_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'sale_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['category'].queryset = CafeteriaCategory.objects.defer('image_data').order_by('code', 'name')
        self.fields['category'].required = True
        self.fields['item_type'].required = False
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
        if self.instance and self.instance.pk and self.instance.image_name:
            self.fields['image'].help_text = 'الصورة الحالية محفوظة؛ اختر ملفًا فقط لاستبدالها.'


    def clean_image(self):
        return _validate_cafeteria_image(self.cleaned_data.get('image'))

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data['item_type'] = cleaned_data.get('item_type') or CafeteriaItem.TYPE_COUNT
        if cleaned_data.get('item_type') == CafeteriaItem.TYPE_MIXED:
            cleaned_data['opening_quantity'] = 0
            cleaned_data['purchase_price'] = 0
        return cleaned_data

    def save(self, commit=True):
        item = super().save(commit=False)
        image = self.cleaned_data.get('image')
        if image:
            item.image_data = image.read()
            item.image_content_type = getattr(image, 'content_type', '') or 'image/jpeg'
            item.image_name = image.name
        if commit:
            item.save()
        return item

class BaseCafeteriaRecipeComponentFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        components = []
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            component = form.cleaned_data.get('component')
            quantity = form.cleaned_data.get('quantity') or 0
            if component:
                if component.item_type == CafeteriaItem.TYPE_MIXED:
                    raise forms.ValidationError('لا يمكن استخدام صنف مختلط كمكوّن داخل وصفة أخرى.')
                if not component.category or component.category.name.strip() != 'الخامات':
                    raise forms.ValidationError('مكونات الصنف المختلط يجب أن تكون من أصناف فئة الخامات فقط.')
                if component.pk == self.instance.pk:
                    raise forms.ValidationError('لا يمكن أن يحتوي الصنف على نفسه كمكوّن.')
                if component.pk in components:
                    raise forms.ValidationError('لا يمكن تكرار نفس المكوّن في الوصفة.')
                components.append(component.pk)
            if component and quantity < 1:
                raise forms.ValidationError('كمية كل مكوّن يجب أن تكون أكبر من صفر.')
        if self.instance.item_type == CafeteriaItem.TYPE_MIXED and not components:
            raise forms.ValidationError('أضف مكوّنًا واحدًا على الأقل للصنف المختلط.')


CafeteriaRecipeComponentFormSet = inlineformset_factory(
    CafeteriaItem,
    CafeteriaRecipeComponent,
    fk_name='product',
    fields=['component', 'quantity'],
    formset=BaseCafeteriaRecipeComponentFormSet,
    extra=4,
    can_delete=True,
    widgets={
        'component': forms.Select(attrs={'class': 'form-select'}),
        'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': '1', 'step': '1'}),
    },
)


class CafeteriaPurchaseForm(forms.ModelForm):
    class Meta:
        model = CafeteriaPurchase
        fields = ['item', 'purchase_date', 'quantity', 'unit_price', 'supplier', 'notes']
        widgets = {
            'purchase_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'unit_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        available_items = CafeteriaItem.objects.filter(is_active=True)
        if self.instance and self.instance.pk and self.instance.item_id:
            available_items = CafeteriaItem.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.item_id)
            )
        self.fields['item'].queryset = available_items.exclude(
            item_type=CafeteriaItem.TYPE_MIXED
        ).select_related('category').defer('image_data', 'category__image_data').order_by('category__code', 'code', 'name')
        self.fields['item'].label_from_instance = lambda obj: f"{obj.category.code if obj.category_id else '-'} / {obj.code} - {obj.name} ({obj.get_item_type_display()})"
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
            if field.widget.__class__.__name__ == 'Select':
                field.widget.attrs['class'] = 'form-select'

    def clean(self):
        cleaned_data = super().clean()
        item = cleaned_data.get('item')
        if item and item.item_type == CafeteriaItem.TYPE_MIXED:
            self.add_error('item', 'الصنف المختلط يُنتج من وصفته ولا تُسجل له حركة شراء مباشرة.')
        return cleaned_data


class CafeteriaAddonForm(forms.ModelForm):
    class Meta:
        model = CafeteriaAddon
        fields = ['name', 'sale_price']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'sale_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
        }


class CafeteriaSaleForm(forms.ModelForm):
    class Meta:
        model = CafeteriaSale
        fields = ['item', 'sale_date', 'quantity', 'unit_price', 'addon', 'addon_quantity', 'notes']
        widgets = {
            'sale_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'unit_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '1'}),
            'addon': forms.Select(attrs={'class': 'form-select'}),
            'addon_quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '0'}),
            'notes': forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        }
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sales_visible_filter = (
            (Q(category__show_in_sales=True) | Q(category__isnull=True))
            & ~Q(category__name__iexact='الخامات')
        )
        visible_items = CafeteriaItem.objects.filter(
            Q(is_active=True) & sales_visible_filter
        )
        if self.instance and self.instance.pk and self.instance.item_id:
            visible_items = CafeteriaItem.objects.filter(
                (Q(is_active=True) & sales_visible_filter)
                | Q(pk=self.instance.item_id)
            )
        self.fields['item'].queryset = visible_items.select_related('category').defer('image_data', 'category__image_data').order_by('category__code', 'code', 'name')
        self.fields['item'].label_from_instance = lambda obj: f"{obj.category.code if obj.category_id else '-'} / {obj.code} - {obj.name}"
        self.fields['addon'].queryset = CafeteriaAddon.objects.order_by('name')
        self.fields['addon'].required = False
        self.fields['addon'].empty_label = 'بدون إضافة'
        self.fields['addon_quantity'].required = False
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if 'form-control' not in css and 'form-select' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()
            if field.widget.__class__.__name__ == 'Select':
                field.widget.attrs['class'] = 'form-select'
        self.fields['unit_price'].label = 'سعر بيع الوحدة'

    def clean(self):
        cleaned_data = super().clean()
        item = cleaned_data.get('item')
        quantity = cleaned_data.get('quantity') or 0
        addon = cleaned_data.get('addon')
        addon_quantity = cleaned_data.get('addon_quantity') or 0
        if item:
            requirements = {}
            if item.item_type == CafeteriaItem.TYPE_MIXED:
                components = list(item.recipe_components.select_related('component').all())
                if not components:
                    raise forms.ValidationError('هذا الصنف المختلط لا توجد له وصفة.')
                for row in components:
                    requirements[row.component_id] = requirements.get(row.component_id, 0) + row.quantity * quantity
            else:
                requirements[item.id] = quantity
            restored = {}
            if self.instance and self.instance.pk:
                if self.instance.item.item_type == CafeteriaItem.TYPE_MIXED:
                    for usage in self.instance.ingredient_usages.all():
                        restored[usage.component_id] = restored.get(usage.component_id, 0) + usage.quantity
                else:
                    restored[self.instance.item_id] = self.instance.quantity
            for component_id, required in requirements.items():
                component = CafeteriaItem.objects.get(pk=component_id)
                available = component.stock_quantity + restored.get(component_id, 0)
                if required > available:
                    raise forms.ValidationError(f'المخزون غير كافٍ للمكوّن {component.name}. المتاح: {available} {component.unit_label}.')
        if item:
            cleaned_data['unit_price'] = item.sale_price_for(
                bool(self.instance and self.instance.pk and self.instance.is_staff_sale)
            )
        if addon:
            if addon_quantity < 1:
                self.add_error('addon_quantity', 'أدخل كمية الإضافة.')
            self.instance.addon_name = addon.name
            self.instance.addon_unit_price = addon.sale_price
        else:
            cleaned_data['addon_quantity'] = 0
            self.instance.addon_name = ''
            self.instance.addon_unit_price = 0
        return cleaned_data


class CafeteriaCashSupplyForm(forms.ModelForm):
    class Meta:
        model = CafeteriaCashSupply
        fields = ['supply_date', 'amount']
        widgets = {
            'supply_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '1'}),
        }

    def clean_amount(self):
        amount = self.cleaned_data.get('amount') or 0
        if amount <= 0:
            raise forms.ValidationError('مبلغ التوريد يجب أن يكون أكبر من صفر.')
        return amount


class CafeteriaOperatingExpenseForm(forms.ModelForm):
    class Meta:
        model = CafeteriaOperatingExpense
        fields = ['expense_date', 'title', 'amount']
        widgets = {
            'expense_date': forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '1'}),
        }

    def clean_amount(self):
        amount = self.cleaned_data.get('amount') or 0
        if amount <= 0:
            raise forms.ValidationError('قيمة المصروفات يجب أن تكون أكبر من صفر.')
        return amount




def _employee_name_choices(current_name=None):
    choices = [('', 'اختر من الموظفين المسجلين')]
    employee_names = list(Employee.objects.values_list('name', flat=True).order_by('name'))
    if current_name and current_name not in employee_names:
        choices.append((current_name, current_name))
    choices.extend([(name, name) for name in employee_names])
    return choices

def _job_title_username_choices(current_username=None):
    choices = [('', 'اختر من الوظائف المسجلة')]
    job_names = list(JobTitle.objects.values_list('name', flat=True).order_by('name'))
    if current_username and current_username not in job_names:
        choices.append((current_username, current_username))
    choices.extend([(name, name) for name in job_names])
    return choices


class EESSUserForm(UserCreationForm):
    username = UsernameField(
        label='اسم المستخدم',
        max_length=150,
        validators=User._meta.get_field('username').validators,
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'username'}),
        help_text='اكتب اسم دخول مستقل للمستخدم؛ لا يشترط تسجيله كموظف أو اختيار وظيفة.'
    )
    first_name = forms.CharField(label='الاسم', required=False, widget=forms.TextInput(attrs={'class':'form-control'}))
    email = forms.EmailField(label='البريد الإلكتروني', required=False, widget=forms.EmailInput(attrs={'class':'form-control'}))
    is_active = forms.BooleanField(label='مستخدم فعال', required=False, initial=True, widget=forms.CheckboxInput(attrs={'class':'form-check-input'}))

    class Meta:
        model = User
        fields = ['username', 'first_name', 'email', 'password1', 'password2', 'is_active']
        labels = {'username': 'اسم المستخدم'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = field.widget.attrs.get('class', '')
            if field.widget.__class__.__name__ == 'Select':
                field.widget.attrs['class'] = 'form-select'
            elif field.widget.__class__.__name__ != 'CheckboxInput' and 'form-control' not in css:
                field.widget.attrs['class'] = (css + ' form-control').strip()


class EESSUserUpdateForm(forms.ModelForm):
    username = UsernameField(
        label='اسم المستخدم',
        max_length=150,
        validators=User._meta.get_field('username').validators,
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'username'}),
        help_text='اكتب اسم دخول مستقل للمستخدم؛ لا يشترط تسجيله كموظف أو اختيار وظيفة.'
    )
    new_password = forms.CharField(
        label='تعيين كلمة مرور جديدة',
        required=False,
        widget=forms.PasswordInput(attrs={'class':'form-control', 'placeholder':'اتركها فارغة للاحتفاظ بكلمة المرور الحالية', 'autocomplete': 'new-password'}),
        help_text='كلمة المرور الحالية مشفّرة ولا يمكن استرجاعها. اكتب كلمة جديدة هنا عند نسيانها، أو اترك الخانة فارغة دون تغيير.'
    )
    confirm_new_password = forms.CharField(
        label='تأكيد كلمة المرور الجديدة',
        required=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'أعد كتابة كلمة المرور الجديدة',
            'autocomplete': 'new-password',
        }),
    )

    class Meta:
        model = User
        fields = ['username', 'first_name', 'email', 'is_active']
        labels = {'username': 'اسم المستخدم', 'first_name': 'الاسم', 'email': 'البريد الإلكتروني', 'is_active': 'مستخدم فعال'}
        widgets = {
            'first_name': forms.TextInput(attrs={'class':'form-control'}),
            'email': forms.EmailInput(attrs={'class':'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class':'form-check-input'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('new_password')
        confirmation = cleaned_data.get('confirm_new_password')
        if password and not confirmation:
            self.add_error('confirm_new_password', 'يجب تأكيد كلمة المرور الجديدة.')
        elif confirmation and not password:
            self.add_error('new_password', 'اكتب كلمة المرور الجديدة أولًا.')
        elif password and confirmation and password != confirmation:
            self.add_error('confirm_new_password', 'كلمتا المرور غير متطابقتين.')
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get('new_password')
        if password:
            user.set_password(password)
        if commit:
            user.save()
        return user


PERMISSION_MODULE_FIELDS = [
    'can_dashboard',
    'can_academies', 'can_daily_booking', 'can_daily_income', 'can_academy_rent',
    'can_operation', 'can_security', 'can_shareholders', 'can_employees', 'can_general_expenses',
    'can_accounts', 'can_cafeteria', 'can_reports', 'can_settings'
]
PERMISSION_REPORT_FIELDS = [
    'can_report_income', 'can_report_shareholders', 'can_report_employees',
    'can_report_payroll', 'can_report_expenses', 'can_report_cafeteria', 'can_report_deposits'
]


class EESSPermissionForm(forms.ModelForm):
    academy_sections = forms.MultipleChoiceField(
        required=False, label='الأقسام والإجراءات المسموح بها',
        choices=[
            ('players', 'عرض اللاعبين'), ('players_add', 'إضافة لاعب'),
            ('coaches', 'عرض المدربين'), ('administrators', 'عرض الإداريين'),
            ('groups', 'عرض المجموعات'), ('placement', 'تسكين وإزالة اللاعبين من المجموعات'),
            ('attendance', 'عرض الحضور والغياب'), ('attendance_record', 'تسجيل وحفظ الحضور والغياب'),
            ('subscriptions', 'عرض الاشتراكات الشهرية'),
        ],
        widget=forms.CheckboxSelectMultiple,
    )
    MODULE_FIELDS = PERMISSION_MODULE_FIELDS
    REPORT_FIELDS = PERMISSION_REPORT_FIELDS

    class Meta:
        model = UserPermission
        fields = ['security_only', 'security_branch', 'academy_only', 'restricted_academy', 'academy_sections'] + PERMISSION_MODULE_FIELDS + PERMISSION_REPORT_FIELDS
        labels = {'job_title': 'المسمى الوظيفي'}
        widgets = {
            'job_title': forms.Select(attrs={'class': 'form-select'}),
            **{name: forms.CheckboxInput(attrs={'class':'form-check-input'}) for name in PERMISSION_MODULE_FIELDS + PERMISSION_REPORT_FIELDS}
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['restricted_academy'].queryset = Academy.objects.order_by('name')
        self.fields['restricted_academy'].widget.attrs['class'] = 'form-select'
        self.fields['academy_only'].widget.attrs['class'] = 'form-check-input'
        self.fields['security_branch'].widget.attrs['class'] = 'form-select'
        self.fields['security_only'].widget.attrs['class'] = 'form-check-input'
        if self.instance and self.instance.pk:
            self.fields['academy_sections'].initial = self.instance.academy_sections
        if 'job_title' in self.fields:
            self.fields['job_title'].queryset = JobTitle.objects.all()
            self.fields['job_title'].empty_label = 'اختر من الوظائف المسجلة'
        if self.instance and self.instance.pk and not self.is_bound:
            if 'can_daily_income' in self.fields and self.instance.can_daily_booking and not self.instance.can_daily_income:
                self.fields['can_daily_income'].initial = True
            if 'can_academy_rent' in self.fields and self.instance.can_report_income and not self.instance.can_academy_rent:
                self.fields['can_academy_rent'].initial = True
            if 'can_accounts' in self.fields and self.instance.can_access_any_report and not self.instance.can_accounts:
                self.fields['can_accounts'].initial = True
            if 'can_settings' in self.fields and self.instance.can_users and not self.instance.can_settings:
                self.fields['can_settings'].initial = True

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('security_only'):
            if not cleaned.get('security_branch'):
                self.add_error('security_branch', 'اختر فرع حساب الأمن.')
            if cleaned.get('academy_only'):
                self.add_error('security_only', 'اختر وضع الأمن فقط أو الأكاديمية الواحدة، وليس الاثنين معًا.')
        if cleaned.get('academy_only'):
            if not cleaned.get('restricted_academy'):
                self.add_error('restricted_academy', 'اختر الأكاديمية المسموح بها.')
            if not cleaned.get('academy_sections'):
                self.add_error('academy_sections', 'اختر قسمًا واحدًا على الأقل.')
        return cleaned
