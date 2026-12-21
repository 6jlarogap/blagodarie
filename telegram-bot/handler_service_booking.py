"""Participant-only service bookings; FSM selects input, API owns durable state."""
from aiogram import Router, F, html
from aiogram.enums import ChatType
from aiogram.filters import StateFilter
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from urllib.parse import urlencode

from common import Misc, Attitude
from handler_universal_offer import UniversalOffer
import me
import settings

router = Router()
OPEN = ('awaiting_approval', 'awaiting_payment', 'payment_proof_submitted')
LABELS = {'awaiting_payment': 'Ждём скрин', 'payment_proof_submitted': 'Ждём подтверждение получателя',
          'confirmed': 'Перевод и бронь подтверждены', 'completed': 'Услуга оказана',
          'cancelled': 'Заявка отменена', 'declined': 'Заявка отклонена',
          'awaiting_approval': 'Ожидает разрешения исполнителя'}


class FSMBooking(StatesGroup):
    proof = State()


class ServiceBooking:
    @staticmethod
    def is_payee(booking, role):
        payee = booking.get('recipient') or booking.get('owner')
        actor = booking.get(role) or {}
        return str(payee.get('uuid')) == str(actor.get('uuid'))

    @staticmethod
    def trust_button(booking, viewer, label='Доверия получателя', target=None):
        payee = target or booking.get('recipient') or booking.get('owner')
        viewer = viewer or booking.get('requester') or {}
        return Misc.make_launch_button(
            text=label,
            redirect_path=settings.GRAPH_HOST + '/?' + urlencode({
                'user_trusts': payee.get('uuid'), 'viewer_uuid': viewer.get('uuid')}),
            keep_user_data='on')

    @staticmethod
    async def request(profile, method='get', **data):
        data.update(tg_token=settings.TOKEN, user_uuid=profile['uuid'])
        return await Misc.api_request(path='/api/service/booking', method=method,
                                      **{('params' if method == 'get' else 'json'): data})

    @staticmethod
    def button(label, action):
        return InlineKeyboardButton(text=label, callback_data='sb:' + action)

    @staticmethod
    def markup(rows):
        return InlineKeyboardMarkup(inline_keyboard=rows)

    @staticmethod
    def person(user, limit=None):
        return '<a href="%s">%s</a>' % (html.quote(Misc.get_start_deeplink(str(user['uuid']), https=True)),
                                        html.quote((user.get('first_name') or 'Профиль')[:limit]))

    @classmethod
    async def select(cls, message, state, profile, booking):
        if booking['role'] != 'requester' or booking['status'] not in ('awaiting_payment', 'payment_proof_submitted'):
            return
        await state.clear()
        await state.set_state(FSMBooking.proof)
        await state.update_data(booking_actor=str(profile['uuid']), booking_id=booking['id'])

    @classmethod
    async def payment(cls, message, booking):
        text, bank, instructions, markup = cls.payment_content(booking)
        if len(html.quote(bank).encode('utf-16-le')) // 2 <= 1500:
            await message.reply(text + '\n' + html.quote(bank) + '\n\n' + html.quote(instructions),
                                parse_mode='HTML', reply_markup=markup)
        else:
            await message.reply(text, parse_mode='HTML', reply_markup=markup)
            for offset in range(0, len(bank), 1500):
                await message.reply(bank[offset:offset + 1500], parse_mode=None)
            await message.reply(html.quote(instructions), parse_mode='HTML', reply_markup=markup)

    @classmethod
    def payment_content(cls, booking):
        payee = booking.get('recipient') or booking.get('owner')
        text = ('Для бронирования «' + html.quote(booking['title']) + '» переведите аванс '
                + html.quote(booking['amount_suggested']) + ' ₽ получателю '
                + html.quote(payee.get('first_name') or 'Профиль') + ' по реквизитам:')
        bank = booking['recipient_payment_info_snapshot']
        terms = (booking.get('advance_terms') or {}).get(
            'text', 'Условия отмены: при отмене с вашей стороны перечисленный аванс не возвращается. '
                    'Если отменяет исполнитель, вопрос возврата решите с ним напрямую.')
        instructions = 'Затем пришлите сюда скрин перевода.\n\n' + terms
        rows = [[cls.trust_button(booking, booking.get('requester'))]]
        approved = any(e['kind'] == 'approve' for e in booking.get('notifications', []))
        if approved:
            rows[0].append(cls.button('Отменить заявку', 'cancel:' + str(booking['id'])))
        rows.append([UniversalOffer.button('Назад к оферу', 'open:' + booking['offer_sid'])])
        markup = cls.markup(rows)
        return text, bank, instructions, markup

    @classmethod
    async def proof_result(cls, message, booking, delivered):
        rows = [[cls.button('К заявке', 'open:' + str(booking['id'])),
                     UniversalOffer.button('К оферу', 'open:' + booking['offer_sid'])]]
        text = ('Скрин отправлен получателю. Ждём подтверждения перевода и брони.' if delivered else
                'Заявка сохранена. Не удалось подтвердить доставку уведомления получателю.')
        if booking['status'] == 'cancelled':
            text = ('Скрин отправлен получателю.' if delivered else text) + ' Заявка отменена.'
        await message.reply(text, reply_markup=cls.markup(rows))

    @classmethod
    def card_rows(cls, booking, origin=None, proof_id=None, viewer=None):
        bid = str(booking['id'])
        role, status = booking['role'], booking['status']
        rows = []
        if role == 'owner' and status == 'awaiting_approval':
            rows.append([cls.button('Написать', 'contact:' + bid), cls.button('Отклонить', 'decline:' + bid)])
            rows.append([Misc.make_launch_button(
                text='Доверия клиента',
                redirect_path=settings.GRAPH_HOST + '/?' + urlencode({
                    'user_trusts': booking['requester']['uuid'],
                             'viewer_uuid': (viewer or booking['owner'])['uuid']}),
                keep_user_data='on'), cls.button('Разрешить', 'approve:' + bid)])
        elif role == 'owner':
            rows.append([cls.trust_button(booking, viewer or booking['owner'], 'Доверия клиента', booking['requester'])])
        if role in ('owner', 'recipient') and cls.is_payee(booking, role) and status == 'payment_proof_submitted' and proof_id:
            rows.append([cls.button('Подтвердить платёж и бронь', 'confirm:%s:%s' % (bid, proof_id))])
        if role == 'owner' and status == 'confirmed':
            rows.append([cls.button('Услуга оказана', 'complete:' + bid)])
        if role == 'requester' and status in OPEN and booking.get('proof'):
            rows.append([cls.button('Заменить скрин', 'proof:' + bid)])
        if not (role == 'owner' and status == 'awaiting_approval'):
            rows.append([cls.button('Связаться', 'contact:' + bid)])
        if (status in OPEN or status == 'confirmed') and role in ('owner', 'requester') and not (role == 'owner' and status == 'awaiting_approval'):
            rows.append([cls.button('Отменить бронь' if status == 'confirmed' else 'Отменить заявку',
                                    'cancel:' + bid)])
        if origin:
            for row in rows:
                for button in row:
                    if getattr(button, 'callback_data', None):
                        button.callback_data += '|' + origin
            rows.append([cls.button('К списку заявок', 'list:' + origin)])
        rows.append([UniversalOffer.button('К оферу', 'open:' + booking['offer_sid'])])
        return rows

    @staticmethod
    def current_events(booking):
        events = booking.get('notifications', [])
        if booking['status'] == 'awaiting_approval':
            return [event for event in reversed(events) if event['kind'] == 'created'][:1]
        if booking['status'] in ('awaiting_payment', 'declined'):
            kind = 'approve' if booking['status'] == 'awaiting_payment' else 'decline'
            return [event for event in reversed(events) if event['kind'] == kind][:1]
        if booking['status'] == 'payment_proof_submitted':
            proof_id = (booking.get('proof') or {}).get('id')
            return [event for event in reversed(events)
                    if event['kind'] == 'proof' and event['id'] == proof_id][:1]
        if booking['status'] in ('confirmed', 'completed', 'cancelled'):
            kind = {'confirmed': 'confirm', 'completed': 'complete', 'cancelled': 'cancel'}[booking['status']]
            return [event for event in reversed(events) if event['kind'] == kind][:1]
        return []

    @staticmethod
    def cancel_text(booking):
        if booking.get('role') == 'requester':
            return 'Если аванс перечислен, при вашей отмене он остаётся получателю.'
        return 'Если аванс перечислен и отменяет исполнитель, получатель должен вернуть аванс.'

    @classmethod
    def card_caption(cls, booking):
        payee = booking.get('recipient') or booking['owner']
        labels = [booking['title'], booking['owner'].get('first_name') or 'Профиль',
                  booking['requester'].get('first_name') or 'Профиль', payee.get('first_name') or 'Профиль']
        suffix = '\n' + LABELS.get(booking['status'], 'История') + '\nАванс: ' + booking['amount_suggested'] + ' ₽'
        if booking['status'] == 'cancelled':
            event = next((e for e in reversed(booking.get('notifications', [])) if e['kind'] == 'cancel'), None)
            if event:
                suffix += ('\nОтменил исполнитель. Если аванс перечислен, получатель должен вернуть его.' if
                           event.get('payload', {}).get('role') == 'owner' else
                           '\nОтменил клиент. Если аванс перечислен, он остаётся получателю.')
        while len((labels[0] + '\nИсполнитель: ' + labels[1] + '\nКлиент: ' + labels[2]
                   + suffix + '\nПолучатель: ' + labels[3]).encode('utf-16-le')) // 2 > 1024:
            longest = max(range(4), key=lambda index: len(labels[index]))
            labels[longest] = labels[longest][:len(labels[longest]) // 2] + '…'
        return ('<a href="' + html.quote(UniversalOffer.link(booking['offer_sid'])) + '">'
                + html.quote(labels[0]) + '</a>\nИсполнитель: '
                + cls.person(dict(booking['owner'], first_name=labels[1])) + '\nКлиент: '
                + cls.person(dict(booking['requester'], first_name=labels[2]))
                + html.quote(suffix + '\nПолучатель: ' + labels[3]))

    @classmethod
    async def show(cls, message, profile, booking, origin=None):
        if booking['role'] == 'requester' and booking['status'] == 'awaiting_payment' and not booking.get('proof'):
            await cls.payment(message, booking)
            return
        if booking.get('proof'):
            try:
                await cls.evidence(message.chat.id, booking, booking['proof'], role=booking['role'], origin=origin, viewer=profile)
                return
            except Exception:
                await message.reply(cls.card_caption(booking) + '\n\nСкрин недоступен в Telegram. '
                                    + ('Попросите клиента прислать скрин повторно.'
                                       if booking['role'] == 'owner' else
                                       'Свяжитесь с исполнителем или замените скрин, если заявка ещё ожидает подтверждения.'),
                                    parse_mode='HTML',
                                    reply_markup=cls.markup(cls.card_rows(booking, origin,
                                                                          booking['proof'].get('id'), viewer=profile)))
                return
        text = cls.card_caption(booking)
        await message.reply(text, parse_mode='HTML', reply_markup=cls.markup(cls.card_rows(booking, origin, viewer=profile)))


    @classmethod
    async def listing(cls, message, profile, token):
        try:
            direction, history, page, offer = token.split(':')
            page = int(page)
            if direction not in ('i', 'o', 'r') or history not in ('a', 'h') or page < 0:
                raise ValueError()
            params = dict(direction={'i': 'incoming', 'o': 'outgoing', 'r': 'recipient'}[direction],
                          history='active' if history == 'a' else 'history', page=page)
            if offer != '-':
                params['offer_sid'] = UniversalOffer.parse_payload(offer)
        except (ValueError, TypeError):
            await message.reply('Некорректный список заявок.')
            return
        status, data = await cls.request(profile, **params)
        if status != 200:
            await UniversalOffer.error(message, data)
            return
        rows = [[cls.button(label, 'list:%s:%s:0:%s' % (direction, value, offer))
                 for value, label in [('a', 'Активные'), ('h', 'История')]]]
        for booking in data['bookings']:
            rows.append([cls.button(('%s · ' % booking['title'][:35] if offer == '-' else '') + '%s · %s' % (booking['participant']['first_name'][:35],
                         LABELS.get(booking['status'], 'История')), 'open:%s|%s' % (booking['id'], token))])
        nav = []
        if page:
            nav.append(cls.button('Назад', 'list:%s:%s:%s:%s' % (direction, history, page - 1, offer)))
        if data.get('has_next'):
            nav.append(cls.button('Далее', 'list:%s:%s:%s:%s' % (direction, history, page + 1, offer)))
        if nav:
            rows.append(nav)
        if offer != '-':
            title = 'Заявки офера «%s»' % data['offer_title']
            rows.append([UniversalOffer.button('К оферу', 'open:' + params['offer_sid'])])
        else:
            title = {'i': 'Заявки мне', 'o': 'Мои заявки', 'r': 'Платежи клиентов'}[direction]
            rows.append([cls.button('Мои заявки', 'list:o:a:0:-'), cls.button('Заявки мне', 'list:i:a:0:-'),
                         cls.button('Платежи клиентов', 'list:r:a:0:-')])
        text = '%s · %s · страница %s · всего %s' % (
            title, 'Активные' if history == 'a' else 'История', page + 1, data['total'])
        if not data['bookings']:
            text += '\nЗаявок пока нет.'
        await message.reply(html.quote(text), parse_mode='HTML', reply_markup=cls.markup(rows))


    @classmethod
    async def evidence(cls, chat_id, booking, proof, role='requester', owner=None, origin=None, viewer=None):
        if owner is not None:
            role = 'owner' if owner else 'requester'
        caption = cls.card_caption(booking)
        send = me.bot.send_photo if proof['file_type'] == 'photo' else me.bot.send_document
        return await send(chat_id=chat_id, **{proof['file_type']: proof['file_id']}, caption=caption,
                          parse_mode='HTML', reply_markup=cls.markup(cls.card_rows(
                              dict(booking, role=role), origin, proof.get('id'), viewer=viewer)))

    @classmethod
    async def notify(cls, profile, booking, origin=None):
        ok = True
        events = cls.current_events(booking)
        if not events:
            return False
        for event in events:
            payee = booking.get('recipient') or booking['owner']
            if event['kind'] == 'created':
                target_profiles = [('owner', booking['owner'])]
            elif event['kind'] in ('approve', 'decline'):
                target_profiles = [('requester', booking['requester'])]
            elif event['kind'] == 'proof':
                target_profiles = [('owner' if str(payee['uuid']) == str(booking['owner']['uuid']) else 'recipient', payee)]
            elif event['kind'] in ('confirm', 'cancel'):
                target_profiles = [('requester', booking['requester']), ('owner', booking['owner']),
                                   ('recipient', payee)]
            else:
                target_profiles = [('requester', booking['requester'])]
            unique = {}
            for role, target in target_profiles:
                unique.setdefault(str(target.get('uuid')), (role, target))
            delivered = set(event['payload'].get('delivered', {}))
            attempted = set()
            for role, recipient in unique.values():
                target_origin = origin if str(recipient['uuid']) == str(profile['uuid']) else None
                accounts = {str(account['tg_uid']) for account in recipient.get('tg_data', []) if account.get('tg_uid')}
                targets = accounts - delivered
                if not accounts:
                    ok = False
                for chat_id in targets - attempted:
                    attempted.add(chat_id)
                    try:
                        if event['kind'] == 'created':
                            sent = await me.bot.send_message(
                                chat_id=int(chat_id), text=('Новая заявка на «' + html.quote(booking['title']) + '».\n'
                                    + 'Клиент: ' + html.quote(booking['requester'].get('first_name') or 'Профиль') + '\n'
                                    + 'Аванс: ' + html.quote(booking['amount_suggested']) + ' ₽\n'
                                    + 'Получатель: ' + html.quote(payee.get('first_name') or 'Профиль')),
                                parse_mode='HTML', reply_markup=cls.markup(cls.card_rows(
                                    dict(booking, role='owner'), viewer=booking['owner'])))
                        elif event['kind'] == 'approve':
                            text = 'Исполнитель разрешил бронирование. Откройте заявку, чтобы получить реквизиты и отправить скрин.'
                            sent = await me.bot.send_message(
                                chat_id=int(chat_id), text=text, parse_mode='HTML',
                                reply_markup=cls.markup([[cls.button('Перейти к оплате', 'open:' + str(booking['id']))],
                                                         [UniversalOffer.button('К оферу', 'open:' + booking['offer_sid'])]]))
                        elif event['kind'] == 'proof':
                            sent = await cls.evidence(int(chat_id), booking, dict(id=event['id'], **event['media']), role=role, viewer=recipient)
                        elif event['kind'] == 'confirm' and booking['status'] == 'confirmed':
                            markup = cls.markup(cls.card_rows(dict(booking, role=role), origin=target_origin, viewer=recipient))
                            sent = None
                            if booking.get('proof'):
                                try:
                                    sent = await cls.evidence(int(chat_id), booking, booking['proof'],
                                                               role=role, origin=target_origin, viewer=recipient)
                                except Exception:
                                    pass
                            if sent is None:
                                sent = await me.bot.send_message(
                                    chat_id=int(chat_id), text=cls.card_caption(booking), parse_mode='HTML',
                                    reply_markup=markup)
                        elif event['kind'] == 'complete' and booking['status'] == 'completed':
                            relation_ok, attitude = await UniversalOffer.trust_state(booking['requester'], booking['owner'])
                            rows = [[cls.button('Связаться', 'contact:' + str(booking['id'])),
                                     cls.button('Смотреть бронь', 'open:' + str(booking['id']))],
                                    [UniversalOffer.button('К оферу', 'open:' + booking['offer_sid'])]]
                            if relation_ok:
                                label = ('Вы доверяете исполнителю' if attitude == Attitude.TRUST else
                                         'Изменить отношение' if attitude == Attitude.MISTRUST else 'Доверяю исполнителю')
                                rows.append([UniversalOffer.button(
                                    label,
                                    'trust:' + booking['offer_sid'])])
                            rows.append([UniversalOffer.button(
                                'Поделиться скидкой' if booking.get('friend_terms') else 'Поделиться',
                                'share:' + booking['offer_sid'])])
                            sent = await me.bot.send_message(
                                chat_id=int(chat_id), text=cls.card_caption(booking) + '\n\nДоверие и рекомендация — по желанию.', parse_mode='HTML',
                                reply_markup=cls.markup(rows))
                        elif event['kind'] == 'decline':
                            sent = await me.bot.send_message(
                                chat_id=int(chat_id), text='Исполнитель отклонил заявку на «' + html.quote(booking['title']) + '».',
                                parse_mode='HTML', reply_markup=cls.markup(
                                    [[UniversalOffer.button('К оферу', 'open:' + booking['offer_sid'])]]))
                        else:
                            sent = await me.bot.send_message(
                                chat_id=int(chat_id), text=cls.card_caption(booking), parse_mode='HTML',
                                reply_markup=cls.markup(cls.card_rows(dict(booking, role=role),
                                                                        origin=target_origin, viewer=recipient)))
                        status, _ = await cls.request(recipient, 'put', booking_id=booking['id'], action='delivered',
                                                      event_id=event['id'], chat_id=int(chat_id), message_id=sent.message_id)
                        if status != 200:
                            ok = False
                        else:
                            event['payload'].setdefault('delivered', {})[chat_id] = sent.message_id
                    except Exception:
                        # Saved state survives one participant's send or acknowledgement failure.
                        ok = False
        return ok


@router.callback_query(F.data.startswith('sb:'), F.message.chat.type.in_((ChatType.PRIVATE,)))
async def booking_callback(callback, state):
    await callback.answer()
    profile = await UniversalOffer.actor(callback.message, callback.from_user)
    if not profile:
        return
    raw, _, origin = callback.data.partition('|')
    if raw.startswith('sb:list:'):
        await state.clear()
        await ServiceBooking.listing(callback.message, profile, raw[len('sb:list:'):])
        return
    parts = raw.split(':')
    if len(parts) not in (3, 4):
        return
    action, identity = parts[1:3]
    if ((action == 'new' and len(parts) != 3)
            or (action == 'newp' and (len(parts) != 4 or len(parts[3]) != 10
                                     or not parts[3].isascii() or not parts[3].isalnum()))):
        await callback.message.reply('Некорректная заявка.')
        return
    recipient_sid = parts[3] if action == 'newp' and len(parts) == 4 else None
    await state.clear()
    if action in ('new', 'newp'):
        try:
            identity = UniversalOffer.parse_payload(identity)
        except ValueError:
            await callback.message.reply('Эта кнопка устарела. Откройте офер заново.')
            return
        status, data = await ServiceBooking.request(profile, 'post', offer_sid=identity,
                                                    **({'recipient_sid': recipient_sid} if recipient_sid else {}))
    else:
        status, data = await ServiceBooking.request(profile, booking_id=identity)
    if status != 200:
        await UniversalOffer.error(callback.message, data)
        return
    booking = data['booking']
    if action in ('new', 'newp'):
        if not await ServiceBooking.notify(profile, booking):
            await callback.message.reply('Заявка сохранена, но уведомление исполнителю пока не доставлено.')
    if action in ('approve', 'decline'):
        status, data = await ServiceBooking.request(profile, 'put', booking_id=identity, action=action)
        if status != 200:
            await UniversalOffer.error(callback.message, data)
            return
        booking = data['booking']
        if not await ServiceBooking.notify(profile, booking):
            await callback.message.reply('Решение сохранено, но уведомление клиенту пока не доставлено.')
        await ServiceBooking.show(callback.message, profile, booking, origin=origin)
        return
    if action in ('contact', 'contact_payee'):
        from common import KeyboardType
        from handler_callbacks import cbq_send_message
        person = booking['requester'] if booking['role'] in ('owner', 'recipient') else booking['owner']
        if action == 'contact_payee':
            person = booking.get('recipient') or booking['owner']
        data = Misc.CALLBACK_DATA_UUID_TEMPLATE % dict(
            keyboard_type=KeyboardType.SEND_MESSAGE, sep=KeyboardType.SEP, uuid=person['uuid'])
        await state.clear()
        await cbq_send_message(callback.model_copy(update={'data': data}), state)
        return
    if action in ('cancel', 'cancel_yes') and booking['role'] == 'recipient':
        await ServiceBooking.show(callback.message, profile, booking, origin=origin)
        return
    approved = any(e['kind'] == 'approve' for e in booking.get('notifications', []))
    draft = booking['role'] == 'requester' and booking['status'] == 'awaiting_payment' and not booking.get('proof')
    if draft and action in ('new', 'newp', 'open', 'proof', 'back', 'retry'):
        await ServiceBooking.select(callback.message, state, profile, booking)
        await ServiceBooking.payment(callback.message, booking)
        return
    if draft and not approved and action in ('cancel', 'cancel_yes'):
        await ServiceBooking.select(callback.message, state, profile, booking)
        await ServiceBooking.payment(callback.message, booking)
        return
    if action == 'proof' and booking['role'] == 'requester' and booking['status'] in ('awaiting_payment', 'payment_proof_submitted'):
        await ServiceBooking.select(callback.message, state, profile, booking)
        await callback.message.reply('Пришлите новый скрин для «' + html.quote(booking['title']) + '».',
            parse_mode='HTML', reply_markup=ServiceBooking.markup([
                [ServiceBooking.trust_button(booking, booking.get('requester'))],
                [ServiceBooking.button('Назад к заявке', 'back:' + identity + ('|' + origin if origin else ''))]]))
        return
    if action == 'cancel':
        object_name = 'бронь' if booking['status'] == 'confirmed' else 'заявку'
        text = f'Отменить {object_name}? {ServiceBooking.cancel_text(booking)}'
        rows = [ServiceBooking.button('Да, отменить', 'cancel_yes:' + identity + ('|' + origin if origin else '')),
                ServiceBooking.button('Назад', 'back:' + identity + ('|' + origin if origin else ''))]
        if booking['role'] in ('owner', 'requester'):
            rows.append(ServiceBooking.button('Связаться', 'contact:' + identity + ('|' + origin if origin else '')))
        payee = booking.get('recipient') or booking['owner']
        if booking['role'] in ('owner', 'requester') and str(payee['uuid']) != str(booking['owner']['uuid']) and booking['role'] != 'recipient':
            rows.append(ServiceBooking.button('Связаться с получателем', 'contact_payee:' + identity + ('|' + origin if origin else '')))
        await callback.message.reply(text, reply_markup=ServiceBooking.markup([rows]))
        return
    if action == 'complete':
        if booking['role'] != 'owner' or booking['status'] != 'confirmed':
            await ServiceBooking.show(callback.message, profile, booking, origin=origin)
            return
        await callback.message.reply(
            'Завершить бронь для «' + html.quote(booking['requester'].get('first_name') or 'Профиль') + '»?',
            parse_mode='HTML', reply_markup=ServiceBooking.markup([[
                ServiceBooking.button('Да, услуга оказана', 'complete_yes:' + identity + ('|' + origin if origin else '')),
                ServiceBooking.button('Назад', 'back:' + identity + ('|' + origin if origin else ''))]]))
        return
    if action == 'complete_yes':
        status, data = await ServiceBooking.request(profile, 'put', booking_id=identity, action='complete')
        if status != 200:
            await UniversalOffer.error(callback.message, data)
            if status == 409 and data.get('booking'):
                await ServiceBooking.show(callback.message, profile, data['booking'], origin=origin)
            return
        booking = data['booking']
        if not await ServiceBooking.notify(profile, booking):
            await callback.message.reply('Завершение сохранено, но уведомление клиенту не подтверждено.')
        await ServiceBooking.show(callback.message, profile, booking, origin=origin)
        return
    if action == 'cancel_yes':
        status, data = await ServiceBooking.request(profile, 'put', booking_id=identity, action='cancel')
        if status != 200:
            await UniversalOffer.error(callback.message, data)
            return
        booking = data['booking']
        if not await ServiceBooking.notify(profile, booking, origin=origin):
            await callback.message.reply('Отмена сохранена, но уведомление пока не доставлено.')
    if action == 'confirm' and len(parts) == 4:
        status, data = await ServiceBooking.request(profile, 'put', booking_id=identity, action='confirm', proof_id=parts[3])
        if status != 200:
            await UniversalOffer.error(callback.message, data)
            if status == 409:
                await ServiceBooking.show(callback.message, profile, data['booking'], origin=origin)
            return
        booking = data['booking']
        if not await ServiceBooking.notify(profile, booking, origin=origin):
            await callback.message.reply('Бронь сохранена. Не удалось подтвердить доставку участникам.')
    if action in ('new', 'newp', 'open', 'proof', 'retry', 'back'):
        await ServiceBooking.show(callback.message, profile, booking, origin=origin)


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMBooking.proof))
async def booking_proof(message, state):
    if message.text and message.text.startswith('/'):
        # Let command handlers clear their own input context.
        from aiogram.dispatcher.event.bases import SkipHandler
        raise SkipHandler()
    profile = await UniversalOffer.actor(message, message.from_user)
    context = await state.get_data()
    if not profile or context.get('booking_actor') != str(profile['uuid']) or not context.get('booking_id'):
        await message.reply('Нажмите «Бронировать» в нужном офере или «Заменить скрин» в отправленной заявке.')
        return
    media = message.photo[-1] if message.photo else message.document
    if not media:
        await message.reply('Пришлите скрин фотографией или файлом.')
        return
    status, data = await ServiceBooking.request(profile, 'put', action='proof', booking_id=context['booking_id'],
        media=dict(chat_id=message.chat.id, message_id=message.message_id,
                   file_type='photo' if message.photo else 'document', file_id=media.file_id))
    if status != 200:
        await UniversalOffer.error(message, data)
        return
    await state.clear()
    delivered = await ServiceBooking.notify(profile, data['booking'])
    await ServiceBooking.proof_result(message, data['booking'], delivered)


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(None), F.content_type.in_(('photo', 'document')))
async def unselected_proof(message):
    if message.forward_origin is not None:
        from aiogram.dispatcher.event.bases import SkipHandler
        raise SkipHandler()
    await message.reply('Нажмите «Бронировать» в нужном офере или «Заменить скрин» в отправленной заявке.')
