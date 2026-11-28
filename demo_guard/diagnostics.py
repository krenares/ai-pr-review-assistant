"""Bounded diagnostic vocabulary. Never serialize exception messages or payloads."""

CODES = frozenset("""
CAMPAIGN_REGISTRY CAMPAIGN_HISTORY CAMPAIGN_READ_ONLY CAMPAIGN_LOCKED CROSS_CAMPAIGN_DUPLICATE OPERATOR_ISOLATION
SAFETY_CHECK_FAILED AUTHORIZATION_FAILED AUTHORIZATION_BINDING AUTHORIZATION_EXPIRED
AUTHORIZATION_CHANGED AUTHORIZATION_LIMITS AUTHORIZATION_PRICING AUTHORIZATION_SDK
CAMPAIGN_ALREADY_CONSUMED PROVIDERS_NOT_DISABLED READINESS_FAILED DUPLICATE_REVIEW REVISION_CHECK_FAILED INPUT_PREPARATION_FAILED
INPUT_BINDING INPUT_COVERAGE INPUT_LIMIT RESULT_SCHEMA RESULT_SENSITIVE
MODEL_IDENTITY RESULT_IDENTITY COVERAGE_INCOMPLETE COVERAGE_WARNINGS
FINDING_LOCATION DIFF_COVERAGE USAGE_UNAVAILABLE USAGE_INVALID USAGE_INCONSISTENT
USAGE_LIMIT COST_LIMIT OBSERVATION_MISSING PROVIDER_HTTP PROVIDER_FAILED
TRANSPORT_DESTINATION TRANSPORT_PROFILE TRANSPORT_PAYLOAD TRANSPORT_LIMIT
DUPLICATE_DISPATCH PERSISTENCE_FAILED PERSISTENCE_ID PERSISTENCE_VERIFICATION
JOURNAL_FAILED CLEANUP_FAILED TIMEOUT INTERRUPTED UNEXPECTED_FAILURE
""".split())
STAGES = frozenset("""
preflight authorization initialization disabled_check readiness duplicate_check
input_preparation input_validation reservation cooldown revision_check journal
provider_generation outgoing_validation provider_observation result_validation
persistence persistence_verification completion cleanup unknown
""".split())
CATEGORIES = frozenset("""
SafetyError AnalysisError DatabaseError TimeoutError CancelledError KeyboardInterrupt
SystemExit OSError ValueError TypeError KeyError RuntimeError UnexpectedError
""".split())
FALLBACK = {'authorization':'AUTHORIZATION_FAILED', 'readiness':'READINESS_FAILED',
            'persistence':'PERSISTENCE_FAILED', 'persistence_verification':'PERSISTENCE_VERIFICATION',
            'disabled_check':'PROVIDERS_NOT_DISABLED', 'revision_check':'REVISION_CHECK_FAILED',
            'input_preparation':'INPUT_PREPARATION_FAILED', 'journal':'JOURNAL_FAILED', 'reservation':'JOURNAL_FAILED',
            'cleanup':'CLEANUP_FAILED', 'provider_generation':'PROVIDER_FAILED'}

class SafetyError(RuntimeError):
    def __init__(self, message='Safety check failed', *, code='SAFETY_CHECK_FAILED'):
        super().__init__(message)
        self.code = code if type(code) is str and code in CODES else 'SAFETY_CHECK_FAILED'

def diagnostic(error, stage):
    """Fixed vocabulary only, even for hostile exception messages/classes/attributes."""
    supplied_stage = getattr(error, 'failure_stage', stage) if isinstance(error, SafetyError) else stage
    stage = supplied_stage if type(supplied_stage) is str and supplied_stage in STAGES else stage
    stage = stage if type(stage) is str and stage in STAGES else 'unknown'
    code = getattr(error, 'code', None) if isinstance(error, SafetyError) else None
    if type(code) is not str or code not in CODES or code == 'SAFETY_CHECK_FAILED':
        code = FALLBACK.get(stage, 'SAFETY_CHECK_FAILED' if isinstance(error, SafetyError) else 'UNEXPECTED_FAILURE')
        if isinstance(error, TimeoutError): code = 'TIMEOUT'
        elif isinstance(error, (KeyboardInterrupt, SystemExit)) or type(error).__name__ == 'CancelledError': code = 'INTERRUPTED'
    category = type(error).__name__
    return {'category': category if category in CATEGORIES else 'UnexpectedError',
            'code': code, 'stage': stage}


def quiet_execution(function):
    """Keep SDK/HTTP debug payloads out of logs throughout the isolated runner.
    Private journal and CLI diagnostics remain available. Restore the prior global
    logging threshold on success, failure and cancellation; never log exceptions.
    """
    import logging
    from functools import wraps
    @wraps(function)
    async def wrapped(*args, **kwargs):
        previous=logging.root.manager.disable
        logging.disable(max(previous,logging.CRITICAL))
        try:return await function(*args, **kwargs)
        finally:logging.disable(previous)
    return wrapped
