import types
import unittest
from unittest import mock

from bot_test_harness import (
    FakeBot,
    FakeCallback,
    FakeMessage,
    FakeState,
    import_fresh,
    install_dependency_stubs,
)


class LegacyProfileMediaCallbackFeedbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.handler_callbacks = import_fresh('handler_callbacks')

    async def test_stale_photo_upload_clears_state_without_sending_photo_to_api(self):
        state = FakeState({'uuid': 'person-uuid'})
        message = FakeMessage()
        with mock.patch.object(
            self.handler_callbacks.Misc, 'put_user_properties', mock.AsyncMock(),
        ) as put_user_properties:
            await self.handler_callbacks.process_photo(message, state)

        put_user_properties.assert_not_awaited()
        self.assertEqual(await state.get_data(), {})
        self.assertEqual(message.replies[0].text, 'Загрузка фото временно недоступна')

    async def test_malformed_photo_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.PHOTO}{self.common.KeyboardType.SEP}'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(),
        ) as check_owner:
            await self.handler_callbacks.cbq_photo(callback, FakeState())

        check_owner.assert_not_awaited()
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    async def test_photo_callback_auth_failure_shows_profile_notice(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.PHOTO}{self.common.KeyboardType.SEP}person-uuid'
            f'{self.common.KeyboardType.SEP}22{self.common.KeyboardType.SEP}0'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=False),
        ):
            await self.handler_callbacks.cbq_photo(callback, FakeState())

        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('профиль', callback.answer_text.lower())

class LegacyProfileEditCallbackParserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.handler_callbacks = import_fresh('handler_callbacks')

    async def test_malformed_new_person_gender_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback('bad~')
        state = FakeState({'uuid': 'person-uuid', 'first_name': 'Person'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user:
            await self.handler_callbacks.cbq_gender_new_person(callback, state)

        post_tg_user.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    async def test_malformed_gender_state_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback('bad~')
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user:
            await self.handler_callbacks.cbq_gender_from_state(callback, state)

        post_tg_user.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    async def test_gender_state_auth_failure_shows_profile_notice(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.GENDER_MALE}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'requester-uuid'})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=False),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(),
        ) as put_user_properties:
            await self.handler_callbacks.cbq_gender_from_state(callback, state)

        put_user_properties.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('профиль', callback.answer_text.lower())

    async def test_meet_gender_auth_failure_shows_profile_notice_before_state_use(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_GENDER_MALE}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(),
        ) as put_user_properties:
            await self.handler_callbacks.cbq_meet_ask_gender(callback, state)

        put_user_properties.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('профиль', callback.answer_text.lower())

    async def test_malformed_attitude_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.TRUST_THANK}{self.common.KeyboardType.SEP}bad'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user:
            await self.handler_callbacks.cbq_attitude(callback, FakeState())

        post_tg_user.assert_not_awaited()
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    async def test_malformed_dates_dod_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.DATES_DOD_NONE}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(),
        ) as check_owner:
            await self.handler_callbacks.cbq_dates_dod_done_or_dead(callback, state)

        check_owner.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    async def test_malformed_meet_action_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_DO}{self.common.KeyboardType.SEP}'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user:
            await self.handler_callbacks.cbq_meet_do_or_revoke(callback, FakeState())

        post_tg_user.assert_not_awaited()
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    async def test_meet_action_callback_routes_to_the_location_gate(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_DO}'
            f'{self.common.KeyboardType.SEP}abcdefghij'
            f'{self.common.KeyboardType.SEP}invite0001'
            f'{self.common.KeyboardType.SEP}'
        )
        profile = {
            'uuid': 'profile-uuid',
            'username': 'abcdefghij',
            'first_name': 'Person',
            'is_active': True,
            'did_meet': False,
            'gender': 'm',
            'dob': '2000-01-01',
            'latitude': None,
            'longitude': None,
            'has_bank': False,
            'has_tgdesc': True,
            'address': 'Парк',
        }

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, profile)),
        ), mock.patch.object(
            self.handler_callbacks,
            'meet_quest_location',
            mock.AsyncMock(),
        ) as meet_quest_location:
            await self.handler_callbacks.cbq_meet_do_or_revoke(callback, FakeState())

        meet_quest_location.assert_awaited_once()
        data = meet_quest_location.await_args.args[0].data
        self.assertEqual(data['what'], self.common.KeyboardType.MEET_DO)
        self.assertEqual(data['username_from'], 'abcdefghij')
        self.assertEqual(data['username_inviter'], 'invite0001')
        self.assertTrue(callback.answered)

    async def test_meet_preview_publish_is_only_path_that_calls_publication(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_PREVIEW_PUBLISH}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({
            'what': self.common.KeyboardType.MEET_DO,
            'uuid': 'profile-uuid',
            'username': 'abcdefghij',
            'first_name': 'Person',
            'username_inviter': 'invite0001',
            'gender': 'm',
            'dob': '2000-01-01',
            'tg_user_sender_id': callback.from_user.id,
        })
        profile = {'uuid': 'profile-uuid', 'latitude': 55.75, 'longitude': 37.62}
        expected_data = dict(state.data)

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, profile)),
        ), mock.patch.object(
            self.handler_callbacks,
            'meet_do_or_revoke',
            mock.AsyncMock(return_value=(200, profile)),
        ) as publish:
            await self.handler_callbacks.cbq_meet_preview(callback, state)

        publish.assert_awaited_once_with(expected_data)
        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)

    async def test_meet_preview_publish_without_current_place_reopens_location_gate(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_PREVIEW_PUBLISH}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({'uuid': 'profile-uuid', 'tg_user_sender_id': callback.from_user.id})
        profile = {'uuid': 'profile-uuid', 'latitude': None, 'longitude': None}

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, profile)),
        ), mock.patch.object(
            self.handler_callbacks,
            'meet_quest_location',
            mock.AsyncMock(),
        ) as location_gate, mock.patch.object(
            self.handler_callbacks,
            'meet_do_or_revoke',
            mock.AsyncMock(),
        ) as publish:
            await self.handler_callbacks.cbq_meet_preview(callback, state)

        location_gate.assert_awaited_once_with(state, profile)
        publish.assert_not_awaited()
        self.assertFalse(state.cleared)

    async def test_meet_location_use_shows_preview_without_profile_write(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_LOCATION_USE}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({'uuid': 'profile-uuid', 'tg_user_sender_id': callback.from_user.id})
        profile = {'uuid': 'profile-uuid', 'latitude': 55.75, 'longitude': 37.62}

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, profile)),
        ), mock.patch.object(
            self.handler_callbacks,
            'meet_show_preview',
            mock.AsyncMock(),
        ) as preview, mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(),
        ) as save:
            await self.handler_callbacks.cbq_meet_location(callback, state)

        preview.assert_awaited_once_with(state, profile)
        save.assert_not_awaited()

    async def test_meet_location_change_without_place_uses_native_profile_prompt(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_LOCATION_CHANGE}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({'uuid': 'profile-uuid', 'tg_user_sender_id': callback.from_user.id})
        profile = {'uuid': 'profile-uuid', 'latitude': None, 'longitude': None}

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, profile)),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'prompt_location',
            mock.AsyncMock(),
        ) as prompt:
            await self.handler_callbacks.cbq_meet_location(callback, state)

        prompt.assert_awaited_once_with(callback.message, state, uuid='profile-uuid')
        self.assertTrue(state.data['meet_location_preview'])

    async def test_meet_location_prompt_escapes_profile_address(self):
        self.handler_callbacks.bot = FakeBot()
        state = FakeState({'tg_user_sender_id': 1001, 'message_id': 3003})

        await self.handler_callbacks.meet_quest_location(state, {
            'uuid': 'profile-uuid',
            'latitude': 55.75,
            'longitude': 37.62,
            'address': 'Парк <центр> & берег',
        })

        chat_id, text, markup, _ = self.handler_callbacks.bot.sent_messages[0]
        self.assertEqual(chat_id, 1001)
        self.assertIn(self.common.Misc.MSG_LOCATION, text)
        self.assertIn('&lt;центр&gt; &amp; берег', text)
        self.assertEqual(state.state, self.handler_callbacks.FSMgeo.geo)
        self.assertTrue(state.data['meet_location_preview'])
        self.assertEqual(state.data['uuid'], 'profile-uuid')
        self.assertEqual(markup.inline_keyboard[0][0].text, 'Использовать это место')
        self.assertEqual(len(markup.inline_keyboard), 3)
        self.assertEqual(markup.inline_keyboard[1][0].text, 'Пропустить')

    async def test_meet_location_prompt_without_place_has_only_cancel_and_accepts_input(self):
        self.handler_callbacks.bot = FakeBot()
        state = FakeState({'tg_user_sender_id': 1001, 'message_id': 3003, 'uuid': 'profile-uuid'})

        await self.handler_callbacks.meet_quest_location(state, {
            'uuid': 'profile-uuid',
            'latitude': None,
            'longitude': None,
        })

        _, text, markup, _ = self.handler_callbacks.bot.sent_messages[0]
        self.assertEqual(text, self.common.Misc.MSG_LOCATION)
        self.assertEqual(state.state, self.handler_callbacks.FSMgeo.geo)
        self.assertTrue(state.data['meet_location_preview'])
        self.assertEqual(len(markup.inline_keyboard), 2)
        self.assertEqual(markup.inline_keyboard[0][0].text, 'Пропустить')
        self.assertEqual(markup.inline_keyboard[1][0].text, 'Отмена')

    async def test_meet_location_skip_shows_preview_without_profile_write(self):
        callback = FakeCallback(f'{self.common.KeyboardType.MEET_LOCATION_SKIP}{self.common.KeyboardType.SEP}')
        state = FakeState({'uuid': 'profile-uuid', 'tg_user_sender_id': callback.from_user.id})
        profile = {'uuid': 'profile-uuid', 'latitude': None, 'longitude': None}
        with mock.patch.object(self.handler_callbacks.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, profile))), \
             mock.patch.object(self.handler_callbacks, 'meet_show_preview', mock.AsyncMock()) as preview, \
             mock.patch.object(self.handler_callbacks.Misc, 'put_user_properties', mock.AsyncMock()) as save:
            await self.handler_callbacks.cbq_meet_location(callback, state)
        self.assertTrue(state.data['meet_location_skipped'])
        preview.assert_awaited_once_with(state, profile)
        save.assert_not_awaited()
        publish_callback = FakeCallback(f'{self.common.KeyboardType.MEET_PREVIEW_PUBLISH}{self.common.KeyboardType.SEP}')
        with mock.patch.object(self.handler_callbacks.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, profile))), \
             mock.patch.object(self.handler_callbacks, 'meet_do_or_revoke', mock.AsyncMock(return_value=(200, profile))) as publish:
            await self.handler_callbacks.cbq_meet_preview(publish_callback, state)
        publish.assert_awaited_once()
        self.assertTrue(state.cleared)

    async def test_meet_publication_sends_did_meet_only_after_preview_action(self):
        data = {
            'what': self.common.KeyboardType.MEET_DO,
            'uuid': 'profile-uuid',
            'username': 'abcdefghij',
            'first_name': 'Person',
            'username_inviter': 'invite0001',
            'gender': 'm',
            'dob': '2000-01-01',
            'tg_user_sender_id': 1001,
            'tgdesc_first': True,
        }
        with mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(return_value=(200, {'uuid': 'profile-uuid'})),
        ) as put_user_properties, mock.patch.object(
            self.handler_callbacks.Misc,
            'show_edit_meet',
            mock.AsyncMock(),
        ):
            status, _response = await self.handler_callbacks.meet_do_or_revoke(data)

        self.assertEqual(status, 200)
        put_user_properties.assert_awaited_once_with(
            did_meet='1',
            uuid='profile-uuid',
            username_inviter='invite0001',
            gender='m',
            dob='2000-01-01',
        )


    async def test_meet_preview_edit_resumes_wizard_without_publication(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_PREVIEW_EDIT}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({
            'what': self.common.KeyboardType.MEET_DO,
            'uuid': 'profile-uuid',
            'username_inviter': 'invite0001',
            'tg_user_sender_id': callback.from_user.id,
        })

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'profile-uuid'})),
        ), mock.patch.object(
            self.handler_callbacks,
            'meet_quest_gender',
            mock.AsyncMock(),
        ) as ask_gender:
            await self.handler_callbacks.cbq_meet_preview(callback, state)

        ask_gender.assert_awaited_once_with(state)
        self.assertEqual(state.state, self.handler_callbacks.FSMmeet.ask_gender)
        self.assertFalse(state.cleared)
        self.assertTrue(callback.answered)

    async def test_meet_preview_edit_then_cancel_returns_to_current_preview(self):
        edit_callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_PREVIEW_EDIT}{self.common.KeyboardType.SEP}'
        )
        state = FakeState({
            'what': self.common.KeyboardType.MEET_DO,
            'uuid': 'profile-uuid',
            'tg_user_sender_id': edit_callback.from_user.id,
        })

        async def set_data(data):
            state.data = data

        state.set_data = set_data

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'profile-uuid'})),
        ), mock.patch.object(
            self.handler_callbacks,
            'meet_quest_gender',
            mock.AsyncMock(),
        ):
            await self.handler_callbacks.cbq_meet_preview(edit_callback, state)

        self.assertTrue(state.data['meet_preview_edit'])
        cancel_callback = FakeCallback('unused')
        cancel_callback.message.answer = cancel_callback.message.reply
        current_profile = {
            'uuid': 'profile-uuid',
            'first_name': 'Person',
            'dob': '2000-01-01',
        }
        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, current_profile)),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'show_edit_meet',
            mock.AsyncMock(),
        ) as show_edit_meet:
            await self.handler_callbacks.cbq_cancel_any(cancel_callback, state)

        show_edit_meet.assert_awaited_once_with(
            state.data['tg_user_sender_id'], current_profile, preview=True,
        )
        self.assertEqual(state.state, self.handler_callbacks.FSMmeet.preview)
        self.assertFalse(state.cleared)
        self.assertNotIn('meet_preview_edit', state.data)
        self.assertTrue(cancel_callback.answered)
        self.assertEqual(cancel_callback.message.replies, [])

        second_cancel = FakeCallback('unused')
        second_cancel.message.answer = second_cancel.message.reply
        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user, mock.patch.object(
            self.handler_callbacks,
            'meet_show_preview',
            mock.AsyncMock(),
        ) as preview:
            await self.handler_callbacks.cbq_cancel_any(second_cancel, state)

        post_tg_user.assert_not_awaited()
        preview.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertEqual(second_cancel.message.replies[-1].text, self.common.Misc.MSG_YOU_CANCELLED_INPUT)


class LegacyProfileEditCallbackFeedbackFinishTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.handler_callbacks = import_fresh('handler_callbacks')

    def assert_stale_notice(self, callback):
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('кнопка устарела', callback.answer_text.lower())

    def assert_profile_notice(self, callback):
        self.assertTrue(callback.answered)
        self.assertTrue(callback.answer_show_alert)
        self.assertIn('профиль', callback.answer_text.lower())

    async def test_malformed_iof_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.IOF}{self.common.KeyboardType.SEP}'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(),
        ) as check_owner:
            await self.handler_callbacks.cbq_existing_iof(callback, FakeState())

        check_owner.assert_not_awaited()
        self.assert_stale_notice(callback)

    async def test_comment_auth_failure_shows_profile_notice_and_skips_prompt(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.COMMENT}{self.common.KeyboardType.SEP}person-uuid'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=False),
        ):
            await self.handler_callbacks.cbq_comment(callback, FakeState())

        self.assert_profile_notice(callback)
        self.assertEqual(callback.message.replies, [])

    async def test_dob_unknown_auth_failure_clears_state_and_shows_profile_notice(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.DATES_DOB_UNKNOWN}{self.common.KeyboardType.SEP}person-uuid'
        )
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=False),
        ):
            await self.handler_callbacks.cbq_dates_dob_unknown(callback, state)

        self.assertTrue(state.cleared)
        self.assert_profile_notice(callback)

    async def test_delete_confirmed_state_mismatch_shows_notice_and_skips_delete_api(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.DELETE_USER_CONFIRMED}{self.common.KeyboardType.SEP}person-uuid'
        )
        state = FakeState({'uuid': 'other-uuid', 'owner_id': 42})
        response_check = {
            'uuid': 'owner-uuid',
            'user_id': 42,
            'response_uuid': {'uuid': 'person-uuid'},
        }

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=response_check),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'api_request',
            mock.AsyncMock(),
        ) as api_request:
            await self.handler_callbacks.cbq_delete_user_confirmed(callback, state)

        api_request.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assert_stale_notice(callback)

    async def test_delete_confirmed_api_validation_uses_delete_response_message(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.DELETE_USER_CONFIRMED}{self.common.KeyboardType.SEP}person-uuid'
        )
        state = FakeState({'uuid': 'person-uuid', 'owner_id': 42})
        response_check = {
            'uuid': 'owner-uuid',
            'user_id': 42,
            'response_uuid': {
                'uuid': 'person-uuid',
                'first_name': 'Person',
                'owner': {'uuid': 'owner-uuid'},
                'r_sympa_username': '',
            },
        }

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=response_check),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'api_request',
            mock.AsyncMock(return_value=(400, {'message': 'cannot delete'})),
        ):
            await self.handler_callbacks.cbq_delete_user_confirmed(callback, state)

        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertFalse(callback.answer_show_alert)
        self.assertIn('cannot delete', callback.message.replies[0].text)

    async def test_undelete_confirmed_auth_failure_clears_state_and_shows_profile_notice(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.UNDELETE_USER_CONFIRMED}{self.common.KeyboardType.SEP}person-uuid'
        )
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=False),
        ):
            await self.handler_callbacks.cbq_udelete_user_confirmed(callback, state)

        self.assertTrue(state.cleared)
        self.assert_profile_notice(callback)

    async def test_send_message_auth_failure_shows_profile_notice(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.SEND_MESSAGE}{self.common.KeyboardType.SEP}person-uuid'
        )
        state = FakeState()

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'get_user_by_uuid',
            mock.AsyncMock(return_value=(200, {'uuid': 'person-uuid', 'first_name': 'Person'})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ):
            await self.handler_callbacks.cbq_send_message(callback, state)

        self.assertIsNone(state.state)
        self.assert_profile_notice(callback)

    async def test_show_messages_malformed_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.SHOW_MESSAGES}{self.common.KeyboardType.SEP}'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user:
            await self.handler_callbacks.cbq_show_messages(callback, FakeState())

        post_tg_user.assert_not_awaited()
        self.assert_stale_notice(callback)

    async def test_user_desc_auth_failure_shows_profile_notice_and_skips_profile_lookup(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.USER_DESC}{self.common.KeyboardType.SEP}person-uuid'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'other-uuid'})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'get_user_by_uuid',
            mock.AsyncMock(),
        ) as get_user_by_uuid:
            await self.handler_callbacks.cbq_get_user_desc(callback, FakeState())

        get_user_by_uuid.assert_not_awaited()
        self.assert_profile_notice(callback)

    async def test_banking_auth_failure_shows_profile_notice_and_skips_bank_lookup(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.BANKING}{self.common.KeyboardType.SEP}person-uuid'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(200, {'uuid': 'other-uuid'})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'get_bank_details',
            mock.AsyncMock(),
        ) as get_bank_details:
            await self.handler_callbacks.cbq_get_banking(callback, FakeState())

        get_bank_details.assert_not_awaited()
        self.assert_profile_notice(callback)

    async def test_meet_edit_back_auth_failure_shows_profile_notice(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MEET_EDIT_BACK}{self.common.KeyboardType.SEP}'
            f'person-uuid{self.common.KeyboardType.SEP}3003{self.common.KeyboardType.SEP}'
            f'{self.common.Misc.CARD_TYPE_MEET}{self.common.KeyboardType.SEP}'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'show_edit_meet',
            mock.AsyncMock(),
        ) as show_edit_meet:
            await self.handler_callbacks.cbq_meet_edit_back(callback, FakeState())

        show_edit_meet.assert_not_awaited()
        self.assert_profile_notice(callback)

    async def test_message_delete_malformed_callback_shows_notice_and_skips_auth(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.MESSAGE_DELETE}{self.common.KeyboardType.SEP}'
        )

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(),
        ) as post_tg_user:
            await self.handler_callbacks.cbq_message_delete(callback, FakeState())

        post_tg_user.assert_not_awaited()
        self.assert_stale_notice(callback)

class LegacyProfileEditStateFeedbackFinishTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.handler_callbacks = import_fresh('handler_callbacks')

    def assert_stale_state_reply(self, message):
        self.assertEqual(len(message.replies), 1)
        self.assertIn('ввод больше не актуален', message.replies[0].text.lower())

    def assert_profile_reply(self, message):
        self.assertEqual(len(message.replies), 1)
        self.assertIn('профиль', message.replies[0].text.lower())

    async def test_dob_missing_state_replies_and_skips_auth(self):
        message = FakeMessage(text='01.01.1990')
        state = FakeState()

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(),
        ) as check_owner:
            await self.handler_callbacks.process_dob(message, state)

        check_owner.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assert_stale_state_reply(message)

    async def test_comment_auth_failure_replies_and_skips_update(self):
        message = FakeMessage(text='comment')
        state = FakeState({'uuid': 'person-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=False),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(),
        ) as put_user_properties:
            await self.handler_callbacks.process_comment(message, state)

        put_user_properties.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assert_profile_reply(message)

    async def test_relay_reply_targets_actual_sender_in_both_directions_and_owned_profile(self):
        for sender, target, owned in (('a', 'b', False), ('b', 'a', False), ('a', 'owned', True)):
            source = dict(uuid=sender, username=sender, first_name=sender)
            recipient = dict(uuid=target, username=target, first_name=target,
                             owner=dict(uuid='owner', username='owner', tg_data=[{'tg_uid': 3003}]) if owned else None,
                             tg_data=[{'tg_uid': 3003}])
            state = FakeState(dict(uuid_pack='pack', profile_from=source, profile_to=recipient))
            bot = FakeBot()
            with mock.patch.object(self.handler_callbacks, 'bot', bot), mock.patch.object(
                self.common.Misc, 'redis_is_key_first_up', return_value=True), mock.patch.object(
                self.common.Misc, 'redis_save_time', return_value=True), mock.patch.object(
                self.common.Misc, 'redis_wait_last_in_pack', mock.AsyncMock(return_value=True)), mock.patch.object(
                self.common.Misc, 'api_request', mock.AsyncMock(return_value=(200, {}))):
                await self.handler_callbacks.process_message_to_send(FakeMessage('hello'), state)
            self.assertEqual(len(bot.sent_messages), 1)
            button = bot.sent_messages[0][2].inline_keyboard[0][0]
            self.assertEqual(button.text, 'Ответить')
            callback = FakeCallback(button.callback_data)
            self.assertEqual(self.common.Misc.parse_uid_message_calback(callback)[0], sender)
            state = FakeState({'booking_id': 99})
            with mock.patch.object(self.common.Misc, 'get_user_by_uuid', mock.AsyncMock(return_value=(200, source))), mock.patch.object(
                self.common.Misc, 'post_tg_user', mock.AsyncMock(return_value=(200, recipient))):
                await self.handler_callbacks.cbq_send_message(callback, state)
            self.assertNotIn('booking_id', state.data)
            self.assertEqual(state.data['profile_to']['uuid'], sender)

    async def test_media_pack_has_one_reply_header_and_cancel_sends_nothing(self):
        data = dict(uuid_pack='album', profile_from=dict(uuid='a', username='a', first_name='A'),
                    profile_to=dict(uuid='b', username='b', first_name='B', owner=None, tg_data=[{'tg_uid': 3003}]))
        bot = FakeBot()
        with mock.patch.object(self.handler_callbacks, 'bot', bot), mock.patch.object(
            self.common.Misc, 'redis_is_key_first_up', side_effect=[False, True]), mock.patch.object(
            self.common.Misc, 'redis_save_time', return_value=True), mock.patch.object(
            self.common.Misc, 'redis_wait_last_in_pack', mock.AsyncMock(return_value=True)), mock.patch.object(
            self.common.Misc, 'api_request', mock.AsyncMock(return_value=(200, {}))), mock.patch.object(
            self.handler_callbacks.TgDesc, 'from_message', return_value={'file_type': 'photo', 'file_id': 'saved'}):
            for _ in range(2):
                await self.handler_callbacks.process_message_to_send(FakeMessage(), FakeState(data.copy()))
        self.assertEqual(len(bot.sent_messages), 1)
        callback = FakeCallback(str(self.common.KeyboardType.CANCEL_ANY) + self.common.KeyboardType.SEP)
        callback.message.answer = mock.AsyncMock()
        state = FakeState(data.copy())
        with mock.patch.object(self.handler_callbacks, 'bot', bot):
            await self.handler_callbacks.cbq_cancel_any(callback, state)
        self.assertEqual(len(bot.sent_messages), 1)
        self.assertFalse(state.data)

    async def test_send_message_api_exception_replies_and_clears(self):
        message = FakeMessage(text='hello')
        state = FakeState({
            'uuid_pack': 'pack-uuid',
            'profile_from': {'uuid': 'from-uuid', 'first_name': 'From'},
            'profile_to': {
                'uuid': 'to-uuid',
                'username': 'to-user',
                'first_name': 'To',
                'owner': None,
                'tg_data': [{'tg_uid': 3003}],
            },
        })

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'redis_is_key_first_up',
            mock.Mock(return_value=True),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'api_request',
            mock.AsyncMock(side_effect=RuntimeError('api down')),
        ):
            await self.handler_callbacks.process_message_to_send(message, state)

        self.assertTrue(state.cleared)
        self.assertEqual(len(message.replies), 1)
        self.assertIn(self.common.Misc.MSG_ERROR_API.lower(), message.replies[0].text.lower())

    async def test_send_message_rejects_non_person_stale_state_before_delivery(self):
        message = FakeMessage(text='hello')
        state = FakeState({
            'uuid_pack': 'pack-uuid',
            'profile_from': {'uuid': 'from-uuid', 'first_name': 'From'},
            'profile_to': {
                'uuid': 'to-uuid', 'username': 'helper_bot', 'first_name': 'Bot',
                'owner': None, 'tg_data': [{'tg_uid': 3003}],
                'is_org': True, 'is_person': False,
            },
        })

        with mock.patch.object(
            self.handler_callbacks.Misc, 'api_request', mock.AsyncMock(),
        ) as api_request, mock.patch.object(
            self.handler_callbacks, 'bot', FakeBot(),
        ) as bot:
            await self.handler_callbacks.process_message_to_send(message, state)

        api_request.assert_not_awaited()
        self.assertFalse(bot.sent_messages)
        self.assertTrue(state.cleared)
        self.assertIn('нельзя написать', message.replies[0].text.lower())

    async def test_send_message_api_rejection_aborts_delivery(self):
        message = FakeMessage(text='hello')
        state = FakeState({
            'uuid_pack': 'pack-uuid',
            'profile_from': {'uuid': 'from-uuid', 'first_name': 'From'},
            'profile_to': {
                'uuid': 'to-uuid', 'username': 'to-user', 'first_name': 'To',
                'owner': None, 'tg_data': [{'tg_uid': 3003}],
                'is_person': True,
            },
        })

        with mock.patch.object(
            self.handler_callbacks.Misc, 'redis_is_key_first_up', mock.Mock(return_value=True),
        ), mock.patch.object(
            self.handler_callbacks.Misc, 'api_request',
            mock.AsyncMock(return_value=(400, {'message': 'rejected'})),
        ), mock.patch.object(
            self.handler_callbacks, 'bot', FakeBot(),
        ) as bot:
            await self.handler_callbacks.process_message_to_send(message, state)

        self.assertFalse(bot.sent_messages)
        self.assertTrue(state.cleared)
        self.assertEqual(message.replies[0].text, 'rejected')

    async def test_user_desc_auth_failure_replies_and_skips_update(self):
        message = FakeMessage(text='description')
        state = FakeState({'uuid': 'person-uuid', 'uuid_pack': 'pack-uuid'})

        with mock.patch.object(
            self.handler_callbacks.Misc,
            'post_tg_user',
            mock.AsyncMock(return_value=(500, {})),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(),
        ) as put_user_properties:
            await self.handler_callbacks.process_get_user_desc(message, state)

        put_user_properties.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assert_profile_reply(message)

    async def test_existing_iof_command_interrupt_skips_profile_update(self):
        message = FakeMessage(text='/start')
        state = FakeState({'uuid': 'person-uuid'})

        async def command_interrupt(message, state):
            await state.clear()
            await message.reply(f'{self.common.Misc.MSG_YOU_CANCELLED_INPUT}\nВыполняю команду /start')
            return True

        with mock.patch.object(
            self.handler_callbacks,
            'is_it_command',
            mock.AsyncMock(side_effect=command_interrupt),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'put_user_properties',
            mock.AsyncMock(),
        ) as put_user_properties:
            await self.handler_callbacks.process_existing_iof(message, state)

        put_user_properties.assert_not_awaited()
        self.assertTrue(state.cleared)
        self.assertEqual(len(message.replies), 1)
        self.assertIn('выполняю команду', message.replies[0].text.lower())

class ProfileLocationCallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.common = import_fresh('common')
        self.handler_callbacks = import_fresh('handler_callbacks')

    async def test_cbq_location_preserves_the_existing_profile_prompt_flow(self):
        callback = FakeCallback(
            f'{self.common.KeyboardType.LOCATION}{self.common.KeyboardType.SEP}profile-uuid'
        )
        state = FakeState()
        with mock.patch.object(
            self.handler_callbacks.Misc,
            'check_owner_by_uuid',
            mock.AsyncMock(return_value=True),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'prompt_location',
            mock.AsyncMock(),
        ) as prompt:
            await self.handler_callbacks.cbq_location(callback, state)

        prompt.assert_awaited_once_with(callback.message, state, uuid='profile-uuid')
        self.assertTrue(callback.answered)

    async def test_fresh_meet_onboarding_cancel_still_clears_state(self):
        callback = FakeCallback('unused')
        callback.message.answer = callback.message.reply
        state = FakeState({'uuid': 'profile-uuid', 'meet_preview': True})

        await self.handler_callbacks.cbq_cancel_any(callback, state)

        self.assertTrue(state.cleared)
        self.assertTrue(callback.answered)
        self.assertEqual(callback.message.replies[-1].text, self.common.Misc.MSG_YOU_CANCELLED_INPUT)

    async def test_meet_preview_cancel_requires_matching_saved_sender(self):
        for saved_sender_id in (None, 2002):
            with self.subTest(saved_sender_id=saved_sender_id):
                callback = FakeCallback('unused')
                callback.message.answer = callback.message.reply
                state_data = {
                    'uuid': 'saved-profile-uuid',
                    'meet_preview_edit': True,
                }
                if saved_sender_id is not None:
                    state_data['tg_user_sender_id'] = saved_sender_id
                state = FakeState(state_data)

                with mock.patch.object(
                    self.handler_callbacks.Misc,
                    'post_tg_user',
                    mock.AsyncMock(),
                ) as post_tg_user, mock.patch.object(
                    self.handler_callbacks,
                    'meet_show_preview',
                    mock.AsyncMock(),
                ) as preview:
                    await self.handler_callbacks.cbq_cancel_any(callback, state)

                post_tg_user.assert_not_awaited()
                preview.assert_not_awaited()
                self.assertTrue(state.cleared)
                self.assertEqual(callback.message.replies[-1].text, self.common.Misc.MSG_YOU_CANCELLED_INPUT)

    async def test_meet_preview_cancel_requires_authenticated_matching_profile(self):
        for auth_result in ((500, {}), (200, {'uuid': 'current-profile-uuid'})):
            with self.subTest(auth_result=auth_result):
                callback = FakeCallback('unused')
                callback.message.answer = callback.message.reply
                state = FakeState({
                    'uuid': 'saved-profile-uuid',
                    'tg_user_sender_id': callback.from_user.id,
                    'meet_preview_edit': True,
                })

                with mock.patch.object(
                    self.handler_callbacks.Misc,
                    'post_tg_user',
                    mock.AsyncMock(return_value=auth_result),
                ), mock.patch.object(
                    self.handler_callbacks,
                    'meet_show_preview',
                    mock.AsyncMock(),
                ) as preview:
                    await self.handler_callbacks.cbq_cancel_any(callback, state)

                preview.assert_not_awaited()
                self.assertTrue(state.cleared)
                self.assertEqual(callback.message.replies[-1].text, self.common.Misc.MSG_YOU_CANCELLED_INPUT)


class LegacyMeetDeeplinkTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        install_dependency_stubs(stub_common=False)
        self.handler_callbacks = import_fresh('handler_callbacks')

    async def test_send_qr_uses_runtime_bot_username(self):
        fake_bot = FakeBot()
        self.handler_callbacks.bot = fake_bot
        profile = {'uuid': 'profile-uuid'}
        tg_user = types.SimpleNamespace(id=5454)
        qr_buffer = types.SimpleNamespace(getvalue=lambda: b'qr', name='qr.png')
        expected_url = 'https://t.me/DoveraBot?start=m-meet-token'

        with mock.patch.object(
            self.handler_callbacks.MeetId,
            'meetId_by_profile',
            mock.AsyncMock(return_value='meet-token'),
        ), mock.patch.object(
            self.handler_callbacks.Misc,
            'get_qrcode',
            mock.AsyncMock(return_value=qr_buffer),
        ) as get_qrcode:
            await self.handler_callbacks.send_qr(profile, tg_user)

        get_qrcode.assert_awaited_once_with(profile, expected_url)
        self.assertEqual(len(fake_bot.sent_photos), 1)
        self.assertEqual(fake_bot.sent_photos[0][0], 5454)
        self.assertIn(expected_url, fake_bot.sent_photos[0][2])

if __name__ == '__main__':
    unittest.main()
