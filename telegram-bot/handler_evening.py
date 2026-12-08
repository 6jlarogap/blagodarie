import re
from html import escape
from urllib.parse import urlencode
from uuid import UUID

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import me
import settings
from common import Misc
from handler_bot import is_it_command


router = Router()
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
API_PATH = '/api/group/evening/meetups/'
CHAT = r'-?\d{1,19}'
START = rf'^/start(?:@\w+)? (evening(?:_{CHAT})?|eveningreview_{CHAT}_\d+|eveningaddress(?:_{CHAT})?|eveningperson_[a-fA-F0-9-]{{32,36}})$'


class EventForm(StatesGroup):
    address = State()
    coordinates = State()


def button(text, data):
    return InlineKeyboardButton(text=text, callback_data='evm:' + data)


def keyboard(*rows):
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


async def api(user, action, **data):
    status, profile = await Misc.post_tg_user(user)
    if status != 200:
        return status, None
    if not isinstance(profile, dict) or not profile.get('uuid'):
        return None, None
    return await Misc.api_request(API_PATH, method='POST', json={
        **data, 'action': action, 'tg_token': settings.TOKEN, 'user_uuid': profile['uuid'],
    })


def error_text(status):
    if status == 403:
        return 'Недостаточно прав для этого действия в группе.'
    if status == 404:
        return 'Событие или профиль недоступны.'
    return 'Не удалось выполнить действие. Попробуйте ещё раз.'


def review_link(chat_id, event_id):
    return f'https://t.me/{me.bot_data.username}?start=eveningreview_{chat_id}_{event_id}'


def share_event_button(event):
    start = f"e_{event['id']}"
    if not event.get('approved') and event.get('share_token'):
        start = f"{start}_{event['share_token']}"
    event_url = f'https://t.me/{me.bot_data.username}?startapp={start}'
    return InlineKeyboardButton(text='Поделиться ивентом',
                                url='https://t.me/share/url?' + urlencode({'url': event_url}))


async def review(message, user, chat_id, event_id):
    status, event = await api(user, 'review', chat_id=chat_id, event_id=event_id)
    if status != 200:
        await message.answer(error_text(status))
        return
    if event['approved']:
        await message.answer('Событие уже одобрено.')
        return
    await message.answer('Заявка на вечернюю встречу\n' + escape(event['address']), reply_markup=keyboard(
        [button('Одобрить публикацию', f'approve:{chat_id}:{event_id}')],
    ))


async def person_marks(message, user, target, edit=False):
    status, marks = await api(user, 'person_state', target_uuid=target)
    if status != 200:
        await message.answer(error_text(status))
        return
    rows = []
    for key, label in [('meet', 'Встретить'), ('excluded', 'Исключить')]:
        enabled = marks[key]
        rows.append([button(('✓ ' if enabled else '') + label, f'person:{target}:{key}:{int(not enabled)}')])
    markup = keyboard(*rows)
    if edit:
        if message.reply_markup != markup:
            await message.edit_reply_markup(reply_markup=markup)
    else:
        await message.answer('Ваши личные отметки для вечерних встреч', reply_markup=markup)


async def mine(message, user, chat_id=None):
    status, data = await api(user, 'mine')
    if status != 200:
        await message.answer(error_text(status))
        return
    if not data['events']:
        await message.answer('У вас пока нет событий.')
    for event in data['events']:
        text = escape(event['address'])
        if event.get('status') == 'archived':
            text += '\nВ архиве.'
            markup = None
        elif event['approved']:
            enabled = event['enabled']
            text += ('\nВключено' if enabled else '\nВыключено') + f" · Назначений: {event['count']}"
            rows = [[button('Выключить' if enabled else 'Включить',
                            f"toggle:{event['id']}:{int(not enabled)}")]]
            rows.append([share_event_button(event)])
            markup = keyboard(*rows)
        else:
            text += '\nНа одобрении.'
            if chat_id:
                text += '\nСсылка для администратора:\n' + review_link(chat_id, event['id'])
            markup = keyboard([share_event_button(event)]) if event.get('share_token') else None
        await message.answer(text, reply_markup=markup)


@router.message(F.text.regexp(START))
async def start(message, state):
    argument = message.text.split()[1]
    operation, _, value = argument.partition('_')
    if operation == 'eveningperson':
        try:
            target = str(UUID(value))
        except ValueError:
            await message.answer('Профиль недоступен.')
            return
        await person_marks(message, message.from_user, target)
    elif operation == 'eveningreview':
        chat_id, event_id = value.split('_')
        await review(message, message.from_user, chat_id, int(event_id))
    elif operation == 'eveningaddress':
        status, data = await api(message.from_user, 'assignment')
        if status != 200:
            await message.answer(error_text(status))
            return
        assignment = data.get('assignment')
        await message.answer(escape(assignment['address']) if assignment else 'У вас пока нет назначенного места.')
    else:
        await state.clear()
        await state.set_state(EventForm.address)
        await message.answer('Введите адрес места встречи. Для выхода нажмите /cancel.', reply_markup=keyboard(
            [button('Мои события', 'mine')],
        ))


@router.message(EventForm.address)
async def address(message, state):
    if await is_it_command(message, state):
        return
    text = (message.text or '').strip()
    if not 1 <= len(text) <= 255:
        await message.answer('Введите адрес текстом, до 255 символов.')
        return
    await state.update_data(evening_address=text)
    await state.set_state(EventForm.coordinates)
    await message.answer('Пришлите точку места встречи через «Геопозиция» или введите широту и долготу через запятую.')


def coordinates(message):
    if message.location:
        return message.location.latitude, message.location.longitude
    parts = (message.text or '').split(',')
    if len(parts) == 2:
        try:
            lat, lon = map(float, parts)
        except ValueError:
            return None
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    return None


@router.message(EventForm.coordinates)
async def submit(message, state):
    if await is_it_command(message, state):
        return
    point = coordinates(message)
    if point is None:
        await message.answer('Пришлите геопозицию или две координаты, например 55.75, 37.62.')
        return
    form = await state.get_data()
    status, event = await api(message.from_user, 'submit', address=form['evening_address'],
                              latitude=point[0], longitude=point[1])
    if status != 201:
        await message.answer(error_text(status))
        return
    await state.clear()
    chat_id = event.get('review_chat_id')
    text = ('Событие опубликовано.' if event.get('published')
            else 'Заявка сохранена и ожидает одобрения.')
    if chat_id:
        link = review_link(chat_id, event['id'])
        text += '\nСсылка для администратора группы:\n' + link
    rows = [[button('Мои события', 'mine')]]
    if event.get('published'):
        rows.insert(0, [share_event_button(event)])
    await message.answer(text, reply_markup=keyboard(*rows))
    if not chat_id:
        return
    try:
        admins = await message.bot.get_chat_administrators(int(chat_id))
    except TelegramAPIError:
        return
    for admin in admins:
        if admin.user.is_bot:
            continue
        try:
            await message.bot.send_message(admin.user.id, 'Новая заявка на вечернюю встречу:\n' + link)
        except TelegramAPIError:
            continue


@router.callback_query(F.data.regexp(rf'^evm:(mine(?::{CHAT})?|approve:{CHAT}:\d+|toggle:(?:{CHAT}:)?\d+:[01]|person:[0-9a-f-]{{36}}:(?:meet|excluded):[01])$'))
async def action(callback, state):
    await callback.answer()
    _, operation, *parts = callback.data.split(':')
    message, user = callback.message, callback.from_user
    if operation == 'mine':
        if await state.get_state() in (EventForm.address.state, EventForm.coordinates.state):
            await state.clear()
        await mine(message, user, parts[0] if parts else None)
        return
    if operation == 'person':
        target, mark, value = parts
        status, _ = await api(user, 'person', target_uuid=target, mark=mark, value=value == '1')
        if status == 200:
            await person_marks(message, user, target, edit=True)
            return
    else:
        if operation == 'toggle':
            event_id, value = parts[-2:]
            chat_id = parts[0] if len(parts) == 3 else None
            status, _ = await api(user, operation, event_id=int(event_id), value=value == '1')
        else:
            chat_id, event_id = parts
            status, _ = await api(user, operation, chat_id=chat_id, event_id=int(event_id))
        if status == 200:
            if operation == 'approve':
                await message.edit_text('Публикация одобрена.')
            else:
                await message.edit_reply_markup(reply_markup=None)
                await mine(message, user, chat_id)
            return
    await message.answer(error_text(status))
