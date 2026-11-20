from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('users', '0071_service_booking_point'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.CreateModel(
            name='EveningPoint',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('latitude', models.FloatField()),
                ('longitude', models.FloatField()),
                ('timezone', models.CharField(max_length=64)),
                ('expires_at', models.DateTimeField()),
                ('label', models.CharField(blank=True, default='', max_length=160)),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.tggroup')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={'constraints': [models.UniqueConstraint(fields=('group', 'user'), name='users_eveningpoint_group_user')]},
        ),
    ]
