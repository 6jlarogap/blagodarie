from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('users', '0080_current_dating_invitation'),
    ]

    operations = [
        migrations.CreateModel(
            name='DatingInvitationView',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('invite', models.CharField(max_length=64)),
                ('viewed_at', models.DateTimeField(auto_now_add=True)),
                ('recipient', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.profile')),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(fields=('invite', 'recipient'), name='dating_invite_first_view'),
                ],
            },
        ),
    ]
