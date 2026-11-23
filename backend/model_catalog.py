"""Bounded dynamic discovery, documented visibility and exact execution profiles.

Listing is not a generation/access guarantee. No remote ID auto-enables a model.
No keys, arbitrary provider strings, response bodies or errors leave this module.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
import httpx
from model_selection_schemas import ModelCatalogResponse, ModelOption
from review_common import AnalysisError, SENSITIVE_CONTENT
from model_catalog_policy import static_exclusion, exclusion_reason, RECOMMENDED, POLICY_VERSION

# Reviewed 2026-11-23; technical profiles are independent of visibility policy.
# Existing adapters: Responses JSON; Messages JSON + disabled thinking; Gemini JSON + LOW.
APPROVED = {
    'openai': ('gpt-6-luna', 'gpt-6.1-sol', 'gpt-6.2-sol', 'gpt-6.2-astra', 'gpt-5.2', 'gpt-5-mini', 'gpt-4.1'),
    'claude': ('claude-haiku-5-5', 'claude-sonnet-5', 'claude-opus-5', 'claude-opus-4-8', 'claude-opus-4-7', 'claude-opus-4-6', 'claude-sonnet-4-6', 'claude-opus-4-5', 'claude-opus-4-5-20251101', 'claude-haiku-4-5', 'claude-haiku-4-5-20251001'),
    'gemini': ('gemini-3.6-flash', 'gemini-3.8-flash', 'gemini-3.5-flash-lite', 'gemini-4-carbon', 'gemini-4-argon', 'gemini-4-neon', 'gemini-4-hydrogen', 'gemini-3.1-pro-preview', 'gemini-3.1-flash-lite', 'gemini-3-flash-preview', 'gemini-3-pro-preview'),
}
# These current Claude IDs are visible, but require reasoning modes that the
# benchmark-pinned Messages adapter intentionally does not implement.
# https://platform.claude.com/docs/en/build-with-claude/thinking-troubleshooting
CLAUDE_ADAPTER_GAPS = {
    'claude-sonnet-5-5': 'Requires a between_tools thinking adapter; the existing adapter sends disabled thinking.',
    **{name: 'Requires an always-on/adaptive thinking adapter; the existing adapter sends disabled thinking.'
       for name in ('claude-opus-5-5', 'claude-fable-5', 'claude-fable-5-1', 'claude-fable-5-2',
                    'claude-mythos-5', 'claude-mythos-5-1', 'claude-mythos-5-2')},
}
DEFAULTS = {p: values[0] for p, values in APPROVED.items()}
PREFIX = {'openai': 'OPENAI', 'claude': 'ANTHROPIC', 'gemini': 'GEMINI'}
URLS = {'openai': 'https://api.openai.com/v1/models',
        'claude': 'https://api.anthropic.com/v1/models',
        'gemini': 'https://generativelanguage.googleapis.com/v1beta/models'}
for name in ('httpx', 'httpcore'):
    logging.getLogger(name).disabled = True

def validate_model_choice(provider, selected):
    if selected not in APPROVED[provider] or static_exclusion(provider, selected):
        raise AnalysisError(422, 'This model is not approved for the selected provider.')
    return selected

# Discovery is bounded, never unrestricted. Partial listings remain explicitly partial.
MAX_PAGES, MAX_MODELS, MAX_BYTES = 100, 10000, 10_000_000

def model_id(provider, model):
    identifier = model.get('name') if provider == 'gemini' else model.get('id')
    if provider == 'gemini' and isinstance(identifier, str):
        identifier = identifier.removeprefix('models/')
    if (not isinstance(identifier, str) or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,512}', identifier)
        or SENSITIVE_CONTENT.search(identifier)):
        return None
    return identifier

def classification(provider, model, cap=3000):
    identifier = model_id(provider, model)
    if exclusion_reason(provider, identifier, model):
        return 'incompatible', 'Excluded by the documented catalog visibility policy.'
    if model.get('lifecycle') not in (None, 'active') or model.get('deprecated') not in (None, False):
        return 'unknown', 'Provider lifecycle metadata is unrecognized; execution disabled.'
    for field in ('retires_at', 'shutdown_date'):
        if model.get(field):
            try:
                expiry = datetime.fromisoformat(model[field].replace('Z', '+00:00'))
                if expiry.tzinfo is None: expiry = expiry.replace(tzinfo=timezone.utc)
                if expiry <= datetime.now(timezone.utc):
                    return 'unknown', 'Scheduled lifecycle date has passed without a conclusive provider status; access is unverified.'
            except (ValueError, TypeError, AttributeError):
                return 'unknown', 'Lifecycle metadata cannot be verified.'
    if provider == 'gemini':
        methods = model.get('supportedGenerationMethods')
        if methods is not None and (not isinstance(methods, list) or 'generateContent' not in methods):
            return 'incompatible', 'Does not advertise the generateContent API used for reviews.'
        if methods is None:
            return 'unknown', 'Generation method metadata is unavailable.'
    if provider == 'openai' and identifier and re.search(r'(embed|tts|whisper|audio|realtime|image|dall-e|sora|moderation)', identifier, re.I):
        return 'incompatible', 'Specialized modality or API is not a structured text review adapter.'
    if provider == 'claude' and identifier in CLAUDE_ADAPTER_GAPS:
        return 'requires_adapter', CLAUDE_ADAPTER_GAPS[identifier]
    if identifier not in APPROVED[provider]:
        if identifier and (identifier.startswith(('gpt-', 'o1', 'o3', 'o4', 'claude-', 'gemini-', 'ft:'))):
            return 'requires_adapter', 'Text-model candidate; exact parameters and structured-output compatibility need a reviewed adapter profile.'
        return 'unknown', 'Listing does not establish text/code-review compatibility.'
    if provider == 'claude' and model.get('capabilities') is not None:
        capabilities = model['capabilities']
        if not isinstance(capabilities, dict): return 'unknown', 'Capability metadata cannot be verified.'
        structured = capabilities.get('structured_outputs')
        thinking = capabilities.get('thinking')
        if not isinstance(structured, dict) or structured.get('supported') is not True:
            return 'requires_adapter', 'Structured JSON support is absent or unverified.'
        disabled = thinking.get('types', {}).get('disabled') if isinstance(thinking, dict) else None
        if not isinstance(disabled, dict) or disabled.get('supported') is not True:
            return 'requires_adapter', 'The existing Messages adapter requires disabled thinking.'
    limit = model.get('outputTokenLimit' if provider == 'gemini' else 'max_tokens')
    if limit is not None and (type(limit) is not int or limit < cap):
        return 'incompatible', 'Output capacity does not meet the configured review token limit.'
    return 'supported', 'Reviewed structured-review profile; listing does not verify generation permission or quota.'

def compatible(provider, model):
    return model_id(provider, model) if classification(provider, model)[0] == 'supported' else None

class ModelCatalog:
    def __init__(self, transport=None, clock=time.monotonic):
        self.transport, self.clock = transport, clock
        self.cache = {}
        self.default_blocks = {}
        self.locks = {p: asyncio.Lock() for p in APPROVED}

    def configuration(self, provider):
        prefix = PREFIX[provider]
        default = os.getenv(prefix + '_MODEL', DEFAULTS[provider])
        key = os.getenv(prefix + '_API_KEY', '')
        cap = int(os.getenv(prefix + '_MAX_OUTPUT_TOKENS', '3000' if provider != 'claude' else '1500'))
        if not 256 <= cap <= 4000: raise ValueError('Invalid cap')
        fingerprint = hashlib.sha256((key + '\0' + default + '\0' + str(cap)).encode()).hexdigest()
        return default, key, cap, fingerprint

    async def discover(self, provider, key, cap):
        headers = {'Accept': 'application/json'}
        if provider == 'openai': headers['Authorization'] = 'Bearer ' + key
        elif provider == 'claude':
            headers.update({'Authorization': 'Bearer ' + key, 'anthropic-version': '2026-10-21'})
        else: headers['x-goog-api-key'] = key
        params = {'pageSize': 100} if provider == 'gemini' else {'limit': 100} if provider == 'claude' else {}
        # Inspect all lifecycle pages to count and exclude obsolete records consistently.
        # Anthropic's documented array is serialized with brackets by its SDK.
        # Bare repeated lifecycle= values are rejected with HTTP 400.
        if provider == 'claude': params['lifecycle[]'] = ['active', 'deprecated', 'retired']
        found, seen, total, size, pages, omitted = {}, set(), 0, 0, 0, 0
        complete = False
        try:
            async with asyncio.timeout(8):
                async with httpx.AsyncClient(transport=self.transport or httpx.AsyncHTTPTransport(retries=0), timeout=5, trust_env=False, follow_redirects=False) as client:
                    for _ in range(MAX_PAGES):
                        async with client.stream('GET', URLS[provider], headers=headers, params=params) as response:
                            response.raise_for_status()
                            raw = bytearray()
                            async for chunk in response.aiter_bytes():
                                raw.extend(chunk)
                                if len(raw) > 1_000_000 or size + len(raw) > MAX_BYTES: raise ValueError('Metadata limit')
                            body = json.loads(raw)
                        if not isinstance(body, dict): raise ValueError('Invalid listing')
                        models = body.get('models' if provider == 'gemini' else 'data')
                        if not isinstance(models, list): raise ValueError('Invalid listing')
                        # Stage a page atomically so malformed pages cannot advertise support.
                        staged = {}
                        invalid = 0
                        for model in models:
                            if not isinstance(model, dict): raise ValueError('Invalid model')
                            identifier = model_id(provider, model)
                            if identifier is None: invalid += 1; continue
                            status, reason = classification(provider, model, cap)
                            option = ModelOption(id=identifier, availability='listed', selectable=status == 'supported',
                                is_default=False, compatibility=status, reason=reason,
                                recommended=status == 'supported' and identifier in RECOMMENDED[provider],
                                exclusion=exclusion_reason(provider, identifier, model))
                            if (identifier in staged and staged[identifier] != option) or (identifier in found and found[identifier] != option):
                                if identifier in found:
                                    found[identifier] = found[identifier].model_copy(update={'selectable': False, 'compatibility': 'unknown', 'reason': 'Conflicting metadata across listing pages; execution disabled.'})
                                raise ValueError('Conflicting duplicate model')
                            staged[identifier] = option
                        if total + len(models) > MAX_MODELS: raise ValueError('Listing limit')
                        found.update(staged); omitted += invalid
                        pages += 1; total += len(models); size += len(raw)
                        if provider == 'openai':
                            # Official OpenAI /models returns an unpaginated list. Never invent a cursor API.
                            if body.get('has_more'): raise ValueError('Unsupported pagination contract')
                            complete = invalid == 0 and omitted == 0; break
                        if provider == 'claude':
                            if type(body.get('has_more', False)) is not bool: raise ValueError('Invalid pagination flag')
                            token = body.get('last_id') if body.get('has_more') else None
                            if body.get('has_more') and not token: raise ValueError('Missing cursor')
                        else: token = body.get('nextPageToken')
                        if not token:
                            complete = omitted == 0; break
                        if not isinstance(token, str) or len(token) > 512 or token in seen: raise ValueError('Invalid cursor')
                        seen.add(token)
                        params['pageToken' if provider == 'gemini' else 'after_id'] = token
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, AttributeError):
            if not pages: raise ValueError('Discovery unavailable') from None
        return found, complete, pages, omitted

    async def get(self, provider):
        try: default, key, cap, fingerprint = self.configuration(provider)
        except (ValueError, TypeError):
            return ModelCatalogResponse(provider=provider, default_model=None, status='configuration_error', models=[],
                message='Model configuration is unavailable. Check backend settings.', cache_seconds=30)
        async with self.locks[provider]:
            cached = self.cache.get(provider)
            if cached and cached[0] == fingerprint and cached[1] > self.clock():
                return cached[2].model_copy(deep=True)
            if self.default_blocks.get(provider, (None,))[0] != fingerprint:
                self.default_blocks.pop(provider, None)
            if default not in APPROVED[provider] or static_exclusion(provider, default):
                result = ModelCatalogResponse(provider=provider, default_model=None, status='configuration_error', models=[],
                    message='The configured default is excluded by catalog policy or has no approved compatibility profile.', cache_seconds=30)
            else:
                found = None
                status = 'missing_credentials' if not key.strip() else 'fallback'
                if key.strip():
                    try:
                        found = await self.discover(provider, key, cap)
                    except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, AttributeError):
                        pass
                if found is None:
                    blocked = provider in self.default_blocks
                    result = ModelCatalogResponse(provider=provider, default_model=None if blocked else default, status=status,
                        models=[ModelOption(id=default, availability='unavailable' if blocked else 'unverified', selectable=not blocked, is_default=True, compatibility='supported', reason='Previously confirmed unavailable or incompatible; discovery failure does not clear that restriction.' if blocked else 'Reviewed default; discovery cannot confirm access.', recommended=not blocked and default in RECOMMENDED[provider])] if not blocked or self.default_blocks[provider][1] != 'excluded' else [],
                        message='Discovery is unavailable. A previously excluded or unavailable default remains disabled; no substitution is permitted.' if blocked else 'Discovery is unavailable. Only the reviewed default is offered; model access is unverified. Analysis still requires configured credentials and explicit server-side enabling.',
                        cache_seconds=30)
                else:
                    options_by_id, complete, pages, omitted = found
                    observed_default = options_by_id.get(default)
                    if observed_default is not None:
                        if observed_default.selectable and observed_default.exclusion is None:
                            self.default_blocks.pop(provider, None)
                        else:
                            self.default_blocks[provider] = (fingerprint, 'excluded' if observed_default.exclusion else 'unavailable')
                    elif complete:
                        self.default_blocks[provider] = (fingerprint, 'unavailable')
                    options = sorted((m for m in options_by_id.values() if m.exclusion is None),
                        key=lambda m: (not m.recommended, RECOMMENDED[provider].index(m.id) if m.recommended else 0, not m.selectable, m.id))
                    for option in options: option.is_default = option.id == default
                    if default not in options_by_id and self.default_blocks.get(provider, (None, None))[1] != 'excluded':
                        options.append(ModelOption(id=default, availability='unavailable' if complete or provider in self.default_blocks else 'unverified',
                            selectable=not complete and provider not in self.default_blocks, is_default=True, compatibility='supported', recommended=not complete and provider not in self.default_blocks and default in RECOMMENDED[provider],
                            reason='Configured default is confirmed unavailable; no substitution permitted.' if provider in self.default_blocks else 'Reviewed default; partial listing cannot confirm availability.'))
                    options.sort(key=lambda m: (not m.recommended, RECOMMENDED[provider].index(m.id) if m.recommended else 0, not m.selectable, m.id))
                    default_available = any(m.id == default and m.selectable for m in options)
                    result = ModelCatalogResponse(provider=provider, default_model=default if default_available else None,
                        status=('discovered' if any(m.availability == 'listed' for m in options) else 'empty') if complete else 'partial', models=options,
                        message='Deprecated, retired, legacy, curated superseded models and incompatible modalities are hidden. Recommended review models appear first; listing does not prove access or quota.'
                            if complete else 'Discovery is incomplete (pagination, limits, invalid metadata or provider failure). Returned IDs are shown; absent models have unknown availability.',
                        cache_seconds=300 if complete else 30, discovery_complete=complete,
                        discovered_count=len(options_by_id), pages_fetched=pages, omitted_invalid_ids=omitted, hidden_count=sum(m.exclusion is not None for m in options_by_id.values()), policy_version=POLICY_VERSION)

            self.cache[provider] = (fingerprint, self.clock() + result.cache_seconds, result)
            return result.model_copy(deep=True)

    async def resolve(self, provider, requested, default):
        selected = requested if requested is not None else default
        validate_model_choice(provider, selected)
        if requested is None:
            _, _, _, fingerprint = self.configuration(provider)
            if self.default_blocks.get(provider, (None,))[0] == fingerprint:
                raise AnalysisError(422, 'The configured default is excluded, unavailable or incompatible. Select another model explicitly.')
        # Legacy requests keep their server default and do not introduce a metadata request.
        # Explicit UI/API selections must belong to the current cached/discovered catalog.
        if requested is None:
            _, _, _, fingerprint = self.configuration(provider)
            cached = self.cache.get(provider)
            if cached and cached[0] == fingerprint and cached[1] > self.clock() and cached[2].status in {'discovered', 'empty', 'configuration_error', 'partial'}:
                if not any(m.id == selected and m.selectable for m in cached[2].models):
                    raise AnalysisError(422, 'The configured default is unavailable. Select an available model explicitly.')
        else:
            catalog = await self.get(provider)
            if not any(m.id == selected and m.selectable for m in catalog.models):
                raise AnalysisError(422, 'The selected model is unavailable or incompatible. Refresh the catalog and select a model explicitly.')
        return selected

catalog = ModelCatalog()
def get_model_catalog(): return catalog
