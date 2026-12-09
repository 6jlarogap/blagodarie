import asyncio
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup


_chat_locks = WeakValueDictionary()
_titles = {
    'pending': 'Видеочат запланирован',
    'live': 'Видеочат идёт',
    'closed': 'Видеочат завершён',
}


def vote_link(username, event_id):
    share_url = f'https://t.me/{username}?startapp=v_{event_id.hex}'
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text='Открыть пульт', url=share_url)
    ]])
    return share_url, keyboard


async def _request(api_request, tg_token, chat_id, **payload):
    for _ in range(2):
        status, result = await api_request(
            path='/api/video-vote/telegram-chat/', method='post',
            json={'tg_token': tg_token, 'chat_id': chat_id, **payload},
        )
        if status in (200, 201) and isinstance(result, dict):
            return result
        if status and status < 500 and status != 429:
            break
    raise RuntimeError(f'Video vote Telegram chat API returned {status}')


async def _edit_card(message, post_message_id, caption, keyboard):
    for attempt in range(2):
        try:
            await message.bot.edit_message_caption(
                chat_id=message.chat.id, message_id=post_message_id,
                caption=caption, reply_markup=keyboard,
            )
        except TelegramRetryAfter as error:
            if attempt:
                raise
            await asyncio.sleep(error.retry_after)
        except TelegramBadRequest as error:
            if 'message is not modified' not in str(error).lower():
                raise
            return
        else:
            return


async def handle_video_chat_vote(message, *, api_request, get_qrcode, tg_token, username):
    lifecycle = {
        'message_id': message.message_id,
        'message_date': int(message.date.timestamp()),
        'attempt_id': str(uuid4()),
    }
    if message.video_chat_scheduled:
        lifecycle.update(
            kind='scheduled', scheduled_at=int(message.video_chat_scheduled.start_date.timestamp()),
        )
    elif message.video_chat_started:
        lifecycle['kind'] = 'started'
    else:
        lifecycle['kind'] = 'ended'

    chat_id = message.chat.id
    async with _chat_locks.setdefault(chat_id, asyncio.Lock()):
        for attempt in range(2):
            event = await _request(api_request, tg_token, chat_id, **lifecycle)
            if not event.get('event_id'):
                return
            event_id = UUID(str(event['event_id']))
            link, keyboard = vote_link(username, event_id)
            caption = f"{_titles[event['status']]}\n\n{link}"
            if not event.get('should_post'):
                if event.get('post_message_id'):
                    await _edit_card(message, event['post_message_id'], caption, keyboard)
                return

            report = {'event_id': str(event_id), 'claim_token': event['claim_token']}
            try:
                qr = await get_qrcode({'username': 'videovote'}, link)
                photo = BufferedInputFile(qr.getvalue(), filename=qr.name)
                await _request(api_request, tg_token, chat_id, kind='sending', **report)
            except Exception as error:
                try:
                    await _request(api_request, tg_token, chat_id, kind='failed', **report)
                except Exception as cleanup_error:
                    raise error from cleanup_error
                raise
            try:
                post = await message.answer_photo(photo, caption=caption, reply_markup=keyboard)
            except (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter) as error:
                await _request(api_request, tg_token, chat_id, kind='failed', **report)
                if attempt or not isinstance(error, TelegramRetryAfter):
                    raise
                await asyncio.sleep(error.retry_after)
                continue
            posted = await _request(
                api_request, tg_token, chat_id, kind='posted',
                post_message_id=post.message_id, **report,
            )
            if posted.get('event_id') == event['event_id'] and posted.get('status') != event['status']:
                await _edit_card(
                    message, post.message_id, f"{_titles[posted['status']]}\n\n{link}", keyboard,
                )
            return
