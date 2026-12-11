"""Unified multi-provider LLM client with automatic key rotation and quota failover.

Provider failover order: Gemini -> CoArena -> NVIDIA NIM -> SEA-LION.
Within each provider, keys are loaded from keychain (Gemini), process environment, and the git-ignored .env
(supporting duplicate names, numbered suffixes like _1/_2 or 1/2, and deduplicating identical keys).
Exhausted or failing keys are placed on a persisted cooldown (keyed by SHA-256 fingerprint only; raw keys are
never written to disk or logs) so subsequent subprocess calls immediately route to the next healthy key or provider.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request

from . import config as _cfg
from . import http_util
from . import log_util
from . import research_stream as _stream
from . import secrets_store

DEFAULT_MODEL = _cfg.GEMINI_DEFAULT_MODELS[0]

# Provider specs in strict failover order.
PROVIDER_SPECS = (
    {
        'name': 'gemini',
        'kind': 'gemini',
        'keychain': 'GEMINI_API_KEY',
        'exact_keys': ('INTELLIGENT_ENGINE_API_KEY', 'GEMINI_API_KEY', 'GOOGLE_API_KEY'),
        'numbered_re': re.compile(r'^(?:INTELLIGENT_ENGINE_API_KEY|GEMINI_API_KEY|GOOGLE_API_KEY)_?(\d+)$'),
        'model_vars': ('INTELLIGENT_ENGINE_MODEL', 'GEMINI_MODEL'),
        'base_url_var': None,
        'default_base_url': None,
        'default_models': _cfg.GEMINI_DEFAULT_MODELS,
    },
    {
        'name': 'coarena',
        'kind': 'openai',
        'keychain': None,
        'exact_keys': ('COARENA_API_KEY',),
        'numbered_re': re.compile(r'^COARENA_API_KEY_?(\d+)$'),
        'model_vars': ('COARENA_MODEL',),
        'base_url_var': 'COARENA_BASE_URL',
        'default_base_url': _cfg.COARENA_BASE_URL,
        'default_models': _cfg.COARENA_DEFAULT_MODELS,
    },
    {
        'name': 'nvidia',
        'kind': 'openai',
        'keychain': None,
        'exact_keys': ('NVIDIA_API_KEY', 'NVIDIA_NIM_API_KEY'),
        'numbered_re': re.compile(r'^(?:NVIDIA_API_KEY|NVIDIA_NIM_API_KEY)_?(\d+)$'),
        'model_vars': ('NVIDIA_MODEL', 'NVIDIA_NIM_MODEL'),
        'base_url_var': 'NVIDIA_BASE_URL',
        'default_base_url': _cfg.NVIDIA_BASE_URL,
        'default_models': _cfg.NVIDIA_DEFAULT_MODELS,
    },
    {
        'name': 'sealion',
        'kind': 'openai',
        'keychain': None,
        'exact_keys': ('SEALION_API_KEY', 'SEA_LION_API_KEY'),
        'numbered_re': re.compile(r'^(?:SEALION_API_KEY|SEA_LION_API_KEY)_?(\d+)$'),
        'model_vars': ('SEALION_MODEL', 'SEA_LION_MODEL'),
        'base_url_var': 'SEALION_BASE_URL',
        'default_base_url': _cfg.SEALION_BASE_URL,
        'default_models': _cfg.SEALION_DEFAULT_MODELS,
    },
)

_MODEL_VAR_NAMES = {var for spec in PROVIDER_SPECS for var in spec['model_vars']}
_BASE_URL_VAR_NAMES = {spec['base_url_var'] for spec in PROVIDER_SPECS if spec['base_url_var']}

_NON_CHAT_MODEL_RE = re.compile(
    r'(?:^|[/._-])(?:embed|embedding|rerank|whisper|tts|audio|speech|transcrib|dall-e|imagen|flux|'
    r'stable-diffusion|sdxl|video|moderation|guard|shield|reward|classify|bge|e5|gte|nv-embed|'
    r'snowflake-arctic-embed|cosmos|vila|nemoretriever|parse|ocr|deplot|gliner|corridor|safety)(?:$|[/._-])',
    re.I,
)
_PREFERRED_MODEL_RE = re.compile(
    r'(?:flash|haiku|mini|instruct|chat|sonnet|llama-3\.[13]|qwen|gemma|deepseek|sea-lion|gpt|claude|gemini|mistral)',
    re.I,
)
_THINK_RE = re.compile(r'<think>.*?</think>', re.I | re.S)
_FENCE_RE = re.compile(r'^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$', re.I | re.S)

_GEMINI_ERRORS = {
    400: 'Intelligent Engine rejected the request. Check the API key and configured model.',
    401: 'Intelligent Engine authentication failed. Check your API key.',
    402: 'Intelligent Engine credits or quota exhausted on all configured keys.',
    403: 'Intelligent Engine access denied. Check the key, project access, and region.',
    404: 'Intelligent Engine model unavailable. Check configured model in settings.',
    429: 'Intelligent Engine quota or rate limit reached on all configured keys.',
    503: 'Intelligent Engine service temporarily experiencing high demand. Please try again in a few moments.',
}


def _match_key_provider(name):
    """Return (provider_name, sort_rank) if env var name is a key for any provider, else None."""
    for spec in PROVIDER_SPECS:
        if name in spec['exact_keys']:
            return spec['name'], (0, spec['exact_keys'].index(name), name)
        m = spec['numbered_re'].match(name)
        if m:
            return spec['name'], (1, int(m.group(1)), name)
    return None


def _is_recognized_var(name):
    return name in _MODEL_VAR_NAMES or name in _BASE_URL_VAR_NAMES or _match_key_provider(name) is not None


def _dedupe(items):
    seen = set()
    out = []
    for item in items:
        v = (item or '').strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def _read_env_entries(path):
    """Parse recognized LLM key/model/base-url lines from a .env file, keeping duplicate keys in order."""
    file_keys = {spec['name']: [] for spec in PROVIDER_SPECS}
    file_vars = {}
    if not path or not Path(path).exists():
        return file_keys, file_vars
    for line_number, raw_line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        name, sep, value = stripped.removeprefix('export ').partition('=')
        name = name.strip()
        if not sep or not _is_recognized_var(name):
            continue
        try:
            parts = shlex.split(value, comments=True)
        except ValueError:
            raise ValueError(f'Invalid .env quoting on line {line_number}.') from None
        if len(parts) > 1:
            raise ValueError(f'Invalid .env value on line {line_number}.')
        v = parts[0] if parts else ''
        file_vars[name] = v
        matched = _match_key_provider(name)
        if matched and v:
            provider_name, rank = matched
            file_keys[provider_name].append((rank, line_number, v))
    return file_keys, file_vars


def _env_keys_for_provider(spec):
    found = []
    for name, value in os.environ.items():
        if not value:
            continue
        matched = _match_key_provider(name)
        if matched and matched[0] == spec['name']:
            found.append((matched[1], value.strip()))
    found.sort(key=lambda item: item[0])
    return [v for _, v in found if v]


def load_config(env_file=None):
    """Load all configured LLM providers and keys from keychain, os.environ, and .env.

    Priority within each provider: keychain (Gemini) -> os.environ -> .env file, deduplicated in order.
    Preserves duplicate GEMINI_API_KEY lines and numbered keys (_1/_2 or 1/2) even when Electron's dotenv
    pre-populates a single key into os.environ.
    """
    if env_file is None:
        path = _cfg.ENV_FILE if _cfg.ENV_FILE.exists() or not _cfg.SEED_ENV_FILE.exists() else _cfg.SEED_ENV_FILE
    else:
        path = env_file
    file_keys, file_vars = _read_env_entries(path)

    providers = []
    gemini_keys = []
    gemini_model = DEFAULT_MODEL

    for spec in PROVIDER_SPECS:
        pname = spec['name']
        ordered = []
        if spec['keychain']:
            kc = secrets_store.keychain_get(spec['keychain'])
            if kc:
                ordered.append(kc)
        ordered.extend(_env_keys_for_provider(spec))
        f_entries = sorted(file_keys[pname], key=lambda item: (item[0], item[1]))
        ordered.extend(v for _, _, v in f_entries)
        keys = _dedupe(ordered)

        explicit_model = ''
        for var in spec['model_vars']:
            val = (os.environ.get(var) or '').strip()
            if val:
                explicit_model = val
                break
        if not explicit_model:
            for var in spec['model_vars']:
                val = (file_vars.get(var) or '').strip()
                if val:
                    explicit_model = val
                    break

        models = _dedupe([explicit_model, *spec['default_models']])
        model = models[0] if models else DEFAULT_MODEL

        base_url = spec['default_base_url']
        if spec['base_url_var']:
            custom_url = (os.environ.get(spec['base_url_var']) or file_vars.get(spec['base_url_var']) or '').strip()
            if custom_url:
                base_url = custom_url.rstrip('/')

        if pname == 'gemini':
            gemini_keys = keys
            gemini_model = model

        if keys:
            providers.append({
                'name': pname,
                'kind': spec['kind'],
                'base_url': base_url,
                'keys': keys,
                'model': model,
                'models': models,
                'explicit_model': bool(explicit_model),
            })

    primary_keys = gemini_keys or (providers[0]['keys'] if providers else [])
    primary_key = primary_keys[0] if primary_keys else ''
    return {
        'key': primary_key,
        'keys': primary_keys,
        'model': gemini_model,
        'providers': providers,
        'providerSummary': [
            {'name': p['name'], 'keyCount': len(p['keys']), 'model': p['model']}
            for p in providers
        ],
    }


def has_any_key(settings=None):
    cfg = settings if settings is not None else load_config()
    if cfg.get('providers'):
        return any(p.get('keys') for p in cfg['providers'])
    return bool(cfg.get('key') or cfg.get('keys'))


def _normalize_providers(settings, gemini_models=None):
    """Normalize either a full load_config() dict or a legacy {'key', 'keys', 'model'} test dict."""
    raw_providers = settings.get('providers')
    if raw_providers is not None:
        out = []
        for p in raw_providers:
            keys = _dedupe(p.get('keys') or ([p['key']] if p.get('key') else []))
            if not keys:
                continue
            models = list(p.get('models') or [])
            if p.get('model') and p['model'] not in models:
                models.insert(0, p['model'])
            if p.get('kind') == 'gemini' and gemini_models:
                for m in gemini_models:
                    if m not in models:
                        models.append(m)
            if not models:
                models = [DEFAULT_MODEL]
            out.append({**p, 'keys': keys, 'models': _dedupe(models), 'model': models[0]})
        return out

    keys = _dedupe(settings.get('keys') or ([settings['key']] if settings.get('key') else []))
    if not keys:
        return []
    primary_model = settings.get('model') or (gemini_models[0] if gemini_models else DEFAULT_MODEL)
    models = _dedupe([primary_model, *(gemini_models or _cfg.GEMINI_DEFAULT_MODELS)])
    return [{
        'name': 'gemini',
        'kind': 'gemini',
        'base_url': None,
        'keys': keys,
        'model': models[0],
        'models': models,
        'explicit_model': bool(settings.get('model')),
    }]


# ---- Persisted cooldown state & model discovery cache (hashed keys only; never stores secrets) ----

def _key_id(provider_name, key, scope='generate'):
    return sha256(f'{provider_name}:{scope}:{key}'.encode()).hexdigest()[:16]


def _read_json_safe(path):
    try:
        if path and Path(path).exists():
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def _write_json_atomic(path, payload):
    if not path:
        return
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f'{p.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp')
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding='utf-8')
        os.replace(tmp, p)
    except OSError:
        pass


def _load_state(state_file, now):
    data = _read_json_safe(state_file)
    entries = data.get('keys') if isinstance(data.get('keys'), dict) else {}
    # Prune stale entries older than 24h past expiry so the state file stays tiny.
    cleaned = {
        k: v for k, v in entries.items()
        if isinstance(v, dict) and float(v.get('cooldownUntil', 0)) > now - 86400
    }
    return {'keys': cleaned}


def _save_state(state_file, state):
    _write_json_atomic(state_file, state)


def _cooldown_until(state, provider_name, key, scope='generate'):
    entry = state['keys'].get(_key_id(provider_name, key, scope))
    if not isinstance(entry, dict):
        return 0.0
    try:
        return float(entry.get('cooldownUntil', 0.0))
    except (TypeError, ValueError):
        return 0.0


def _mark_cooldown(state, state_file, provider_name, key, reason, seconds, now, scope='generate'):
    kid = _key_id(provider_name, key, scope)
    state['keys'][kid] = {
        'provider': provider_name,
        'scope': scope,
        'reason': reason,
        'cooldownUntil': round(now + seconds, 1),
        'updatedAt': datetime.fromtimestamp(now, tz=timezone.utc).isoformat(timespec='seconds'),
    }
    if state_file:
        _save_state(state_file, state)


def _clear_cooldown(state, state_file, provider_name, key, scopes=('generate',)):
    changed = False
    for scope in scopes:
        kid = _key_id(provider_name, key, scope)
        if kid in state['keys']:
            del state['keys'][kid]
            changed = True
    if changed and state_file:
        _save_state(state_file, state)


def _partition_keys(keys, state, provider_name, now, scopes=('generate',)):
    """Split keys into fresh (non-cooled-down) and cooled-down (ordered by earliest expiry)."""
    fresh = []
    cooled = []
    for idx, key in enumerate(keys):
        until = max((_cooldown_until(state, provider_name, key, sc) for sc in scopes), default=0.0)
        if until > now:
            cooled.append((until, idx, key))
        else:
            fresh.append((idx, key))
    cooled.sort(key=lambda item: (item[0], item[1]))
    return [k for _, k in fresh], [k for _, _, k in cooled]


def _load_cached_models(cache_file, provider_name, base_url, now):
    if not cache_file:
        return [], ''
    data = _read_json_safe(cache_file)
    entry = data.get(provider_name)
    if not isinstance(entry, dict) or entry.get('baseUrl') != base_url:
        return [], ''
    fetched_at = float(entry.get('fetchedAt', 0.0) or 0.0)
    preferred = entry.get('preferredModel') if isinstance(entry.get('preferredModel'), str) else ''
    models = entry.get('models') if isinstance(entry.get('models'), list) and (now - fetched_at) < _cfg.LLM_MODELS_CACHE_TTL_S else []
    return [m for m in models if isinstance(m, str) and m.strip()], preferred


def _save_cached_models(cache_file, provider_name, base_url, now, models=None, preferred_model=None):
    if not cache_file:
        return
    data = _read_json_safe(cache_file)
    entry = data.get(provider_name) if isinstance(data.get(provider_name), dict) else {}
    entry = {**entry, 'baseUrl': base_url}
    if models is not None:
        entry['models'] = list(models[:12])
        entry['fetchedAt'] = round(now, 1)
    if preferred_model:
        entry['preferredModel'] = preferred_model
        entry['preferredAt'] = round(now, 1)
    data[provider_name] = entry
    _write_json_atomic(cache_file, data)


# ---- HTTP error classification & OpenAI <-> Gemini translation ----

def _error_detail(err):
    body = ''
    try:
        fp = getattr(err, 'fp', None)
        if fp is not None:
            raw = fp.read(4096)
            body = raw.decode('utf-8', 'ignore') if isinstance(raw, (bytes, bytearray)) else str(raw)
    except Exception:
        body = ''
    retry_after = None
    try:
        headers = getattr(err, 'headers', None)
        ra = headers.get('Retry-After') if headers else None
        if ra and str(ra).strip().isdigit():
            retry_after = max(15, min(int(str(ra).strip()), 86400))
    except Exception:
        retry_after = None
    return body.lower(), retry_after


def _classify_key_error(code, body_lower, retry_after):
    """Return (reason, cooldown_seconds) if this HTTP error indicates key exhaustion/auth failure."""
    quota_words = ('insufficient_quota', 'exceeded your current quota', 'quota', 'daily', 'rpd', 'credit', 'balance', 'billing', 'exhausted', 'limit reached')
    auth_words = ('api_key_invalid', 'api key not valid', 'invalid api key', 'invalid_api_key', 'unauthorized', 'invalid key', 'revoked', 'suspended')
    if code == 402:
        return 'credit', retry_after or _cfg.LLM_CREDIT_COOLDOWN_S
    if code in (401, 403):
        if any(w in body_lower for w in ('credit', 'balance', 'billing', 'quota')):
            return 'credit', retry_after or _cfg.LLM_CREDIT_COOLDOWN_S
        return 'auth', retry_after or _cfg.LLM_AUTH_COOLDOWN_S
    if code == 429:
        if any(w in body_lower for w in quota_words):
            return 'quota', retry_after or _cfg.LLM_QUOTA_COOLDOWN_S
        return 'rate_limit', retry_after or _cfg.LLM_RATE_LIMIT_COOLDOWN_S
    if code == 400:
        if any(w in body_lower for w in ('insufficient_quota', 'insufficient credit', 'insufficient balance', 'out of credits', 'quota exceeded', 'exceeded your current quota')):
            return 'quota', retry_after or _cfg.LLM_QUOTA_COOLDOWN_S
        if any(w in body_lower for w in auth_words):
            return 'auth', retry_after or _cfg.LLM_AUTH_COOLDOWN_S
    return None, 0


def _is_model_error(code, body_lower):
    if code == 404:
        return True
    if code == 400 and 'model' in body_lower:
        return any(tok in body_lower for tok in (
            'not found', 'does not exist', 'not supported', 'unavailable', 'invalid', 'deprecated', 'unknown', 'not exist', 'no such',
        ))
    return False


def _contents_to_openai_messages(system_instruction, contents, generation_config):
    messages = []
    sys_parts = []
    if system_instruction:
        sys_parts.append(str(system_instruction).strip())

    gen = generation_config or {}
    wants_json = gen.get('responseMimeType') == 'application/json'
    schema = gen.get('responseSchema')
    if schema:
        compact_schema = json.dumps(schema, separators=(',', ':'))
        sys_parts.append(
            'Return ONLY a single valid JSON object (no markdown fences, no commentary) matching this exact JSON schema:\n'
            + compact_schema
        )
    elif wants_json:
        sys_parts.append('Return ONLY valid JSON with no markdown code fences or extra text.')

    if sys_parts:
        messages.append({'role': 'system', 'content': '\n\n'.join(sys_parts)})

    for item in contents or []:
        role = item.get('role') or 'user'
        if role == 'model':
            role = 'assistant'
        elif role not in ('system', 'user', 'assistant'):
            role = 'user'
        parts = item.get('parts') or []
        text = ''.join(str(p.get('text', '')) for p in parts if isinstance(p, dict) and p.get('text'))
        if text:
            messages.append({'role': role, 'content': text})
    return messages


def _extract_json_text(text):
    cleaned = _FENCE_RE.sub(r'\1', text.strip()).strip()
    try:
        json.loads(cleaned)
        return cleaned
    except (ValueError, TypeError):
        pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch in '{[':
            try:
                obj, _ = decoder.raw_decode(cleaned, idx)
                return json.dumps(obj, ensure_ascii=False)
            except (ValueError, TypeError):
                continue
    return None


def _extract_openai_text(raw, wants_json=False):
    choices = raw.get('choices') if isinstance(raw, dict) else None
    if not choices or not isinstance(choices, list):
        return None
    choice = choices[0] if isinstance(choices[0], dict) else {}
    msg = choice.get('message') if isinstance(choice.get('message'), dict) else {}
    content = msg.get('content')
    if isinstance(content, list):
        content = ''.join(
            str(part.get('text', '')) for part in content
            if isinstance(part, dict) and part.get('text')
        )
    if not isinstance(content, str):
        return None
    text = _THINK_RE.sub('', content).strip()
    if '</think>' in text.lower():
        text = re.split(r'</think>', text, flags=re.I)[-1].strip()
    if not text:
        return None
    if wants_json:
        extracted = _extract_json_text(text)
        if extracted is None:
            return None
        return extracted
    return text


def _as_gemini_envelope(text, provider_name, model_name):
    return {
        'candidates': [{
            'finishReason': 'STOP',
            'content': {'parts': [{'text': text}]},
        }],
        '_provider': provider_name,
        '_model': model_name,
    }


def _discover_openai_models(provider_name, base_url, key, opener, timeout, cache_file, now):
    """Query GET {base_url}/models to find available chat models when defaults are unavailable."""
    url = f"{base_url.rstrip('/')}/models"
    req = Request(
        url,
        method='GET',
        headers={
            'Authorization': f'Bearer {key}',
            'Accept': 'application/json',
            'User-Agent': _cfg.UA_APP,
        },
    )
    try:
        with opener(req, timeout=min(timeout, 15)) as response:
            payload = json.load(response)
    except Exception:
        return []

    raw_items = []
    if isinstance(payload, dict):
        if isinstance(payload.get('data'), list):
            raw_items = payload['data']
        elif isinstance(payload.get('models'), list):
            raw_items = payload['models']
    elif isinstance(payload, list):
        raw_items = payload

    candidates = []
    for item in raw_items:
        mid = item.get('id') or item.get('name') if isinstance(item, dict) else (item if isinstance(item, str) else '')
        mid = (mid or '').strip()
        if not mid or _NON_CHAT_MODEL_RE.search(mid):
            continue
        candidates.append(mid)

    candidates = _dedupe(candidates)
    preferred = [m for m in candidates if _PREFERRED_MODEL_RE.search(m)]
    others = [m for m in candidates if not _PREFERRED_MODEL_RE.search(m)]
    ordered = (preferred + others)[:12]
    if ordered:
        _save_cached_models(cache_file, provider_name, base_url, now, models=ordered)
    return ordered


def _log_rotation(message, *args):
    try:
        log_util.logger('macro_terminal.llm').info(message, *args)
    except Exception:
        pass


# ---- Provider execution engines ----

def _emit_prompt_blocks(system_instruction, contents):
    """Emit the full system prompt and user context payload to the live terminal stream."""
    if not _stream.enabled():
        return
    sys_txt = str(system_instruction or '').strip()
    if sys_txt:
        _stream.emit_block(
            'prompt',
            f'System Prompt ({len(sys_txt):,} chars)',
            sys_txt,
            tag='SYS',
            lang='markdown',
            collapsed=False,
        )
    parts_txt = []
    for item in (contents or []):
        if isinstance(item, dict):
            for part in (item.get('parts') or []):
                if isinstance(part, dict) and part.get('text'):
                    parts_txt.append(str(part['text']))
    user_raw = '\n\n'.join(parts_txt).strip()
    if user_raw:
        lang = 'text'
        formatted = user_raw
        if user_raw.startswith('{') or user_raw.startswith('['):
            try:
                formatted = json.dumps(json.loads(user_raw), indent=2, ensure_ascii=False)
                lang = 'json'
            except Exception:
                pass
        _stream.emit_block(
            'prompt',
            f'User Prompt & Context ({len(formatted):,} chars)',
            formatted,
            tag='USER',
            lang=lang,
            collapsed=False,
        )


def _merge_grounding(acc, incoming):
    if not isinstance(incoming, dict) or not incoming:
        return acc
    if not acc:
        return dict(incoming)
    merged = dict(acc)
    for list_key in ('groundingChunks', 'groundingSupports', 'webSearchQueries'):
        if incoming.get(list_key):
            merged[list_key] = list(merged.get(list_key) or []) + list(incoming[list_key])
    if incoming.get('searchEntryPoint'):
        merged['searchEntryPoint'] = incoming['searchEntryPoint']
    return merged


def _read_gemini_response(response, *, streaming, stream_prefix, model):
    """Read Gemini generateContent JSON or live SSE streamGenerateContent, emitting chunks in real time."""
    if not streaming:
        raw = json.load(response)
        if _stream.enabled():
            cand = (raw.get('candidates') or [{}])[0]
            for part in (cand.get('content', {}).get('parts') or []):
                txt = part.get('text') or ''
                if not txt:
                    continue
                if part.get('thought'):
                    _stream.emit_chunk(f'{stream_prefix}-thought', txt, tag='THINK', title=f'AI Thinking · gemini/{model}', kind='thought')
                else:
                    _stream.emit_chunk(f'{stream_prefix}-out', txt, tag='AI', title=f'AI Response · gemini/{model}', kind='response')
        return raw

    ctype = ''
    try:
        ctype = str(response.headers.get('Content-Type') or '').lower()
    except Exception:
        pass
    if 'text/event-stream' not in ctype and hasattr(response, 'read'):
        raw_bytes = response.read()
        raw_str = raw_bytes.decode('utf-8', errors='replace') if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes)
        if raw_str.lstrip().startswith('{') or raw_str.lstrip().startswith('['):
            parsed = json.loads(raw_str)
            if isinstance(parsed, list):
                chunks = parsed
            else:
                cand = (parsed.get('candidates') or [{}])[0]
                for part in (cand.get('content', {}).get('parts') or []):
                    txt = part.get('text') or ''
                    if not txt:
                        continue
                    if part.get('thought'):
                        _stream.emit_chunk(f'{stream_prefix}-thought', txt, tag='THINK', title=f'AI Thinking · gemini/{model}', kind='thought')
                    else:
                        _stream.emit_chunk(f'{stream_prefix}-out', txt, tag='AI', title=f'AI Response · gemini/{model}', kind='response')
                return parsed
        else:
            chunks = []
            for ln in raw_str.splitlines():
                ln = ln.strip()
                if ln.startswith('data:'):
                    data_str = ln[5:].strip()
                    if data_str and data_str != '[DONE]':
                        try:
                            chunks.append(json.loads(data_str))
                        except Exception:
                            pass
    else:
        chunks = None

    text_buf = []
    thought_buf = []
    finish_reason = None
    grounding = {}

    def _consume_event(obj):
        nonlocal finish_reason, grounding
        if not isinstance(obj, dict):
            return
        cand = (obj.get('candidates') or [None])[0]
        if not isinstance(cand, dict):
            return
        if cand.get('finishReason'):
            finish_reason = cand['finishReason']
        if cand.get('groundingMetadata'):
            grounding = _merge_grounding(grounding, cand['groundingMetadata'])
        for part in (cand.get('content', {}).get('parts') or []):
            if not isinstance(part, dict):
                continue
            txt = part.get('text') or ''
            if not txt:
                continue
            if part.get('thought'):
                thought_buf.append(txt)
                _stream.emit_chunk(f'{stream_prefix}-thought', txt, tag='THINK', title=f'AI Thinking · gemini/{model}', kind='thought')
            else:
                text_buf.append(txt)
                _stream.emit_chunk(f'{stream_prefix}-out', txt, tag='AI', title=f'AI Response · gemini/{model}', kind='response')

    if chunks is not None:
        for obj in chunks:
            _consume_event(obj)
    else:
        for raw_line in response:
            line = raw_line.decode('utf-8', errors='replace').strip() if isinstance(raw_line, (bytes, bytearray)) else str(raw_line).strip()
            if not line.startswith('data:'):
                continue
            data_str = line[5:].strip()
            if not data_str or data_str == '[DONE]':
                continue
            try:
                _consume_event(json.loads(data_str))
            except Exception:
                continue

    parts = []
    if thought_buf:
        parts.append({'text': ''.join(thought_buf), 'thought': True})
    joined_text = ''.join(text_buf)
    if text_buf:
        parts.append({'text': joined_text})
    if not parts:
        return {'candidates': []}
    if not finish_reason:
        stripped = joined_text.lstrip()
        if stripped.startswith('{'):
            try:
                json.loads(stripped)
                finish_reason = 'STOP'
            except Exception:
                finish_reason = 'INCOMPLETE'
        else:
            finish_reason = 'STOP'
    cand_out = {
        'content': {'role': 'model', 'parts': parts},
        'finishReason': finish_reason,
    }
    if grounding:
        cand_out['groundingMetadata'] = grounding
    return {'candidates': [cand_out]}


def _read_openai_response(response, *, streaming, stream_prefix, pname, model, wants_json):
    """Read OpenAI-compatible JSON or live SSE chat completion, emitting tokens in real time."""
    if not streaming:
        raw = json.load(response)
        text = _extract_openai_text(raw, wants_json=wants_json)
        if text and _stream.enabled():
            _stream.emit_chunk(f'{stream_prefix}-out', text, tag='AI', title=f'AI Response · {pname}/{model}', kind='response')
        return text

    ctype = ''
    try:
        ctype = str(response.headers.get('Content-Type') or '').lower()
    except Exception:
        pass
    if 'text/event-stream' not in ctype and hasattr(response, 'read'):
        raw_bytes = response.read()
        raw_str = raw_bytes.decode('utf-8', errors='replace') if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes)
        if raw_str.lstrip().startswith('{'):
            text = _extract_openai_text(json.loads(raw_str), wants_json=wants_json)
            if text:
                _stream.emit_chunk(f'{stream_prefix}-out', text, tag='AI', title=f'AI Response · {pname}/{model}', kind='response')
            return text
        lines_iter = raw_str.splitlines()
    else:
        lines_iter = response

    content_chunks = []
    for raw_line in lines_iter:
        line = raw_line.decode('utf-8', errors='replace').strip() if isinstance(raw_line, (bytes, bytearray)) else str(raw_line).strip()
        if not line.startswith('data:'):
            continue
        data_str = line[5:].strip()
        if not data_str or data_str == '[DONE]':
            if data_str == '[DONE]':
                break
            continue
        try:
            obj = json.loads(data_str)
        except Exception:
            continue
        choices = obj.get('choices') or []
        if not choices or not isinstance(choices[0], dict):
            continue
        delta = choices[0].get('delta') or choices[0].get('message') or {}
        if not isinstance(delta, dict):
            continue
        reasoning = delta.get('reasoning_content') or delta.get('reasoning') or ''
        if reasoning:
            _stream.emit_chunk(f'{stream_prefix}-thought', str(reasoning), tag='THINK', title=f'AI Thinking · {pname}/{model}', kind='thought')
        piece = delta.get('content') or ''
        if piece:
            content_chunks.append(str(piece))
            _stream.emit_chunk(f'{stream_prefix}-out', str(piece), tag='AI', title=f'AI Response · {pname}/{model}', kind='response')
    full_text = ''.join(content_chunks)
    if not full_text:
        return None
    return _extract_openai_text({'choices': [{'message': {'content': full_text}}]}, wants_json=wants_json)


def _call_gemini_provider(
    provider,
    *,
    keys_for_search,
    keys_for_generate,
    contents,
    system_instruction,
    generation_config,
    timeout,
    search,
    opener,
    state,
    state_file,
    now,
    retry_single_key_429_s,
    total_key_count,
):
    """Execute against Google Gemini API. Returns (result_tuple_or_None, search_unavailable, last_err)."""
    base = {'contents': contents}
    if system_instruction:
        base['systemInstruction'] = {'parts': [{'text': system_instruction}]}
    if generation_config:
        base['generationConfig'] = dict(generation_config)

    search_unavailable = None
    last_err = None
    dead_keys = set()        # keys that hit auth/credit failure in this request
    search_dead_keys = set()

    for model in provider['models']:
        search_modes = (True, False) if search else (False,)
        for with_search in search_modes:
            key_pool = keys_for_search if with_search else keys_for_generate
            active_pool = [
                k for k in key_pool
                if k not in dead_keys and (not with_search or k not in search_dead_keys)
            ]
            if not active_pool:
                if with_search and not keys_for_search and keys_for_generate:
                    search_unavailable = search_unavailable or 'quota'
                continue

            payload = {**base, 'tools': [{'google_search': {}}]} if with_search else base
            encoded = json.dumps(payload).encode()
            base_url = _cfg.GEMINI_GENERATE_URL.format(model=model)
            use_sse = _stream.enabled() and ':generateContent' in base_url
            url = base_url.replace(':generateContent', ':streamGenerateContent?alt=sse') if use_sse else base_url

            model_abort = False
            for key_pos, key in enumerate(active_pool, 1):
                req = Request(
                    url,
                    data=encoded,
                    method='POST',
                    headers={'x-goog-api-key': key, 'Content-Type': 'application/json'},
                )
                max_attempts = 2 if (retry_single_key_429_s > 0 and total_key_count == 1 and not with_search) else 1
                search_rejected = False
                for attempt in range(max_attempts):
                    try:
                        t0 = time.monotonic()
                        stream_prefix = f'gemini-{model}-{int(t0 * 1000)}'
                        _stream.emit(
                            'prompt',
                            f'Calling gemini/{model} (key #{key_pos}/{len(active_pool)}' + (', live SSE' if use_sse else '') + (', search' if with_search else '') + ')',
                            tag='CALL',
                        )
                        with opener(req, timeout=timeout) as response:
                            raw = _read_gemini_response(response, streaming=use_sse, stream_prefix=stream_prefix, model=model)
                        dt = time.monotonic() - t0
                        _clear_cooldown(state, state_file, 'gemini', key, ('search', 'generate') if with_search else ('generate',))
                        _stream.emit('prompt', f'Completed gemini/{model} in {dt:.1f}s', level='ok', tag='OK')
                        return (raw, model, with_search, None if with_search else search_unavailable), search_unavailable, None
                    except HTTPError as err:
                        last_err = err
                        body_lower, retry_after = _error_detail(err)

                        if with_search and err.code == 429:
                            search_unavailable = 'quota'
                            search_dead_keys.add(key)
                            _mark_cooldown(
                                state, state_file, 'gemini', key, 'quota',
                                retry_after or _cfg.LLM_RATE_LIMIT_COOLDOWN_S, now, scope='search',
                            )
                            _log_rotation('gemini search quota hit on key #%d/%d (model=%s); rotating', key_pos, len(active_pool), model)
                            _stream.emit('prompt', f'gemini search quota (HTTP 429) on key #{key_pos}/{len(active_pool)} — rotating', level='warn', tag='429')
                            break

                        if with_search and err.code == 400 and not _classify_key_error(err.code, body_lower, retry_after)[0] and not _is_model_error(err.code, body_lower):
                            search_unavailable = 'rejected'
                            search_rejected = True
                            break

                        reason, cooldown_s = _classify_key_error(err.code, body_lower, retry_after)
                        if reason:
                            if err.code == 429 and attempt + 1 < max_attempts:
                                _stream.emit('prompt', f'gemini rate limit (HTTP 429) — retrying in {retry_single_key_429_s:.0f}s', level='warn', tag='WAIT')
                                time.sleep(retry_single_key_429_s)
                                continue
                            _mark_cooldown(state, state_file, 'gemini', key, reason, cooldown_s, now, scope='generate')
                            if reason in ('auth', 'credit'):
                                dead_keys.add(key)
                            _log_rotation('gemini %s on key #%d/%d (HTTP %d, model=%s); switching key', reason, key_pos, len(active_pool), err.code, model)
                            _stream.emit('prompt', f'gemini {reason} (HTTP {err.code}) on key #{key_pos}/{len(active_pool)} — switching key', level='warn', tag='FAILOVER')
                            break

                        if err.code == 503 and attempt + 1 < max_attempts:
                            time.sleep(1.5)
                            continue
                        if err.code in (404, 500, 502, 503, 504) or _is_model_error(err.code, body_lower):
                            model_abort = True
                            break

                        # Non-retryable client error on single-provider legacy setup: preserve explicit error if no other providers.
                        model_abort = True
                        break
                    except (URLError, TimeoutError, OSError) as err:
                        last_err = err
                        if with_search:
                            search_unavailable = 'unreachable'
                        return None, search_unavailable, last_err
                if search_rejected or model_abort:
                    break
            if model_abort:
                break
    return None, search_unavailable, last_err


def _call_openai_provider(
    provider,
    *,
    keys,
    contents,
    system_instruction,
    generation_config,
    timeout,
    opener,
    state,
    state_file,
    models_cache_file,
    now,
):
    """Execute against an OpenAI-compatible provider (CoArena, NVIDIA NIM, SEA-LION)."""
    if not keys:
        return None, None

    pname = provider['name']
    base_url = (provider.get('base_url') or '').rstrip('/')
    endpoint = f'{base_url}/chat/completions'
    gen = generation_config or {}
    wants_json = gen.get('responseMimeType') == 'application/json'
    messages = _contents_to_openai_messages(system_instruction, contents, gen)
    max_tokens = min(int(gen.get('maxOutputTokens') or 2048), _cfg.LLM_OPENAI_MAX_TOKENS)
    temperature = gen.get('temperature')

    cached_models, preferred_model = _load_cached_models(models_cache_file, pname, base_url, now)
    if provider.get('explicit_model'):
        models = _dedupe([*provider['models'], preferred_model, *cached_models])
    else:
        models = _dedupe([preferred_model, *provider['models'], *cached_models])

    discovered = False
    key_idx = 0
    model_idx = 0
    last_err = None

    while key_idx < len(keys) and model_idx < len(models):
        key = keys[key_idx]
        model = models[model_idx]
        body = {
            'model': model,
            'messages': messages,
            'max_tokens': max_tokens,
            'stream': _stream.enabled(),
        }
        if temperature is not None:
            body['temperature'] = temperature
        if wants_json:
            body['response_format'] = {'type': 'json_object'}

        param_adjustments = 0
        while True:
            use_sse = bool(body.get('stream'))
            req = Request(
                endpoint,
                data=json.dumps(body).encode(),
                method='POST',
                headers={
                    'Authorization': f'Bearer {key}',
                    'Content-Type': 'application/json',
                    'Accept': 'text/event-stream, application/json' if use_sse else 'application/json',
                    'User-Agent': _cfg.UA_APP,
                },
            )
            try:
                t0 = time.monotonic()
                stream_prefix = f'{pname}-{model}-{int(t0 * 1000)}'
                _stream.emit('prompt', f'Calling {pname}/{model} (key #{key_idx + 1}/{len(keys)}' + (', live SSE' if use_sse else '') + ')', tag='CALL')
                with opener(req, timeout=timeout) as response:
                    text = _read_openai_response(response, streaming=use_sse, stream_prefix=stream_prefix, pname=pname, model=model, wants_json=wants_json)
                if not text:
                    _log_rotation('%s returned empty/invalid content on model=%s; trying next model', pname, model)
                    _stream.emit('prompt', f'{pname}/{model} returned empty content — trying next model', level='warn', tag='RETRY')
                    model_idx += 1
                    break
                dt = time.monotonic() - t0
                _clear_cooldown(state, state_file, pname, key, ('generate',))
                _save_cached_models(models_cache_file, pname, base_url, now, preferred_model=model)
                _stream.emit('prompt', f'Completed {pname}/{model} in {dt:.1f}s ({len(text):,} chars)', level='ok', tag='OK')
                return (_as_gemini_envelope(text, pname, model), f'{pname}:{model}'), None
            except HTTPError as err:
                last_err = err
                body_lower, retry_after = _error_detail(err)

                reason, cooldown_s = _classify_key_error(err.code, body_lower, retry_after)
                if reason:
                    _mark_cooldown(state, state_file, pname, key, reason, cooldown_s, now, scope='generate')
                    _log_rotation('%s %s on key #%d/%d (HTTP %d, model=%s); rotating key', pname, reason, key_idx + 1, len(keys), err.code, model)
                    _stream.emit('prompt', f'{pname} {reason} (HTTP {err.code}) on key #{key_idx + 1}/{len(keys)} — rotating', level='warn', tag='FAILOVER')
                    key_idx += 1
                    break

                # OpenAI-compatible request-parameter adjustments (e.g. response_format, max_completion_tokens, temperature, stream).
                if err.code in (400, 422) and param_adjustments < 3 and not _is_model_error(err.code, body_lower):
                    adjusted = False
                    if body.get('stream') and 'stream' in body_lower:
                        body['stream'] = False
                        adjusted = True
                    if 'response_format' in body and any(tok in body_lower for tok in ('response_format', 'json_object', 'json_schema')):
                        body.pop('response_format', None)
                        adjusted = True
                    if 'max_tokens' in body and 'max_completion_tokens' in body_lower:
                        body['max_completion_tokens'] = body.pop('max_tokens')
                        adjusted = True
                    elif 'max_tokens' in body and 'max_tokens' in body_lower and body['max_tokens'] > 2048:
                        body['max_tokens'] = 2048
                        adjusted = True
                    if 'temperature' in body and 'temperature' in body_lower:
                        body.pop('temperature', None)
                        adjusted = True
                    if adjusted:
                        param_adjustments += 1
                        continue

                if _is_model_error(err.code, body_lower) or err.code in (400, 404, 422, 500, 502, 503, 504):
                    _log_rotation('%s model=%s unavailable (HTTP %d); trying next model', pname, model, err.code)
                    model_idx += 1
                    if model_idx >= len(models) and not discovered:
                        discovered = True
                        found = _discover_openai_models(pname, base_url, key, opener, timeout, models_cache_file, now)
                        new_models = [m for m in found if m not in models][:4]
                        if new_models:
                            _log_rotation('%s auto-discovered %d fallback model(s) via /v1/models', pname, len(new_models))
                            models.extend(new_models)
                    break

                # Unexpected HTTP status: rotate key once if other keys exist, else move to next provider.
                key_idx += 1
                break
            except (URLError, TimeoutError, OSError) as err:
                last_err = err
                _log_rotation('%s network error (%s); moving to next provider', pname, type(err).__name__)
                return None, last_err

    return None, last_err


# ---- Main public entry point ----

def generate_content(
    *,
    contents,
    settings,
    timeout=None,
    system_instruction=None,
    generation_config=None,
    search=False,
    gemini_models=None,
    opener=None,
    state_file=None,
    models_cache_file=None,
    retry_single_key_429_s=0.0,
    now=None,
):
    """Call configured LLM providers with automatic per-key and cross-provider quota failover.

    Returns (raw_gemini_shaped_response, used_model_label, search_used, search_unavailable).
    """
    providers = _normalize_providers(settings, gemini_models=gemini_models)
    if not providers:
        raise ValueError('Configure an Intelligent Engine API key in .env or settings.')

    opener = opener or http_util.open_url
    timeout = timeout if timeout is not None else _cfg.TIMEOUT_GEMINI
    now_ts = float(now if now is not None else time.time())

    # Persist cooldowns for real load_config() calls (or explicit state_file). Synthetic single-provider test dicts
    # without 'providers' run statelessly so repeated test runs stay deterministic.
    managed = 'providers' in settings or state_file is not None
    eff_state_file = (state_file if state_file is not None else _cfg.LLM_STATE_FILE) if managed else None
    eff_models_cache = (models_cache_file if models_cache_file is not None else _cfg.LLM_MODELS_CACHE_FILE) if managed else None
    state = _load_state(eff_state_file, now_ts) if eff_state_file else {'keys': {}}

    total_key_count = sum(len(p['keys']) for p in providers)
    _emit_prompt_blocks(system_instruction, contents)
    search_unavailable = None
    last_err = None
    skipped_cooled = []     # (provider, cooled_keys) for Phase 2 recovery if ALL fresh keys fail

    # Phase 1: Try all fresh (non-cooled-down) keys across providers in priority order.
    for provider in providers:
        pname = provider['name']
        if provider['kind'] == 'gemini':
            fresh_gen, cooled_gen = _partition_keys(provider['keys'], state, 'gemini', now_ts, ('generate',))
            fresh_search, _ = _partition_keys(provider['keys'], state, 'gemini', now_ts, ('search', 'generate'))
            if cooled_gen:
                skipped_cooled.append((provider, cooled_gen))
            if not fresh_gen and not (search and fresh_search):
                if search:
                    search_unavailable = search_unavailable or 'quota'
                _log_rotation('skipping gemini (all %d key(s) in cooldown); failing over to next provider', len(provider['keys']))
                _stream.emit('prompt', f'Skipping gemini (all {len(provider["keys"])} key(s) in cooldown) — failing over', level='warn', tag='FAILOVER')
                continue
            res, s_unavail, err = _call_gemini_provider(
                provider,
                keys_for_search=fresh_search,
                keys_for_generate=fresh_gen,
                contents=contents,
                system_instruction=system_instruction,
                generation_config=generation_config,
                timeout=timeout,
                search=search,
                opener=opener,
                state=state,
                state_file=eff_state_file,
                now=now_ts,
                retry_single_key_429_s=retry_single_key_429_s,
                total_key_count=total_key_count,
            )
            if s_unavail:
                search_unavailable = s_unavail
            if res is not None:
                return res
            if err is not None:
                last_err = err
        else:
            fresh_keys, cooled_keys = _partition_keys(provider['keys'], state, pname, now_ts, ('generate',))
            if cooled_keys:
                skipped_cooled.append((provider, cooled_keys))
            if not fresh_keys:
                _log_rotation('skipping %s (all %d key(s) in cooldown); failing over to next provider', pname, len(provider['keys']))
                _stream.emit('prompt', f'Skipping {pname} (all {len(provider["keys"])} key(s) in cooldown) — failing over', level='warn', tag='FAILOVER')
                continue
            res, err = _call_openai_provider(
                provider,
                keys=fresh_keys,
                contents=contents,
                system_instruction=system_instruction,
                generation_config=generation_config,
                timeout=timeout,
                opener=opener,
                state=state,
                state_file=eff_state_file,
                models_cache_file=eff_models_cache,
                now=now_ts,
            )
            if res is not None:
                raw, used_model = res
                if search and not search_unavailable:
                    search_unavailable = 'quota'
                return raw, used_model, False, search_unavailable if search else None
            if err is not None:
                last_err = err

    # Phase 2 (recovery probe): Every fresh key was exhausted or skipped in cooldown.
    # Probe the soonest-expiring cooled key(s) per provider so recovery works immediately after rate limits reset.
    if skipped_cooled:
        _log_rotation('all fresh keys exhausted; probing soonest-expiring cooled keys across %d provider(s)', len(skipped_cooled))
        for provider, cooled_keys in skipped_cooled:
            probe_keys = cooled_keys[:2]
            pname = provider['name']
            if provider['kind'] == 'gemini':
                res, s_unavail, err = _call_gemini_provider(
                    provider,
                    keys_for_search=probe_keys,
                    keys_for_generate=probe_keys,
                    contents=contents,
                    system_instruction=system_instruction,
                    generation_config=generation_config,
                    timeout=timeout,
                    search=search,
                    opener=opener,
                    state=state,
                    state_file=eff_state_file,
                    now=now_ts,
                    retry_single_key_429_s=0.0,
                    total_key_count=total_key_count,
                )
                if s_unavail:
                    search_unavailable = s_unavail
                if res is not None:
                    return res
                if err is not None:
                    last_err = err
            else:
                res, err = _call_openai_provider(
                    provider,
                    keys=probe_keys,
                    contents=contents,
                    system_instruction=system_instruction,
                    generation_config=generation_config,
                    timeout=timeout,
                    opener=opener,
                    state=state,
                    state_file=eff_state_file,
                    models_cache_file=eff_models_cache,
                    now=now_ts,
                )
                if res is not None:
                    raw, used_model = res
                    if search and not search_unavailable:
                        search_unavailable = 'quota'
                    return raw, used_model, False, search_unavailable if search else None
                if err is not None:
                    last_err = err

    # Raise a clear, user-friendly error without leaking any credentials.
    code = getattr(last_err, 'code', None)
    if code in (402, 429):
        raise ValueError(_GEMINI_ERRORS[code]) from None
    if code in _GEMINI_ERRORS:
        raise ValueError(_GEMINI_ERRORS[code]) from None
    if isinstance(last_err, (URLError, TimeoutError, OSError)):
        raise ValueError('Intelligent Engine unreachable.') from None
    if code is not None:
        raise ValueError(f'Intelligent Engine request failed (HTTP {code}). Retry later.') from None
    raise ValueError('Intelligent Engine request failed.')
