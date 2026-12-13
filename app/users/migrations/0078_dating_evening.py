from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('users', '0077_meetup_suggestions_and_public_id')]

    operations = [
        migrations.CreateModel(
            name='DatingProfile',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('settings', models.JSONField(default=dict)),
                ('profile', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to='users.profile')),
            ],
        ),
        migrations.CreateModel(
            name='DatingInvitation',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField()),
                ('token', models.CharField(max_length=64, unique=True)),
                ('selected_at', models.DateTimeField(auto_now=True)),
                ('inviter', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.profile')),
            ],
            options={'unique_together': {('inviter', 'date')}},
        ),
        migrations.CreateModel(
            name='DatingInvitationAcceptance',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('invite', models.CharField(max_length=64)),
                ('date', models.DateField()),
                ('accepted_at', models.DateTimeField(auto_now_add=True)),
                ('joined_at', models.DateTimeField(blank=True, null=True)),
                ('inviter', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='users.profile')),
                ('recipient', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.profile')),
            ],
            options={'unique_together': {('recipient', 'date')}},
        ),
        migrations.CreateModel(
            name='DatingEvening',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('starts_at', models.DateTimeField()),
                ('ends_at', models.DateTimeField()),
                ('enabled', models.BooleanField(default=False)),
                ('price', models.CharField(blank=True, max_length=100)),
                ('entry_terms', models.CharField(blank=True, max_length=300)),
                ('landmark', models.CharField(blank=True, max_length=300)),
                ('event', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, to='users.meetupevent')),
            ],
        ),
        migrations.CreateModel(
            name='DatingLobby',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('date', models.DateField(unique=True)),
                ('state', models.JSONField(default=dict)),
            ],
        ),
    ]
