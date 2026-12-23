import types
import unittest
from unittest import mock

from bot_test_harness import import_fresh, install_dependency_stubs


LEGACY_CARD = (
    'Мир вашему дому, Салам, Шалом, Намастэ!\n'
    '. Нажмите кнопку Карта - откроется карта.\n'
    '. Установите свою точку на карте и смотрите где другие участники!\n'
    '. Нажмите «Куда пойти», отметьте понравившиеся места и нажмите «Пойти». Предлагайте свои встречи на карте.\n'
    '. «Знакомства». Войдите в лобби, отметьте симпатии - и получите приглашение!\n'
    '. Доверия участников можно смотреть и ставить на Сфере доверия.\n'
    '. Посмотреть доверия любого пользователя телеграма - перешлите его сообщение @doverabot.'
)
LEGACY_CARD_WITHOUT_DATING = LEGACY_CARD.replace(
    '. «Знакомства». Войдите в лобби, отметьте симпатии - и получите приглашение!\n', '', 1,
)


class SavedPinRefreshTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.chat_id = -100123
        self.group_pk = 8
        self.message_id = 42
        self.card = {'pk': self.group_pk, 'chat_id': self.chat_id, 'pin_message_id': self.message_id}
        self.text, self.markup = self.common.Misc.group_map_card(self.group_pk)
        self.author_id = 9001
        self.common.bot_data.id = self.author_id

    def pinned_message(self, **overrides):
        values = {
            'message_id': self.message_id,
            'text': LEGACY_CARD,
            'reply_markup': self.markup,
            'chat': types.SimpleNamespace(id=self.chat_id),
            'from_user': types.SimpleNamespace(id=self.author_id),
            'sender_chat': None,
            'forward_origin': None,
            'forward_date': None,
        }
        values.update(overrides)
        return types.SimpleNamespace(**values)

    async def refresh(self, pinned):
        chat = types.SimpleNamespace(
            id=self.chat_id, type=self.common.ChatType.GROUP, pinned_message=pinned,
        )
        bot = types.SimpleNamespace(
            get_chat=mock.AsyncMock(return_value=chat),
            edit_message_text=mock.AsyncMock(),
        )
        self.common.bot = bot
        with mock.patch.object(
            self.common.Misc, 'api_request', mock.AsyncMock(side_effect=[(200, [self.card]), (200, [])]),
        ), mock.patch.object(self.common.TgGroup, 'put', mock.AsyncMock()) as put:
            await self.common.Misc.refresh_group_cards()
        return bot, put

    async def test_old_verified_card_is_edited_at_the_saved_message_id(self):
        for old_text in (LEGACY_CARD, LEGACY_CARD_WITHOUT_DATING):
            with self.subTest(old_text_has_dating='Войдите' in old_text):
                bot, put = await self.refresh(self.pinned_message(text=old_text))
                bot.get_chat.assert_awaited_once_with(chat_id=self.chat_id)
                bot.edit_message_text.assert_awaited_once()
                edit = bot.edit_message_text.await_args.kwargs
                self.assertEqual(edit['chat_id'], self.chat_id)
                self.assertEqual(edit['message_id'], self.message_id)
                self.assertEqual(edit['text'], self.text)
                self.assertEqual(edit['reply_markup'].inline_keyboard[0][0].url, self.markup.inline_keyboard[0][0].url)
                put.assert_not_awaited()

    async def test_missing_or_unrecognized_pin_is_never_edited_or_rebound(self):
        wrong_markup = types.SimpleNamespace(inline_keyboard=[[types.SimpleNamespace(text='Карта', url='https://invalid')]])
        wrong_label = types.SimpleNamespace(inline_keyboard=[[types.SimpleNamespace(
            text='Other', url=self.markup.inline_keyboard[0][0].url,
        )]])
        cases = (
            ('missing', None),
            ('different id', self.pinned_message(message_id=self.message_id + 1)),
            ('wrong author', self.pinned_message(from_user=types.SimpleNamespace(id=self.author_id + 1))),
            ('wrong chat', self.pinned_message(chat=types.SimpleNamespace(id=self.chat_id - 1))),
            ('unrelated text', self.pinned_message(text='unrelated message')),
            ('wrong link', self.pinned_message(reply_markup=wrong_markup)),
            ('wrong label', self.pinned_message(reply_markup=wrong_label)),
            ('sender chat', self.pinned_message(sender_chat=types.SimpleNamespace(id=self.author_id))),
            ('forwarded pin', self.pinned_message(forward_origin=object())),
        )
        for label, pinned in cases:
            with self.subTest(label=label):
                bot, put = await self.refresh(pinned)
                bot.get_chat.assert_awaited_once_with(chat_id=self.chat_id)
                bot.edit_message_text.assert_not_awaited()
                put.assert_not_awaited()

    async def test_preflight_and_edit_retry_then_keep_the_saved_id(self):
        pinned = self.pinned_message()
        chat = types.SimpleNamespace(id=self.chat_id, type=self.common.ChatType.GROUP, pinned_message=pinned)
        network_error = self.common.TelegramNetworkError('temporary')
        bot = types.SimpleNamespace(
            get_chat=mock.AsyncMock(side_effect=[network_error, chat]),
            edit_message_text=mock.AsyncMock(side_effect=[network_error, None]),
        )
        self.common.bot = bot
        with mock.patch.object(
            self.common.Misc, 'api_request', mock.AsyncMock(side_effect=[(200, [self.card]), (200, [])]),
        ), mock.patch.object(self.common.TgGroup, 'put', mock.AsyncMock()) as put, mock.patch.object(
            self.common.asyncio, 'sleep', mock.AsyncMock(),
        ):
            await self.common.Misc.refresh_group_cards()
        self.assertEqual(bot.get_chat.await_count, 2)
        self.assertEqual(bot.edit_message_text.await_count, 2)
        self.assertEqual(bot.edit_message_text.await_args.kwargs['message_id'], self.message_id)
        put.assert_not_awaited()
