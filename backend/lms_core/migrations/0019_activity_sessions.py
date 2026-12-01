from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('lms_core', '0018_practice_forms_and_schedule'),
    ]

    operations = [
        migrations.AddField(
            model_name='learningactivity',
            name='session_size',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='learningactivityattempt',
            name='drawn',
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name='learningactivityattempt',
            name='submitted',
            field=models.BooleanField(default=True),
        ),
    ]
