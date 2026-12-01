from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('academies', '0093_branch_cafeteria_cash_adjustment'),
    ]

    operations = [
        migrations.AddField(
            model_name='employee',
            name='termination_date',
            field=models.DateField(blank=True, null=True, verbose_name='تاريخ إنهاء العمل'),
        ),
        migrations.AddField(
            model_name='employee',
            name='termination_notes',
            field=models.TextField(blank=True, verbose_name='ملاحظات إنهاء العمل'),
        ),
        migrations.AddField(
            model_name='employee',
            name='termination_reason',
            field=models.CharField(
                blank=True,
                choices=[('resignation', 'استقالة'), ('dismissal', 'إقالة'), ('death', 'وفاة')],
                max_length=20,
                verbose_name='سبب إنهاء العمل',
            ),
        ),
    ]
