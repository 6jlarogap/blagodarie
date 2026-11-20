from django.db import migrations, models
import django.db.models.deletion


def backfill_recipients(apps, schema_editor):
    Booking = apps.get_model('users', 'ServiceBooking')
    for booking in Booking.objects.filter(recipient__isnull=True).select_related('offer'):
        Booking.objects.filter(pk=booking.pk).update(recipient_id=booking.offer.owner_id)


class Migration(migrations.Migration):
    dependencies = [('users', '0068_service_booking_approval')]

    operations = [
        migrations.AddField(
            model_name='servicebooking', name='recipient',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='service_booking_recipients', to='auth.user'),
        ),
        migrations.CreateModel(
            name='ServiceOfferReferrer',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('insert_timestamp', models.BigIntegerField(db_index=True, default=0, verbose_name='Когда добавлено')),
                ('update_timestamp', models.BigIntegerField(db_index=True, default=0, verbose_name='Когда изменено')),
                ('offer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='service_referrers', to='users.rentaloffer')),
                ('referrer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='service_offer_referrals', to='auth.user')),
            ],
        ),
        migrations.AddConstraint(
            model_name='serviceofferreferrer',
            constraint=models.UniqueConstraint(fields=('offer', 'referrer'), name='service_offer_referrer_pair'),
        ),
        migrations.RunPython(backfill_recipients, migrations.RunPython.noop),
    ]
