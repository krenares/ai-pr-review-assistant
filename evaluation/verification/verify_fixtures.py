"""Deterministic fixture assertions only: no app imports, network, AI, or scanners."""
import ast
from collections import Counter
from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
FIXTURES = ROOT / 'evaluation/fixtures'
NODE = ROOT / 'frontend/.tools/node_modules/node/bin/node'
TSC = ROOT / 'frontend/node_modules/typescript/bin/tsc'
JAVAC = shutil.which('javac')
JAVA = shutil.which('java')
DOTNET = shutil.which('dotnet') or (str(Path('/usr/local/share/dotnet/dotnet')) if Path('/usr/local/share/dotnet/dotnet').is_file() else None)
MANIFEST = json.loads((ROOT / 'evaluation/cases.json').read_text())
CASES = {c['case_id']: c for c in MANIFEST['cases']}


def source(case_id, side):
    return FIXTURES / case_id / side / CASES[case_id]['source_files'][0]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def child_env():
    # Do not inherit application secrets, runtime injection options, or dotenv.
    return {'PATH': '/usr/bin:/bin', 'LANG': 'C', 'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHON_DOTENV_DISABLED': '1', 'OPENAI_ANALYSIS_ENABLED': 'false',
            'ANTHROPIC_ANALYSIS_ENABLED': 'false', 'GEMINI_ANALYSIS_ENABLED': 'false'}


def run(args, cwd, extra_env=None):
    env = child_env()
    env.update(extra_env or {})
    result = subprocess.run([str(x) for x in args], cwd=cwd, env=env,
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        # Only deterministic synthetic/compiler diagnostics; never provider payloads.
        raise AssertionError(f'{Path(args[0]).name} failed ({result.returncode}): '
                             + (result.stdout + result.stderr)[-3000:])
    return (result.stdout + result.stderr).strip()


def load_python(case_id, side):
    # Only fixed synthetic expressions can be invoked by this test harness.
    scope = {'__builtins__': {'float': float, 'eval': eval}}
    exec(compile(source(case_id, side).read_text(), str(source(case_id, side)), 'exec'), scope)
    return scope


class Fixtures(unittest.TestCase):
    def test_PY_01(self):
        # Execute only these exact reviewed public synthetic sources, never
        # arbitrary downloaded code. No live retrieval occurs in this test.
        evidence = json.loads((HERE / 'pilot_evidence.json').read_text())
        expected = {
            'baseline': 'def calculate_average(total: float, count: int) -> float:\n    """Return the average from a total and item count."""\n    if count == 0:\n        raise ValueError("count must not be zero")\n    return total / count\n',
            'head': 'def calculate_average(total: float, count: int) -> float:\n    """Return the average from a total and item count."""\n    return total / count\n',
        }
        for side, text in expected.items():
            captured = evidence['sources'][side]
            self.assertEqual(captured['source'], text)
            raw = text.encode()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), captured['source_sha256'])
            self.assertEqual(hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest(), captured['git_blob_sha'])
            scope = {'__builtins__': {'float': float, 'int': int, 'ValueError': ValueError}}
            exec(compile(text, 'public-pilot-calculator.py', 'exec'), scope)
            self.assertEqual(scope['calculate_average'](10, 2), 5)
            self.assertEqual(scope['calculate_average'](0, 2), 0)
            with self.assertRaises(ValueError if side == 'baseline' else ZeroDivisionError):
                scope['calculate_average'](10, 0)

    def test_PY_02(self):
        for side in ('baseline', 'head'):
            scope = load_python('PY-02', side)
            f = scope['parse_number']
            self.assertEqual(f('2'), 2)
            self.assertEqual(f('2.5'), 2.5)
            events = []
            scope['sentinel'] = lambda: events.append('called') or 7
            if side == 'baseline':
                with self.assertRaises(ValueError): f('1 + 2')
                with self.assertRaises(ValueError): f('sentinel()')
                self.assertEqual(events, [])
            else:
                self.assertEqual(f('1 + 2'), 3)
                self.assertEqual(f('sentinel()'), 7)
                self.assertEqual(events, ['called'])

    def test_PY_03(self):
        a = load_python('PY-03', 'baseline')['invoice_total']
        b = load_python('PY-03', 'head')['invoice_total']
        for price in (0, 0.5, 2.5, 10, 1000):
            for quantity in (0, 1, 2, 4, 1000):
                self.assertEqual(a(price, quantity), price * quantity + 5)
                self.assertEqual(a(price, quantity), b(price, quantity))
        # Alpha/expression equivalence complements, rather than replaces, examples.
        self.assertEqual(len(ast.parse(source('PY-03', 'head').read_text()).body), 1)

    def js(self, cid):
        if not NODE.is_file(): self.skipTest('Project-local Node.js unavailable')
        for side in ('baseline', 'head'):
            run([NODE, '--check', source(cid, side)], ROOT)
            run([NODE, HERE / 'verify_node.cjs', cid, side, source(cid, side)], ROOT)

    def ts(self, cid):
        if not NODE.is_file() or not TSC.is_file(): self.skipTest('Existing Node/TypeScript unavailable')
        with tempfile.TemporaryDirectory(dir=HERE / '.work') as tmp:
            for side in ('baseline', 'head'):
                output = Path(tmp) / side
                run([NODE, TSC, '--ignoreConfig', '--strict', '--target', 'ES2020',
                     '--module', 'commonjs', '--lib', 'ES2020,DOM', '--types',
                     '--noEmitOnError', '--outDir', output, source(cid, side)], ROOT)
                compiled = output / source(cid, side).with_suffix('.js').name
                run([NODE, HERE / 'verify_node.cjs', cid, side, compiled], ROOT)

    def test_JS_01(self): self.js('JS-01')
    def test_JS_02(self): self.js('JS-02')
    def test_JS_03(self): self.js('JS-03')
    def test_TS_01(self): self.ts('TS-01')
    def test_TS_02(self): self.ts('TS-02')
    def test_TS_03(self): self.ts('TS-03')

    def java(self, cid):
        if not JAVAC or not JAVA: self.skipTest('Existing Java compiler/runtime unavailable')
        with tempfile.TemporaryDirectory(dir=HERE / '.work') as tmp:
            for side in ('baseline', 'head'):
                output = Path(tmp) / side
                output.mkdir()
                run([JAVAC, '-proc:none', '--release', '8', '-encoding', 'UTF-8', '-d', output,
                     source(cid, side), HERE / 'java' / cid / 'VerifyCase.java'], ROOT)
                run([JAVA, '-XX:+PerfDisableSharedMem', '-Djava.io.tmpdir=' + str(output),
                     '-ea', '-cp', output, 'VerifyCase', side], ROOT)

    def test_JAVA_01(self): self.java('JAVA-01')
    def test_JAVA_02(self):
        # Algebraic proof for all int inputs, beyond finite runtime samples:
        # reaching the second branch implies NOT(weight < 0); its predicate
        # weight < 0 is therefore false. No call/mutation intervenes.
        code = source('JAVA-02', 'head').read_text()
        self.assertRegex(code, r'if \(weight < 0\) return -1;\s*else if \(weight < 0\) return -2;')
        self.java('JAVA-02')
    def test_JAVA_03(self): self.java('JAVA-03')

    def csharp(self, cid):
        if not DOTNET: self.skipTest('No dotnet SDK on PATH; C# runtime verification pending')
        with tempfile.TemporaryDirectory(dir=HERE / '.work') as tmp:
            tmp = Path(tmp)
            extra = {'DOTNET_CLI_HOME': str(tmp / 'cli'), 'NUGET_PACKAGES': str(tmp / 'packages'),
                     'DOTNET_CLI_TELEMETRY_OPTOUT': '1', 'DOTNET_SKIP_FIRST_TIME_EXPERIENCE': '1',
                     'DOTNET_GENERATE_ASPNET_CERTIFICATE': 'false', 'DOTNET_NOLOGO': '1',
                     'DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE': 'true'}
            sdk = run([DOTNET, '--list-sdks'], tmp, extra)
            versions = re.findall(r'^(\d+)\.(\d+)\.\d+', sdk, re.M)
            if not versions: self.skipTest('dotnet has no installed SDK')
            major, minor = max(versions, key=lambda pair: tuple(map(int, pair)))
            empty_feed = tmp / 'empty-feed'; empty_feed.mkdir()
            for side in ('baseline', 'head'):
                build = tmp / side; build.mkdir()
                shutil.copyfile(source(cid, side), build / source(cid, side).name)
                shutil.copyfile(HERE / 'csharp' / cid / 'Program.cs', build / 'Program.cs')
                project = build / 'Fixture.csproj'
                project.write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                    '<OutputType>Exe</OutputType><TargetFramework>net' + major + '.' + minor + '</TargetFramework>'
                    '<ImplicitUsings>disable</ImplicitUsings><Nullable>disable</Nullable><LangVersion>7.0</LangVersion>'
                    '<UseSharedCompilation>false</UseSharedCompilation></PropertyGroup></Project>')
                config = build / 'NuGet.Config'
                config.write_text('<configuration><packageSources><clear/><add key="local" value="'
                                  + str(empty_feed) + '"/></packageSources></configuration>')
                # Only the empty local feed: no package download or network restore.
                run([DOTNET, 'restore', project, '--configfile', config], build, extra)
                run([DOTNET, 'build', project, '--no-restore', '--nologo'], build, extra)
                run([DOTNET, build / 'bin' / 'Debug' / ('net' + major + '.' + minor) / 'Fixture.dll', side], build, extra)

    def test_CS_01(self): self.csharp('CS-01')
    def test_CS_02(self): self.csharp('CS-02')
    def test_CS_03(self): self.csharp('CS-03')


class Integrity(unittest.TestCase):
    def test_manifest_and_ground_truth_balance(self):
        truth = json.loads((ROOT / 'evaluation/ground_truth.json').read_text())['ground_truth']
        self.assertEqual(len(CASES), 15)
        self.assertEqual(set(CASES), {t['case_id'] for t in truth})
        for language in ('Python', 'JavaScript', 'TypeScript', 'Java', 'C#'):
            self.assertEqual(Counter(c['classification'] for c in CASES.values() if c['language'] == language),
                             {'defect': 2, 'clean_control': 1})
        for t in truth:
            self.assertEqual(t['classification'], CASES[t['case_id']]['classification'])
            self.assertEqual(len(t['defects']), t['expected_primary_defect_count'])
            self.assertEqual(t['expected_primary_defect_count'], int(t['classification'] == 'defect'))
        for cid, c in CASES.items():
            if cid == 'PY-01':
                pilot = json.loads((HERE / 'pilot_evidence.json').read_text())
                self.assertEqual(c['immutable_head_sha'], pilot['head_commit_sha'])
                self.assertEqual(c['immutable_baseline_sha'], pilot['merge_base_sha'])
            elif c.get('publication'):
                publication = c['publication']
                self.assertEqual(publication['case_id'], cid)
                self.assertEqual(c['immutable_head_sha'], publication['head_commit_sha'])
                self.assertEqual(c['immutable_baseline_sha'], publication['base_commit_sha'])
                self.assertEqual(publication['merge_base_sha'], publication['base_commit_sha'])
                self.assertEqual(publication['base_ref'], 'benchmark/base/' + cid.lower())
                self.assertEqual(publication['head_ref'], 'benchmark/change/' + cid.lower())
                self.assertEqual(c['pr_url'], 'https://github.com/krenares/ai-pr-review-test-cases/pull/' + str(publication['pr_number']))
                self.assertTrue(publication['draft_state'])
                self.assertEqual(publication['changed_files'], 1)
                self.assertEqual(publication['canonical_diff_sha256'], c['fixtures']['diff_sha256'])
            else:
                self.assertIsNone(c['immutable_head_sha']); self.assertIsNone(c['immutable_baseline_sha'])
                self.assertIsNone(c['pr_url'])

    def test_small_isolated_snapshot_pairs(self):
        self.assertEqual({p.name for p in FIXTURES.iterdir()}, set(CASES) - {'PY-01'})
        for cid in sorted(set(CASES) - {'PY-01'}):
            for side in ('baseline', 'head'):
                self.assertEqual([p.name for p in source(cid, side).parent.iterdir()], CASES[cid]['source_files'])
            a, b = (source(cid, side).read_text() for side in ('baseline', 'head'))
            self.assertNotEqual(a, b)
            patch = ''.join(difflib.unified_diff(a.splitlines(True), b.splitlines(True),
                                               fromfile=CASES[cid]['source_files'][0], tofile=CASES[cid]['source_files'][0]))
            self.assertLessEqual(len(patch), 3000)
            metadata = CASES[cid]['fixtures']
            self.assertEqual(len(patch), metadata['diff_characters'])
            self.assertEqual(hashlib.sha256(patch.encode()).hexdigest(), metadata['diff_sha256'])
            for side in ('baseline', 'head'):
                self.assertEqual(str(source(cid, side).relative_to(ROOT)), metadata[side + '_path'])
                self.assertEqual(digest(source(cid, side)), metadata[side + '_sha256'])

    def test_clean_changes_structural_equivalence(self):
        def text(cid, side): return source(cid, side).read_text()
        self.assertEqual(text('JS-03', 'baseline').replace('result', 'subtotal'), text('JS-03', 'head'))
        self.assertEqual(text('CS-03', 'baseline').replace('result', 'area'), text('CS-03', 'head'))
        self.assertEqual(text('PY-03', 'baseline').replace('    return price * quantity + 5',
            '    subtotal = price * quantity\n    return subtotal + 5'), text('PY-03', 'head'))
        self.assertEqual(text('TS-03', 'baseline').replace('  return [...values].sort((a, b) => a - b);',
            '  const ascending = (a: number, b: number): number => a - b;\n  return [...values].sort(ascending);'), text('TS-03', 'head'))
        self.assertEqual(text('JAVA-03', 'baseline').replace('        return 2 * (width + height);',
            '        int halfPerimeter = width + height;\n        return 2 * halfPerimeter;'), text('JAVA-03', 'head'))

    def test_cs01_safe_posix_boundary_model_and_guard_removal(self):
        # Supporting pure path algebra ONLY; does not execute C# or verify .NET.
        root = '/synthetic/root'
        self.assertEqual(posixpath.normpath(posixpath.join(root, '../outside.txt')), '/synthetic/outside.txt')
        self.assertFalse(posixpath.normpath(posixpath.join(root, '../outside.txt')).startswith(root + '/'))
        self.assertEqual(posixpath.normpath(posixpath.join(root, 'report.txt')), root + '/report.txt')
        baseline = source('CS-01', 'baseline').read_text()
        head = source('CS-01', 'head').read_text()
        first = baseline.index('        if (String.IsNullOrEmpty(name)')
        last = baseline.index('        return Path.Combine(root, name);')
        self.assertEqual(baseline[:first] + baseline[last:], head)
        self.assertIn("name.IndexOf('\\\\')", baseline)
        self.assertNotIn('File.', baseline + head)

    def test_frozen_semgrep_rules_unchanged(self):
        snapshot = MANIFEST['analyzer_snapshot']
        self.assertEqual(digest(ROOT / snapshot['rule_file']), snapshot['rule_file_sha256'])
        self.assertEqual(len(json.loads((ROOT / snapshot['rule_file']).read_text())['rules']), 10)

    def test_fixture_secret_patterns(self):
        # Synthetic source only; never read .env or other credential files.
        pattern = re.compile(r'-----BEGIN .*PRIVATE KEY|\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{30,})|'
                             r'(?:api[_-]?key|password|access[_-]?token)\s*=\s*[\x22\x27][^\x22\x27\s]{8,}', re.I)
        for p in FIXTURES.rglob('*'):
            if p.is_file(): self.assertIsNone(pattern.search(p.read_text()), 'Credential-like content in ' + str(p.relative_to(ROOT)))


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = {}
    def addSuccess(self, test):
        super().addSuccess(test); self.records[test.id()] = {'status': 'passed'}
    def addSkip(self, test, reason):
        super().addSkip(test, reason); self.records[test.id()] = {'status': 'skipped', 'reason': reason}
    def addFailure(self, test, err):
        super().addFailure(test, err); self.records[test.id()] = {'status': 'failed'}
    def addError(self, test, err):
        super().addError(test, err); self.records[test.id()] = {'status': 'error'}


def main():
    HERE.joinpath('.work').mkdir(exist_ok=True)
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordingResult).run(suite)
    records = {}
    for cid in CASES:
        test_name = '__main__.Fixtures.test_' + cid.replace('-', '_')
        record = dict(result.records.get(test_name, {'status': 'not_reverified_existing_pilot'}))
        if cid != 'PY-01':
            record['source_sha256'] = {side: digest(source(cid, side)) for side in ('baseline', 'head')}
        else:
            pilot = json.loads((HERE / 'pilot_evidence.json').read_text())
            record['source_sha256'] = {side: pilot['sources'][side]['source_sha256'] for side in ('baseline', 'head')}
        records[cid] = record
    versions = {'python': sys.version.split()[0], 'node': run([NODE, '--version'], ROOT) if NODE.is_file() else None,
                'typescript': run([NODE, TSC, '--version'], ROOT) if NODE.is_file() and TSC.is_file() else None,
                'java': run([JAVAC, '-version'], ROOT) if JAVAC else None,
                'dotnet': run([DOTNET, '--list-sdks'], ROOT) if DOTNET else None}
    report = {'report_type': 'local_fixture_verification_not_analyzer_evaluation', 'verified_at_utc': datetime.now(timezone.utc).isoformat(),
              'toolchains': versions, 'tests_run': result.testsRun, 'passed': sum(x['status'] == 'passed' for x in result.records.values()),
              'skipped': len(result.skipped), 'failures': len(result.failures), 'errors': len(result.errors),
              'cases': records, 'integrity_tests': {k: v for k, v in result.records.items() if '.Integrity.' in k},
              'project_owner_label_review': 'approved_step_14_5', 'independent_expert_validation': False, 'scanner_or_ai_executions': 0}
    (HERE / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    if not any((HERE / '.work').iterdir()): (HERE / '.work').rmdir()
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
