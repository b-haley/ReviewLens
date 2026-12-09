"""Run targeted checks without scanning generated project directories."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

from codex_context import SKILLS, inventory, test_files, verify

PREFIX = {
    'core': ('application/', 'analysis/', 'domain/', 'reporting/', 'scoring/', 'grouping/'),
    'web': ('presentation/web/',),
    'desktop': ('presentation/desktop/', 'ui/'),
    'marketplace': ('collection/', 'marketplaces/', 'collectors/', 'normalization/'),
    'ml': ('analysis/absa.py', 'analysis/semantic/', 'analysis/content_metrics.py'),
    'database': ('storage/', 'cache/'),
    'testing': (),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('component', choices=(*SKILLS, 'all'))
    parser.add_argument('--preview', action='store_true')
    parser.add_argument('--fix-imports', action='store_true')
    parser.add_argument('--with-database', action='store_true')
    parser.add_argument('--with-ml', action='store_true')
    parser.add_argument('--qt-platform', choices=('windows', 'offscreen'), default='offscreen')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.component == 'docs':
        if args.preview:
            print('Would validate context and map (no edits).')
            return 0
        return verify(root)
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError('Run using the existing project Python 3.12 environment')
    paths = inventory(root)
    category = args.component
    if category in {'testing', 'all'}:
        tests = [p for p in paths if p.startswith(('tests/unit/', 'tests/web/')) and Path(p).name.startswith('test_') and p.endswith('.py')]
        lint = [p for p in paths if p.endswith('.py') and p.startswith(('src/', 'tests/', 'migrations/', 'scripts/', 'ml/'))]
    else:
        tests = test_files(paths, category)
        if category == 'database':
            tests = [p for p in paths if p.startswith('tests/unit/') and Path(p).name.startswith('test_') and any(h in Path(p).name for h in ('storage', 'cache_policy', 'postgres', 'review_feedback', 'onboarding'))]
        prefixes = tuple('src/reviewlens/' + p for p in PREFIX[category])
        lint = [p for p in paths if p.endswith('.py') and (p.startswith(prefixes) or p in tests or (category == 'database' and p.startswith('migrations/')))]
    if args.with_database:
        tests += [p for p in paths if p.startswith('tests/integration/') and Path(p).name.startswith('test_') and p.endswith('.py')]
    if not tests:
        raise RuntimeError('No matching tests found; inspect repository map and select tests explicitly')
    lint = sorted(set(lint + tests))
    tests = sorted(set(tests))
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = args.qt_platform
    env['PYTHONFAULTHANDLER'] = '1'
    def run(program, *argv):
        cmd = [str(program), *argv]
        print('[RUN]' if not args.preview else '[PREVIEW]', subprocess.list2cmdline(cmd), flush=True)
        if not args.preview:
            subprocess.run(cmd, cwd=root, env=env, check=True)
    def chunks(seq, n=60):
        return (seq[i:i+n] for i in range(0, len(seq), n))
    if args.fix_imports:
        for chunk in chunks(lint):
            run(sys.executable, '-m', 'ruff', 'check', '--select', 'I', '--fix', *chunk)
    for chunk in chunks(lint):
        run(sys.executable, '-m', 'ruff', 'check', *chunk)
    # Single pytest process for shared fixtures; path count bounded by tracked tests.
    run(sys.executable, '-m', 'pytest', '-m', 'not live', '-q', *tests)
    if args.with_ml:
        ml_python = root / '.venv-ml/Scripts/python.exe'
        ml_tests = [p for p in paths if p.startswith('ml/tests/') and Path(p).name.startswith('test_') and p.endswith('.py')]
        if not ml_python.is_file() or not ml_tests:
            raise RuntimeError('ML environment or tests missing')
        run(ml_python, '-m', 'pytest', '-m', 'not live', '-q', *ml_tests)
    print('PREVIEW ONLY' if args.preview else 'SELECTED CHECKS PASSED (not a live or deployment test)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
