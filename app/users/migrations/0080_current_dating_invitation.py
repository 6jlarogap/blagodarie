from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('users', '0079_dating_game')]

    operations = [
        migrations.AlterField('datinginvitation', 'date', models.DateField(blank=True, null=True)),
        migrations.AlterField('datinginvitationacceptance', 'date', models.DateField(blank=True, null=True)),
        migrations.AddConstraint(
            'datinginvitation',
            models.UniqueConstraint(fields=['inviter'], condition=models.Q(date__isnull=True),
                                    name='dating_invite_current_inviter'),
        ),
        migrations.AddConstraint(
            'datinginvitationacceptance',
            models.UniqueConstraint(fields=['recipient'], condition=models.Q(date__isnull=True, joined_at__isnull=True),
                                    name='dating_invite_current_pending'),
        ),
        migrations.AddConstraint(
            'datinginvitationacceptance',
            models.UniqueConstraint(fields=['recipient', 'invite'], condition=models.Q(date__isnull=True),
                                    name='dating_invite_current_attribution'),
        ),
    ]
