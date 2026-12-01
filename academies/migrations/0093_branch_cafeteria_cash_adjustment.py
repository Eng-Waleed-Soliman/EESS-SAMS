from django.db import migrations, models
from django.db.models import Q


CASH_RESET_ADJUSTMENT = 423129


def apply_cafeteria_cash_reset(apps, schema_editor):
    Branch = apps.get_model('academies', 'Branch')
    CafeteriaItem = apps.get_model('academies', 'CafeteriaItem')

    cafeteria_branch_ids = list(
        CafeteriaItem.objects.exclude(branch_id__isnull=True)
        .values_list('branch_id', flat=True)
        .distinct()
    )
    if len(cafeteria_branch_ids) == 1:
        branch = Branch.objects.filter(pk=cafeteria_branch_ids[0]).first()
    else:
        branch = Branch.objects.filter(
            Q(short_name__iexact='BICC') | Q(name__icontains='BICC')
        ).first()
    if branch is None and Branch.objects.count() == 1:
        branch = Branch.objects.first()
    if branch is not None:
        branch.cafeteria_cash_adjustment = CASH_RESET_ADJUSTMENT
        branch.save(update_fields=['cafeteria_cash_adjustment'])


def reverse_cafeteria_cash_reset(apps, schema_editor):
    Branch = apps.get_model('academies', 'Branch')
    Branch.objects.filter(cafeteria_cash_adjustment=CASH_RESET_ADJUSTMENT).update(
        cafeteria_cash_adjustment=0
    )


class Migration(migrations.Migration):
    dependencies = [
        ('academies', '0092_allocatedamounttransaction_academy'),
    ]

    operations = [
        migrations.AddField(
            model_name='branch',
            name='cafeteria_cash_adjustment',
            field=models.IntegerField(
                default=0,
                editable=False,
                verbose_name='تسوية رصيد كاش الكافيتريا',
            ),
        ),
        migrations.RunPython(
            apply_cafeteria_cash_reset,
            reverse_cafeteria_cash_reset,
        ),
    ]
