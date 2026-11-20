from django.db import migrations, models
import random
import string


def backfill_service_offer_sids(apps, schema_editor):
    RentalOffer = apps.get_model('users', 'RentalOffer')
    alphabet = string.ascii_letters + string.digits
    for offer in RentalOffer.objects.filter(kind='service', offer_sid__isnull=True).iterator():
        while True:
            sid = ''.join(random.choices(alphabet, k=10))
            if not RentalOffer.objects.filter(offer_sid=sid).exists():
                RentalOffer.objects.filter(pk=offer.pk).update(offer_sid=sid)
                break


class Migration(migrations.Migration):
    dependencies = [('users', '0069_service_booking_recipient')]

    operations = [
        migrations.AddField(
            model_name='rentaloffer',
            name='offer_sid',
            field=models.CharField(blank=True, editable=False, max_length=10, null=True, unique=True),
        ),
        migrations.RunPython(backfill_service_offer_sids, migrations.RunPython.noop),
    ]
