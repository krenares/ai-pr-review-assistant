"""Application catalog curation, independent of frozen evaluator/adapter profiles.

Reviewed 2026-11-23. Exclusions name exact documented IDs/aliases, never numeric
cutoffs, prefix families, release-age calculations or inferred snapshot aliases.
A replacement recommendation is an app curation decision, not a retirement claim.
"""
from dataclasses import dataclass
from datetime import datetime, timezone

POLICY_VERSION = 'review-catalog-2026-11-23'
OPENAI_STATUS = 'https://developers.openai.com/api/docs/deprecations'
CLAUDE_STATUS = 'https://platform.claude.com/docs/en/about-claude/model-deprecations'
GEMINI_STATUS = 'https://aistudio.google.com/docs/deprecations'

@dataclass(frozen=True)
class Exclusion:
    provider: str
    identifiers: frozenset[str]
    reason: str
    source: str

EXCLUSIONS = (
    Exclusion('openai', frozenset({
        'gpt-4.1', 'gpt-4.1-2025-04-14', 'gpt-4.1-mini', 'gpt-4.1-mini-2025-04-14',
        'gpt-4o', 'gpt-4o-2024-08-06', 'gpt-4o-2024-11-20', 'gpt-4o-mini', 'gpt-4o-mini-2024-07-18',
        'gpt-4.1-nano', 'gpt-4.1-nano-2025-04-14', 'gpt-4-turbo', 'gpt-4-turbo-2024-04-09',
        'gpt-4-turbo-completions', 'gpt-4o-2024-05-13', 'o1', 'o1-2024-12-17', 'o1-mini', 'o1-preview',
        'gpt-4', 'gpt-4-0613', 'gpt-4-0314', 'gpt-4-32k', 'gpt-4-32k-0613', 'gpt-4-32k-0314',
        'gpt-4-0125-preview', 'gpt-4-turbo-preview', 'gpt-4-turbo-preview-completions',
        'gpt-4.5-preview', 'chatgpt-4o-latest', 'text-davinci-003', 'text-davinci-002',
        'text-ada-001', 'text-babbage-001', 'text-curie-001', 'code-davinci-002',
    }), 'Provider-deprecated or retired model/alias.', OPENAI_STATUS),
    Exclusion('openai', frozenset({'gpt-3.5-turbo', 'gpt-3.5-turbo-0125', 'gpt-3.5-turbo-1106',
        'gpt-3.5-turbo-0613', 'gpt-3.5-turbo-0301', 'gpt-3.5-turbo-16k',
        'gpt-3.5-turbo-16k-0613', 'gpt-3.5-turbo-instruct'}),
        'Legacy chat/completions family; not offered for new structured reviews.',
        'https://developers.openai.com/api/docs/models/gpt-3.5-turbo'),
    Exclusion('openai', frozenset({'gpt-5.2', 'gpt-5.2-2025-12-11'}),
        'App curation: previous flagship has an explicit recommended successor; not a provider retirement claim.',
        'https://developers.openai.com/api/docs/models/gpt-5.2'),
    Exclusion('claude', frozenset({'claude-sonnet-4-5', 'claude-sonnet-4-5-20250929',
        'claude-mythos-preview', 'claude-opus-4-1', 'claude-opus-4-1-20250805',
        'claude-opus-4', 'claude-opus-4-0', 'claude-opus-4-20250514',
        'claude-sonnet-4', 'claude-sonnet-4-0', 'claude-sonnet-4-20250514',
        'claude-3-7-sonnet-latest', 'claude-3-7-sonnet-20250219', 'claude-3-5-haiku-latest',
        'claude-3-5-haiku-20241022', 'claude-3-haiku-20240307', 'claude-3-opus-20240229',
        'claude-3-sonnet-20240229', 'claude-3-5-sonnet-20240620', 'claude-3-5-sonnet-20241022',
        'claude-2.0', 'claude-2.1', 'claude-instant-1.2', 'claude-1.3'}),
        'Provider-deprecated or retired model/alias.', CLAUDE_STATUS),
    Exclusion('gemini', frozenset({'gemini-3-pro-preview', 'gemini-3.1-flash-lite-preview',
        'gemini-2.5-pro', 'gemini-2.5-flash', 'gemini-2.5-pro-preview-03-25',
        'gemini-2.5-pro-preview-05-06', 'gemini-2.5-pro-preview-06-05',
        'gemini-2.5-flash-preview-05-20', 'gemini-2.5-flash-preview-09-2025',
        'gemini-2.5-flash-lite-preview-09-2025', 'gemini-2.0-flash', 'gemini-2.0-flash-001',
        'gemini-2.0-flash-lite', 'gemini-2.0-flash-lite-001', 'gemini-2.0-flash-lite-preview',
        'gemini-2.0-flash-lite-preview-02-05'}),
        'Provider-deprecated or shutdown model; no automatic upgrade routing permitted.', GEMINI_STATUS),
    Exclusion('gemini', frozenset({'gemini-1.5-pro', 'gemini-1.5-pro-001', 'gemini-1.5-pro-002',
        'gemini-1.5-flash', 'gemini-1.5-flash-001', 'gemini-1.5-flash-002', 'gemini-1.5-flash-8b'}),
        'Provider announced shutdown of this named family, including its listed snapshots.',
        'https://aistudio.google.com/docs/changelog#09-29-2025'),
    Exclusion('gemini', frozenset({'gemini-3-flash-preview'}),
        'App curation: superseded preview has an explicit stable replacement, gemini-3.6-flash.', GEMINI_STATUS),
)

# Only reviewed, executable choices may carry an app recommendation. This ranks
# them for this review workflow; it is not a claim about benchmark accuracy/cost.
RECOMMENDED = {
    'openai': ('gpt-6-luna', 'gpt-6.2-sol', 'gpt-6.2-astra'),
    'claude': ('claude-haiku-5-5', 'claude-sonnet-5', 'claude-opus-5'),
    'gemini': ('gemini-3.8-flash', 'gemini-3.5-flash-lite', 'gemini-4-hydrogen'),
}

# Explicit non-review modalities. Input-image support on a text-output model is
# NOT a reason to hide it. Unknown future IDs are not classified by name alone.
# Modality references: provider catalogs (not model-name/version guesses).
# https://developers.openai.com/api/docs/models
# https://aistudio.google.com/docs/models
NON_REVIEW_MODELS = {
    'openai': frozenset({'tts-1', 'tts-1-hd', 'whisper-1', 'text-embedding-ada-002',
        'text-embedding-3-small', 'text-embedding-3-large', 'dall-e-2', 'dall-e-3',
        'gpt-image-1', 'gpt-image-1-mini', 'gpt-image-1.5', 'sora-2', 'sora-2-pro',
        'gpt-realtime', 'gpt-realtime-2.1', 'gpt-realtime-2.1-mini', 'gpt-audio', 'gpt-audio-1.5',
        'gpt-audio-1.5-mini', 'gpt-image-2.5-sunburst', 'gpt-image-2.5-flare', 'omni-moderation-latest'}),
    'gemini': frozenset({'gemini-embedding-001', 'text-embedding-004', 'embedding-001',
        'gemini-3.1-flash-image', 'gemini-3.1-flash-lite-image', 'gemini-3-pro-image',
        'gemini-2.5-flash-image', 'gemini-3.8-live', 'gemini-3.8-live-extended-thinking',
        'gemini-3.8-flash-tts', 'gemini-3.8-flash-lite-tts', 'gemini-embedding-2',
        'gemini-embedding-2-preview', 'gemini-nano-banana-2.1', 'gemini-3.5-transcribe',
        'gemini-3.5-transcribe-live', 'gemini-3.5-live-translate-preview', 'gemini-3.1-flash-live-preview',
        'gemini-3.1-flash-tts-preview', 'gemini-2.5-flash-preview-tts', 'gemini-2.5-pro-preview-tts'}),
}

def static_exclusion(provider, identifier):
    for rule in EXCLUSIONS:
        if rule.provider == provider and identifier in rule.identifiers:
            return rule.reason
    if identifier in NON_REVIEW_MODELS.get(provider, ()):
        return 'Specialized output modality/API is outside text code review.'
    return None

def exclusion_reason(provider, identifier, model):
    reason = static_exclusion(provider, identifier)
    if reason: return reason
    # Explicit provider lifecycle, not the age/version of a model.
    if model.get('deprecated') is True or model.get('deprecated_at') or model.get('lifecycle') in {'deprecated', 'retired', 'legacy'}:
        return 'Provider marks this model deprecated, retired or legacy.'
    if model.get('shutdown_date'):
        try:
            shutdown = datetime.fromisoformat(model['shutdown_date'].replace('Z', '+00:00'))
            if shutdown.tzinfo is None: shutdown = shutdown.replace(tzinfo=timezone.utc)
            if shutdown <= datetime.now(timezone.utc): return 'Provider shutdown date has passed.'
        except (ValueError, TypeError, AttributeError): pass
    methods = model.get('supportedGenerationMethods')
    if provider == 'gemini' and isinstance(methods, list) and 'generateContent' not in methods:
        return 'Provider does not advertise the text generation API used for reviews.'
    return None
