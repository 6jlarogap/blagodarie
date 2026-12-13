import ast
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock


ROOT = Path(__file__).resolve().parent


def load_node(filename, name, node_type):
    tree = ast.parse((ROOT / filename).read_text(encoding='utf-8'))
    return next(node for node in ast.walk(tree) if isinstance(node, node_type) and node.name == name)


class MeetgameTests(unittest.IsolatedAsyncioTestCase):
    def test_launch_buttons_share_the_offer_route(self):
        helper = load_node('common.py', 'meetgame_launch_button', ast.FunctionDef)
        helper.decorator_list = []
        make_launch_button = Mock()
        env = {
            'Misc': SimpleNamespace(make_launch_button=make_launch_button),
            'settings': SimpleNamespace(MAP_HOST='https://map.example'),
        }
        exec(compile(ast.Module(body=[helper], type_ignores=[]), '<launch button>', 'exec'), env)
        invite_payload = 'dating_' + 'Ab0_' * 8
        for payload, dating in (
            ('invite', 'invite'),
            (invite_payload, invite_payload),
            ('dating_open', '1'),
        ):
            with self.subTest(payload=payload):
                env['meetgame_launch_button'](payload)
                kwargs = make_launch_button.call_args.kwargs
                self.assertEqual(kwargs['redirect_path'], f'https://map.example/offer/?participant_map=1&dating={dating}')
                self.assertTrue(kwargs['use_mini_app'])
                self.assertEqual(kwargs['keep_user_data'], 'on')

    async def test_start_links_and_rules_continuation(self):
        start = load_node('handler_bot.py', 'cmd_start', ast.AsyncFunctionDef)
        branch = next(
            node for node in ast.walk(start)
            if isinstance(node, ast.If) and ast.unparse(node.test).startswith("re.fullmatch('dating_")
        )
        branch.orelse = []
        rules = load_node('handler_bot.py', 'cbq_agree_to_rules', ast.AsyncFunctionDef)
        continuation = next(
            node for node in ast.walk(rules)
            if isinstance(node, ast.If) and 'meetgame_payload' in ast.unparse(node.test)
        )
        for payload, active, created, expected in (
            ('dating_Ab0_-', True, False, 'button'),
            ('dating_open', True, False, 'button'),
            ('dating_' + 'A' * 57, True, True, 'rules'),
            ('dating_valid', False, False, 'inactive'),
            ('dating_' + 'A' * 58, True, False, None),
            ('dating_', True, False, None),
            ('dating_К', True, False, None),
            ('dating_a&b', True, False, None),
            ('dating_a\n', True, False, None),
        ):
            with self.subTest(payload=payload, expected=expected):
                message = SimpleNamespace(answer=AsyncMock(), reply=AsyncMock())
                state = SimpleNamespace(update_data=AsyncMock(), clear=AsyncMock())
                callback = SimpleNamespace(message=message, answer=AsyncMock())
                show_start = AsyncMock()
                launch = Mock(return_value='launch')
                env = {
                    're': re,
                    'arg': payload,
                    'message': message,
                    'state': state,
                    'callback': callback,
                    'response_sender': {'is_active': active, 'created': created},
                    'Misc': SimpleNamespace(meetgame_launch_button=launch, MSG_NOT_SENDER_NOT_ACTIVE='inactive'),
                    'show_start': show_start,
                    'InlineKeyboardMarkup': lambda *, inline_keyboard: inline_keyboard,
                }
                await self.run_branch(branch, env)
                if expected == 'rules':
                    state.update_data.assert_awaited_once_with(meetgame_payload=payload, meet_id=None)
                    show_start.assert_awaited_once_with(message, state)
                    message.answer.assert_not_awaited()
                    env.update(data=state.update_data.call_args.kwargs, meet_id=None)
                    await self.run_branch(continuation, env)
                    state.clear.assert_awaited_once()
                    callback.answer.assert_awaited_once()
                if expected in ('button', 'rules'):
                    launch.assert_called_once_with(payload)
                    message.answer.assert_awaited_once()
                    self.assertEqual(message.answer.call_args.kwargs['reply_markup'], [['launch']])
                else:
                    launch.assert_not_called()
                    state.update_data.assert_not_awaited()
                    message.answer.assert_not_awaited()
                if expected == 'inactive':
                    message.reply.assert_awaited_once_with('inactive')
                else:
                    message.reply.assert_not_awaited()

    async def run_branch(self, branch, env):
        wrapper = ast.parse('async def run():\n    pass\n')
        wrapper.body[0].body = [branch]
        exec(compile(wrapper, '<handler branch>', 'exec'), env)
        await env['run']()
