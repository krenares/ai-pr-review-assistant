"""Application regressions with real network/scans prohibited for Step 14.6B."""
from pathlib import Path
import os
import socket
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[3]
# Only this test process is isolated; no server or dotenv file is changed.
os.environ['PYTHON_DOTENV_DISABLED']='1'
for name in ['OPENAI_ANALYSIS_ENABLED','ANTHROPIC_ANALYSIS_ENABLED','GEMINI_ANALYSIS_ENABLED']:os.environ[name]='false'
for name in ['OPENAI_API_KEY','ANTHROPIC_API_KEY','GEMINI_API_KEY','GITHUB_TOKEN','DATABASE_URL']:os.environ[name]=''
sys.path.insert(0,str(ROOT/'backend'))
suite=unittest.defaultTestLoader.discover(str(ROOT/'backend/tests'))
skipped={'test_actual_five_language_rules_and_negative_controls','test_actual_literal_zero_rules_all_languages','test_actual_incomplete_source_is_not_clean_coverage','test_csharp_modern_syntax_probe_does_not_assume_support'}
def leaves(suite):
    for item in suite:
        if isinstance(item,unittest.TestSuite):yield from leaves(item)
        else:yield item
count=0
for test in leaves(suite):
    if test._testMethodName in skipped:
        method=getattr(type(test),test._testMethodName);method.__unittest_skip__=True;method.__unittest_skip_why__='User prohibits real Semgrep execution in this task';count+=1
assert count==4
with patch.object(socket.socket,'connect',side_effect=AssertionError('Real network forbidden')),patch('asyncio.create_subprocess_exec',side_effect=AssertionError('Real scan/subprocess forbidden')):
    result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
