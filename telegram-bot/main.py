import asyncio
import aiohttp
from aiogram import Bot, Dispatcher, enums
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import MemoryStorage

from aiogram.client.telegram import TelegramAPIServer
from aiogram.client.session.aiohttp import AiohttpSession

from apscheduler.schedulers.asyncio import AsyncIOScheduler

import logging
import settings
import me


def _redis_key_builder(prefix):
    from aiogram.fsm.storage.redis import DefaultKeyBuilder

    try:
        return DefaultKeyBuilder(prefix=prefix, with_bot_id=True)
    except TypeError:
        return DefaultKeyBuilder(prefix=prefix)


def build_fsm_storage():
    storage_name = getattr(settings, 'BOT_FSM_STORAGE', 'redis')
    if storage_name == 'memory':
        logging.warning('Using volatile MemoryStorage for bot FSM')
        return MemoryStorage()
    if storage_name != 'redis':
        raise RuntimeError('Unsupported BOT_FSM_STORAGE: %s' % storage_name)

    try:
        import redis.asyncio as aioredis
        from aiogram.fsm.storage.redis import RedisStorage
    except Exception:
        if getattr(settings, 'BOT_FSM_REDIS_FALLBACK_TO_MEMORY', False):
            logging.exception('Redis FSM storage unavailable, falling back to MemoryStorage')
            return MemoryStorage()
        raise

    redis_connect = dict(getattr(settings, 'BOT_FSM_REDIS_CONNECT', settings.REDIS_CONNECT))
    redis_client = aioredis.Redis(**redis_connect)
    key_builder = _redis_key_builder(getattr(settings, 'BOT_FSM_REDIS_PREFIX', 'doverabot:fsm'))
    try:
        return RedisStorage(redis=redis_client, key_builder=key_builder)
    except TypeError:
        return RedisStorage(redis_client, key_builder=key_builder)


async def register_personal_commands(bot):
    # Only the unlocalized private scope changes; group and localized menus stay intact.
    scope = {'type': 'all_private_chats'}
    commands = await bot.get_my_commands(scope=scope)
    if not commands:
        commands = await bot.get_my_commands(scope={'type': 'default'})
    additions = {'myoffers': 'Мои оферы', 'bookings': 'Мои заявки', 'requests': 'Заявки мне',
                 'offers': 'Карта предложений', 'videovote': 'Голосование по ходу эфира',
                 'groups': 'Группы с ботом', 'trust_topic': 'Настроить тему доверия'}
    merged = [command for command in commands if command.command not in additions]
    merged.extend({'command': command, 'description': description} for command, description in additions.items())
    await bot.set_my_commands(merged, scope=scope)


async def main_():
    kwargs_bot = dict(
        token=settings.TOKEN,
        default=DefaultBotProperties(
            parse_mode=enums.ParseMode.HTML,
            link_preview_is_disabled=True,
    ))
    if settings.LOCAL_SERVER:
        kwargs_bot.update(
            session = AiohttpSession(
                api=TelegramAPIServer.from_base(settings.LOCAL_SERVER, is_local=True),
        ))
    elif settings.PROXY:
        kwargs_bot.update(
            session = AiohttpSession(proxy=settings.PROXY),
        )
    bot = Bot(**kwargs_bot)
    dp = Dispatcher(storage=build_fsm_storage())

    me.bot = bot
    me.dp = dp
    me.bot_data = await bot.get_me()
    me.api_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=settings.HTTP_TIMEOUT))
    try:
        from handler_bot import router as router_bot
        from handler_evening import router as router_evening
        from handler_callbacks import router as router_callbacks
        from handler_group import router as router_group
        from handler_trust_topic import observe_trust_membership, observe_trust_message, router as router_trust_topic
        from handler_offer import router as router_offer
        from handler_rental import router as router_rental
        from handler_universal_offer import router as router_universal_offer
        from handler_service_booking import router as router_service_booking
        from handler_sympas import router as router_sympas
        from handler_relatives import router as router_relatives

        schedule_start = False
        if settings.SCHEDULE_CRON:
            scheduler = AsyncIOScheduler()
            from common import Schedule
            for task in settings.SCHEDULE_CRON:
                if proc := getattr(Schedule, task, None):
                    try:
                        if scheduler.add_job(proc, 'cron', **settings.SCHEDULE_CRON[task]):
                            schedule_start = True
                    except:
                        pass
        if schedule_start:
            scheduler.start()

        dp.message.outer_middleware(observe_trust_message)
        dp.my_chat_member.outer_middleware(observe_trust_membership)
        dp.include_routers(
            router_trust_topic,
            router_universal_offer,
            router_service_booking,
            router_evening,
            router_bot,
            router_callbacks,
            router_group,
            router_offer,
            router_rental,
            router_sympas,
            router_relatives,
        )

        await register_personal_commands(bot)
        await bot.delete_webhook(drop_pending_updates=False)
        from common import Misc
        async def refresh_saved_cards():
            try:
                await Misc.refresh_group_cards()
            except Exception as exc:
                logging.exception('Group card refresh failed')
                print(f'Saved group cards: refresh failed ({type(exc).__name__})', flush=True)

        refresh = asyncio.create_task(refresh_saved_cards())
        try:
            await dp.start_polling(bot, polling_timeout=20)
        finally:
            refresh.cancel()
            await asyncio.gather(refresh, return_exceptions=True)
    finally:
        await me.api_session.close()
        me.api_session = None

if __name__ == '__main__':
    asyncio.run(main_())
