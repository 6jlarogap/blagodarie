import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bot_test_harness import import_fresh, install_dependency_stubs


class GroupListTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.handler = import_fresh('handler_bot')

    async def test_private_list_checks_live_bot_and_requester_membership(self):
        handler = self.handler
        message = SimpleNamespace(
            chat=SimpleNamespace(type='private'), from_user=SimpleNamespace(id=42), answer=AsyncMock(),
        )
        chats = {
            -1: SimpleNamespace(type='group', username='publicgroup', title='Public & group'),
            -1010000000002: SimpleNamespace(
                type='supergroup', username=None, title='Private group', id=-1010000000002,
                pinned_message=SimpleNamespace(message_id=7),
            ),
            -3: SimpleNamespace(type='group', username=None, title='Hidden group'),
            -4: SimpleNamespace(
                type='group', username=None, title='Basic private group', invite_link='https://t.me/+restricted',
            ),
            -6: SimpleNamespace(
                type='group', username=None, title='My private group', invite_link='https://t.me/+organizer',
            ),
            -7: SimpleNamespace(
                type='group', username=None, title='Private group I moderate', invite_link='https://t.me/+moderator',
            ),
        }
        bot_id = 100

        async def get_chat_member(chat_id, user_id):
            if chat_id == -5 or (chat_id == -3 and user_id == 42):
                return SimpleNamespace(status='left')
            if chat_id == -4 and user_id == 42:
                return SimpleNamespace(status='restricted', is_member=True)
            if chat_id in (-6, -7) and user_id == 42:
                return SimpleNamespace(status='administrator', can_invite_users=chat_id == -6)
            return SimpleNamespace(status='member')

        bot = SimpleNamespace(
            id=bot_id, get_chat=AsyncMock(side_effect=chats.__getitem__),
            get_chat_member=AsyncMock(side_effect=get_chat_member),
        )
        candidates = [{'pk': pk, 'chat_id': chat_id} for pk, chat_id in enumerate([*chats, -5], start=1)]
        api = AsyncMock(return_value=(200, candidates))
        with patch.object(handler, 'bot', bot), patch.object(handler.Misc, 'api_request', api):
            await handler.cmd_groups(message)

        api.assert_awaited_once_with(path='/api/bot/group', method='post',
                                     json={'tg_token': handler.settings.TOKEN, 'groups_after': 0})
        bot.get_chat_member.assert_any_await(-5, bot_id)
        listing = message.answer.await_args.args[0]
        self.assertIn('<a href="https://t.me/publicgroup">Public &amp; group</a>', listing)
        self.assertIn('<a href="https://t.me/c/10000000002/7">Private group</a>', listing)
        self.assertIn('Basic private group — найдите группу', listing)
        self.assertIn('<a href="https://t.me/+organizer">My private group</a>', listing)
        self.assertIn('Private group I moderate — найдите группу', listing)
        self.assertNotIn('+restricted', listing)
        self.assertNotIn('+moderator', listing)
        self.assertNotIn('Hidden group', listing)

    async def test_group_interrupt_does_not_fetch_or_disclose_the_list(self):
        handler = self.handler
        message = SimpleNamespace(
            text='/groups', content_type=handler.ContentType.TEXT, chat=SimpleNamespace(type='group'),
            reply=AsyncMock(), answer=AsyncMock(),
        )
        state = SimpleNamespace(clear=AsyncMock())
        with patch.object(handler.Misc, 'api_request', new_callable=AsyncMock) as api:
            await handler.interrupt_command(message, state)

        state.clear.assert_awaited_once_with()
        api.assert_not_awaited()
        message.answer.assert_awaited_once()
        button = message.answer.await_args.kwargs['reply_markup'].inline_keyboard[0][0]
        self.assertEqual(button.url, f'https://t.me/{handler.bot_data.username}')

    async def test_group_list_fetches_the_next_page_after_the_final_candidate(self):
        handler = self.handler
        message = SimpleNamespace(
            chat=SimpleNamespace(type='private'), from_user=SimpleNamespace(id=42), answer=AsyncMock(),
        )
        bot = SimpleNamespace(id=100, get_chat_member=AsyncMock(return_value=SimpleNamespace(status='left')))
        candidates = [{'pk': pk, 'chat_id': -pk} for pk in range(1, 101)]
        api = AsyncMock(side_effect=[(200, candidates), (200, [])])
        with patch.object(handler, 'bot', bot), patch.object(handler.Misc, 'api_request', api):
            await handler.cmd_groups(message)

        self.assertEqual([call.kwargs['json']['groups_after'] for call in api.await_args_list], [0, 100])
        message.answer.assert_awaited_once_with('Доступных групп с ботом пока нет.')
