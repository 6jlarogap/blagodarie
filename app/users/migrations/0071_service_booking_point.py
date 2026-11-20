from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('users', '0070_service_offer_sid')]

    operations = [
        migrations.AddField(
            model_name='servicebooking',
            name='meeting_latitude',
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='servicebooking',
            name='meeting_longitude',
            field=models.FloatField(blank=True, null=True),
        ),
    ]
