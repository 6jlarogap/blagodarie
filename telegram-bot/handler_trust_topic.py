import html
import logging
import re

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, KeyboardButtonRequestChat,
    LinkPreviewOptions, MessageOriginUser, ReplyKeyboardMarkup, ReplyKeyboardRemove,
)

from common import Misc
from handler_bot import cmd_start, is_it_command
import settings
from trust_topic_links import linked_thread, message_link


router = Router()
log = logging.getLogger(__name__)
PICK_FORUM = 7143
HUMAN_CONTENT = {
    'animation', 'audio', 'checklist', 'contact', 'dice', 'document', 'game', 'giveaway',
    'invoice', 'live_photo', 'location', 'paid_media', 'photo', 'poll', 'sticker',
    'story', 'text', 'venue', 'video', 'video_note', 'voice',
}


class TrustTopicSettings(StatesGroup):
    link = State()


async def trust_api(action, **data):
    status, result = await Misc.api_request(
        path='/api/bot/trust-topic', method='post',
        json={'tg_token': settings.TOKEN, 'action': action, **data},
    )
    return result if status == 200 and isinstance(result, dict) else None


async def owned_forum(bot, chat_id, user_id):
    try:
        chat = await bot.get_chat(chat_id)
        if chat.is_forum and (await bot.get_chat_member(chat_id, user_id)).status == 'creator':
            return chat
    except TelegramAPIError:
        log.info('Could not verify forum ownership for %s', chat_id)
    return None


@router.message(Command('trust_topic'), F.chat.type == ChatType.PRIVATE)
async def trust_topic_settings(message, state):
    await state.clear()
    await message.answer('Выберите форум, которым вы владеете.', reply_markup=ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text='Выбрать форум', request_chat=KeyboardButtonRequestChat(
            request_id=PICK_FORUM, chat_is_channel=False, chat_is_forum=True, bot_is_member=True,
        ))]], resize_keyboard=True, one_time_keyboard=True,
    ))


@router.message(F.chat.type == ChatType.PRIVATE, F.chat_shared.request_id == PICK_FORUM)
async def trust_topic_selected(message):
    chat_id = message.chat_shared.chat_id
    chat = await owned_forum(message.bot, chat_id, message.from_user.id)
    if chat is None:
        await message.answer('Настройка доступна владельцу форума.', reply_markup=ReplyKeyboardRemove())
        return
    await message.answer(chat.title, reply_markup=ReplyKeyboardRemove())
    await message.answer('Куда отправлять карточки доверия?', reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f'ttc:{action}:{chat_id}')]
            for label, action in (
                ('Создать тему Доверие', 'create'), ('Ссылка на сообщение в теме', 'link'),
                ('Выключить карточки', 'disable'),
            )
        ],
    ))


@router.callback_query(F.data.startswith('ttc:'), F.message.chat.type == ChatType.PRIVATE)
async def trust_topic_setting(callback, state):
    _, action, chat_id = callback.data.split(':')
    chat_id = int(chat_id)
    chat = await owned_forum(callback.bot, chat_id, callback.from_user.id)
    if chat is None:
        await callback.answer('Настройка доступна владельцу форума.', show_alert=True)
        return
    await callback.answer()
    if action == 'link':
        await state.set_state(TrustTopicSettings.link)
        await state.update_data(trust_chat_id=chat_id)
        await answer_with_forum(callback.message, 'Пришлите ссылку на сообщение в теме форума.', chat, cancel=True)
        return
    await state.clear()
    if action == 'disable':
        result = await trust_api('disable', chat_id=chat_id)
        await callback.message.answer('Карточки выключены.' if result is not None else 'Не удалось сохранить настройку.')
    if action == 'create':
        permission_help = 'Проверьте, что бот добавлен в форум, назначен администратором форума и у него есть право «Управление темами». Затем снова запустите /trust_topic.'
        try:
            bot_user = await callback.bot.me()
            bot_member = await callback.bot.get_chat_member(chat_id, bot_user.id)
        except TelegramForbiddenError:
            await answer_with_forum(callback.message, permission_help, chat)
            return
        except TelegramAPIError:
            await callback.message.answer('Не удалось проверить права бота. Создание темы не началось. Проверьте доступ и снова запустите /trust_topic.')
            return
        if bot_member.status != 'administrator' or not getattr(bot_member, 'can_manage_topics', False):
            await answer_with_forum(callback.message, permission_help, chat)
            return
        try:
            topic = await callback.bot.create_forum_topic(chat_id, 'Доверие')
        except TelegramForbiddenError:
            await answer_with_forum(callback.message, permission_help, chat)
            return
        except TelegramAPIError:
            await answer_with_forum(callback.message, 'Telegram не подтвердил создание темы. Проверьте темы форума. Если «Доверие» появилась, снова запустите /trust_topic и выберите «Ссылка на сообщение в теме». Повторяйте создание только если темы нет.', chat)
            return
        if await owned_forum(callback.bot, chat_id, callback.from_user.id) is None:
            await callback.message.answer('Telegram больше не подтверждает ваши права владельца.')
            return
        await save_topic(callback.message, chat, callback.from_user.id, topic.message_thread_id)


@router.message(TrustTopicSettings.link, F.chat.type == ChatType.PRIVATE, Command('start', ignore_case=True))
async def trust_topic_link_start(message, state):
    await state.clear()
    await cmd_start(message, state)


@router.message(TrustTopicSettings.link, F.chat.type == ChatType.PRIVATE, Command('cancel', ignore_case=True))
async def trust_topic_link_cancel(message, state):
    await state.clear()
    await message.answer('Настройка отменена.')


@router.callback_query(TrustTopicSettings.link, F.message.chat.type == ChatType.PRIVATE, F.data == 'ttc_cancel')
async def trust_topic_link_cancel_button(callback, state):
    await callback.answer()
    await trust_topic_link_cancel(callback.message, state)


@router.message(
    TrustTopicSettings.link, F.chat.type == ChatType.PRIVATE, F.text,
    lambda message: re.match(r'^/\S+', Misc.strip_text(message.text)),
)
async def trust_topic_link_command(message, state):
    await state.clear()
    await is_it_command(message, state)


@router.message(TrustTopicSettings.link, F.chat.type == ChatType.PRIVATE, F.text)
async def trust_topic_link(message, state):
    chat_id = (await state.get_data())['trust_chat_id']
    chat = await owned_forum(message.bot, chat_id, message.from_user.id)
    if chat is None:
        await state.clear()
        await message.answer('Настройка доступна владельцу форума.')
        return
    thread_id = linked_thread(message.text, chat)
    if thread_id is None:
        await answer_with_forum(message, 'Нужна ссылка на сообщение в теме выбранного форума с номером темы.', chat, cancel=True)
        return
    await state.clear()
    await save_topic(message, chat, message.from_user.id, thread_id)


async def save_topic(message, chat, owner_tg_id, thread_id):
    chat_id = chat.id
    try:
        bot_user = await message.bot.me()
        can_read_all = bot_user.can_read_all_group_messages or (
            await message.bot.get_chat_member(chat_id, bot_user.id)
        ).status == 'administrator'
    except TelegramAPIError:
        await message.answer('Не удалось проверить, видит ли бот обычные сообщения форума.')
        return
    if not can_read_all:
        await answer_with_forum(message, 'Бот видит только часть сообщений форума. Назначьте бота администратором форума или отключите режим приватности бота.', chat)
        return
    result = await trust_api('configure', chat_id=chat_id, owner_tg_id=owner_tg_id, thread_id=thread_id)
    if result:
        await message.answer('Тема доверия включена.')
    else:
        await answer_with_forum(message, 'Не удалось подтвердить настройку. Откройте тему, скопируйте ссылку на сообщение и выберите «Ссылка на сообщение в теме» в /trust_topic.', chat, thread_id)


def forum_keyboard(chat, thread_id=None):
    thread_id = thread_id if thread_id and thread_id != 1 else None
    url = message_link(chat, thread_id, thread_id) if thread_id else (
        f'https://t.me/{chat.username}' if chat.username else getattr(chat, 'invite_link', None)
    )
    if not url:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text='Открыть тему' if thread_id else 'Открыть форум',
            url=url,
        ),
    ]])


async def answer_with_forum(message, text, chat, thread_id=None, *, cancel=False):
    reply_markup = forum_keyboard(chat, thread_id)
    if reply_markup is None:
        text += f'\n\nНайдите группу «{html.escape(chat.title)}» в списке чатов.'
    if cancel:
        rows = reply_markup.inline_keyboard if reply_markup else []
        reply_markup = InlineKeyboardMarkup(inline_keyboard=[
            *rows, [InlineKeyboardButton(text='Отмена', callback_data='ttc_cancel')],
        ])
    await message.answer(text, reply_markup=reply_markup)


def card_keyboard(profile_url, profile_uuid, source_url, count):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='Профиль', url=profile_url), InlineKeyboardButton(text='К сообщению', url=source_url)],
        [InlineKeyboardButton(text=f'Доверяю · {count}', callback_data=f'ttv:{profile_uuid}')],
    ])


@router.callback_query(F.data.startswith('ttv:'))
async def trust_topic_vote(callback):
    status, actor = await Misc.post_tg_user(callback.from_user, did_bot_start=False)
    if status != 200 or not actor:
        await callback.answer('Не удалось открыть ваш профиль.', show_alert=True)
        return
    result = await trust_api(
        'toggle', query_id=callback.id, actor_uuid=actor['uuid'], profile_uuid=callback.data[4:],
    )
    if not result:
        await callback.answer('Изменение доверия не подтверждено.', show_alert=True)
        return
    if result.get('duplicate'):
        return
    await callback.answer(result['message'], show_alert=True)
    message = callback.message
    markup = getattr(message, 'reply_markup', None)
    if 'count' in result and markup:
        links, _ = markup.inline_keyboard
        try:
            await message.edit_reply_markup(reply_markup=card_keyboard(
                links[0].url, callback.data[4:], links[1].url, result['count'],
            ))
        except TelegramAPIError:
            log.info('Could not refresh trust card for callback %s', callback.id)


async def update_availability(bot, topic, suspended, field='suspended'):
    updated = await trust_api(
        'availability', chat_id=topic['chat_id'], revision=topic['revision'], field=field, suspended=int(suspended),
    )
    if updated and updated['notify']:
        try:
            await bot.send_message(updated['owner_tg_id'], 'Карточки доверия приостановлены. Проверьте доступ бота и тему доверия.')
        except TelegramAPIError:
            log.info('Could not notify trust topic owner for %s', topic['chat_id'])
    return updated


async def trust_topic_message(message):
    if not message.chat.is_forum:
        return
    author = message.from_user
    closed = message.forum_topic_closed is not None
    reopened = message.forum_topic_reopened is not None
    human = author and not author.is_bot and message.sender_chat is None and message.content_type in HUMAN_CONTENT
    if not (closed or reopened or human):
        return
    topic = await trust_api('get', chat_id=message.chat.id)
    if not topic or not topic['enabled']:
        return
    if message.message_thread_id == topic['thread_id']:
        if closed or reopened:
            await update_availability(message.bot, topic, closed)
        return
    if not human or topic['suspended']:
        return
    if topic['access_lost']:
        try:
            bot_user = await message.bot.me()
            member = await message.bot.get_chat_member(message.chat.id, bot_user.id)
            chat = await message.bot.get_chat(message.chat.id)
        except TelegramAPIError:
            return
        if not can_post(member, chat):
            return
        topic = await update_availability(message.bot, topic, False, 'access_lost')
        if not topic or topic['suspended']:
            return
    people = {author.id: author}
    if isinstance(message.forward_origin, MessageOriginUser):
        origin = message.forward_origin.sender_user
        people[origin.id] = origin
    source_event = f'a{message.media_group_id}' if message.media_group_id else f'm{message.message_id}'
    source_url = message_link(message.chat, message.message_id, message.message_thread_id)
    for person in people.values():
        status, profile = await Misc.post_tg_user(person, did_bot_start=False)
        if status != 200 or not profile:
            continue
        reservation = await trust_api(
            'reserve', chat_id=message.chat.id, revision=topic['revision'],
            source_thread_id=message.message_thread_id or 1, source_event=source_event, profile_uuid=profile['uuid'],
        )
        if not reservation:
            continue
        sent = None
        try:
            destination = reservation['thread_id']
            bot_user = await message.bot.me()
            card = await message.bot.send_message(
                message.chat.id, person.full_name, parse_mode=None, message_thread_id=destination,
                link_preview_options=LinkPreviewOptions(is_disabled=True), reply_markup=card_keyboard(
                    f'https://t.me/{bot_user.username}?start={profile["uuid"]}', profile['uuid'], source_url, profile['trust_count'],
                ),
            )
            sent = card.message_thread_id == destination
            if not sent:
                await update_availability(message.bot, topic, True)
                await card.delete()
        except TelegramForbiddenError:
            sent = False
            await update_availability(message.bot, topic, True, 'access_lost')
        except TelegramBadRequest as exc:
            sent = False
            error = str(exc).lower().replace('_', ' ')
            if any(reason in error for reason in ('thread not found', 'topic closed', 'topic deleted')):
                await update_availability(message.bot, topic, True)
            elif any(reason in error for reason in (
                'not enough rights', 'chat not found', 'not a member', 'write forbidden', 'chat restricted',
            )):
                await update_availability(message.bot, topic, True, 'access_lost')
        except TelegramRetryAfter:
            sent = False
        except TelegramAPIError:
            log.info('Delivery of trust card %s was not confirmed', reservation['delivery_id'])
        finally:
            if sent is not None:
                await trust_api('finish', chat_id=message.chat.id, delivery_id=reservation['delivery_id'], sent=int(sent))


async def observe_trust_message(handler, message, data):
    if message.chat.type == ChatType.SUPERGROUP and message.chat.is_forum:
        try:
            await trust_topic_message(message)
        except Exception:
            log.exception('Could not process trust message %s in %s', message.message_id, message.chat.id)
    return await handler(message, data)


async def observe_trust_membership(handler, event, data):
    if event.chat.type == ChatType.SUPERGROUP and event.chat.is_forum:
        try:
            await trust_topic_membership(event)
        except Exception:
            log.exception('Could not process trust membership in %s', event.chat.id)
    return await handler(event, data)


def can_post(member, chat=None):
    if member.status in ('creator', 'administrator'):
        return True
    if member.status == 'restricted':
        return member.is_member and member.can_send_messages
    return member.status == 'member' and (
        chat is None or chat.permissions is None or chat.permissions.can_send_messages
    )


async def trust_topic_membership(event):
    topic = await trust_api('get', chat_id=event.chat.id)
    if not topic or not topic['enabled']:
        return
    member = event.new_chat_member
    chat = await event.bot.get_chat(event.chat.id) if member.status == 'member' else None
    await update_availability(event.bot, topic, not can_post(member, chat), 'access_lost')
