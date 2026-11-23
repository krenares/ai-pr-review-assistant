"""Application wrapper; never changes benchmark-pinned provider implementations."""
import re
from model_selection_schemas import SelectedReviewResponse
from review_common import AnalysisError, SENSITIVE_CONTENT

def selected_response(result, requested, *, explicit):
    actual = result.model
    if not isinstance(actual, str) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,100}', actual) or SENSITIVE_CONTENT.search(actual):
        raise AnalysisError(502, 'The provider did not return a usable model identifier. No automatic retry was made.')
    # Known version suffixes are identities, not fallback families.
    if explicit and not re.fullmatch(re.escape(requested) + r'(?:-\d{4}-\d{2}-\d{2}|-\d{8}|-\d{3})?', actual):
        raise AnalysisError(502, 'The provider returned a different model than selected. No fallback or retry was made.')
    values = result.model_dump()
    if explicit: values['requested_model'] = requested
    return SelectedReviewResponse(**values)
