from urllib.parse import parse_qs, urlsplit


def message_link(chat, message_id, thread_id=None):
    peer = chat.username or f'c/{str(chat.id).removeprefix("-100")}'
    message_path = f'{thread_id}/{message_id}' if thread_id and thread_id != 1 else str(message_id)
    return f'https://t.me/{peer}/{message_path}'


def linked_thread(text, chat):
    try:
        link = urlsplit(text.strip())
        if link.scheme != 'https' or link.netloc.lower() != 't.me':
            return None
        parts = link.path.strip('/').split('/')
        if parts[0] == 'c':
            if parts[1] != str(chat.id).removeprefix('-100'):
                return None
            parts = parts[2:]
        else:
            if parts[0].lower() != (chat.username or '').lower():
                return None
            parts = parts[1:]
        threads = parse_qs(link.query).get('thread', [])
        if len(parts) == 2 and (not threads or threads == parts[:1]):
            thread, message_id = parts
        elif len(parts) == 1 and len(threads) == 1:
            thread, message_id = threads[0], parts[0]
        else:
            return None
        if 1 < int(thread) < 2**31 and 0 < int(message_id) < 2**31:
            return int(thread)
    except (IndexError, ValueError):
        return None
    return None
