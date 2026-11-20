from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('users', '0067_service_booking')]

    operations = [
        migrations.RemoveConstraint(
            model_name='servicebooking',
            name='one_active_service_booking',
        ),
        migrations.AddConstraint(
            model_name='servicebooking',
            constraint=models.UniqueConstraint(
                fields=('offer', 'requester'),
                condition=models.Q(status__in=(
                    'awaiting_approval', 'awaiting_payment', 'payment_proof_submitted', 'confirmed')),
                name='one_active_service_booking',
            ),
        ),
    ]
