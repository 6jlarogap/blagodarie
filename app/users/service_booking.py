"""Service bookings have no rental calendar, expiry or system payment recipient."""
import re
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q, Case, When, Value, IntegerField, Count
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from contact.models import CurrentState, Key, KeyType
from .models import RentalOffer, ServiceBooking as Booking, ServiceBookingEvent as Event, ServiceBookingCounter, ServiceOfferReferrer, TgDesc
from .views import ApiRentalMixin, ServiceException

ACTIVE = ('awaiting_approval', 'awaiting_payment', 'payment_proof_submitted', 'confirmed')
SID_RE = re.compile(r'[A-Za-z0-9]{10}')


class ServiceBookingAPI(ApiRentalMixin, APIView):
    def actor(self, request):
        self.check_bot_token(request)
        data = request.GET if request.method == 'GET' else request.data
        return self.check_user_uuid(uuid=data.get('user_uuid'), related=('user',))[0]

    def queryset(self):
        return Booking.objects.filter(offer__kind='service').select_related(
            'offer', 'offer__owner', 'offer__owner__profile', 'requester', 'requester__profile', 'recipient', 'recipient__profile')

    def serialize(self, booking, actor):
        recipient = booking.recipient or booking.offer.owner
        role = ('owner' if actor.pk == booking.offer.owner_id else
                'requester' if actor.pk == booking.requester_id else
                'recipient' if actor.pk == recipient.pk else None)
        if role is None:
            raise PermissionDenied()
        proof = booking.events.filter(kind='proof').select_related('media').order_by('-pk').first()
        created = booking.events.filter(kind='created').order_by('pk').first()
        notifications = [dict(id=e.pk, kind=e.kind, actor_id=e.actor_id, payload=e.payload,
                              media=e.media.message_dict() if e.media_id else None)
                         for e in booking.events.filter(kind__in=('created', 'approve', 'decline', 'proof', 'confirm', 'cancel', 'complete')).select_related('media').order_by('pk')]
        return dict(proof=dict(id=proof.pk, **proof.media.message_dict()) if proof else None,
                    notifications=notifications, id=booking.pk, offer_sid=booking.offer.offer_sid,
                    status=booking.status,
                    amount_suggested=str(booking.amount_suggested),
                    recipient_payment_info_snapshot=booking.recipient_payment_info_snapshot,
                    recipient=self.rental_user_payload(recipient),
                    friend_terms=(created.payload.get('friend_terms', booking.offer.friend_terms) if created else booking.offer.friend_terms),
                    advance_terms=((created.payload if created else {}).get(
                        'advance_terms', {'amount': str(booking.amount_suggested), 'version': 0,
                                          'text': ('Условия отмены: при отмене с вашей стороны перечисленный аванс не возвращается. '
                                                   'Если отменяет исполнитель, вопрос возврата решите с ним напрямую.')})),
                    role=role, title=booking.offer.title,
                    owner=self.rental_user_payload(booking.offer.owner),
                    requester=self.rental_user_payload(booking.requester))

    @staticmethod
    def bank_details(user):
        key = Key.objects.filter(owner=user, type_id=KeyType.BANKING_DETAILS_ID).order_by('pk').first()
        return (key.value or '').strip() if key else ''

    @staticmethod
    def public_user(user):
        return dict(uuid=str(user.profile.uuid), first_name=user.first_name or 'Профиль', username=user.username)

    def mistrust_pair(self, first, second):
        return first.pk != second.pk and second.pk in self.rental_mistrust_owner_ids(first)

    def mistrust_message(self, actor, pairs, prefix, retry):
        for first, second in pairs:
            if actor.pk not in (first.pk, second.pk):
                continue
            other = second if actor.pk == first.pk else first
            if not self.mistrust_pair(actor, other):
                continue
            outgoing = CurrentState.objects.filter(user_from=actor, user_to=other,
                                                   is_reverse=False, attitude=CurrentState.MISTRUST).exists()
            incoming = CurrentState.objects.filter(user_from=other, user_to=actor,
                                                   is_reverse=False, attitude=CurrentState.MISTRUST).exists()
            name = other.first_name or 'Профиль'
            if outgoing and incoming:
                return '%s: Вы установили недоверие %s. Также %s установил(а) вам недоверие. Отмените своё недоверие, попросите %s отменить его недоверие и %s.' % (
                    prefix, name, name, name, retry)
            if outgoing:
                if prefix == 'Бронирование недоступно':
                    return 'Вы установили недоверие %s. Отмените его и %s.' % (name, retry)
                return '%s: Вы установили недоверие %s. Отмените его и %s.' % (prefix, name, retry)
            return '%s: %s установил(а) вам недоверие. Попросите отменить его и %s.' % (
                prefix, name, retry)
        if any(self.mistrust_pair(first, second) for first, second in pairs):
            return 'Реферальная ссылка недоступна для нового бронирования.'
        return None

    def mistrust_denial(self, actor, pairs, prefix, retry):
        message = self.mistrust_message(actor, pairs, prefix, retry)
        if message:
            raise ServiceException(message)

    @transaction.atomic
    def post(self, request):
        try:
            actor = self.actor(request)
            action = request.data.get('action')
            sid = self.service_sid(request.data)
            if action == 'enroll':
                try:
                    offer = RentalOffer.objects.filter(offer_sid=sid, kind='service', status='active').first()
                except (ValidationError, ValueError):
                    offer = None
                if not offer or offer.owner_id == actor.pk:
                    raise ServiceException('Офер недоступен для регистрации')
                self.mistrust_denial(actor, ((actor, offer.owner),), 'Подключение недоступно', 'повторите подключение')
                if not self.bank_details(actor):
                    raise ServiceException('Сначала укажите реквизиты для перевода')
                ServiceOfferReferrer.objects.get_or_create(offer=offer, referrer=actor)
                return Response(dict(enrolled=True, offer_sid=offer.offer_sid, referrer_uuid=str(actor.profile.uuid),
                                     referrer_sid=actor.username))
            recommender_sid = request.data.get('recommender_sid')
            if recommender_sid is not None and (not isinstance(recommender_sid, str) or not SID_RE.fullmatch(recommender_sid)):
                raise ServiceException('Некорректный рекомендатель')
            try:
                offer = RentalOffer.objects.select_for_update().get(
                    offer_sid=sid, kind='service')
            except (RentalOffer.DoesNotExist, ValidationError, ValueError):
                raise ServiceException('Офер не найден')
            if offer.owner_id == actor.pk:
                raise PermissionDenied()
            booking = self.queryset().filter(offer=offer, requester=actor, status__in=ACTIVE).first()
            if booking:
                return Response(dict(booking=self.serialize(booking, actor)))
            recipient_sid = request.data.get('recipient_sid')
            recipient = offer.owner
            if recipient_sid is not None:
                if not isinstance(recipient_sid, str) or not re.fullmatch(r'[A-Za-z0-9]{10}', recipient_sid):
                    raise ServiceException('Некорректный получатель')
                recipient = User.objects.filter(username=recipient_sid, profile__isnull=False).first()
                if not recipient:
                    raise ServiceException('Получатель не зарегистрирован для этого офера')
                if recipient.pk in (actor.pk, offer.owner_id):
                    recipient = offer.owner
                elif not ServiceOfferReferrer.objects.filter(offer=offer, referrer=recipient).exists():
                    raise ServiceException('Получатель не зарегистрирован для этого офера')
            self.mistrust_denial(actor, ((actor, offer.owner), (actor, recipient),
                                         (offer.owner, recipient)),
                                 'Бронирование недоступно', 'повторите бронирование')
            if not booking:
                if offer.status != 'active':
                    raise ServiceException('Офер недоступен для бронирования')
                recipient_bank = self.bank_details(recipient) if recipient.pk != offer.owner_id else offer.payment_details_text().strip()
                if not offer.advance_amount or offer.advance_amount <= 0 or not recipient_bank:
                    raise ServiceException('Мастер должен указать аванс и реквизиты')
                booking = Booking.objects.create(
                    offer=offer, requester=actor, status='awaiting_approval',
                    recipient=recipient,
                    amount_suggested=offer.advance_amount,
                    recipient_payment_info_snapshot=recipient_bank)
                payload = {}
                if recommender_sid:
                    recommender = User.objects.filter(username=recommender_sid, profile__isnull=False).select_related('profile').first()
                    if recommender and recommender.pk not in (actor.pk, offer.owner_id):
                        payload['recommender'] = {'uuid': str(recommender.profile.uuid), 'sid': recommender_sid}
                payload['approval_required'] = True
                payload['advance_terms'] = {
                    'amount': str(offer.advance_amount), 'version': 1,
                    'text': ('При вашей отмене аванс остаётся получателю. При оказании услуги '
                             'он учитывается в оплате. Если отменит исполнитель, получатель должен вернуть аванс.'),
                }
                payload['friend_terms'] = offer.friend_terms
                if recipient.pk != offer.owner_id:
                    payload['recipient'] = {'uuid': str(recipient.profile.uuid), 'sid': recipient.username}
                Event.objects.create(booking=booking, actor=actor, kind='created', event_key='created', payload=payload)
            return Response(dict(booking=self.serialize(booking, actor)))
        except ServiceException as exc:
            transaction.set_rollback(True)
            return Response(dict(message=str(exc)), status=400)

    def get(self, request):
        try:
            sid = self.service_sid(request.GET, required=request.GET.get('action') == 'recipient')
        except ServiceException as exc:
            return Response(dict(message=str(exc)), status=400)
        actor = self.actor(request)
        if request.GET.get('action') == 'recipient':
            try:
                offer = RentalOffer.objects.filter(offer_sid=sid, kind='service', status='active').first()
            except (ValidationError, ValueError):
                offer = None
            recipient = User.objects.filter(username=request.GET.get('recipient_sid'), profile__isnull=False).select_related('profile').first()
            if not offer or not recipient:
                return Response(dict(message='Получатель не зарегистрирован для этого офера'), status=400)
            if recipient.pk in (actor.pk, offer.owner_id):
                recipient = offer.owner
            elif not ServiceOfferReferrer.objects.filter(offer=offer, referrer=recipient).exists():
                return Response(dict(message='Получатель не зарегистрирован для этого офера'), status=400)
            message = self.mistrust_message(actor, ((actor, offer.owner), (actor, recipient),
                                                     (offer.owner, recipient)),
                                            'Бронирование недоступно', 'повторите бронирование')
            if message:
                return Response(dict(message=message), status=400)
            return Response(dict(recipient=self.public_user(recipient)))
        if not request.GET.get('booking_id'):
            direction = request.GET.get('direction', 'outgoing')
            history = request.GET.get('history', 'active')
            if direction not in ('incoming', 'outgoing', 'recipient') or history not in ('active', 'history'):
                return Response(dict(message='Некорректный список'), status=400)
            try:
                page = int(request.GET.get('page', 0))
                if page < 0 or page > 1000000:
                    raise ValueError()
            except (ValueError, TypeError):
                return Response(dict(message='Некорректная страница'), status=400)
            field = 'offer__owner' if direction == 'incoming' else 'requester'
            if direction == 'recipient':
                queryset = self.queryset().filter(Q(recipient=actor) | Q(recipient__isnull=True, offer__owner=actor))
            else:
                queryset = self.queryset().filter(**{field: actor})
            offer_sid = sid
            if offer_sid is not None:
                try:
                    offer = RentalOffer.objects.get(offer_sid=offer_sid, kind='service',
                                                   **({'owner': actor} if direction == 'incoming' else {}))
                except (RentalOffer.DoesNotExist, ValidationError, ValueError):
                    raise PermissionDenied()
                queryset = queryset.filter(offer=offer)
            if direction == 'incoming':
                queryset = queryset.exclude(status__in=('awaiting_payment',))
            counts = dict(self.queryset().filter(offer__owner=actor, status='payment_proof_submitted')
                          .values('offer__offer_sid').annotate(n=Count('pk')).values_list('offer__offer_sid', 'n'))
            queryset = queryset.filter(status__in=ACTIVE) if history == 'active' else queryset.exclude(status__in=ACTIVE)
            queryset = queryset.annotate(priority=Case(
                When(status='payment_proof_submitted', then=Value(0)),
                When(status='awaiting_approval', then=Value(1)),
                When(status='awaiting_payment', then=Value(2)),
                When(status='confirmed', then=Value(3)), default=Value(4), output_field=IntegerField()
            ))
            if history == 'history' and direction == 'outgoing' and offer_sid is not None:
                queryset = queryset.order_by('-pk')
            else:
                queryset = queryset.order_by('priority', 'pk')
            total = queryset.count()
            # Lists omit private payment/evidence payloads; opening verifies the participant again.
            bookings = [dict(id=b.pk, title=b.offer.title, status=b.status,
                             participant=dict(first_name=(b.requester if direction == 'incoming' else
                                                          b.offer.owner if direction == 'outgoing' else
                                                          b.requester).first_name or 'Профиль'))
                        for b in queryset[page * 5:page * 5 + 5]]
            return Response(dict(bookings=bookings, total=total, has_next=(page + 1) * 5 < total,
                                 offer_title=offer.title if offer_sid is not None else None,
                                 pending_counts={str(uid): count for uid, count in counts.items()}))
        try:
            booking = self.queryset().get(pk=request.GET.get('booking_id'))
        except (Booking.DoesNotExist, ValueError, TypeError):
            return Response(dict(message='Заявка не найдена'), status=404)
        return Response(dict(booking=self.serialize(booking, actor)))


    @transaction.atomic
    def put(self, request):
        try:
            self.service_sid(request.data, required=False)
            actor = self.actor(request)
            try:
                booking = self.queryset().select_for_update(of=('self',)).get(pk=request.data.get('booking_id'))
            except (Booking.DoesNotExist, ValueError, TypeError):
                raise ServiceException('Заявка не найдена')
            recipient = booking.recipient or booking.offer.owner
            role = ('owner' if actor.pk == booking.offer.owner_id else
                    'requester' if actor.pk == booking.requester_id else
                    'recipient' if actor.pk == recipient.pk else None)
            if role is None:
                raise PermissionDenied()
            action = request.data.get('action')
            if action in ('approve', 'decline'):
                if role != 'owner':
                    raise PermissionDenied()
                if booking.status == 'awaiting_approval':
                    if action == 'approve':
                        self.mistrust_denial(actor, ((actor, booking.requester), (actor, recipient),
                                                     (booking.requester, recipient)),
                                             'Одобрение недоступно', 'повторите одобрение')
                    booking.status = 'awaiting_payment' if action == 'approve' else 'declined'
                    booking.save(update_fields=('status', 'update_timestamp'))
                    Event.objects.create(booking=booking, actor=actor, kind=action,
                                         event_key=action, payload={})
                elif (action == 'approve' and booking.status != 'awaiting_payment') or \
                        (action == 'decline' and booking.status != 'declined'):
                    raise ServiceException('Эта заявка уже обработана')
            elif action == 'proof':
                if role != 'requester':
                    raise PermissionDenied()
                approval_required = booking.events.filter(kind='created', payload__approval_required=True).exists()
                approved = booking.events.filter(kind='approve').exists()
                if booking.status not in ('awaiting_payment', 'payment_proof_submitted', 'cancelled') or (booking.status == 'cancelled' and approval_required and not approved):
                    raise ServiceException('Эта заявка больше не принимает скрины')
                media = request.data.get('media')
                if not isinstance(media, dict) or media.get('file_type') not in ('photo', 'document'):
                    raise ServiceException('Пришлите скрин фотографией или файлом.')
                file_id = media.get('file_id')
                if not isinstance(file_id, str) or not file_id or len(file_id) > 255:
                    raise ServiceException('Некорректный файл')
                try:
                    chat_id, message_id = int(media['chat_id']), int(media['message_id'])
                    if not chat_id or message_id <= 0 or abs(chat_id) >= 2 ** 63 or message_id >= 2 ** 63:
                        raise ValueError()
                except (KeyError, TypeError, ValueError):
                    raise ServiceException('Некорректное сообщение')
                key = 'proof:%s:%s' % (chat_id, message_id)
                if not booking.events.filter(event_key=key).exists():
                    saved = TgDesc.objects.create(chat_id=chat_id, message_id=message_id,
                                                 file_id=file_id, file_type=media['file_type'])
                    Event.objects.create(booking=booking, actor=actor, kind='proof', event_key=key,
                                         media=saved, payload=dict(late=booking.status == 'cancelled'))
                    if booking.status != 'cancelled':
                        booking.status = 'payment_proof_submitted'
                        booking.save(update_fields=('status', 'update_timestamp'))
            elif action == 'cancel':
                if role not in ('owner', 'requester'):
                    raise PermissionDenied()
                if booking.status not in (*ACTIVE, 'cancelled'):
                    raise ServiceException('Эту заявку нельзя отменить')
                if booking.status != 'cancelled':
                    old_status = booking.status
                    booking.status = 'cancelled'
                    booking.save(update_fields=('status', 'update_timestamp'))
                    Event.objects.create(booking=booking, actor=actor, kind='cancel', event_key='cancel',
                                         payload=dict(previous_status=old_status, role=role))
            elif action == 'confirm':
                if actor.pk != recipient.pk:
                    raise PermissionDenied()
                proof = booking.events.filter(kind='proof').order_by('-pk').first()
                if not proof or str(proof.pk) != str(request.data.get('proof_id')):
                    return Response(dict(message='Скрин изменился. Проверьте актуальный скрин.',
                                         booking=self.serialize(booking, actor)), status=409)
                if booking.status not in ('payment_proof_submitted', 'confirmed'):
                    raise ServiceException('Подтверждение этой заявки недоступно')
                if booking.status != 'confirmed':
                    ServiceBookingCounter.objects.get_or_create(owner=booking.offer.owner)
                    counter = ServiceBookingCounter.objects.select_for_update().get(owner=booking.offer.owner)
                    counter.confirmed_count += 1
                    counter.save(update_fields=('confirmed_count',))
                    booking.status = 'confirmed'
                    booking.save(update_fields=('status', 'update_timestamp'))
                    Event.objects.create(booking=booking, actor=actor, kind='confirm', event_key='confirm',
                                         payload=dict(proof_id=proof.pk))
            elif action == 'complete':
                if role != 'owner':
                    raise PermissionDenied()
                if booking.status == 'completed':
                    pass
                elif booking.status == 'confirmed':
                    booking.status = 'completed'
                    booking.save(update_fields=('status', 'update_timestamp'))
                    Event.objects.create(booking=booking, actor=actor, kind='complete', event_key='complete')
                else:
                    raise ServiceException('Завершение этой заявки недоступно')
            elif action == 'delivered':
                try:
                    event = booking.events.get(pk=request.data.get('event_id'))
                except (Event.DoesNotExist, ValueError, TypeError):
                    raise ServiceException('Уведомление не найдено')
                if event.kind not in ('created', 'approve', 'decline', 'proof', 'confirm', 'cancel', 'complete'):
                    raise ServiceException('Нет уведомления')
                try:
                    chat_id = int(request.data.get('chat_id'))
                    message_id = int(request.data.get('message_id'))
                except (ValueError, TypeError):
                    raise ServiceException('Некорректная доставка')
                recipients = self.event_recipients(booking, event)
                recipient = next((u for u in recipients if u.pk == actor.pk), None)
                if recipient is None:
                    raise PermissionDenied()
                if str(chat_id) not in {str(account.get('tg_uid')) for account in recipient.profile.tg_data()} or message_id <= 0:
                    raise ServiceException('Некорректная доставка')
                delivered = event.payload.setdefault('delivered', {})
                delivered[str(chat_id)] = message_id
                event.save(update_fields=('payload',))
            else:
                raise ServiceException('Неизвестное действие')
            return Response(dict(booking=self.serialize(booking, actor)))
        except ServiceException as exc:
            transaction.set_rollback(True)
            return Response(dict(message=str(exc)), status=400)

    @staticmethod
    def event_recipients(booking, event):
        recipient = booking.recipient or booking.offer.owner
        if event.kind == 'created':
            return [booking.offer.owner]
        if event.kind in ('approve', 'decline', 'proof'):
            return [booking.requester] if event.kind != 'proof' else [recipient]
        if event.kind in ('confirm', 'cancel'):
            return list({u.pk: u for u in (booking.requester, booking.offer.owner, recipient)}.values())
        return [booking.requester]
