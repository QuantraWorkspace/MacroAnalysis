"""Lightweight, opt-in live progress stream for calendar event research.

Emits structured JSON lines prefixed with `__MT_STREAM__` to `sys.stderr` ONLY when
`MACRO_TERMINAL_STREAM=1` is set by the desktop host. Leaves `sys.stdout` completely
untouched so the CLI JSON contract and unit tests remain unaffected.
"""
import json
import os
import sys
import threading
import time

PREFIX = '__MT_STREAM__'
_LOCK = threading.Lock()


def enabled() -> bool:
    return os.environ.get('MACRO_TERMINAL_STREAM') == '1'


def _write_payload(payload: dict) -> None:
    line = PREFIX + json.dumps(payload, separators=(',', ':'), ensure_ascii=False) + '\n'
    try:
        with _LOCK:
            sys.stderr.write(line)
            sys.stderr.flush()
    except Exception:
        pass


def emit(stage: str, msg: str, *, level: str = 'info', tag: str = '', detail: str = '') -> None:
    if not enabled():
        return
    payload = {
        'type': 'line',
        'ts': round(time.time(), 3),
        'stage': str(stage or 'engine'),
        'level': str(level or 'info'),
        'msg': str(msg or ''),
    }
    if tag:
        payload['tag'] = str(tag)
    if detail:
        payload['detail'] = str(detail)
    _write_payload(payload)


def emit_block(
    stage: str,
    title: str,
    body: str,
    *,
    tag: str = 'TEXT',
    detail: str = '',
    lang: str = 'text',
    collapsed: bool = False,
) -> None:
    if not enabled():
        return
    text = str(body or '')
    if not text.strip():
        return
    payload = {
        'type': 'block',
        'ts': round(time.time(), 3),
        'stage': str(stage or 'engine'),
        'tag': str(tag or 'TEXT'),
        'title': str(title or 'Output'),
        'body': text[:120000],
        'lang': str(lang or 'text'),
        'collapsed': bool(collapsed),
    }
    if detail:
        payload['detail'] = str(detail)
    _write_payload(payload)


def emit_chunk(
    stream_id: str,
    text: str,
    *,
    stage: str = 'prompt',
    tag: str = 'AI',
    title: str = 'AI Response',
    kind: str = 'response',
) -> None:
    if not enabled() or not text:
        return
    _write_payload({
        'type': 'chunk',
        'ts': round(time.time(), 3),
        'streamId': str(stream_id),
        'stage': str(stage or 'prompt'),
        'tag': str(tag or 'AI'),
        'title': str(title or 'AI Response'),
        'kind': str(kind or 'response'),
        'text': str(text),
    })
