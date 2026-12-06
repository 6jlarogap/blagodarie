from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('users', '0074_meetups'),
    ]

    operations = [
        migrations.AlterField(
            model_name='meetupevent',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to='users.tggroup'),
        ),
        migrations.AlterField(
            model_name='meetupassignment',
            name='group',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    to='users.tggroup'),
        ),
        migrations.AddConstraint(
            model_name='meetupassignment',
            constraint=models.UniqueConstraint(fields=('user',), condition=models.Q(group__isnull=True),
                                               name='users_meetup_assignment_no_group'),
        ),
    ]
