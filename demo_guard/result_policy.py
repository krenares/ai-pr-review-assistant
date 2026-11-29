"""Versioned location-only uncertainty; never a general incomplete-input bypass."""
from pathlib import PurePosixPath
import re
from .core import require

LOCATION_POLICY = 'location-null-v1'
LOCATION_WARNING = 'An unreliable diff line reference was removed.'


def enabled(plan):
    # Set by the sealed Plan validator, never selected from provider output.
    return getattr(plan, 'result_policy', 'strict-v1') == LOCATION_POLICY


def binding(plan, slot):
    value = plan.data['result_bindings'][str(slot['pr_number'])]
    require(type(value) is dict and set(value) == {'file_path', 'patch_sha256', 'changed_patch_positions'}, code='INPUT_BINDING')
    path = value['file_path']
    require(type(path) is str and re.fullmatch(r'demos/[A-Za-z0-9_./-]+', path) is not None and str(PurePosixPath(path)) == path and len(path) <= 512 and '..' not in PurePosixPath(path).parts and '\\' not in path, code='INPUT_BINDING')
    require(value['patch_sha256'] == slot['patch_sha256'], code='INPUT_BINDING')
    positions = value['changed_patch_positions']
    require(type(positions) is list and positions and all(type(n) is int and 1 <= n <= 3000 for n in positions), code='INPUT_BINDING')
    require(positions == sorted(set(positions)), code='INPUT_BINDING')
    return value


def raw_schema(analysis):
    """Reject missing/extra/coerced metadata before Pydantic can discard it."""
    require(set(analysis) == {'repository', 'number', 'summary', 'findings', 'model', 'usage', 'coverage', 'disclaimer'}, code='RESULT_SCHEMA')
    coverage = analysis.get('coverage'); usage = analysis.get('usage')
    require(type(coverage) is dict and set(coverage) == {'total_files', 'analyzed_files', 'skipped_files', 'files_not_retrieved', 'diff_characters', 'partial', 'warnings'}, code='RESULT_SCHEMA')
    require(type(usage) is dict and set(usage) == {'input_tokens', 'output_tokens', 'total_tokens'}, code='USAGE_INVALID')
    require(type(analysis['findings']) is list, code='RESULT_SCHEMA')
    fields = {'file_path', 'severity', 'category', 'title', 'explanation', 'recommended_fix', 'diff_line'}
    require(all(type(f) is dict and set(f) == fields for f in analysis['findings']), code='RESULT_SCHEMA')


def validate(plan, slot, review, observed):
    proof = binding(plan, slot)
    c = review.coverage
    require(c.analyzed_files == [proof['file_path']], code='INPUT_BINDING')
    require(c.total_files == 1 and c.files_not_retrieved == 0 and not c.skipped_files, code='COVERAGE_INCOMPLETE')
    require(all(f.file_path == proof['file_path'] for f in review.findings), code='FINDING_LOCATION')
    require(all(f.diff_line is None or f.diff_line in proof['changed_patch_positions'] for f in review.findings), code='FINDING_LOCATION')
    if c.warnings:
        require(c.partial is True and all(w == LOCATION_WARNING for w in c.warnings), code='COVERAGE_WARNINGS')
        require(0 < len(c.warnings) <= sum(f.diff_line is None for f in review.findings), code='FINDING_LOCATION')
    else:
        require(c.partial is False, code='COVERAGE_INCOMPLETE')
    u = review.usage
    require(u is not None and u.total_tokens == u.input_tokens + u.output_tokens, code='USAGE_INCONSISTENT')
    require(isinstance(observed.get('usage'), dict) and u.input_tokens == observed['usage'].get('input_tokens') and u.output_tokens == observed['usage'].get('output_tokens'), code='USAGE_INCONSISTENT')
