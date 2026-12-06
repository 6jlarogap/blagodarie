from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
from django.utils import timezone


def preserve_active_points(apps, schema_editor):
    points = apps.get_model('users', 'EveningPoint').objects.using(schema_editor.connection.alias)
    points.filter(expires_at__gt=timezone.now()).update(expires_at=None)


def expire_persistent_points(apps, schema_editor):
    points = apps.get_model('users', 'EveningPoint').objects.using(schema_editor.connection.alias)
    points.filter(expires_at__isnull=True).update(expires_at=timezone.now())


class Migration(migrations.Migration):
    dependencies = [('users', '0072_evening_point'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.AlterField(model_name='eveningpoint', name='expires_at', field=models.DateTimeField(blank=True, null=True)),
        migrations.RunPython(preserve_active_points, expire_persistent_points),
        migrations.CreateModel(
            name='GroupOfferInterest',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('group', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.tggroup')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ('offer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.rentaloffer')),
            ],
            options={'constraints': [models.UniqueConstraint(fields=('group', 'user', 'offer'), name='users_group_offer_interest_unique')]},
        ),
    ]
