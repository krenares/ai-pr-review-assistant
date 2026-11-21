import json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from reproduce_pilot import reproduce

ROOT=Path(__file__).resolve().parents[1]
class ReproductionTests(unittest.TestCase):
    def setUp(self):
        self.scratch=ROOT/'.runs'
        self.scratch.mkdir(mode=0o700,exist_ok=True)

    def check_mutation(self,mutate):
        data=json.loads((ROOT/'reports/pilot-summary.json').read_text());mutate(data)
        with tempfile.TemporaryDirectory(dir=self.scratch) as temporary:
            file=Path(temporary)/'summary.json';file.write_text(json.dumps(data))
            with self.assertRaises(ValueError):reproduce(file)
    def test_saved_approved_pilot_reproduces(self):
        actual=reproduce(ROOT/'reports/pilot-summary.json')
        self.assertEqual(len(actual),4)
    def test_altered_counts_rejected(self):
        self.check_mutation(lambda d:d['analyzers']['OpenAI']['results']['detection_counts'].update(TP=2))
    def test_missing_case_rejected(self):
        self.check_mutation(lambda d:d['analyzers']['OpenAI']['scoring_inputs'].pop())
    def test_unexpected_analyzer_rejected(self):
        self.check_mutation(lambda d:d['analyzers'].update(Other={}))
    def test_changed_scorer_hash_rejected(self):
        self.check_mutation(lambda d:d.update(scoring_source_sha256='0'*64))

    def test_clean_checkout_suite_without_private_artifacts(self):
        # Copy only proposed public research inputs; never copy private .runs data.
        with tempfile.TemporaryDirectory(dir=self.scratch,prefix='clean-checkout-') as temporary:
            checkout=Path(temporary)
            shutil.copytree(ROOT/'scoring',checkout/'evaluation/scoring',ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copytree(ROOT/'reports',checkout/'evaluation/reports')
            shutil.copyfile(ROOT/'cases.json',checkout/'evaluation/cases.json')
            shutil.copyfile(ROOT/'.gitignore',checkout/'evaluation/.gitignore')
            self.assertFalse((checkout/'evaluation/.runs').exists())
            script = """import json,socket,unittest
from unittest.mock import patch
suite=unittest.defaultTestLoader.discover('evaluation/scoring',pattern='test_*.py')
def flatten(node):
    for item in node:
        if isinstance(item,unittest.TestSuite):yield from flatten(item)
        else:yield item
# Exclude only this simulation's recursive invocation, not any other test.
suite=unittest.TestSuite(t for t in flatten(suite) if not t.id().endswith('.test_clean_checkout_suite_without_private_artifacts'))
with patch.object(socket.socket,'connect',side_effect=AssertionError('No network permitted')):
    result=unittest.TextTestRunner(verbosity=0).run(suite)
print(json.dumps(dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped))))
raise SystemExit(0 if result.wasSuccessful() else 1)
"""
            env={'PATH':'/usr/bin:/bin','PYTHON_DOTENV_DISABLED':'1','PYTHONDONTWRITEBYTECODE':'1'}
            result=subprocess.run([sys.executable,'-B','-c',script],cwd=checkout,env=env,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            counts=json.loads(result.stdout)
            self.assertEqual(counts,dict(tests=25,failures=0,errors=0,skipped=0))
            self.assertTrue((checkout/'evaluation/.runs').is_dir())
            self.assertEqual(list((checkout/'evaluation/.runs').iterdir()),[])
            reproduction=subprocess.run([sys.executable,'-B','evaluation/scoring/reproduce_pilot.py'],cwd=checkout,env=env,capture_output=True,text=True,timeout=10)
            self.assertEqual(reproduction.returncode,0,reproduction.stderr)
            self.assertEqual(set(json.loads(reproduction.stdout)),{'OpenAI','Anthropic','Gemini','Semgrep'})
