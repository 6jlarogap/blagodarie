"""Persisted service offers; surveys and rentals retain their own handlers."""
import asyncio
from copy import copy
import re
from decimal import Decimal, InvalidOperation
from secrets import token_hex
from urllib.parse import urlencode

from aiogram import Router, F, html
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, InputMediaVideo

from common import Misc, TgDesc, Attitude, OperationType
import me
import settings

router = Router()
# ponytail: serialize wizard updates in this polling process; use distributed
# event isolation before running multiple bot consumers against the same drafts.
input_lock = asyncio.Lock()


class FSMService(StatesGroup):
    ask = State()


class UniversalOffer:
    FIELDS = ('title', 'description_text', 'advance_amount', 'bank', 'media', 'place', 'friend_terms')
    PROMPTS = {
        'title': 'Название услуги (до 255 символов)',
        'description_text': 'Описание услуги',
        'advance_amount': 'Аванс за 1 человека, ₽',
        'bank': 'Напишите Ваши реквизиты для входящих переводов. Для СБП укажите телефон, банк и имя получателя.',
        'media': 'Прикрепите 1–10 фото или видео, затем нажмите «Готово».',
        'place': 'Место оказания услуги: адрес текстом или геопозиция.\n\n' + Misc.LOCATION_INPUT_INSTRUCTION,
        'friend_terms': 'Условия скидки другу на итоговую цену услуги (аванс фиксирован) или «Пропустить»',
    }
    STATUS = {'draft': 'Черновик', 'active': 'Активен', 'paused': 'Пауза', 'archived': 'Архив'}

    @staticmethod
    def link(offer_sid):
        if not re.fullmatch(r'[A-Za-z0-9]{10}', str(offer_sid)):
            raise ValueError('Invalid service offer SID')
        return Misc.get_start_deeplink('svc-' + offer_sid, https=True)

    @staticmethod
    def enrollment_link(offer_sid):
        if not re.fullmatch(r'[A-Za-z0-9]{10}', str(offer_sid)):
            raise ValueError('Invalid service offer SID')
        return Misc.get_start_deeplink('svce-' + offer_sid, https=True)

    @staticmethod
    def personal_link(offer_sid, sid):
        if not re.fullmatch(r'[A-Za-z0-9]{10}', str(offer_sid)) or not re.fullmatch(r'[A-Za-z0-9]{10}', sid):
            raise ValueError('Invalid referrer')
        return Misc.get_start_deeplink('svcp-' + offer_sid + '-' + sid, https=True)

    @staticmethod
    def parse_payload(payload):
        if re.fullmatch(r'[A-Za-z0-9]{10}', payload):
            return payload
        raise ValueError('Invalid service offer SID')

    @staticmethod
    def parse_link(payload):
        return UniversalOffer.parse_payload(payload)

    @staticmethod
    def parse_enrollment_link(payload):
        return UniversalOffer.parse_payload(payload)

    @staticmethod
    def parse_personal_link(payload):
        if len(payload) != 21 or payload[10] != '-' or not re.fullmatch(r'[A-Za-z0-9]{10}', payload[:10]) or not re.fullmatch(r'[A-Za-z0-9]{10}', payload[11:]):
            raise ValueError('Invalid personal offer payload')
        return payload[:10], payload[11:]

    @staticmethod
    def share_caption(offer, link, heading=None, link_label='Ссылка', support_user=None):
        author = offer['owner']
        profile_link = html.quote(Misc.get_start_deeplink(str(author['uuid']), https=True))
        support_link = (html.quote(Misc.get_start_deeplink(str(support_user['uuid']), https=True))
                        if support_user and support_user.get('uuid')
                        and str(support_user['uuid']) != str(author.get('uuid')) else '')
        parts = [offer.get('title') or 'Новый офер', author.get('first_name') or 'Исполнитель',
                 offer.get('friend_terms') or '',
                 (support_user or {}).get('first_name') or 'Профиль']

        def render():
            title, name, terms, support_name = map(html.quote, parts)
            return ((heading + '\n\n' if heading else '') + title + '\nИсполнитель: <a href="' + profile_link + '">' + name + '</a>'
                    + ('\n' + terms if terms else '')
                    + '\n\n' + html.quote(link_label) + ': ' + html.quote(link)
                    + ('\nАванс при бронировании получит <a href="' + support_link + '">' + support_name + '</a>' if support_link else ''))

        for index in (2, 3, 0, 1):
            if len(render().encode('utf-16-le')) // 2 <= 1024:
                break
            original = parts[index]
            if not original:
                continue
            low, high = 0, min(len(original), 1024)
            while low < high:
                middle = (low + high + 1) // 2
                parts[index] = original[:middle] + '…'
                if len(render().encode('utf-16-le')) // 2 <= 1024:
                    low = middle
                else:
                    high = middle - 1
            parts[index] = original[:low] + '…'
        return render()

    @staticmethod
    def button(text, action):
        return InlineKeyboardButton(text=text, callback_data='svc:' + action)

    @staticmethod
    def markup(rows):
        return InlineKeyboardMarkup(inline_keyboard=rows)

    @classmethod
    def media_controls(cls, uid, token):
        return cls.markup([[cls.button(label, '%s:%s:%s' % (action, token, uid))
                            for label, action in [('Готово', 'done'), ('Отмена', 'cancel')]]])

    @staticmethod
    async def request(profile, method='get', **values):
        values.update(tg_token=settings.TOKEN, kind='service', user_uuid=profile['uuid'])
        return await Misc.api_request(path='/api/rental/offer', method=method,
                                      **{('params' if method == 'get' else 'json'): values})

    @staticmethod
    async def error(message, response):
        await message.reply((response.get('message') if isinstance(response, dict) else None) or 'Не удалось получить или сохранить офер. Попробуйте ещё раз.', parse_mode=None)

    @classmethod
    async def actor(cls, message, user):
        status, profile = await Misc.post_tg_user(user)
        if status != 200:
            await cls.error(message, profile)
            return None
        return profile

    @classmethod
    async def start(cls, message, state):
        profile = await cls.actor(message, message.from_user)
        if not profile:
            return
        status, response = await cls.request(profile, 'post')
        if status != 200:
            await cls.error(message, response)
            return
        await cls.prompt(message, state, response['offer'])

    @classmethod
    async def prompt(cls, message, state, offer, field=None, editing=False):
        field = field or offer.get('draft_step', 'title')
        if field == 'contact_text':
            field = 'friend_terms'
        await state.clear()
        if field == 'preview':
            await cls.show(message, offer['owner'], offer)
            return
        await state.set_state(FSMService.ask)
        await state.update_data(service_sid=offer['offer_sid'], field=field, editing=editing, pending={})
        rows = []
        text = cls.PROMPTS[field]
        if editing and field not in ('bank', 'media'):
            text += '\n\nОтправьте новое значение — оно сохранится сразу. «Отмена» вернёт к карточке без изменений.'
        if field == 'bank':
            details = await Misc.get_bank_details(offer['owner']['uuid'])
            await state.update_data(uuid=offer['owner']['uuid'], bank_input=not bool(details))
            if details:
                bank_text = text + '\n\n' + html.quote(details)
                if len(bank_text.encode('utf-16-le')) // 2 <= 4096:
                    text = bank_text
                else:
                    for start in range(0, len(details), 600):
                        await message.answer(html.quote(details[start:start + 600]), parse_mode='HTML')
                rows.append([cls.button('Оставить', 'bankkeep:' + offer['offer_sid']),
                             cls.button('Изменить', 'bankchange:' + offer['offer_sid'])])
        if field == 'friend_terms':
            rows.append([cls.button('Пропустить', 'skip:' + offer['offer_sid'])])
        if field == 'media':
            token = token_hex(4)
            await state.update_data(media_token=token)
            await message.reply(text, reply_markup=cls.media_controls(offer['offer_sid'], token))
            return
        rows.append([cls.button('Отмена', 'open:' + offer['offer_sid'])])
        await message.reply(text, reply_markup=cls.markup(rows), parse_mode='HTML' if field == 'bank' else None)

    @classmethod
    def card_text(cls, offer):
        place = offer.get('address') or ', '.join(str(offer.get(k, '')) for k in ('latitude', 'longitude'))
        parts = [offer.get('title') or 'Новый офер',
            cls.STATUS.get(offer.get('status'), ''), offer.get('description_text'),
            'Аванс за 1 человека: %s ₽' % (offer.get('advance_amount') or 'не указан'),
            'Место: ' + place]
        if offer.get('contact_text'):
            parts.append('Контакт: ' + offer['contact_text'])
        if offer.get('friend_terms'):
            parts.append(offer['friend_terms'])
        return '\n\n'.join(filter(None, parts))

    @classmethod
    async def trust_state(cls, profile, owner):
        relations = getattr(Misc, 'call_response_relations', None)
        if not relations:
            return False, None
        try:
            status, response = await relations(profile, owner)
            relation = response.get('from_to') if isinstance(response, dict) else None
            if status != 200 or not isinstance(relation, dict) or 'attitude' not in relation:
                return False, None
            return True, relation['attitude']
        except Exception:
            return False, None

    @classmethod
    async def show(cls, message, profile, offer, recipient_sid=None):
        uid = offer['offer_sid']
        owner = str(offer['owner']['uuid']) == str(profile['uuid'])
        rows = []
        booking_disclosure = False
        participant_eligible = owner
        status_note = ''
        if offer['status'] == 'active' and not owner:
            rows.append([cls.button('Связаться', 'contact:' + uid)])
            booking = None
            history_booking = None
            try:
                params = dict(tg_token=settings.TOKEN, user_uuid=profile['uuid'], direction='outgoing',
                              history='active', page=0, offer_sid=uid)
                status, data = await Misc.api_request(path='/api/service/booking', method='get', params=params)
                if status == 200 and data.get('bookings'):
                    booking = data['bookings'][0]
                elif status == 200:
                    params['history'] = 'history'
                    status, data = await Misc.api_request(path='/api/service/booking', method='get', params=params)
                    if status != 200:
                        raise RuntimeError()
                    history_booking = (data.get('bookings') or [None])[0]
                else:
                    raise RuntimeError()
                participant_eligible = bool(booking and booking.get('status') == 'confirmed')
            except Exception:
                status_note = 'Не удалось получить статус заявки.'
                rows.append([InlineKeyboardButton(text='Мои заявки', callback_data='sb:list:o:a:0:-')])
            if not status_note:
                if booking and booking['status'] in ('awaiting_approval', 'awaiting_payment', 'payment_proof_submitted'):
                    label = 'Смотреть заявку'
                    callback = 'sb:open:' + str(booking['id'])
                elif booking and booking['status'] == 'confirmed':
                    label = 'Смотреть бронь'
                    callback = 'sb:open:' + str(booking['id'])
                else:
                    if history_booking:
                        history_label = 'Смотреть бронь' if history_booking['status'] == 'completed' else 'Смотреть заявку'
                        rows.append([InlineKeyboardButton(text=history_label,
                            callback_data='sb:open:' + str(history_booking['id'])),
                            InlineKeyboardButton(text='Бронировать снова',
                                callback_data=('sb:newp:' + uid + ':' + recipient_sid if recipient_sid else
                                               'sb:new:' + uid))])
                        booking_disclosure = True
                        label = callback = None
                    else:
                        if recipient_sid:
                            label, callback = 'Бронировать', 'sb:newp:' + uid + ':' + recipient_sid
                        else:
                            label, callback = 'Бронировать', 'sb:new:' + uid
                        booking_disclosure = True
                if label:
                    rows[-1].append(InlineKeyboardButton(text=label, callback_data=callback))
        elif not owner and offer['status'] in ('paused', 'archived'):
            try:
                status, data = await Misc.api_request(path='/api/service/booking', method='get', params=dict(
                    tg_token=settings.TOKEN, user_uuid=profile['uuid'], direction='outgoing',
                    history='active', page=0, offer_sid=uid))
                participant_eligible = status == 200 and any(
                    booking.get('status') == 'confirmed' for booking in data.get('bookings', []))
            except Exception:
                participant_eligible = False
        if offer['status'] != 'draft' and not owner:
            relation_ok, attitude = await cls.trust_state(profile, offer['owner'])
            label = 'Вы доверяете исполнителю' if relation_ok and attitude == Attitude.TRUST else 'Поставить доверие'
            rows.insert(0, [cls.button(label, 'trust:' + uid)])
            if offer['status'] == 'active':
                rows.insert(1, [cls.button('Для друзей', 'share:' + uid)])
                if offer.get('viewer_referrer_sid'):
                    rows.insert(2, [cls.button('Для рефералов', 'referral:' + uid)])
            rows.append([Misc.make_launch_button(
                text='Доверия исполнителя',
                redirect_path=settings.GRAPH_HOST + '/?' + urlencode({
                    'user_trusts': offer['owner']['uuid'], 'viewer_uuid': profile['uuid']}),
                keep_user_data='on')])
            if not relation_ok:
                status_note = status_note or 'Не удалось получить отношение к исполнителю.'
        elif offer['status'] == 'active':
            rows.insert(0, [cls.button('Для друзей', 'share:' + uid)])
            if owner:
                rows.insert(1, [cls.button('Для рефералов', 'referral:' + uid)])
            elif offer.get('viewer_referrer_sid'):
                rows.insert(1, [cls.button('Для рефералов', 'referral:' + uid)])
        if owner:
            if offer['status'] == 'draft':
                rows.append([cls.button('Опубликовать', 'active:' + uid)] if offer.get('draft_step') == 'preview'
                            else [cls.button('Продолжить заполнение', 'resume:' + uid)])
            else:
                action = 'paused' if offer['status'] == 'active' else 'active'
                rows.append([cls.button('Пауза' if action == 'paused' else 'Возобновить', action + ':' + uid)])
                if offer['status'] != 'archived':
                    rows[-1].append(cls.button('В архив', 'archived:' + uid))
            rows.append([cls.button('Редактировать', 'edit:' + uid)])
            if offer['status'] != 'draft':
                rows.append([InlineKeyboardButton(text='Заявки этого офера',
                    callback_data='sb:list:i:a:0:' + uid)])
        if offer['status'] == 'active' or participant_eligible:
            participant_map = bool(participant_eligible)
            map_query = {'service': 'on'}
            if participant_map:
                map_query['participants'] = 'on'
            map_query['offer_sid'] = uid
            rows.append([Misc.make_launch_button(
                text='Карта участников' if participant_map else 'Карта',
                redirect_path=settings.FRONTEND_HOST.rstrip('/') + '/offer/?' + urlencode(map_query),
                keep_user_data='on')])
        markup = cls.markup(rows)
        link = cls.link(offer['offer_sid'])
        author = offer['owner']
        profile_link = Misc.get_start_deeplink(str(author['uuid']), https=True)
        footer = '<a href="%s">%s</a> · <a href="%s">Открыть офер</a>' % (
            html.quote(profile_link), html.quote(author.get('first_name') or 'Исполнитель'), html.quote(link))
        raw = (status_note + '\n\n' if status_note else '') + cls.card_text(offer)
        if booking_disclosure:
            raw += '\n\nПосле подтверждения исполнителем получения аванса ваш профиль будет виден исполнителю и другим подтверждённым участникам офера.'
        text = html.quote(raw) + '\n\n' + footer
        media = offer.get('desc') or []
        caption_fits = len(text.encode('utf-16-le')) // 2 <= 1024
        if media:
            try:
                if len(media) == 1:
                    item = media[0]
                    send = me.bot.send_photo if item['file_type'] == 'photo' else me.bot.send_video
                    await send(chat_id=message.chat.id, **{item['file_type']: item['file_id']},
                               caption=text if caption_fits else None, parse_mode='HTML',
                               reply_markup=markup if caption_fits else None)
                    if caption_fits:
                        return
                else:
                    album = [(InputMediaPhoto if item['file_type'] == 'photo' else InputMediaVideo)(
                        media=item['file_id']) for item in media]
                    await me.bot.send_media_group(chat_id=message.chat.id, media=album)
            except TelegramBadRequest:
                await message.answer('Telegram не отдаёт сохранённое медиа. ' + (
                    'Замените его через «Редактировать → Медиа».' if owner else 'Попросите исполнителя прикрепить медиа повторно.'))
        # Escape whole characters; keep tags/entities and emoji intact.
        pieces = [(html.quote(char), len(html.quote(char).encode('utf-16-le')) // 2) for char in raw]
        footer = '\n\n' + footer
        remaining = sum(size for _, size in pieces) + len(footer.encode('utf-16-le')) // 2
        chunk, size = [], 0
        for piece, width in pieces:
            if size + width > 4096 or (size and remaining <= 4096 and size + remaining > 4096):
                await message.answer(''.join(chunk), parse_mode='HTML')
                chunk, size = [], 0
            chunk.append(piece)
            size += width
            remaining -= width
        await message.answer(''.join(chunk) + footer, parse_mode='HTML', reply_markup=markup)

    @classmethod
    async def open(cls, message, state, profile, offer_sid, recipient_sid=None):
        await state.clear()
        status, response = await cls.request(profile, offer_sid=offer_sid)
        if status != 200:
            await cls.error(message, response)
            return
        offer = response['offer']
        uid = offer['offer_sid']
        if recipient_sid:
            status, response = await Misc.api_request(path='/api/service/booking', method='get', params=dict(
                tg_token=settings.TOKEN, user_uuid=profile['uuid'], action='recipient',
                offer_sid=uid, recipient_sid=recipient_sid))
            if status != 200:
                await cls.error(message, response)
                return
        await cls.show(message, profile, offer, recipient_sid=recipient_sid)

    @staticmethod
    async def booking_request(profile, method='post', **values):
        values.update(tg_token=settings.TOKEN, user_uuid=profile['uuid'])
        return await Misc.api_request(path='/api/service/booking', method=method,
                                      **{('params' if method == 'get' else 'json'): values})

    @classmethod
    async def enrollment_prompt(cls, message, state, profile, offer):
        details = await Misc.get_bank_details(profile['uuid'])
        await state.clear()
        await state.set_state(FSMService.ask)
        await state.update_data(service_sid=offer['offer_sid'], field='enroll_bank', enrollment=True,
                                editing=False, pending={}, uuid=profile['uuid'], bank_input=not bool(details))
        if details:
            controls = cls.markup([[cls.button('Оставить', 'enrollkeep:' + offer['offer_sid']),
                                    cls.button('Изменить', 'enrollchange:' + offer['offer_sid'])],
                                   [cls.button('Отмена', 'enrollcancel:' + offer['offer_sid'])]])
            text = 'Ваши реквизиты для переводов:\n\n' + html.quote(details)
            if len(text.encode('utf-16-le')) // 2 <= 4096:
                await message.reply(text, parse_mode='HTML', reply_markup=controls)
            else:
                await message.reply('Ваши реквизиты для переводов:', parse_mode='HTML')
                for start in range(0, len(details), 600):
                    await message.answer(html.quote(details[start:start + 600]), parse_mode='HTML')
                await message.reply('Использовать эти реквизиты?', reply_markup=controls)
        else:
            await message.reply(cls.PROMPTS['bank'], reply_markup=cls.markup(
                [[cls.button('Отмена', 'enrollcancel:' + offer['offer_sid'])]]))

    @classmethod
    async def enroll(cls, message, state, profile, offer_sid):
        status, response = await cls.request(profile, offer_sid=offer_sid)
        if status != 200:
            await cls.error(message, response)
            return
        offer = response['offer']
        if offer.get('status') != 'active':
            await message.reply('Офер сейчас недоступен для регистрации.')
            return
        if str(offer['owner']['uuid']) == str(profile['uuid']):
            await message.reply('Обычная ссылка клиента:\n' + cls.link(offer_sid),
                                reply_markup=cls.markup([[cls.button('К оферу', 'open:' + offer['offer_sid'])]]))
            await cls.show(message, profile, offer)
            return
        await cls.enrollment_prompt(message, state, profile, offer)

    @classmethod
    async def enrollment_complete(cls, message, state, profile, uid):
        status, response = await cls.booking_request(profile, 'post', action='enroll', offer_sid=uid)
        if status != 200:
            await cls.error(message, response)
            return
        await state.clear()
        sid = response.get('referrer_sid')
        offer_sid = response.get('offer_sid')
        if sid and re.fullmatch(r'[A-Za-z0-9]{10}', sid) and offer_sid and re.fullmatch(r'[A-Za-z0-9]{10}', offer_sid):
            status, offer_response = await cls.request(profile, offer_sid=offer_sid)
            if status != 200 or not offer_response.get('offer'):
                await cls.error(message, offer_response)
                return
            if not offer_response['offer'].get('owner', {}).get('uuid') or not profile.get('uuid'):
                await message.reply('Не удалось определить получателя бронирования. Откройте офер заново.')
                return
            link = cls.personal_link(offer_sid, sid)
            text = cls.share_caption(offer_response['offer'], link,
                                     link_label='Личная ссылка для приглашения клиента',
                                     support_user=profile)
            try:
                qr = await Misc.get_qrcode(dict(username='personal-' + offer_sid), link)
                await me.bot.send_photo(chat_id=message.chat.id,
                    photo=BufferedInputFile(qr.getvalue(), filename=qr.name), caption=text, parse_mode='HTML',
                    reply_markup=cls.markup([[cls.button('К оферу', 'open:' + offer_sid)]]))
            except Exception:
                await message.reply(text, parse_mode='HTML',
                                    reply_markup=cls.markup([[cls.button('К оферу', 'open:' + offer_sid)]]))
        else:
            await message.reply('Реквизиты сохранены, но сервер не вернул корректный идентификатор личной ссылки.',
                                reply_markup=cls.markup([[cls.button('К оферу', 'open:' + uid)]]))

    @classmethod
    async def listing(cls, message, profile, kind='service', status_filter='all', page=0):
        if kind not in ('service', 'rental', 'survey') or status_filter not in ('all', *cls.STATUS) or page < 0:
            return
        params = dict(tg_token=settings.TOKEN, number=5, offset=page * 5)
        if kind == 'survey':
            params['uuid'] = profile['uuid']
            path = '/api/offer/list'
        else:
            params.update(owner_uuid=profile['uuid'], kind=kind)
            if status_filter != 'all':
                params['status'] = status_filter
            path = '/api/rental/offer'
        status, response = await Misc.api_request(path=path, method='get', params=params)
        if status != 200:
            await cls.error(message, response)
            return
        rows = [[cls.button(label, 'list:%s:all:0' % value) for label, value in
                 [('Услуги', 'service'), ('Прокат', 'rental'), ('Опросы', 'survey')]]]
        if kind != 'survey':
            rows.append([cls.button(label, 'list:%s:%s:0' % (kind, value)) for value, label in [('all', 'Все'), *cls.STATUS.items()]])
        pending = {}
        if kind == 'service':
            booking_status, booking_data = await Misc.api_request(
                path='/api/service/booking', method='get',
                params=dict(tg_token=settings.TOKEN, user_uuid=profile['uuid'], direction='incoming'))
            if booking_status == 200:
                pending = booking_data.get('pending_counts', {})
        for item in response.get('offers', []):
            offer = item['offer'] if kind == 'survey' else item
            title = (offer.get('title') or offer.get('question') or 'Новый офер')[:70]
            if kind == 'service':
                if pending.get(offer['offer_sid']):
                    title += ' · ждут подтверждения: %s' % pending[offer['offer_sid']]
                rows.append([cls.button(title, 'open:' + offer['offer_sid'])])
            else:
                prefix = 'rent-' if kind == 'rental' else 'offer-'
                rows.append([InlineKeyboardButton(text=title, url=Misc.get_start_deeplink(prefix + str(offer['uuid']), https=True))])
        nav = []
        if page:
            nav.append(cls.button('← Назад', 'list:%s:%s:%s' % (kind, status_filter, page - 1)))
        if response.get('has_next'):
            nav.append(cls.button('Вперёд →', 'list:%s:%s:%s' % (kind, status_filter, page + 1)))
        if nav:
            rows.append(nav)
        rows.append([InlineKeyboardButton(text='Мои заявки', callback_data='sb:list:o:a:0:-'),
                     InlineKeyboardButton(text='Заявки мне', callback_data='sb:list:i:a:0:-')])
        rows.append([cls.button('Создать офер услуги', 'new')])
        await message.reply('Мои оферы · страница %s%s' % (page + 1, '' if response.get('offers') else ' · пусто'), reply_markup=cls.markup(rows))

    @classmethod
    async def accept(cls, message, state, profile, offer, data, values):
        uid = offer['offer_sid']
        if data['field'] == 'bank' and data['editing']:
            await state.clear()
            await cls.show(message, profile, offer)
            return
        if data['editing']:
            status, response = await cls.request(profile, 'put', offer_sid=uid, **values)
            if status == 200:
                await state.clear()
                await cls.show(message, profile, response['offer'])
            else:
                await cls.error(message, response)
            return
        next_step = (*cls.FIELDS, 'preview')[cls.FIELDS.index(data['field']) + 1]
        status, response = await cls.request(profile, 'put', offer_sid=uid, draft_step=next_step, **values)
        if status != 200:
            await cls.error(message, response)
            if data['field'] == 'bank':
                await message.reply('Сохранённые реквизиты остаются в профиле. Повторите переход кнопкой «Оставить».')
                await cls.prompt(message, state, offer, field='bank')
            return
        await cls.prompt(message, state, response['offer'])


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMService.ask))
async def service_input(message, state):
    async with input_lock:
        data = await state.get_data()
        if not data.get('service_sid'):
            await state.clear()
            await message.reply('Эта форма устарела. Откройте офер заново.')
            return
        profile = await UniversalOffer.actor(message, message.from_user)
        if not profile:
            return
        if data.get('enrollment'):
            text = (message.text or '').strip()
            if not text or len(text) > 12000:
                await message.reply('Отправьте непустые реквизиты допустимой длины.')
                return
            if not data.get('bank_input'):
                await message.reply('Нажмите «Оставить», чтобы использовать сохранённые реквизиты, или «Изменить».')
                return
            from handler_callbacks import put_banking
            await state.update_data(uuid=profile['uuid'])
            status, response = await put_banking(message, state)
            if status != 200:
                await UniversalOffer.error(message, response)
                return
            await UniversalOffer.enrollment_complete(message, state, profile, data['service_sid'])
            return
        status, response = await UniversalOffer.request(profile, offer_sid=data['service_sid'])
        if status != 200:
            await UniversalOffer.error(message, response)
            return
        offer = response['offer']
        if str(offer['owner']['uuid']) != str(profile['uuid']):
            return
        field = data['field']
        if field == 'contact_text':
            await UniversalOffer.prompt(message, state, offer, field='friend_terms', editing=data['editing'])
            return
        text = (message.text or '').strip()
        if text.startswith('/'):
            await message.reply('Вернитесь к карточке кнопкой «Отмена», затем отправьте команду.')
            return
        if field == 'save':
            await message.reply('Откройте актуальную карточку и повторите изменение.')
            return
        if field == 'media':
            if not data.get('media_token'):
                data['media_token'] = token_hex(4)
                await state.update_data(media_token=data['media_token'])
            controls = UniversalOffer.media_controls(data['service_sid'], data['media_token'])
            if not (message.photo or message.video):
                await message.reply(UniversalOffer.PROMPTS['media'], reply_markup=controls)
                return
            media = list(data.get('pending', {}).get('service_media', []) if data['editing'] else offer.get('desc', []))
            item = TgDesc.from_message(message, data['service_sid'])
            if any(m['message_id'] == item['message_id'] and m['chat_id'] == item['chat_id'] for m in media):
                return
            if len(media) >= 10:
                await message.reply('Уже добавлено 10 файлов. Нажмите «Готово».', reply_markup=controls)
                return
            media.append(item)
            media.sort(key=lambda m: m['message_id'])
            if data['editing']:
                await state.update_data(pending=dict(service_media=media))
            else:
                status, response = await UniversalOffer.request(profile, 'put', offer_sid=data['service_sid'], service_media=media)
                if status != 200:
                    await UniversalOffer.error(message, response)
                    return
            await message.reply('Медиа принято: %s из 10' % len(media), reply_markup=controls)
            return
        values = {field: text}
        if field == 'place':
            if message.location:
                values = dict(address='', latitude=message.location.latitude, longitude=message.location.longitude)
            else:
                coordinates = re.fullmatch(r'\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+|nan|inf(?:inity)?))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+|nan|inf(?:inity)?))\s*', text, re.IGNORECASE)
                if coordinates:
                    try:
                        latitude, longitude = float(coordinates[1]), float(coordinates[2])
                    except ValueError:
                        latitude = longitude = float('nan')
                    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                        await message.reply('Введите широту от −90 до 90 и долготу от −180 до 180, например: 55.75, 37.62.')
                        return
                    values = dict(address='', latitude=latitude, longitude=longitude)
                else:
                    values = dict(address=text, latitude=None, longitude=None)
        elif field == 'advance_amount':
            try:
                amount = Decimal(text.replace(',', '.'))
                if not amount.is_finite() or not 0 < amount < Decimal('10000000000') or amount != amount.quantize(Decimal('.01')):
                    raise ValueError
                values = dict(advance_amount=str(amount))
            except (InvalidOperation, ValueError):
                await message.reply('Введите положительную сумму с точностью до копейки.')
                return
        if (not text and not (field == 'place' and message.location)) or len(text) > (255 if field == 'title' else 12000):
            await message.reply('Отправьте непустой текст допустимой длины.')
            return
        if field == 'bank':
            if not data.get('bank_input'):
                await message.reply('Нажмите «Изменить», чтобы заменить реквизиты, или «Оставить».')
                return
            from handler_callbacks import put_banking
            await state.update_data(uuid=profile['uuid'])
            status, response = await put_banking(message, state)
            if status != 200:
                await UniversalOffer.error(message, response)
                return
            values = {}
        await UniversalOffer.accept(message, state, profile, offer, data, values)


@router.callback_query(F.data.startswith('svc:'), F.message.chat.type.in_((ChatType.PRIVATE,)))
async def service_callback(callback, state):
    await callback.answer()
    async with input_lock:
        cls = UniversalOffer
        profile = await cls.actor(callback.message, callback.from_user)
        if not profile:
            return
        parts = callback.data.split(':')
        action = parts[1]
        if action == 'open':
            await state.clear()
        if action == 'list':
            try:
                kind, status_filter, page = parts[2:]
                page = int(page)
            except ValueError:
                return
            await state.clear()
            await cls.listing(callback.message, profile, kind, status_filter, page)
            return
        if action == 'new':
            status, response = await cls.request(profile, 'post')
            if status == 200:
                await cls.prompt(callback.message, state, response['offer'])
            else:
                await cls.error(callback.message, response)
            return
        try:
            uid = cls.parse_payload(parts[-1])
        except (ValueError, IndexError):
            await callback.message.reply('Эта кнопка устарела. Откройте офер заново.')
            return
        status, response = await cls.request(profile, offer_sid=uid)
        if status != 200:
            if action == 'share':
                await callback.message.reply('Офер сейчас недоступен для приглашения.')
            else:
                await cls.error(callback.message, response)
            return
        offer = response['offer']
        if action in ('share', 'invite', 'personal', 'referral'):
            if offer['status'] != 'active':
                await callback.message.reply('Офер сейчас недоступен для приглашения.')
                return
            if not offer.get('owner', {}).get('uuid'):
                await callback.message.reply('Офер сейчас недоступен для приглашения.')
                return
            owner = str(offer['owner']['uuid']) == str(profile['uuid'])
            if action == 'invite' and not owner:
                await callback.message.reply('Только исполнитель может пригласить реферера.')
                return
            if action == 'referral' and not owner and not offer.get('viewer_referrer_sid'):
                await callback.message.reply('Только исполнитель может пригласить реферера.')
                return
            personal = action == 'personal' or (action == 'referral' and not owner)
            if personal:
                if owner or not offer.get('viewer_referrer_sid'):
                    await callback.message.reply('Личная ссылка сейчас недоступна.')
                    return
                if not await Misc.get_bank_details(profile['uuid']):
                    await cls.enrollment_prompt(callback.message, state, profile, offer)
                    return
                link = cls.personal_link(offer['offer_sid'], offer['viewer_referrer_sid'])
                if not profile.get('uuid'):
                    await callback.message.reply('Не удалось определить получателя бронирования.')
                    return
            elif action in ('invite', 'referral'):
                link = cls.enrollment_link(offer['offer_sid'])
            else:
                link = cls.link(offer['offer_sid'])
            if personal:
                ordinary_text = cls.share_caption(
                    offer, link,
                    link_label='Личная ссылка для приглашения клиента',
                    support_user=profile,
                )
            elif action in ('invite', 'referral') and owner:
                ordinary_text = cls.share_caption(
                    offer, link,
                    link_label='Ссылка для подключения рефереров',
                )
            else:
                ordinary_text = cls.share_caption(
                    offer, link,
                    heading='Скидка для друзей',
                    link_label='Ссылка для друзей',
                )
            try:
                qr = await Misc.get_qrcode(dict(username='offer-' + uid), link)
                await me.bot.send_photo(chat_id=callback.message.chat.id,
                    photo=BufferedInputFile(qr.getvalue(), filename=qr.name),
                    caption=ordinary_text, parse_mode='HTML',
                    reply_markup=cls.markup([[cls.button('К оферу', 'open:' + uid)]]))
            except Exception:
                await callback.message.reply(
                    ordinary_text, parse_mode='HTML',
                    reply_markup=cls.markup([[cls.button('К оферу', 'open:' + uid)]]),
                )
            return
        if action == 'open':
            await cls.show(callback.message, profile, offer)
            return
        if action == 'contact':
            if offer['status'] != 'active' or str(offer['owner']['uuid']) == str(profile['uuid']):
                await callback.message.reply('Связаться можно с мастером активного чужого офера.')
                return
            from handler_rental import FSMRentalContact
            await state.clear()
            await state.set_state(FSMRentalContact.ask)
            await state.update_data(user_uuid=profile['uuid'], offer_sid=uid, kind='service')
            await callback.message.reply('Напишите сообщение мастеру.', reply_markup=Misc.reply_markup_cancel_row())
            return
        if action == 'trust':
            if offer['status'] == 'draft' or str(offer['owner']['uuid']) == str(profile['uuid']):
                return
            relation_ok, attitude = await cls.trust_state(profile, offer['owner'])
            if not relation_ok:
                await callback.answer('Не удалось получить отношение к исполнителю.', show_alert=True)
                return
            operation = OperationType.NULLIFY_ATTITUDE if attitude == Attitude.TRUST else OperationType.TRUST
            try:
                await Misc.put_attitude(dict(
                    profile_from=profile, profile_to=offer['owner'],
                    tg_user_sender=callback.from_user, operation_type_id=operation,
                    group_member=None))
            except Exception:
                pass
            relation_ok, saved_attitude = await cls.trust_state(profile, offer['owner'])
            expected_attitude = None if operation == OperationType.NULLIFY_ATTITUDE else Attitude.TRUST
            if not relation_ok or saved_attitude != expected_attitude:
                await callback.answer('Не удалось изменить доверие.', show_alert=True)
                return
            label = 'Поставить доверие' if operation == OperationType.NULLIFY_ATTITUDE else 'Вы доверяете исполнителю'
            markup = getattr(callback.message, 'reply_markup', None)
            if markup:
                rows = []
                for row in markup.inline_keyboard:
                    updated = []
                    for button in row:
                        if getattr(button, 'callback_data', None) == callback.data:
                            button = copy(button)
                            button.text = label
                        updated.append(button)
                    rows.append(updated)
                try:
                    await callback.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
                except TelegramBadRequest as exc:
                    if 'message is not modified' not in str(exc).lower():
                        await callback.answer('Доверие сохранено, но кнопку обновить не удалось.', show_alert=True)
            return
        if action in ('enrollkeep', 'enrollchange', 'enrollcancel'):
            data = await state.get_data()
            if not data.get('enrollment') or data.get('service_sid') != uid:
                await callback.message.reply('Откройте актуальную ссылку регистрации.')
                return
            if action == 'enrollkeep':
                await cls.enrollment_complete(callback.message, state, profile, uid)
            elif action == 'enrollchange':
                await state.update_data(bank_input=True)
                await callback.message.reply(cls.PROMPTS['bank'], reply_markup=cls.markup(
                    [[cls.button('Отмена', 'enrollcancel:' + uid)]]))
            else:
                await state.clear()
                await cls.show(callback.message, profile, offer)
            return
        if str(offer['owner']['uuid']) != str(profile['uuid']):
            await callback.message.reply('Изменять офер может только мастер.')
            return
        if action == 'resume' and offer['status'] == 'draft':
            await cls.prompt(callback.message, state, offer)
        elif action == 'bank':
            await cls.prompt(callback.message, state, offer, field='bank', editing=True)
        elif action in ('bankkeep', 'bankchange'):
            data = await state.get_data()
            if data.get('service_sid') != uid or data.get('field') != 'bank':
                await callback.message.reply('Откройте актуальную карточку и продолжите ввод.')
                return
            if action == 'bankchange':
                await state.update_data(bank_input=True)
                await callback.message.reply(cls.PROMPTS['bank'], reply_markup=cls.markup(
                    [[cls.button('Отмена', 'open:' + uid)]]))
            elif await Misc.get_bank_details(profile['uuid']):
                await cls.accept(callback.message, state, profile, offer, data, {})
            else:
                await cls.prompt(callback.message, state, offer, field='bank', editing=data['editing'])
        elif action == 'edit':
            labels = ('Название', 'Описание', 'Аванс', 'Реквизиты для перевода', 'Медиа', 'Место', 'Скидка другу')
            await state.clear()
            await callback.message.reply('Что изменить?', reply_markup=cls.markup(
                [[cls.button(label, 'field:%s:%s' % (field, uid))] for field, label in zip(cls.FIELDS, labels)] +
                [[cls.button('Отмена', 'open:' + uid)]]))
        elif action == 'field' and len(parts) == 4 and parts[2] in cls.FIELDS:
            await cls.prompt(callback.message, state, offer, field=parts[2], editing=True)
        elif action in ('skip', 'done', 'cancel', 'save'):
            data = await state.get_data()
            if data.get('service_sid') != uid:
                await callback.message.reply('Откройте актуальную карточку и продолжите ввод.')
                return
            if action in ('done', 'cancel') and (len(parts) != 4 or data.get('field') != 'media'
                    or not data.get('media_token') or parts[2] != data['media_token']):
                await callback.message.reply('Эта кнопка устарела. Используйте кнопки текущего ввода медиа.')
                return
            if action == 'skip' and data.get('field') == 'friend_terms':
                await cls.accept(callback.message, state, profile, offer, data, dict(friend_terms=''))
            elif action == 'done' and data.get('field') == 'media':
                values = data.get('pending', {}) if data['editing'] else {}
                if not (values.get('service_media') if data['editing'] else offer.get('desc')):
                    await callback.message.reply('Добавьте хотя бы одно фото или видео.')
                    return
                await cls.accept(callback.message, state, profile, offer, data, values)
            elif action == 'cancel':
                await state.clear()
                await cls.show(callback.message, profile, offer)
            elif action == 'save':
                await callback.message.reply('Откройте актуальную карточку и повторите изменение.')
        elif action in ('active', 'paused', 'archived'):
            status, response = await cls.request(profile, 'put', offer_sid=uid, status=action)
            if status == 200:
                await state.clear()
                await cls.show(callback.message, profile, response['offer'])
            else:
                await cls.error(callback.message, response)
