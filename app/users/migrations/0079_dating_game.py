from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('users', '0078_dating_evening'),
    ]

    operations = [
        migrations.CreateModel(
            name='DatingGame',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('state', models.JSONField(blank=True, default=dict)),
            ],
        ),
    ]
