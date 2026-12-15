# handler_callbacks.py
#
# Сallback реакции

import re, base64, time
from uuid import uuid4

import asyncio

from aiogram import Router, F, html
from aiogram.filters import Command, StateFilter
from aiogram.filters.logic import or_f
from aiogram.types import Message, CallbackQuery, ContentType, \
                          InlineKeyboardMarkup, InlineKeyboardButton, BufferedInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

from handler_bot import is_it_command, MorphAnalyzer

import logging
import settings

from common import Misc, OperationType, KeyboardType, Rcache, MeetId, TgDesc
from common import FSMnewPerson, FSMdelete, FSMgeo

import me
dp, bot, bot_data = me.dp, me.bot, me.bot_data

router = Router()

MSG_STATE_STALE = 'Ввод больше не актуален. Повторите команду и попробуйте снова.'


async def reply_and_clear_state(message: Message, state: FSMContext, text=MSG_STATE_STALE):
    await message.reply(text)
    await state.clear()


async def check_pack_state_or_reply(value, message: Message, state: FSMContext):
    if await Misc.check_none_n_clear(value, state):
        return True
    await message.reply(MSG_STATE_STALE)
    return False

class FSMgender(StatesGroup):
    ask = State()

class FSMmeet(StatesGroup):
    ask_gender = State()
    ask_dob = State()
    ask_tgdesc = State()
    preview = State()

class FSMexistingIOF(StatesGroup):
    ask = State()

class FSMphoto(StatesGroup):
    ask = State()
    remove = State()

class FSMdates(StatesGroup):
    dob = State()
    dod = State()

class FSMcomment(StatesGroup):
    ask = State()

class FSMundelete(StatesGroup):
    ask = State()

class FSMsendMessage(StatesGroup):
    ask = State()

class FSMpersonDesc(StatesGroup):
    ask = State()

class FSMbanking(StatesGroup):
    ask = State()

class FSMbankingBeforeInivite(StatesGroup):
    ask = State()

class FSMaskMoney(StatesGroup):
    ask = State()

@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.CANCEL_ANY,
        KeyboardType.SEP,
        )))
async def cbq_cancel_any(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data() if state else {}
    if (
        data.get('meet_preview_edit')
        and data.get('uuid')
        and data.get('tg_user_sender_id') == callback.from_user.id
    ):
        status_sender, profile_sender = await Misc.post_tg_user(callback.from_user)
        if status_sender == 200 and profile_sender and profile_sender.get('uuid') == data['uuid']:
            await meet_show_preview(state, profile_sender)
            await callback.answer()
            return
    reply_code = Misc.callback_part(callback, 1)
    if reply_code and Misc.CANCEL_BTN_REPLIES.get(reply_code):
        reply = Misc.CANCEL_BTN_REPLIES[reply_code]
    else:
        reply = Misc.MSG_YOU_CANCELLED_INPUT
    await callback.message.answer(reply)
    if state:
        await state.clear()
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMnewPerson.ask))
async def enter_new_person_name(message: Message, state: FSMContext):

    MAX_NUM_CONCIDES = 5

    if message.content_type != ContentType.TEXT:
        await message.reply(
            Misc.MSG_ERROR_TEXT_ONLY + '\n\n' + \
            Misc.PROMPT_NEW_IOF,
            reply_markup=Misc.reply_markup_cancel_row(),
        )
        return
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    if data.get('wait_confirm'):
        await message.reply(
            'Пожалуйста, ответьте на поставленный выше вопрос',
            reply_markup=Misc.reply_markup_cancel_row(),
        )
        return
    first_name = message.text.strip()
    if (re.search(r'^\S*$', first_name)):
        await message.reply(
            'Одной фамилии (или одного имени ?) недостаточно. Пожалуйста, дайте хотя бы имя и фамилию.',
            reply_markup=Misc.reply_markup_cancel_row(),
        )
        return
    status_sender, response_sender = await Misc.post_tg_user(message.from_user)
    if status_sender == 200:
        search_phrase = Misc.text_search_phrase(
            first_name,
            MorphAnalyzer,
        )
        if not search_phrase:
            await message.reply(
                'Странное имя отчество фамилия. Практически пустое.\n\nПовторите, пожалуйста!',
                reply_markup=Misc.reply_markup_cancel_row(),
            )
            return
        status, a_found = await Misc.search_users('query_person', search_phrase)
        await state.update_data(first_name=first_name)
        if status != 200:
            a_found = []
        if a_found:
            len_a_found = len(a_found)
            text = 'Найден человек' if len_a_found == 1 else 'Найдены люди'
            text += f' с ИОФ таким же или похожим на <i>{html.quote(first_name)}</i>:\n\n'
            for f in a_found[:MAX_NUM_CONCIDES]:
                text += f'{html.quote(f["first_name"])}'
                lifetime_years_str = Misc.get_lifetime_years_str(f)
                if lifetime_years_str:
                    text += ', ' + lifetime_years_str
                text += '\n'
            if len_a_found > MAX_NUM_CONCIDES:
                text += f'...\nВсего {len_a_found} человек. Полный список можете получить командой /findperson\n'
            text += f'\nВы уверены, что хотите добавить <i>{html.quote(first_name)}</i> как своего нового собственного?'
            callback_data = Misc.CALLBACK_DATA_KEY_TEMPLATE % dict(
                keyboard_type=KeyboardType.NEW_PERSON_CONFIRM,
                sep=KeyboardType.SEP,
            )
            inline_btn = InlineKeyboardButton(text='Да', callback_data=callback_data)
            reply_markup = InlineKeyboardMarkup(inline_keyboard=[[
                inline_btn, Misc.inline_button_cancel(caption='Нет')
            ]])
            await state.update_data(wait_confirm=True)
            await message.reply(text, reply_markup=reply_markup)
            return
        await state.set_state(FSMnewPerson.ask_gender)
        await new_iof_ask_gender(message, state)
    else:
        await state.clear()
        await message.reply(Misc.MSG_ERROR_API)


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.NEW_PERSON_CONFIRM,
        KeyboardType.SEP,
    )), StateFilter(FSMnewPerson.ask))
async def cbq_new_person_confirm(callback: CallbackQuery, state: FSMContext):
    await state.set_state(FSMnewPerson.ask_gender)
    await callback.answer()
    await new_iof_ask_gender(callback.message, state)


async def new_iof_ask_gender(message: Message, state: FSMContext):
    data = await state.get_data()
    callback_data_template = Misc.CALLBACK_DATA_KEY_TEMPLATE
    callback_data_male = callback_data_template % dict(
        keyboard_type=KeyboardType.NEW_IOF_GENDER_MALE,
        sep=KeyboardType.SEP,
    )
    inline_btn_male = InlineKeyboardButton(text='Муж', callback_data=callback_data_male)
    callback_data_female = callback_data_template % dict(
        keyboard_type=KeyboardType.NEW_IOF_GENDER_FEMALE,
        sep=KeyboardType.SEP,
    )
    inline_btn_female = InlineKeyboardButton(text='Жен', callback_data=callback_data_female)
    reply_markup = InlineKeyboardMarkup(inline_keyboard=[[
        inline_btn_male, inline_btn_female, Misc.inline_button_cancel()
    ]])
    await message.reply(
        '<u>' + data['first_name'] + '</u>:\n\n' + 'Укажите пол', reply_markup=reply_markup,)


@router.callback_query(F.data.regexp(r'^(%s|%s)%s$' % (
        KeyboardType.NEW_IOF_GENDER_MALE, KeyboardType.NEW_IOF_GENDER_FEMALE,
        KeyboardType.SEP,
    )), StateFilter(FSMnewPerson.ask_gender))
async def cbq_gender_new_person(callback: CallbackQuery, state: FSMContext):
    keyboard_type = Misc.callback_int_part(callback, 0)
    if keyboard_type not in (KeyboardType.NEW_IOF_GENDER_MALE, KeyboardType.NEW_IOF_GENDER_FEMALE):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    gender = 'm' if keyboard_type == KeyboardType.NEW_IOF_GENDER_MALE else 'f'
    status_sender, response_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    data = await state.get_data()
    if response_sender['uuid'] == data.get('uuid') and data.get('first_name'):
        payload_iof = dict(
            tg_token=settings.TOKEN,
            owner_id=response_sender['user_id'],
            first_name=data['first_name'],
            gender=gender,
        )
        logging.debug('post iof, payload: %s' % Misc.secret(payload_iof))
        status, response = await Misc.api_request(
            path='/api/profile',
            method='post',
            data=payload_iof,
        )
        logging.debug('post iof, status: %s' % status)
        logging.debug('post iof, response: %s' % response)
        if status == 200:
            await callback.message.reply('Добавлен' if gender == 'm' else 'Добавлена')
            await Misc.show_card(
                profile=response,
                profile_sender=response_sender,
                tg_user_sender=callback.from_user,
            )
    else:
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    await state.clear()
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.GENDER,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_gender_from_card(callback: CallbackQuery, state: FSMContext):
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    response_sender = await Misc.check_owner_by_uuid(owner_tg_user=callback.from_user, uuid=uuid)
    if not response_sender:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    response_uuid = response_sender['response_uuid']
    dict_gender = dict(
        keyboard_type=KeyboardType.GENDER_MALE,
        sep=KeyboardType.SEP,
    )
    callback_data_template = Misc.CALLBACK_DATA_KEY_TEMPLATE
    inline_button_male = InlineKeyboardButton(text='Муж', callback_data=callback_data_template % dict_gender)
    dict_gender.update(keyboard_type=KeyboardType.GENDER_FEMALE)
    inline_button_female = InlineKeyboardButton(text='Жен', callback_data=callback_data_template % dict_gender)
    await state.set_state(FSMgender.ask)
    await state.update_data(
        uuid=uuid,
        card_message_id=card_message_id,
        card_type=card_type,
    )
    your = '' if response_uuid['owner'] else 'Ваш '
    prompt_gender = (
        f'<b>{response_uuid["first_name"]}</b>.\n\n'
        f'Уточните {your}пол:'
    )
    reply_markup = InlineKeyboardMarkup(inline_keyboard=[[
        inline_button_male, inline_button_female, Misc.inline_button_cancel()
    ]])
    await callback.message.reply(
        prompt_gender,
        reply_markup=reply_markup,
    )
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMgender.ask))
async def got_gender_text(message: Message, state: FSMContext):
    if await is_it_command(message, state):
        return
    await message.reply(
        (
            'Ожидается выбор пола, нажатием одной из кнопок, в сообщении выше.\n\n'
            'Или отмените выбор пола, нажав сейчас <u>Отмена</u>'
        ),
        reply_markup=Misc.reply_markup_cancel_row(),
    )


@router.callback_query(F.data.regexp(r'^(%s|%s)%s$' % (
        KeyboardType.GENDER_MALE, KeyboardType.GENDER_FEMALE,
        KeyboardType.SEP,
    )), StateFilter(FSMgender.ask))
async def cbq_gender_from_state(callback: CallbackQuery, state: FSMContext):
    keyboard_type = Misc.callback_int_part(callback, 0)
    if keyboard_type not in (KeyboardType.GENDER_MALE, KeyboardType.GENDER_FEMALE):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    status_sender, response_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    data = await state.get_data()
    if not data.get('uuid'):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    response_sender = await Misc.check_owner_by_uuid(owner_tg_user=callback.from_user, uuid=data['uuid'])
    if not response_sender:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    gender = 'm' if keyboard_type == KeyboardType.GENDER_MALE else 'f'
    status, response = await Misc.put_user_properties(
        uuid=data['uuid'],
        gender=gender,
    )
    if status == 200 and response:
        s_gender = 'мужской' if gender == 'm' else 'женский'
        deeplink = Misc.get_deeplink_with_name(response)
        await callback.message.reply(
            text= f'{deeplink}\nУстановлен пол: {s_gender}',
        )
        if data.get('card_type') == Misc.CARD_TYPE_MEET:
            await Misc.show_edit_meet(
                callback.from_user.id,
                response,
            )
    await state.clear()
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.LOCATION,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_location(callback: CallbackQuery, state: FSMContext):
    """
    Действия по местоположению

    На входе строка:
        <KeyboardType.LOCATION>             # 0
        <KeyboardType.SEP>
        uuid                                # 1
        <KeyboardType.SEP>
    """
    tg_user_sender = callback.from_user
    code = Misc.parse_callback_data(callback, KeyboardType.LOCATION, min_parts=2)
    if not code or not code[1]:
        await Misc.answer_callback_notice(callback)
        return
    uuid = code[1]
    if not await Misc.check_owner_by_uuid(owner_tg_user=callback.from_user, uuid=uuid):
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await callback.answer()
    await Misc.prompt_location(callback.message, state, uuid=uuid)


async def meet_quest_gender(state):
    data = await state.get_data()
    callback_data_template = Misc.CALLBACK_DATA_KEY_TEMPLATE
    callback_data_male = callback_data_template % dict(
        keyboard_type=KeyboardType.MEET_GENDER_MALE,
        sep=KeyboardType.SEP,
    )
    inline_btn_male = InlineKeyboardButton(text='Муж', callback_data=callback_data_male)
    callback_data_female = callback_data_template % dict(
        keyboard_type=KeyboardType.MEET_GENDER_FEMALE,
        sep=KeyboardType.SEP,
    )
    inline_btn_female = InlineKeyboardButton(text='Жен', callback_data=callback_data_female)
    await bot.send_message(
        chat_id=data['tg_user_sender_id'],
        text='Укажите Ваш пол',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[inline_btn_male, inline_btn_female, Misc.inline_button_cancel()]]),
        reply_to_message_id=data['message_id'],
    )


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMmeet.ask_gender))
async def meet_got_gender_text(message: Message, state: FSMContext):
    if await is_it_command(message, state):
        return
    await message.reply(
        Misc.PROMPT_MESSAGE_INSTEAD_OF_GENDER,
        reply_markup=Misc.reply_markup_cancel_row(),
    )


async def meet_quest_dob(state, error_message=None):
    data = await state.get_data()
    text = f'Напишите мне Вашу дату рождения, ' + Misc.PROMPT_DATE_FORMAT
    if error_message:
        text = f'{error_message}\n\n{text}'
    await bot.send_message(
        chat_id=data['tg_user_sender_id'],
        text=text,
        reply_markup=Misc.reply_markup_cancel_row(),
    )


async def meet_quest_bank(state):
    data = await state.get_data()
    await bot.send_message(
        chat_id=data['tg_user_sender_id'],
        text = (
                'Напишите мне сообщение с реквизитами для получения '
                'благодарственных пожертвований от других пользователей'
        ),
        reply_markup=Misc.reply_markup_cancel_row(),
    )


async def meet_quest_tgdesc(state):
    data = await state.get_data()
    await state.update_data(uuid_pack=str(uuid4()))
    await bot.send_message(
        chat_id=data['tg_user_sender_id'],
        text=Misc.PROMPT_USER_DESC,
        reply_markup=Misc.reply_markup_cancel_row(),
    )


async def meet_quest_location(state, profile):
    data = await state.get_data()
    coordinates = Misc.valid_coordinates(profile.get('latitude'), profile.get('longitude'))
    text = Misc.MSG_LOCATION
    buttons = []
    if coordinates:
        place = html.quote(profile.get('address') or '%.6f, %.6f' % coordinates)
        text += '\n\nСейчас: %s' % place
        buttons.append([InlineKeyboardButton(
            text='Использовать это место',
            callback_data=Misc.CALLBACK_DATA_KEY_TEMPLATE % dict(
                keyboard_type=KeyboardType.MEET_LOCATION_USE,
                sep=KeyboardType.SEP,
            ),
        )])
    buttons.append([InlineKeyboardButton(
        text='Пропустить',
        callback_data=Misc.CALLBACK_DATA_KEY_TEMPLATE % dict(
            keyboard_type=KeyboardType.MEET_LOCATION_SKIP, sep=KeyboardType.SEP,
        ),
    )])
    buttons.append([Misc.inline_button_cancel()])
    await state.update_data(meet_location_preview=True, uuid=profile.get('uuid') or data.get('uuid'))
    await state.set_state(FSMgeo.geo)
    await bot.send_message(
        chat_id=data['tg_user_sender_id'],
        text=text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        reply_to_message_id=data.get('message_id'),
    )


async def meet_show_preview(state, profile):
    data = await state.get_data()
    data.pop('meet_preview_edit', None)
    await state.set_data(data)
    await state.set_state(FSMmeet.preview)
    await Misc.show_edit_meet(
        data['tg_user_sender_id'],
        profile,
        preview=True,
    )


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        f'{KeyboardType.MEET_LOCATION_USE}|{KeyboardType.MEET_LOCATION_CHANGE}|{KeyboardType.MEET_LOCATION_SKIP}',
        KeyboardType.SEP,
    )), StateFilter(FSMgeo.geo))
@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        f'{KeyboardType.MEET_LOCATION_USE}|{KeyboardType.MEET_LOCATION_CHANGE}|{KeyboardType.MEET_LOCATION_SKIP}',
        KeyboardType.SEP,
    )), StateFilter(FSMmeet.preview))
async def cbq_meet_location(callback: CallbackQuery, state: FSMContext):
    action = Misc.callback_int_part(callback, 0)
    if action not in (KeyboardType.MEET_LOCATION_USE, KeyboardType.MEET_LOCATION_CHANGE, KeyboardType.MEET_LOCATION_SKIP):
        await Misc.answer_callback_notice(callback)
        return
    data = await state.get_data()
    status_sender, profile_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200 or profile_sender.get('uuid') != data.get('uuid'):
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if action == KeyboardType.MEET_LOCATION_USE and not Misc.valid_coordinates(
        profile_sender.get('latitude'), profile_sender.get('longitude')
    ):
        await callback.answer()
        await meet_quest_location(state, profile_sender)
        return
    await callback.answer()
    if action in (KeyboardType.MEET_LOCATION_USE, KeyboardType.MEET_LOCATION_SKIP):
        await state.update_data(meet_location_skipped=action == KeyboardType.MEET_LOCATION_SKIP)
        await meet_show_preview(state, profile_sender)
    else:
        await state.update_data(meet_location_preview=True)
        await Misc.prompt_location(callback.message, state, uuid=profile_sender['uuid'])


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMmeet.ask_tgdesc))
async def process_message_meet_tgdesc(message: Message, state: FSMContext):
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    status, response, is_first = await do_get_user_desc(message, state)
    if status == 200:
        if not is_first:
            return
        key = (
            f'{Rcache.USER_DESC_PREFIX}{Rcache.KEY_SEP}'
            f'{data["uuid_pack"]}'
        )
        if not await check_pack_state_or_reply(await Misc.redis_wait_last_in_pack(key), message, state):
            return
        data.update(tgdesc_first=is_first)
        logging.info(f'MEET_LOG: {data["first_name"]} ({data["username"]}) entered description')
        if data.get('meet_preview'):
            await meet_quest_location(state, response)
        else:
            await state.clear()
            await meet_do_or_revoke(data)


@router.message(F.text, F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMmeet.ask_dob))
async def process_message_meet_dob(message: Message, state: FSMContext):
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    uuid = data.get('uuid')
    if not uuid:
        await reply_and_clear_state(message, state)
        return
    status_from, profile_from = await Misc.post_tg_user(message.from_user)
    if status_from != 200 or profile_from.get('uuid') != uuid:
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    dob = message.text.strip()
    status, response = await Misc.api_request(
        path='/api/check/date',
        method='get',
        params=dict(date=dob, min_age='10', max_age='100')
    )
    if status == 400:
        await meet_quest_dob(state, error_message=response['message'])
        return
    status, response = await Misc.put_user_properties(
        uuid=data['uuid'],
        dob=dob,
    )
    if status == 400:
        await meet_quest_dob(state, error_message=response['message'])
    elif status == 200:
        logging.info(f'MEET_LOG: {profile_from["first_name"]} ({profile_from["username"]}) entered valid dob')
        await state.update_data(dob=dob)
        if not data['has_tgdesc']:
            await state.set_state(FSMmeet.ask_tgdesc)
            await meet_quest_tgdesc(state)
        else:
            data.update(dob=dob)
            if data.get('meet_preview'):
                await meet_quest_location(state, response)
            else:
                await state.clear()
                await meet_do_or_revoke(data)
    else:
        await reply_and_clear_state(message, state, Misc.MSG_ERROR_API)


def _parse_meet_action_callback(callback):
    code = Misc.parse_callback_data(callback, min_parts=2)
    if not code or code[0] not in (str(KeyboardType.MEET_DO), str(KeyboardType.MEET_REVOKE)):
        return None
    username_from = code[1]
    if not re.search(Misc.RE_SID, username_from or ''):
        return None
    username_inviter = code[2] if len(code) > 2 else ''
    if username_inviter and not re.search(Misc.RE_SID, username_inviter):
        return None
    return int(code[0]), username_from, username_inviter


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        f'{KeyboardType.MEET_DO}|{KeyboardType.MEET_REVOKE}',
        KeyboardType.SEP,
        # sid_from         # 1
        # KeyboardType.SEP,
        # sid_to           # 2
    )), StateFilter(None))
async def cbq_meet_do_or_revoke(callback: CallbackQuery, state: FSMContext):
    parsed = _parse_meet_action_callback(callback)
    if not parsed:
        await Misc.answer_callback_notice(callback)
        return
    what, username_from, username_inviter = parsed
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from != 200 or profile_from.get('username') != username_from:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if not profile_from['is_active']:
        await callback.message.reply(Misc.MSG_NOT_SENDER_NOT_ACTIVE)
        await callback.answer()
        return
    text_scram = ''
    if profile_from['did_meet'] and what == KeyboardType.MEET_DO:
        text_scram = 'Вы участвуете в игре знакомств. Выход из игры: посредством команды /meet'
    elif not profile_from['did_meet'] and what == KeyboardType.MEET_REVOKE:
        text_scram = 'Вы и так не участвуете в игре знакомств. Для участия: команда /meet'
    if text_scram:
        await callback.message.reply(text=text_scram)
        return
    data = dict(
        what=what,
        uuid=profile_from['uuid'],
        username_from=profile_from['username'],
        username=profile_from['username'],
        first_name=profile_from['first_name'],
        username_inviter=username_inviter,
        gender=profile_from['gender'],
        dob=profile_from['dob'],
        latitude=profile_from['latitude'],
        longitude=profile_from['longitude'],
        has_bank=profile_from['has_bank'],
        bank='',
        has_tgdesc=profile_from['has_tgdesc'],
        meet_preview=what == KeyboardType.MEET_DO,
        meet_location_skipped=False,
        tg_user_sender_id=callback.from_user.id,
        message_id=callback.message.message_id,
    )
    await callback.answer()
    if what == KeyboardType.MEET_DO:
        logging.info(f'MEET_LOG: {profile_from["first_name"]} ({profile_from["username"]}) accepted meet game invitation')
        next_proc = None
        if not profile_from['gender']:
            await state.set_state(FSMmeet.ask_gender)
            next_proc = meet_quest_gender
        elif not profile_from['dob']:
            await state.set_state(FSMmeet.ask_dob)
            next_proc = meet_quest_dob
        elif not profile_from['has_tgdesc']:
            await state.set_state(FSMmeet.ask_tgdesc)
            next_proc = meet_quest_tgdesc
        if next_proc:
            await state.update_data(**data)
            await next_proc(state)
            return
    if what == KeyboardType.MEET_DO:
        await state.update_data(**data)
        await meet_quest_location(state, profile_from)
    else:
        await state.clear()
        await meet_do_or_revoke(data)


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        f'{KeyboardType.MEET_PREVIEW_PUBLISH}|{KeyboardType.MEET_PREVIEW_EDIT}',
        KeyboardType.SEP,
    )), StateFilter(FSMmeet.preview))
async def cbq_meet_preview(callback: CallbackQuery, state: FSMContext):
    action = Misc.callback_int_part(callback, 0)
    if action not in (KeyboardType.MEET_PREVIEW_PUBLISH, KeyboardType.MEET_PREVIEW_EDIT):
        await Misc.answer_callback_notice(callback)
        return
    data = await state.get_data()
    status_sender, profile_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200 or profile_sender.get('uuid') != data.get('uuid'):
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if action == KeyboardType.MEET_PREVIEW_EDIT:
        await state.update_data(meet_preview_edit=True)
        await state.set_state(FSMmeet.ask_gender)
        await callback.answer()
        await meet_quest_gender(state)
        return
    if not data.get('meet_location_skipped') and not Misc.valid_coordinates(profile_sender.get('latitude'), profile_sender.get('longitude')):
        await callback.answer()
        await meet_quest_location(state, profile_sender)
        return
    status, _response = await meet_do_or_revoke(data)
    if status == 200:
        await state.clear()
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        f'{KeyboardType.MEET_GENDER_FEMALE}|{KeyboardType.MEET_GENDER_MALE}',
        KeyboardType.SEP,
    )), StateFilter(FSMmeet.ask_gender))

async def cbq_meet_ask_gender(callback: CallbackQuery, state: FSMContext):
    keyboard_type = Misc.callback_int_part(callback, 0)
    if keyboard_type not in (KeyboardType.MEET_GENDER_MALE, KeyboardType.MEET_GENDER_FEMALE):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    status_sender, response_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    data = await state.get_data()
    if not data.get('uuid'):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    if data.get('uuid') != response_sender['uuid']:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    gender = 'm' if keyboard_type == KeyboardType.MEET_GENDER_MALE else 'f'
    status, response = await Misc.put_user_properties(
        uuid=response_sender['uuid'],
        gender=gender,
    )
    await state.update_data(gender=gender)
    logging.info(f'MEET_LOG: {response_sender["first_name"]} ({response_sender["username"]}) entered gender: "{gender}"')
    data = await state.get_data()
    next_proc = None
    if not response_sender['dob']:
        await state.set_state(FSMmeet.ask_dob)
        next_proc = meet_quest_dob
    elif not data['has_tgdesc']:
        await state.set_state(FSMmeet.ask_tgdesc)
        next_proc = meet_quest_tgdesc
    await callback.answer()
    if next_proc:
        await next_proc(state)
    else:
        data.update(gender=gender)
        if data.get('meet_preview'):
            await meet_quest_location(state, response or response_sender)
        else:
            await state.clear()
            await meet_do_or_revoke(data)


async def meet_do_or_revoke(data):
    did_meet = '1' if data['what'] == KeyboardType.MEET_DO else ''
    if not did_meet or ('tgdesc_first' not in data) or data['tgdesc_first']:
        parms = dict(did_meet=did_meet)
        if data['what'] == KeyboardType.MEET_DO:
            fields = ['uuid', 'username_inviter', 'gender', 'dob',]
            if data.get('bank'):
                fields.append('bank')
        else:
            fields = ('uuid', 'username_inviter',)
        for k in fields:
            if k in data:
                parms[k] = data[k]
        status, response = await Misc.put_user_properties(**parms)
        if status == 200:
            reply_markup = None
            if did_meet:
                logging.info(f'MEET_LOG: {data["first_name"]} ({data["username"]}) entered the game')
                await Misc.show_edit_meet(data['tg_user_sender_id'], response)
            else:
                await bot.send_message(
                    data['tg_user_sender_id'],
                    text=(
                        'Вы вышли из игры знакомств. Нам вас будет не хватать\n\n'
                        'Для возврата к игре выберите в меню бота или напишите команду /meet\n'
                    ),
                    reply_markup=reply_markup,
                )
        elif status == 400 and response.get('message'):
            await bot.send_message(
                data['tg_user_sender_id'],
                text=f'Ошибка ввода данных: {response["message"]}'
            )
        return status, response
    return None, None


async def send_qr(profile, tg_user):
    meet_id = await MeetId.meetId_by_profile(profile)
    if meet_id:
        url = Misc.get_start_deeplink(f'm-{meet_id}', https=True)
        link = Misc.get_html_a(url, 'Вход...')
        caption = f'Приглашение в игру знакомств! Перешлите знакомым без половины! {link}'
        bytes_io = await Misc.get_qrcode(profile, url)
        await bot.send_photo(
            chat_id=tg_user.id,
            photo=BufferedInputFile(bytes_io.getvalue(), filename=bytes_io.name),
            caption=caption,
        )


async def put_banking(message, state):
    status, response = None, None
    data = await state.get_data()
    if (uuid := data.get('uuid')) and \
       (response_check := await Misc.check_owner_by_uuid(message.from_user, uuid, check_own_only=True)):
        status, response = await Misc.api_request(
            path='/api/addkey',
            method='post',
            json=dict(
                tg_token=settings.TOKEN,
                keytype_id=Misc.BANKING_DETAILS_ID,
                owner_uuid=response_check['uuid'],
                user_uuid=response_check['uuid'],
                keys=[message.text.strip()],
        ))
    return status, response


async def quest_bank_after_invite(message, state, prefix=''):
    inline_btn_pass = InlineKeyboardButton(
        text='Пропустить',
        callback_data=Misc.CALLBACK_DATA_KEY_TEMPLATE % dict(
        keyboard_type=KeyboardType.MEET_INVITE_BANK_PASS,
        sep=KeyboardType.SEP,
    ))
    text= (
        'Чтобы получать добровольные дары - в благодарность за приглашения в игру - '
        'напишите Ваши Реквизиты платежей для переводов'
    )
    if prefix:
        text = prefix + '\n\n' + text
    await message.reply(
        text= text,
        reply_markup= InlineKeyboardMarkup(inline_keyboard=[ [inline_btn_pass] ])
    )

@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.MEET_INVITE_BANK_PASS,
        KeyboardType.SEP,
    )), StateFilter(FSMbankingBeforeInivite.ask))
async def cbq_meet_invite_pass_banking(callback: CallbackQuery, state: FSMContext):
    status, profile = await Misc.post_tg_user(callback.from_user)
    if status == 200:
        await send_qr(profile, callback.from_user)
    await callback.answer()
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.MEET_INVITE,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_meet_invite(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    if callback.message is None:
        return

    chat_id = callback.message.chat.id
    status, profile = await Misc.post_tg_user(callback.from_user)
    if status != 200:
        await bot.send_message(chat_id, Misc.MSG_ERROR_API)
        return

    status, invitation = await Misc.api_request(
        path='/api/group/evening/dating/invite/bot/',
        method='post',
        data=dict(tg_token=settings.TOKEN, tg_uid=callback.from_user.id),
    )
    if status != 200 or not isinstance(invitation, dict) or not invitation.get('url'):
        await bot.send_message(chat_id, Misc.MSG_ERROR_API)
        return

    url = invitation['url']
    bytes_io = await Misc.get_qrcode(profile, url)
    await bot.send_photo(
        chat_id=chat_id,
        photo=BufferedInputFile(bytes_io.getvalue(), filename=bytes_io.name),
        caption=f"Приглашение в игру знакомств! {Misc.get_html_a(url, 'Открыть Meetgame')}",
    )


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMbankingBeforeInivite.ask))
async def process_message_banking_after_invite(message: Message, state: FSMContext):
    if (message.content_type != ContentType.TEXT) or not message.text.strip():
        await quest_bank_after_invite(message, state, prefix='Это не Реквизиты платежей')
        return
    if await is_it_command(message, state):
        return
    status, response = await put_banking(message, state)
    if status == 200:
        await send_qr(response, message.from_user)
    else:
        await message.reply(Misc.MSG_ERROR_API)
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.TRUST_THANK,
        KeyboardType.SEP,
    )),
    StateFilter(None)
)
async def cbq_attitude(callback: CallbackQuery, state: FSMContext):
    """
    Действия по нажатию кнопок доверия, недоверия, не знакомы

    На входе строка:
        <KeyboardType.TRUST_THANK>          # 0
        <KeyboardType.SEP>
        <operation_type_id>                 # 1
        <KeyboardType.SEP>
        <user_uuid_to (без знаков -)>       # 2
        <KeyboardType.SEP>
        <message_to_forward_id>             # 3
        <KeyboardType.SEP>
        <card_type>                         # 4,
                    '1':    отправлено из карточки после благодарности
                    '2':    отправлено из карточки вместе с описанием
        <KeyboardType.SEP>
    """
    try:
        code = Misc.parse_callback_data(callback, KeyboardType.TRUST_THANK, min_parts=3)
        if not code:
            raise ValueError
        try:
            operation_type_id=int(code[1])
        except (ValueError, IndexError,):
            raise ValueError
        uuid = Misc.uuid_from_text(code[2], unstrip=True)
        if not uuid:
            raise ValueError
        try:
            message_to_forward_id = int(code[3])
        except (ValueError, IndexError,):
            message_to_forward_id = None
        try:
            card_type = code[4]
            is_thank_card = code[4] == '1'
        except (IndexError,):
            is_thank_card = False
        message = callback.message
        group_member = \
            message.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and \
            dict(
                    group_chat_id=message.chat.id,
                    group_title=message.chat.title,
                    group_type=message.chat.type,
                    group_username=getattr(message.chat, 'username', None) or '',
            ) \
            or None
        tg_user_sender = callback.from_user
        status_sender, profile_sender = await Misc.post_tg_user(
            tg_user_sender,
            did_bot_start=message.chat.type == ChatType.PRIVATE,
        )
        if status_sender != 200:
            await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
            return
        if not operation_type_id or operation_type_id not in (
                OperationType.TRUST,
                OperationType.MISTRUST, OperationType.NULLIFY_ATTITUDE,
                OperationType.ACQ, OperationType.THANK,
            ):
            raise ValueError
        status_to, profile_to = await Misc.get_user_by_uuid(uuid)
        if status_to != 200:
            raise ValueError
    except ValueError:
        await Misc.answer_callback_notice(callback)
        return

    if profile_sender['uuid'] == profile_to['uuid']:
        text_same = 'Операция на себя не позволяется'
        if group_member:
            if operation_type_id == OperationType.TRUST:
                text_same ='Доверие самому себе не предусмотрено'
            try:
                await bot.answer_callback_query(
                        callback.id,
                        text=text_same,
                        show_alert=True,
                     )
            except TelegramBadRequest:
                pass
        else:
            await message.reply(text_same,)
        await callback.answer()
        return

    data = dict(
        tg_user_sender=tg_user_sender,
        profile_from = profile_sender,
        profile_to = profile_to,
        operation_type_id = operation_type_id,
        callback=callback,
        message_to_forward_id = message_to_forward_id,
        group_member=group_member,
        is_thank_card=is_thank_card,
        state=state,
    )
    if group_member:
        group_member.update(user_tg_uid=tg_user_sender.id)
    await Misc.put_attitude(data)
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.CANCEL_THANK,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_cancel_thank(callback: CallbackQuery, state: FSMContext):
    journal_id = Misc.callback_int_part(callback, 1)
    if not journal_id:
        await Misc.answer_callback_notice(callback)
        return
    payload = dict(tg_token=settings.TOKEN, journal_id=journal_id)
    logging.debug('cancel thank in api, payload: %s' % Misc.secret(payload))
    status, response = await Misc.api_request(
        path='/api/cancel_thank',
        method='delete',
        json=payload
    )
    logging.debug('cancel thank in api, status: %s' % status)
    logging.debug('cancel thank in api, response: %s' % response)
    reply_markup = callback.message.reply_markup
    if status == 200:
        text = 'Благодарность отменена'
        reply_markup = None
    elif status == 400:
        text = callback.message.text + '\n\n' + response['message']
    else:
        text = callback.message.text + '\n\n' + Misc.MSG_ERROR_API
    try:
        await callback.message.edit_text(text=text, reply_markup=reply_markup,)
    except TelegramBadRequest:
        pass
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.IOF,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_existing_iof(callback: CallbackQuery, state: FSMContext):
    """
    Заменить имя, фамилию, отчество или название организации
    """
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    response_sender = await Misc.check_owner_by_uuid(owner_tg_user=callback.from_user, uuid=uuid)
    if not response_sender:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    response_uuid = response_sender['response_uuid']
    await state.set_state(FSMexistingIOF.ask)
    await state.update_data(
        uuid=uuid,
        is_org=response_uuid['is_org'],
        card_message_id=card_message_id,
        card_type=card_type,
    )
    if response_uuid['is_org']:
        text = 'Укажите для\n\n%(name)s\n\nдругое название'
    elif card_type == Misc.CARD_TYPE_MEET:
        text = 'Укажите имя для %(name)s'
    else:
        text = (
            "Укажите для\n\n%(name)s\n\nдругие имя отчество и фамилию - "
            "в одной строке, например: 'Иван Иванович Иванов'"
        )
    text = text % dict(name=response_uuid['first_name'])
    await bot.send_message(
        callback.from_user.id,
        text,
        reply_markup=Misc.reply_markup_cancel_row(),
    )
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMexistingIOF.ask))
async def process_existing_iof(message: Message, state: FSMContext):
    if message.content_type != ContentType.TEXT:
        await message.reply(Misc.MSG_ERROR_TEXT_ONLY, reply_markup=Misc.reply_markup_cancel_row())
        return
    if await is_it_command(message, state):
        return
    first_name = Misc.strip_text(message.text)
    data = await state.get_data()
    uuid = data.get('uuid')
    if not uuid:
        await reply_and_clear_state(message, state)
        return
    response_sender = await Misc.check_owner_by_uuid(
        owner_tg_user=message.from_user,
        uuid=uuid
    )
    if not response_sender:
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    status, response = await Misc.put_user_properties(
        uuid=uuid,
        first_name=first_name,
    )
    if status == 200:
        await message.reply('Изменено')
        if data.get('card_type') == Misc.CARD_TYPE_MEET:
            await Misc.show_edit_meet(
                message.from_user.id,
                response,
            )
        else:
            await Misc.show_card(
                profile=response,
                profile_sender=response_sender,
                tg_user_sender=message.from_user,
            )
    elif status == 400 and response and response.get('message'):
        await message.reply(f'Ошибка!\n{response["message"]}')
    else:
        await message.reply(Misc.MSG_ERROR_API)
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.PHOTO,       # 0
        KeyboardType.SEP,
        # uuid, кому              # 1
        # KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_photo(callback: CallbackQuery, state: FSMContext):
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    inline_button_cancel = Misc.inline_button_cancel()
    await state.set_state(FSMphoto.ask)
    await state.update_data(
        uuid=uuid,
        card_message_id=card_message_id,
        card_type=card_type,
    )
    prompt_photo = Misc.PROMPT_PHOTO
    status, response = await Misc.get_user_by_uuid(uuid)
    if status == 200 and Misc.is_photo_downloaded(response):
        prompt_photo += '\n' + Misc.PROMPT_PHOTO_REMOVE
        callback_data_remove = Misc.CALLBACK_DATA_UUID_TEMPLATE % dict(
            keyboard_type=KeyboardType.PHOTO_REMOVE,
            sep=KeyboardType.SEP,
            uuid=uuid,
        )
        inline_btn_remove = InlineKeyboardButton(
            text='Удалить',
            callback_data=callback_data_remove,
        )
        buttons = [[inline_button_cancel, inline_btn_remove]]
    else:
        buttons = [[inline_button_cancel]]
    await callback.message.reply(prompt_photo, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMphoto.ask))
async def process_photo(message: Message, state: FSMContext):
    msg_error = '<b>Ошибка</b>. Фото не внесено.\n'
    if message.content_type != ContentType.PHOTO or \
       message.photo[-1].file_size > settings.DOWNLOAD_PHOTO_MAX_SIZE * 1024 * 1024:
        await message.reply(
            Misc.MSG_ERROR_PHOTO_ONLY,
            reply_markup=Misc.reply_markup_cancel_row(),
        )
        return
    data = await state.get_data()
    if response_check := await Misc.check_owner_by_uuid(owner_tg_user=message.from_user, uuid=data.get('uuid')):
        image = await Misc.get_file_bytes(message.photo[-1])
        image = base64.b64encode(image).decode('UTF-8')
        status_put, response_put = await Misc.put_user_properties(
            uuid=data['uuid'],
            photo=image,
        )
        if status_put == 200:
            card_message_id = data.get('card_message_id')
            if data.get('card_type') == Misc.CARD_TYPE_MEET:
                await message.reply(f'Фото внесено')
                await Misc.show_edit_meet(
                    message.from_user.id,
                    response_put,
                )
            else:
                await message.reply(f'{Misc.get_deeplink_with_name(response_put)} : фото внесено')
                await Misc.show_card(response_put, response_check, message.from_user)
        elif status_put == 400:
            if response_put.get('message'):
                await message.reply(msg_error + response_put['message'])
            else:
                await message.reply(msg_error + Misc.MSG_ERROR_API)
        else:
            await message.reply(msg_error + Misc.MSG_ERROR_API)
    else:
        await message.reply(msg_error + Misc.MSG_ERROR_API)
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.PHOTO_REMOVE,      # 0
        KeyboardType.SEP,
        # uuid, кому                    # 1
        # KeyboardType.SEP,
    )), StateFilter(FSMphoto.ask))
async def process_callback_photo_remove(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await state.clear(); await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await state.clear(); await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    inline_btn_remove = InlineKeyboardButton(
        text='Да, удалить',
        callback_data=Misc.CALLBACK_DATA_UUID_TEMPLATE % dict(
            keyboard_type=KeyboardType.PHOTO_REMOVE_CONFIRMED,
            sep=KeyboardType.SEP,
            uuid=uuid,
    ))
    reply_markup = InlineKeyboardMarkup(
        inline_keyboard=[[Misc.inline_button_cancel(), inline_btn_remove]]
    )
    prompt_photo_confirm = (
        'Подтвердите <b>удаление фото</b> у:\n'
        f'<b>{response_check["response_uuid"]["first_name"]}</b>\n'
    )
    await state.set_state(FSMphoto.remove)
    await callback.message.reply(prompt_photo_confirm, reply_markup=reply_markup)
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.PHOTO_REMOVE_CONFIRMED,      # 0
        KeyboardType.SEP,
        # uuid, кому                    # 1
        # KeyboardType.SEP,
    )), StateFilter(FSMphoto.remove))
async def cbq_photo_remove_confirmed(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await state.clear(); await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await state.clear(); await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    logging.debug('put (remove) photo: post tg_user data')
    status_put, response_put = await Misc.put_user_properties(
        photo='',
        uuid=uuid,
    )
    msg_error = '<b>Ошибка</b>. Фото не удалено.\n'
    if status_put == 200:
        data = await state.get_data()
        if data.get('card_type') == Misc.CARD_TYPE_MEET:
            await callback.message.reply(f'{html.quote(response_check["response_uuid"]["first_name"])} : фото удалено')
            await Misc.show_edit_meet(
                callback.from_user.id,
                response_put,
            )
        else:
            await callback.message.reply(f'{Misc.get_deeplink_with_name(response_put)} : фото удалено')
            await Misc.show_card(response_put, response_check, callback.from_user)
    elif status_put == 400:
        if response_put.get('message'):
            await callback.message.reply(msg_error + response_put['message'])
        else:
            await callback.message.reply(msg_error + Misc.MSG_ERROR_API)
    else:
        await callback.message.reply(msg_error + Misc.MSG_ERROR_API)
    await state.clear()
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.DATES,
        KeyboardType.SEP,
        # uuid, кому                    # 1
        # KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_dates(callback: CallbackQuery, state: FSMContext):
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    response_uuid = response_check['response_uuid']
    his_her = Misc.his_her(response_uuid) if response_uuid['owner'] else 'Ваш'
    title_dob_unknown = 'Не знаю'
    buttons = []
    prompt_dob = (
        f'<b>{response_uuid["first_name"]}</b>\n\n'
        f'Укажите {his_her} день рождения '
    ) + Misc.PROMPT_DATE_FORMAT
    if not card_message_id:
        if not response_uuid['owner']:
            prompt_dob += (
                f'\n\nЕсли хотите скрыть дату своего рождения '
                f'или в самом деле не знаете, когда Ваш день рождения, нажмите <u>{title_dob_unknown}</u>'
            )
        inline_button_dob_unknown = InlineKeyboardButton(
            text=title_dob_unknown, callback_data=Misc.CALLBACK_DATA_UUID_TEMPLATE % dict(
            keyboard_type=KeyboardType.DATES_DOB_UNKNOWN,
            sep=KeyboardType.SEP,
            uuid=uuid,
        ))
        buttons = [inline_button_dob_unknown]
    reply_markup = InlineKeyboardMarkup(
        inline_keyboard=[ buttons + [Misc.inline_button_cancel()]]
    )
    await state.set_state(FSMdates.dob)
    await state.update_data(
        uuid=uuid,
        card_message_id=card_message_id,
        card_type=card_type,
    )
    await callback.message.reply(
        prompt_dob,
        reply_markup=reply_markup,
    )
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.DATES_DOB_UNKNOWN,
        KeyboardType.SEP,
    )), StateFilter(FSMdates.dob))
async def cbq_dates_dob_unknown(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await state.update_data(dob=None)
    if (profile := response_check['response_uuid'])['owner']:
        await draw_dod(profile, callback.message, state)
    else:
        await put_dates(callback.message, state, callback.from_user)
    await callback.answer()


async def draw_dod(profile, message, state):
    if profile['gender']:
        is_male = profile['gender'] == 'm'
        s_alive = 'Жив' if is_male else 'Жива'
        s_alive_or_dont_know = s_alive + ' или не знаю'
        s_dead = 'Умер' if is_male else 'Умерла'
        s_dead_none_title = s_dead + ', дату не знаю'
        his_her = 'его' if is_male else 'её'
        he_she = 'он' if is_male else 'она'
        prompt_dod = (
            f'<b>{profile["first_name"]}</b>\n\n'
            f'Нажмите <u>{s_alive_or_dont_know}</u>, если {s_alive.lower()} или Вы не знаете, {s_dead.lower()} {he_she} или нет\n\n'
            f'Или нажмите <u>{s_dead_none_title}</u>, если {s_dead.lower()}, но Вы не знаете, когда {he_she} {s_dead.lower()}\n\n'
            f'Или укажите дату {his_her} смерти {Misc.PROMPT_DATE_FORMAT}, если она Вам известна'
        )
    else:
        s_alive = 'Жив(а)'
        s_alive_or_dont_know = 'Жив(а) или не знаю'
        s_dead = 'Умер(ла)'
        s_dead_none_title = s_dead + ', дату не знаю'
        prompt_dod = (
            f'<b>{profile["first_name"]}</b>\n\n'
            f'Нажмите <u>{s_alive_or_dont_know}</u>, если {s_alive.lower()} или Вы не знаете, {s_dead.lower()} или нет\n\n'
            f'Или нажмите <u>{s_dead_none_title}</u>, если {s_dead.lower()}, но Вы не знаете дату смерти\n\n'
            f'Или укажите дату смерти {Misc.PROMPT_DATE_FORMAT}'
        )
    callback_data_template = Misc.CALLBACK_DATA_UUID_TEMPLATE
    dict_callback = dict(
        keyboard_type=KeyboardType.DATES_DOD_NONE,
        sep=KeyboardType.SEP,
        uuid=profile['uuid'],
    )
    inline_button_alive = InlineKeyboardButton(
        text=s_alive_or_dont_know,
        callback_data=callback_data_template % dict_callback
    )
    dict_callback.update(keyboard_type=KeyboardType.DATES_DOD_DEAD)
    inline_button_dead = InlineKeyboardButton(
        text=s_dead_none_title,
        callback_data=callback_data_template % dict_callback
    )
    reply_markup = InlineKeyboardMarkup(
        inline_keyboard=[[inline_button_alive, inline_button_dead, Misc.inline_button_cancel()]]
    )
    await state.set_state(FSMdates.dod)
    await message.reply(
        prompt_dod,
        reply_markup=reply_markup,
    )


async def put_dates(message, state, tg_user_sender):
    data = await state.get_data()
    uuid = data.get('uuid')
    if not uuid:
        await reply_and_clear_state(message, state)
        return
    response_check = await Misc.check_owner_by_uuid(tg_user_sender, uuid)
    if not response_check:
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    dob = data.get('dob') or ''
    dod = data.get('dod') or ''
    is_dead = data.get('is_dead') or dod or ''
    status_put, response_put = await Misc.put_user_properties(
        uuid=uuid,
        dob=dob,
        dod=dod,
        is_dead = '1' if is_dead else '',
    )
    if status_put == 200:
        if data.get('card_type') == Misc.CARD_TYPE_MEET:
            await message.reply(f'Дата рождения изменена')
            await Misc.show_edit_meet(
                message.from_user.id,
                response_put,
            )
        else:
            await Misc.show_card(response_put, response_check, tg_user_sender)
    elif status_put == 400 and response_put.get('message'):
        dates = 'даты' if response_check['response_uuid']['owner'] else 'дату рождения'
        await message.reply(f'Ошибка!\n{response_put["message"]}\n\nНазначайте {dates} по новой')
    else:
        await message.reply(Misc.MSG_ERROR_API)
    await state.clear()


@router.callback_query(F.data.regexp(r'^(%s|%s)%s' % (
        KeyboardType.DATES_DOD_NONE, KeyboardType.DATES_DOD_DEAD,
        KeyboardType.SEP,
    )), StateFilter(FSMdates.dod))
async def cbq_dates_dod_done_or_dead(callback: CallbackQuery, state: FSMContext):
    keyboard_type = Misc.callback_int_part(callback, 0)
    if keyboard_type not in (KeyboardType.DATES_DOD_NONE, KeyboardType.DATES_DOD_DEAD):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    if not await Misc.check_owner_by_uuid(callback.from_user, uuid):
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await state.update_data(
        dod=None,
        is_dead=keyboard_type == KeyboardType.DATES_DOD_DEAD,
    )
    await put_dates(callback.message, state, callback.from_user)
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMdates.dob))
async def process_dob(message: Message, state: FSMContext):
    if (message.content_type != ContentType.TEXT) or \
       not (message_text := Misc.strip_text(message.text)):
        await message.reply(
            Misc.MSG_ERROR_TEXT_ONLY,
            reply_markup=Misc.reply_markup_cancel_row()
        )
        return
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    uuid = data.get('uuid')
    if not uuid:
        await reply_and_clear_state(message, state)
        return
    response_check = await Misc.check_owner_by_uuid(message.from_user, uuid)
    if not response_check:
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    await state.update_data(dob=message_text)
    if (profile := response_check['response_uuid'])['owner']:
        await draw_dod(profile, message, state)
    else:
        await put_dates(message, state, message.from_user)


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMdates.dod))
async def process_dod(message: Message, state: FSMContext):
    if (message.content_type != ContentType.TEXT) or \
       not (message_text := Misc.strip_text(message.text)):
        await message.reply(
            Misc.MSG_ERROR_TEXT_ONLY,
            reply_markup=Misc.reply_markup_cancel_row()
        )
        return
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    uuid = data.get('uuid')
    if not uuid:
        await reply_and_clear_state(message, state)
        return
    if not await Misc.check_owner_by_uuid(message.from_user, uuid):
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    await state.update_data(dod=message_text)
    await put_dates(message, state, message.from_user)


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.COMMENT,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_comment(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await state.set_state(FSMcomment.ask)
    await state.update_data(uuid=uuid)
    await callback.message.reply(
        f'Введите комментарий для:\n{response_check["response_uuid"]["first_name"]}',
        reply_markup=Misc.reply_markup_cancel_row(),
    )
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMcomment.ask))
async def process_comment(message: Message, state: FSMContext):
    if (message.content_type != ContentType.TEXT) or \
       not (message_text := message.text.strip()):
        await message.reply(
            Misc.MSG_ERROR_TEXT_ONLY,
            reply_markup=Misc.reply_markup_cancel_row()
        )
        return
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    uuid = data.get('uuid')
    if not uuid:
        await reply_and_clear_state(message, state)
        return
    response_check = await Misc.check_owner_by_uuid(message.from_user, uuid)
    if not response_check:
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    status_put, response_put = await Misc.put_user_properties(
        uuid=uuid,
        comment=message_text,
    )
    if status_put == 200:
        await message.reply(
            f'{"Изменен" if response_check["response_uuid"]["comment"] else "Добавлен"} комментарий'
        )
        await Misc.show_card(response_put, response_check, message.from_user)
    elif status_put == 400 and response_put and response_put.get('message'):
        await message.reply(f'Ошибка!\n{response_put["message"]}')
    else:
        await message.reply(Misc.MSG_ERROR_API)
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.DELETE_USER,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_delete_user(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    profile = response_check['response_uuid']
    owner = response_check
    if profile['is_active'] or profile['owner']:
        prompt, reply_markup = Misc.message_delete_user(profile, owner)
        await state.set_state(FSMdelete.ask)
        await state.update_data(uuid=uuid, owner_id=owner['user_id'])
        await callback.message.reply(prompt, reply_markup=reply_markup)
    else:
        await callback.message.reply('Профиль уже обезличен')
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.DELETE_USER_CONFIRMED,
        KeyboardType.SEP,
    )), StateFilter(FSMdelete.ask))
async def cbq_delete_user_confirmed(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    # Удаление! Доп. проверки!
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if not data.get('uuid') or not data.get('owner_id') or \
       response_check['response_uuid']['uuid'] != data['uuid'] or uuid != data['uuid']:
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    if response_check['user_id'] != data['owner_id']:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return

    profile = response_check['response_uuid']
    profile_sympa = None
    if profile['r_sympa_username']:
        status_r_sympa, profile_sympa = await Misc.get_user_by_sid(profile['r_sympa_username'])
        if status_r_sympa != 200:
            profile_sympa = None
    if profile['owner']:
        msg_debug = 'delete owned user, '
        msg_deleted = f'Профиль <u>{response_check["response_uuid"]["first_name"]}</u> удалён'
    else:
        msg_debug = 'depersonalize user, '
        msg_deleted = 'Ваш профиль обезличен.'

    payload = dict(tg_token=settings.TOKEN, uuid=uuid, owner_id=data['owner_id'])
    logging.debug(msg_debug + 'payload: %s' % Misc.secret(payload))
    status_delete, response_delete = await Misc.api_request(
        path='/api/profile',
        method='delete',
        data=payload,
    )
    logging.debug(msg_debug + 'status: %s' % status_delete)
    logging.debug(msg_debug + 'response: %s' % response_delete)
    if status_delete == 400:
        await callback.message.reply('Ошибка: %s' % response_delete['message'])
    elif status_delete != 200:
        await callback.message.reply('Неизвестная ошибка')
    else:
        await callback.message.reply(msg_deleted)
        if not profile['owner']:
            await Misc.show_card(response_delete, response_check, callback.from_user)
            if profile_sympa:
                for tgd in profile_sympa['tg_data']:
                    try:
                        await bot.send_message(
                            tgd['tg_uid'],
                            text=(
                                f'Симпатия к Вам отменена. Приглашайте новых игроков '
                                f'и ставьте больше интересов на '
                                f'<a href="{settings.MEET_HOST}">карте</a> - '
                                f'чтобы скорее найти совпадения!'
                        ))
                    except (TelegramBadRequest, TelegramForbiddenError):
                        pass
    await state.clear()
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.UNDELETE_USER,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_undelete_user(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    profile = response_check['response_uuid']
    owner = response_check
    if profile['uuid'] != owner['uuid']:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if profile['is_active']:
        await callback.message.reply('Вы уже восстановлены')
    else:
        prompt = (
            f'<b>{profile["first_name"]}</b>\n'
            '\n'
            'Вы собираетесь <u>восстановить</u> себя и свои данные в системе.\n'
            '\n'
            'Если подтверждаете, то нажмите <u>Продолжить</u>. Иначе <u>Отмена</u>\n'
        )
        inline_btn_go = InlineKeyboardButton(
            text='Продолжить',
            callback_data=Misc.CALLBACK_DATA_UUID_TEMPLATE % dict(
                keyboard_type=KeyboardType.UNDELETE_USER_CONFIRMED,
                uuid=profile['uuid'],
                sep=KeyboardType.SEP,
        ))
        reply_markup = InlineKeyboardMarkup(inline_keyboard=[[inline_btn_go, Misc.inline_button_cancel()]])
        await state.set_state(FSMundelete.ask)
        await callback.message.reply(prompt, reply_markup=reply_markup)
    await callback.answer()

@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.UNDELETE_USER_CONFIRMED,
        KeyboardType.SEP,
    )), StateFilter(FSMundelete.ask))
async def cbq_udelete_user_confirmed(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    response_check = await Misc.check_owner_by_uuid(callback.from_user, uuid)
    if not response_check:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    profile = response_check['response_uuid']
    owner = response_check
    if profile['uuid'] != owner['uuid']:
        await state.clear()
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if profile['is_active']:
        await state.clear()
        await Misc.answer_callback_notice(callback)
        return
    logging.debug('un-depersonalize user')
    status, response = await Misc.post_tg_user(callback.from_user, activate=True)
    if status == 400:
        await callback.message.reply('Ошибка: %s' % response['message'])
    elif status != 200:
        await callback.message.reply('Неизвестная ошибка')
    else:
        await callback.message.reply(
            "Ваш профиль восстановлен."
        )
        status_photo, response_photo = await Misc.update_user_photo(callback.from_user, response)
        if status_photo == 200:
            response = response_photo
        await Misc.show_card(response, response, callback.from_user)
    await state.clear()
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.SEND_MESSAGE,
        KeyboardType.SEP,
    )))
async def cbq_send_message(callback: CallbackQuery, state: FSMContext):
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    status_to, profile_to = await Misc.get_user_by_uuid(uuid, with_owner_tg_data=True)
    if status_to != 200:
        await Misc.answer_callback_notice(callback)
        return
    if not profile_to.get('is_person', not profile_to.get('is_org')):
        await Misc.answer_callback_notice(callback, 'Этому профилю пока нельзя написать')
        return
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from != 200:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await state.clear()
    await state.set_state(FSMsendMessage.ask)
    await state.update_data(
        uuid_pack=str(uuid4()),
        card_message_id=card_message_id,
        card_type=card_type,
        profile_from=profile_from,
        profile_to=profile_to,
    )
    if card_type == Misc.CARD_TYPE_MEET:
        iof_link = html.quote(profile_to['first_name'])
    else:
        iof_link = Misc.get_deeplink_with_name(profile_to)
    await callback.message.reply(
        f'Напишите мне сообщение для передачи <b>{iof_link}</b>',
        reply_markup=Misc.reply_markup_cancel_row(),
    )
    await callback.answer()

@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMsendMessage.ask))
async def process_message_to_send(message: Message, state: FSMContext):
    if await is_it_command(message, state):
        return
    msg_saved = 'Сообщение сохранено'
    msg_delivered = msg_saved
    success = False
    data = await state.get_data()
    if not (data.get('uuid_pack') and data.get('profile_to') and data.get('profile_from')):
        await reply_and_clear_state(message, state)
        return
    profile_to = data['profile_to']; profile_from = data['profile_from']
    if not profile_to.get('is_person', not profile_to.get('is_org')):
        await reply_and_clear_state(message, state, 'Этому профилю нельзя написать')
        return
    key = (
        f'{Rcache.SEND_MESSAGE_PREFIX}{Rcache.KEY_SEP}'
        f'{data["uuid_pack"]}'
    )
    if not await check_pack_state_or_reply(is_first := Misc.redis_is_key_first_up(key), message, state):
        return

    # Возможны варианты с получателем:
    #   - самому себе                               нет смысла отправлять
    #   - своему овнеду                             нет смысла отправлять
    #   - чужому овнеду с владельцем с телеграмом
    #   - чужому овнеду с владельцем без телеграма  нет смысла отправлять
    #   - юзеру с телеграмом
    #   - юзеру без телеграма                       нет смысла отправлять

    # Есть ли смысл отправлять и если есть то кому?
    #
    tg_user_to_tg_data = []
    user_to_delivered_uuid = None
    user_to_delivered_username = None
    if profile_from['uuid'] == profile_to['uuid']:
        # самому себе
        user_to_delivered_uuid = profile_to['uuid']
    elif profile_to['owner'] and profile_to['owner']['uuid'] == profile_from['uuid']:
        # своему овнеду
        pass
    elif profile_to['owner'] and profile_to['owner']['uuid'] != profile_from['uuid']:
        # чужому овнеду: телеграм у него есть?
        if profile_to['owner'].get('tg_data'):
            tg_user_to_tg_data = profile_to['owner']['tg_data']
            user_to_delivered_uuid = profile_to['owner']['uuid']
            user_to_delivered_username = profile_to['owner']['username']
    elif profile_to.get('tg_data'):
        tg_user_to_tg_data = profile_to['tg_data']
        user_to_delivered_uuid = profile_to['uuid']
        user_to_delivered_username = profile_to['username']
    else:
        if is_first:
            await message.reply(msg_saved)
    payload_send_message = dict(
        tg_token=settings.TOKEN,
        user_from_uuid=profile_from['uuid'],
        user_to_uuid=profile_to['uuid'],
        user_to_delivered_uuid=user_to_delivered_uuid,
    )
    payload_send_message.update(TgDesc.from_message(message, data['uuid_pack']))
    try:
        status_log, response_log = await Misc.api_request(
            path='/api/tg_message',
            method='post',
            json=payload_send_message,
        )
    except Exception:
        await reply_and_clear_state(message, state, Misc.MSG_ERROR_API)
        return
    if status_log != 200:
        await reply_and_clear_state(
            message, state, (response_log or {}).get('message') or Misc.MSG_ERROR_API,
        )
        return

    if not await check_pack_state_or_reply(Misc.redis_save_time(key), message, state):
        return
    if not is_first:
        return
    if not await check_pack_state_or_reply(await Misc.redis_wait_last_in_pack(key), message, state):
        return

    if tg_user_to_tg_data:
        if data.get('card_type') == Misc.CARD_TYPE_MEET:
            iof_link = html.quote(profile_from['first_name'])
        else:
            iof_link = Misc.get_deeplink_with_name(profile_from)
        for tgd in tg_user_to_tg_data:
            try:
                await bot.send_message(
                    tgd['tg_uid'],
                    text=f'\u2193\u2193\u2193 Вам сообщение от <b>{iof_link}</b> \u2193\u2193\u2193' + (
                            f'\n\nдля {Misc.get_deeplink_with_name(profile_to)}' \
                            if user_to_delivered_username != profile_to['username'] \
                            else ''
                ), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                    text='Ответить', callback_data=Misc.CALLBACK_DATA_UUID_TEMPLATE % dict(
                        keyboard_type=KeyboardType.SEND_MESSAGE, sep=KeyboardType.SEP,
                        uuid=profile_from['uuid']))]]))
                success = True
            except (TelegramBadRequest, TelegramForbiddenError):
                msg_delivered = 'Получатель не смог принять сообщение'
        if success:
            msg_delivered = 'Сообщение доставлено'
    await message.reply(msg_delivered)
    if success:
        payload_send_pack = dict(
            tg_token=settings.TOKEN,
            uuid_pack=data['uuid_pack'],
            username=user_to_delivered_username,
            what='messages',
        )
        # Api пошлёт всем
        status_send_pack, response_send_pack = await Misc.api_request(
            path='/api/show_tgmsg_pack',
            method='post',
            json=payload_send_pack,
        )
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.SHOW_MESSAGES,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_show_messages(callback: CallbackQuery, state: FSMContext):
    user_to_uuid = Misc.get_uuid_from_callback(callback)
    if not user_to_uuid:
        await Misc.answer_callback_notice(callback)
        return
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from != 200:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    status_to, profile_to = await Misc.get_user_by_uuid(user_to_uuid)
    if status_to != 200:
        await Misc.answer_callback_notice(callback)
        return
    tg_user_sender = callback.from_user
    payload = dict(
        tg_token=settings.TOKEN,
        user_from_uuid=profile_from['uuid'],
        user_to_uuid=user_to_uuid,
    )
    logging.debug('get_user_messages, payload: %s' % Misc.secret(payload))
    status, response = await Misc.api_request(
        path='/api/tg_message/list',
        method='post',
        json=payload,
    )
    logging.debug('get_user_messages, status: %s' % status)
    logging.debug('get_user_messages, response: %s' % response)
    if status != 200:
        await bot.send_message(tg_user_sender.id, text='Проблема с получением архива сообщений')
    await callback.answer()

@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.USER_DESC,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_get_user_desc(callback: CallbackQuery, state: FSMContext):
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    status_sender, profile_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200 or profile_sender.get('uuid') != uuid:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    status, profile = await Misc.get_user_by_uuid(uuid)
    if status != 200:
        await Misc.answer_callback_notice(callback)
        return
    await state.set_state(FSMpersonDesc.ask)
    await state.update_data(
        uuid=uuid,
        uuid_pack=str(uuid4()),
        card_message_id=card_message_id,
        card_type=card_type,
    )
    await callback.message.reply(
        Misc.PROMPT_USER_DESC,
        reply_markup=Misc.reply_markup_cancel_row(),
    )
    await callback.answer()


async def do_get_user_desc(message: Message, state: FSMContext):
    failed = (None, None, None)
    if await is_it_command(message, state):
        return failed
    data = await state.get_data()
    if not (data.get('uuid') and data.get('uuid_pack')):
        await reply_and_clear_state(message, state)
        return failed
    status, profile = await Misc.post_tg_user(message.from_user)
    if status != 200 or profile.get('uuid') != data['uuid']:
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return failed
    key = (
        f'{Rcache.USER_DESC_PREFIX}{Rcache.KEY_SEP}'
        f'{data["uuid_pack"]}'
    )
    if not await check_pack_state_or_reply(is_first := Misc.redis_is_key_first_up(key), message, state):
        return failed
    status, response = await Misc.put_user_properties(
        form_data=False,
        uuid=data['uuid'],
        is_first=is_first,
        tgdesc=TgDesc.from_message(message, data['uuid_pack'])
    )
    if status != 200:
        await reply_and_clear_state(message, state, Misc.MSG_ERROR_API)
        return failed
    if not await check_pack_state_or_reply(Misc.redis_save_time(key), message, state):
        return failed
    return status, response, is_first


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMpersonDesc.ask))
async def process_get_user_desc(message: Message, state: FSMContext):
    status, response, is_first = await do_get_user_desc(message, state)
    if status == 200:
        if not is_first:
            return
        data = await state.get_data()
        if data.get('uuid_pack'):
            key = (
                f'{Rcache.USER_DESC_PREFIX}{Rcache.KEY_SEP}'
                f'{data["uuid_pack"]}'
            )
            if not await check_pack_state_or_reply(await Misc.redis_wait_last_in_pack(key), message, state):
                return
            await message.reply('Описание сохранено')
            if data.get('card_type') == Misc.CARD_TYPE_MEET:
                await Misc.show_edit_meet(
                    message.from_user.id,
                    response,
                )
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.BANKING,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_get_banking(callback: CallbackQuery, state: FSMContext):
    if not (uuid := Misc.get_uuid_from_callback(callback)):
        await Misc.answer_callback_notice(callback)
        return
    status_sender, response_sender = await Misc.post_tg_user(callback.from_user)
    if status_sender != 200 or response_sender.get('uuid') != uuid:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    text = (
        'Напишите мне сообщение с реквизитами для получения '
        'благодарственных пожертвований от других пользователей'
    )
    if bank_details := await Misc.get_bank_details(uuid):
        text += (
            '.\n\n'
            '<b>Ваши Реквизиты платежей:</b>\n\n'
            f'{html.quote(bank_details)}\n\n'
            '<b>будут заменены</b>'
        )
    await state.set_state(FSMbanking.ask)
    await state.update_data(uuid=uuid)
    await callback.message.reply(text, reply_markup=Misc.reply_markup_cancel_row())
    await callback.answer()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMbanking.ask))
async def process_message_banking(message: Message, state: FSMContext):
    if (message.content_type != ContentType.TEXT) or \
       not (message_text := message.text.strip()):
        await message.reply(
            Misc.MSG_ERROR_TEXT_ONLY,
            reply_markup=Misc.reply_markup_cancel_row()
        )
        return
    if await is_it_command(message, state):
        return
    status, response = await put_banking(message, state)
    if status == 200:
        await message.reply('Реквизиты платежей записаны')
    elif status == 400 and response and response.get('message'):
        await message.reply(f'Ошибка!\n{response["message"]}')
    else:
        await message.reply(Misc.MSG_ERROR_API)
    await state.clear()


@router.message(F.chat.type.in_((ChatType.PRIVATE,)), StateFilter(FSMaskMoney.ask))
async def process_message_thank_ask_money(message: Message, state: FSMContext):
    if await is_it_command(message, state):
        return
    data = await state.get_data()
    profile_to = data.get('profile_to')
    journal_id = data.get('journal_id')
    if not (profile_to and journal_id and data.get('uuid_pack')):
        await reply_and_clear_state(message, state)
        return
    status_from, profile_from = await Misc.post_tg_user(message.from_user)
    if status_from != 200 or profile_from.get('uuid') != data.get('profile_from', {}).get('uuid', ''):
        await reply_and_clear_state(message, state, Misc.MSG_CALLBACK_AUTH)
        return
    key = (
        f'{Rcache.ASK_MONEY_PREFIX}{Rcache.KEY_SEP}'
        f'{data["uuid_pack"]}'
    )
    if not await check_pack_state_or_reply(is_first := Misc.redis_is_key_first_up(key), message, state):
        return
    tgdesc_payload  = dict(
        tg_token=settings.TOKEN,
        journal_id=journal_id,
        is_first=is_first,
    )
    tgdesc_payload.update(tgdesc=TgDesc.from_message(message, data['uuid_pack']))
    logging.debug('post thank_bank, payload: %s' % Misc.secret(tgdesc_payload))
    status, response = await Misc.api_request(
        '/api/thank_bank',
        method='POST',
        json = tgdesc_payload
    )
    logging.debug('post thank_bank, status: %s' % status)
    logging.debug('post thank_bank, response: %s' % response)
    if status == 200:
        if not is_first:
            return
        if not await check_pack_state_or_reply(await Misc.redis_wait_last_in_pack(key), message, state):
            return
        payload_send_pack = dict(
            tg_token=settings.TOKEN,
            uuid_pack=data['uuid_pack'],
            username=profile_to['username'],
            what='tgdesc',
        )
        # Api пошлёт всем
        status_send_pack, response_send_pack = await Misc.api_request(
            path='/api/show_tgmsg_pack',
            method='post',
            json=payload_send_pack,
        )
        await message.reply(
            'Сообщение передано получателю благодарности' if status_send_pack == 200 else \
            'Получатель не принял сообщение'
        )
    else:
        await message.reply(Misc.MSG_ERROR_API)
    await state.clear()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.DONATE_THANK,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_donate_thank(callback: CallbackQuery, state: FSMContext):
    code = Misc.parse_callback_data(callback, KeyboardType.DONATE_THANK, min_parts=3)
    journal_id = Misc.callback_int_part(callback, 1)
    if not code or not journal_id or not code[2]:
        await Misc.answer_callback_notice(callback)
        return
    sid = code[2]
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from != 200:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    status_to, profile_to = await Misc.get_user_by_sid(sid)
    if status_to != 200:
        await Misc.answer_callback_notice(callback)
        return
    bank_details = await Misc.get_bank_details(profile_to['uuid'])
    if bank_details:
        text_after_thank = (
            'Пришлите мне снимок экрана добровольного пожертвования любой суммы '
            'в качестве благодарности на Реквизиты платежей ниже, '
            'можно добавить фото/видео/текстовый комментарий\n'
            '\n'
            f'{html.quote(bank_details)}\n\n'
        )
        try:
            await state.set_state(FSMaskMoney.ask)
            await state.update_data(
                profile_to=profile_to,
                profile_from=profile_from,
                journal_id=journal_id,
                uuid_pack=str(uuid4()),
            )
            await bot.send_message(
                callback.from_user.id,
                text=text_after_thank,
                reply_markup=Misc.reply_markup_cancel_row(),
            )
        except (TelegramBadRequest, TelegramForbiddenError,):
            pass
    else:
        await callback.message.reply(f'{profile_to["first_name"]} не имеет банковских реквизитов')
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.MEET_EDIT,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_meet_edit(callback: CallbackQuery, state: FSMContext):
    if not (username_from := Misc.get_sid_from_callback(callback)):
        await Misc.answer_callback_notice(callback); return
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from == 200:
        if not profile_from['is_active']:
            await callback.message.reply(Misc.MSG_NOT_SENDER_NOT_ACTIVE)
            await callback.answer(); return
        if status_from != 200 or profile_from['username'] != username_from:
            await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH); return
        await Misc.show_edit_meet(
            callback.from_user.id,
            profile_from,
            edit=True,
            card_message_id=callback.message.message_id,
        )
    else:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.MEET_EDIT_BACK,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_meet_edit_back(callback: CallbackQuery, state: FSMContext):
    uuid, card_message_id, card_type = Misc.parse_uid_message_calback(callback)
    if not uuid:
        await Misc.answer_callback_notice(callback)
        return
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from != 200:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    if not profile_from['is_active']:
        await callback.message.reply(Misc.MSG_NOT_SENDER_NOT_ACTIVE)
        await callback.answer(); return
    if profile_from['uuid'] != uuid:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    await Misc.show_edit_meet(
        callback.from_user.id,
        profile_from,
        edit=False,
        card_message_id=card_message_id,
    )
    await callback.answer()


@router.callback_query(F.data.regexp(Misc.RE_KEY_SEP % (
        KeyboardType.MESSAGE_DELETE,
        KeyboardType.SEP,
    )), StateFilter(None))
async def cbq_message_delete(callback: CallbackQuery, state: FSMContext):
    if not (uuid_pack := Misc.get_uuid_from_callback(callback)):
        await Misc.answer_callback_notice(callback)
        return
    status_from, profile_from = await Misc.post_tg_user(callback.from_user)
    if status_from != 200:
        await Misc.answer_callback_notice(callback, Misc.MSG_CALLBACK_AUTH)
        return
    payload = dict(
        tg_token=settings.TOKEN,
        uuid_pack=uuid_pack,
        user_from_uuid=profile_from['uuid'],
    )
    logging.debug('delete message in archive, payload: %s' % Misc.secret(payload))
    status, response = await Misc.api_request(
        path='/api/tg_message',
        method='delete',
        json=payload,
    )
    logging.debug('delete message in archive, status: %s' % status)
    logging.debug('delete message in archive, response: %s' % response)
    if status in (200, 404):
        await bot.edit_message_text(
            chat_id=callback.from_user.id,
            message_id=callback.message.message_id,
            text=callback.message.text + '\n\n(удалено из архива)',
            reply_markup=None,
        )
    else:
        await Misc.answer_callback_notice(callback)
        return
    await callback.answer()
