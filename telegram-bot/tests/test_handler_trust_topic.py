import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from bot_test_harness import import_fresh

trust_topic_links = import_fresh('trust_topic_links')
linked_thread = trust_topic_links.linked_thread
message_link = trust_topic_links.message_link


class TrustTopicLinkTests(TestCase):
    def test_existing_topic_requires_matching_forum_and_explicit_thread(self):
        chat = SimpleNamespace(id=-10012345, username='forum')
        self.assertEqual(linked_thread('https://t.me/c/12345/73/84', chat), 73)
        self.assertEqual(linked_thread('https://t.me/forum/84?thread=73', chat), 73)
        self.assertIsNone(linked_thread('https://t.me/c/67890/73/84', chat))
        self.assertIsNone(linked_thread('https://t.me/forum/84', chat))
        self.assertIsNone(linked_thread('https://t.me/forum/73/84?thread=15', chat))
        self.assertIsNone(linked_thread('https://t.me/forum/73/0', chat))

    def test_source_links_preserve_forum_topic_and_support_general(self):
        chat = SimpleNamespace(id=-10012345, username=None)
        self.assertEqual(message_link(chat, 84, 73), 'https://t.me/c/12345/73/84')
        self.assertEqual(message_link(chat, 84, 1), 'https://t.me/c/12345/84')
        self.assertEqual(message_link(chat, 84), 'https://t.me/c/12345/84')

    def test_dispatcher_observes_group_updates_and_registers_callback_router(self):
        main_path = Path(__file__).resolve().parents[1] / 'main.py'
        calls = {
            ast.unparse(node.func): [ast.unparse(arg) for arg in node.args]
            for node in ast.walk(ast.parse(main_path.read_text())) if isinstance(node, ast.Call)
        }
        self.assertEqual(calls['dp.message.outer_middleware'], ['observe_trust_message'])
        self.assertNotIn('observe_trust_message', calls.get('dp.edited_message.outer_middleware', []))
        self.assertEqual(calls['dp.my_chat_member.outer_middleware'], ['observe_trust_membership'])
        self.assertIn('router_trust_topic', calls['dp.include_routers'])
