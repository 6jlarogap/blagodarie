import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('contact', '0096_journal_offer_answer'),
        ('users', '0081_dating_invitation_view'),
    ]

    operations = [
        migrations.CreateModel(
            name='TrustTopic',
            fields=[
                ('chat_id', models.BigIntegerField(primary_key=True, serialize=False)),
                ('thread_id', models.BigIntegerField()),
                ('owner_tg_id', models.BigIntegerField()),
                ('enabled', models.BooleanField(default=True)),
                ('suspended', models.BooleanField(default=False)),
                ('access_lost', models.BooleanField(default=False)),
                ('revision', models.PositiveIntegerField(default=1)),
            ],
        ),
        migrations.CreateModel(
            name='TrustTopicDelivery',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source_event', models.CharField(max_length=32)),
                ('reserved_at', models.DateTimeField()),
                ('sent_at', models.DateTimeField(null=True)),
                ('finished', models.BooleanField(default=False)),
                ('profile', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.profile')),
                ('topic', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='contact.trusttopic')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('topic', 'profile', 'source_event'), name='trust_topic_source_once')],
                'indexes': [models.Index(fields=['topic', 'profile', '-sent_at'], name='trust_topic_recent_delivery')],
            },
        ),
        migrations.CreateModel(
            name='TrustTopicCallback',
            fields=[
                ('query_id', models.CharField(max_length=64, primary_key=True, serialize=False)),
                ('result', models.JSONField(default=dict)),
            ],
        ),
    ]
