from .models import AppSetting, Branch
from .middleware import is_cafeteria_specialist
from .branching import TRAINING_YEAR_CHOICES, selected_branch, selected_training_year


def active_sidebar_module(request):
    """Return the sidebar module that owns the current management screen."""
    path = (getattr(request, 'path', '') or '').lower()

    module_prefixes = (
        ('academy_rent', ('/academy-rent-payments/',)),
        ('daily_booking', ('/daily-bookings/', '/daily-income/')),
        ('operation', ('/operation/',)),
        ('security', ('/security/',)),
        ('company', ('/company-management/', '/shareholders/', '/employees/')),
        ('accounts', (
            '/accounts/',
            '/general-expenses/',
            '/founding-expenses/',
            '/monthly-expenses/',
            '/daily-expenses/',
            '/operating-expenses/',
        )),
        ('cafeteria', ('/cafeteria/',)),
        ('reports', ('/reports/',)),
        ('settings', ('/settings/', '/users/')),
        ('academies', ('/academies/', '/academy-access/')),
        ('dashboard', ('/dashboard/',)),
    )
    for module, prefixes in module_prefixes:
        if any(path.startswith(prefix) for prefix in prefixes):
            return module
    return ''


def app_settings(request):
    try:
        branch, all_branches = selected_branch(request)
        # The images themselves can be several megabytes.  The sidebar only
        # needs their saved names because it serves the bytes through the
        # persistent-media endpoint.  Deferring the binary columns keeps every
        # management page small and prevents Render from timing out while
        # opening settings screens.
        settings_object, _ = AppSetting.objects.defer(
            'company_logo_data',
            'main_screen_image_data',
        ).get_or_create(pk=1)
        return {
            'active_sidebar_module': active_sidebar_module(request),
            'restricted_academy_profile': getattr(request, 'restricted_academy_profile', None),
            'security_guard_profile': getattr(request, 'security_guard_profile', None),
            'app_settings': settings_object,
            'is_cafeteria_specialist': is_cafeteria_specialist(request.user),
            'external_cafeteria_employee': getattr(request, 'external_cafeteria_employee', None),
            'external_cafeteria_only': getattr(request, 'external_cafeteria_only', False),
            'available_branches': Branch.objects.defer(
                'logo_data',
                'image_data',
            ).order_by('name'),
            'active_branch': branch,
            'active_branch_is_all': all_branches,
            'active_branch_value': 'all' if all_branches else str(branch.pk),
            'training_year_choices': TRAINING_YEAR_CHOICES,
            'training_year': selected_training_year(request),
        }
    except Exception:
        return {
            'active_sidebar_module': active_sidebar_module(request),
            'restricted_academy_profile': getattr(request, 'restricted_academy_profile', None),
            'security_guard_profile': getattr(request, 'security_guard_profile', None),
            'app_settings': None,
            'is_cafeteria_specialist': is_cafeteria_specialist(request.user),
            'external_cafeteria_employee': getattr(request, 'external_cafeteria_employee', None),
            'external_cafeteria_only': getattr(request, 'external_cafeteria_only', False),
        }
