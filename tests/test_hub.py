"""Offline regression checks. Import only a temporary copy, never a live .env or DB."""
import importlib.util
import logging
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest


@pytest.fixture
def hub(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    for name in ('main.py', '.env.example'):
        shutil.copy(root / name, tmp_path / name)
    (tmp_path / '.env.example').rename(tmp_path / '.env')
    for line in (tmp_path / '.env').read_text(encoding='utf8').splitlines():
        if '=' in line and not line.startswith('#'):
            monkeypatch.delenv(line.split('=')[0], raising=False)
    for key in ('DB_PATH', 'BACKUP_DIR'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('OWNER_ID', '42')
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', '123:offline')
    spec = importlib.util.spec_from_file_location('test_bot', tmp_path / 'main.py')
    bot = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, bot)
    before = sys.modules.copy()
    try:
        spec.loader.exec_module(bot)
        yield bot
    finally:
        for name in bot._shim_names:
            if name in before:
                sys.modules[name] = before[name]
            else:
                sys.modules.pop(name, None)


def test_configuration(hub, monkeypatch):
    assert not any(hub.DEFAULT_CHANNELS.values())
    assert hub.create_application().handlers
    record = logging.makeLogRecord({'msg': 'request %s', 'args': (hub.BOT_TOKEN,)})
    assert hub.BOT_TOKEN not in hub.BotLogFormatter().format(record)
    monkeypatch.setattr(hub, 'OWNER_ID', 0)
    with pytest.raises(ValueError, match='OWNER_ID'):
        hub.create_application()
    monkeypatch.setattr(hub, 'BOT_TOKEN', '')
    with pytest.raises(ValueError, match='TELEGRAM_BOT_TOKEN'):
        hub.create_application()


@pytest.mark.asyncio
async def test_start_upgrade_and_backup(hub):
    app = hub.create_application()
    await hub.post_init(app)
    try:
        message = AsyncMock()
        user = NS(id=73, username=None, first_name='A&B', last_name=None)
        await hub.start_command(NS(effective_message=message, effective_user=user),
                                NS(args=[], bot=AsyncMock()))
        assert 'A&amp;B' in message.reply_text.await_args.kwargs['text']
        assert (await hub.UserRepository.activate_trial_24h(73))[0]
        await hub.run_migrations()
        assert not (await hub.UserRepository.activate_trial_24h(73))[0]
        assert (await hub.UserRepository.get_user(73)).has_active_vip
        assert (await hub.UserRepository.get_user(42)).role == 'owner'
        ok, path, size, checksum = await hub.BackupEngine.create_backup()
        assert ok and size and hub.calculate_sha256(path) == checksum
        assert hub.BackupEngine.verify_backup_integrity(path)[0]
    finally:
        await hub.post_shutdown(app)


@pytest.mark.asyncio
async def test_manual_payment_requires_configuration(hub):
    await hub.run_migrations()
    query = NS(data='pay_card_plan_vip_15d', from_user=NS(id=73),
               answer=AsyncMock(), edit_message_text=AsyncMock())
    context = NS(bot=AsyncMock(), user_data={})
    await hub.handle_subscription_callbacks(NS(callback_query=query), context)
    query.edit_message_text.assert_not_awaited()
    assert not context.user_data
    await hub.SettingsRepository.set_card_info('test', 'Test', '')
    await hub.run_migrations()
    await hub.handle_subscription_callbacks(NS(callback_query=query), context)
    assert context.user_data['pending_card_order']['amount_toman'] == 120000
    query.edit_message_text.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['document', 'video', 'photo', 'audio', 'voice',
                                  'animation', 'video_note', 'sticker'])
async def test_media_round_trip(hub, kind):
    await hub.run_migrations()
    bot = AsyncMock()
    owner = await hub.UserRepository.get_user(42)
    media = NS(file_name='demo', file_id='remote', file_unique_id='unique', file_size=12)
    message = NS(document=None, video=None, photo=[], audio=None, voice=None,
                 animation=None, video_note=None, sticker=None)
    setattr(message, kind, [media] if kind == 'photo' else media)
    if kind == 'animation':  # Telegram also sets document for compatibility
        message.document = media
    saved = await hub.FileEngine.ingest_media(bot, owner, message, anti_forward=True)
    link, item = await hub.LinkRepository.get_link_with_file(saved.token)
    assert item.file_type == kind and link.file_id == item.id
    await hub.FileEngine.deliver_file(bot, owner.id, item)
    sent = getattr(bot, 'send_' + kind).await_args.kwargs
    assert sent[kind] == 'remote' and sent['protect_content'] is True


@pytest.mark.asyncio
async def test_link_settings_survive_independent_edits(hub):
    await hub.run_migrations()
    bot = AsyncMock()
    owner = await hub.UserRepository.get_user(42)
    media = NS(file_name='demo', file_id='remote', file_unique_id='unique', file_size=12)
    item = await hub.FileEngine.ingest_media(bot, owner, NS(document=media, animation=None))
    for field, value in [('password', 'sample'), ('limit', '1'), ('password', 'changed')]:
        update = NS(effective_user=owner, effective_message=AsyncMock(text=value))
        context = NS(bot=bot, user_data={f'awaiting_{field}_file_id': item.id})
        await hub.handle_any_text_message(update, context)
    link, _ = await hub.LinkRepository.get_link_with_file(item.token)
    assert link.password == 'changed' and link.max_downloads == 1
    await hub.LinkRepository.increment_downloads(link.id)
    assert not (await hub.LinkRepository.get_link_by_id(link.id)).is_active
    context.user_data['awaiting_limit_file_id'] = item.id
    update.effective_message.text = '0'
    await hub.handle_any_text_message(update, context)
    assert (await hub.LinkRepository.get_link_by_id(link.id)).is_active


@pytest.mark.asyncio
async def test_next_upload_category(hub):
    await hub.run_migrations()
    owner = await hub.UserRepository.get_user(42)
    group = await hub.PackageRepository.create_group('Examples')
    query = NS(from_user=owner, data='choose_category', answer=AsyncMock(), edit_message_text=AsyncMock())
    context = NS(bot=AsyncMock(), user_data={})
    context.bot.get_me.return_value = NS(username='demo_bot')
    await hub.handle_user_callbacks(NS(callback_query=query), context)
    menu = query.edit_message_text.await_args.kwargs['reply_markup']
    query.data = menu.inline_keyboard[0][0].callback_data
    await hub.handle_user_callbacks(NS(callback_query=query), context)
    media = NS(file_name='demo', file_id='remote', file_unique_id='unique', file_size=12)
    message = NS(document=media, animation=None, reply_text=AsyncMock())
    await hub.handle_media_upload(NS(effective_user=owner, effective_message=message), context)
    assert 'next_category' not in context.user_data
    assert (await hub.FileRepository.list_user_files(42))[0].category_id == group.id
    assert 'reply_markup' in message.reply_text.await_args.kwargs


@pytest.mark.asyncio
async def test_forum_message(hub, monkeypatch):
    await hub.run_migrations()
    monkeypatch.setattr(hub, 'FORUM_SUPERGROUP_ID', -42)
    bot = AsyncMock()
    await hub.ForumTopicManager.send_to_topic(bot, 'support', 'hello', parse_mode='HTML')
    bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_regular_user_cannot_review_orders_or_answer_tickets(hub):
    await hub.run_migrations()
    context = NS(bot=AsyncMock(), user_data={})
    for handler, data in [(hub.handle_ticket_callback, 'reply_ticket_12'),
                          (hub.handle_admin_receipt_action, 'rcpt_approve_12')]:
        query = NS(from_user=NS(id=77), data=data, answer=AsyncMock())
        await handler(NS(callback_query=query), context)
        assert query.answer.await_args.kwargs['show_alert']
        assert not context.user_data


def test_private_settings(hub, monkeypatch):
    assert not hub.SEND_BACKUPS_TO_OWNER
    assert not hub.COPY_MEDIA_TO_OWNER_ON_STORAGE_FAILURE
    for value, expected in [('false', False), ('1', True)]:
        monkeypatch.setenv('SEND_BACKUPS_TO_OWNER', value)
        assert hub.env_switch('SEND_BACKUPS_TO_OWNER') is expected
    monkeypatch.setenv('SEND_BACKUPS_TO_OWNER', 'typo')
    with pytest.raises(ValueError, match='SEND_BACKUPS_TO_OWNER'):
        hub.env_switch('SEND_BACKUPS_TO_OWNER')
    assert 'owner_id' not in hub.get_safe_config_summary()
    assert hub.BOT_TOKEN not in repr(hub.get_safe_config_summary())


@pytest.mark.asyncio
async def test_notifications_go_to_the_responsible_role(hub):
    await hub.run_migrations()
    for uid, role in [(81, 'finance_admin'), (82, 'support_admin'), (83, 'system_admin')]:
        await hub.UserRepository.create_or_update(uid, None, 'Test')
        await hub.db_manager.execute('UPDATE users SET role = ? WHERE id = ?', (role, uid))
    assert set(await hub.UserRepository.get_admin_user_ids('finance_admin')) == {42, 81, 83}
    assert set(await hub.UserRepository.get_admin_user_ids('support_admin')) == {42, 82, 83}
    await hub.UserRepository.set_user_ban(81, True)
    assert set(await hub.UserRepository.get_admin_user_ids('finance_admin')) == {42, 83}


@pytest.mark.asyncio
async def test_stars_invoice_validates_payer_and_creates_pay_button(hub):
    await hub.run_migrations()
    await hub.UserRepository.create_or_update(73, None, 'Buyer')
    order = await hub.PaymentEngine.create_stars_order(73, 'plan', 'vip_15d', 40)
    bot = AsyncMock()
    gateway = hub.TelegramStarsGateway()
    await gateway.create_payment_request(bot, order, 73)
    keyboard = bot.send_invoice.await_args.kwargs['reply_markup'].inline_keyboard
    assert keyboard[0][0].pay
    for payer, currency, total, expected in [
        (73, 'XTR', 40, True), (74, 'XTR', 40, False),
        (73, 'USD', 40, False), (73, 'XTR', 1, False),
    ]:
        query = NS(invoice_payload=order.id, from_user=NS(id=payer),
                   currency=currency, total_amount=total, answer=AsyncMock())
        await gateway.handle_pre_checkout(query)
        assert query.answer.await_args.kwargs['ok'] is expected
    assert not (await hub.ManualReceiptGateway.approve_receipt(bot, order.id, 42))[0]
    await hub.OrderRepository.update_status(order.id, 'CANCELLED')
    assert not (await hub.PaymentEngine.fulfill_order(bot, order.id))[0]
