"""Bounded ReviewLens repository inventory and Codex-context validation."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

MARK = '<!-- reviewlens-codex-context:v1 -->'
SKILLS = ('core', 'web', 'desktop', 'marketplace', 'testing', 'ml', 'database', 'docs')
SCOPES = ('src/reviewlens', 'tests', 'ml', 'scripts', 'config', 'migrations', 'deploy', '.github/workflows', '.agents/skills', 'docs')
DENIED = {'.git', 'var', 'data', 'models', 'weights', 'artifacts', 'experiments', 'checkpoints', 'runs', 'outputs', 'logs', 'reports', 'browser_profiles', '__pycache__', 'fixtures', 'history', 'secrets', 'credentials', 'build', 'dist', 'node_modules'}
TOP = ('AGENTS.md', 'README.md', 'Project.md', 'CONTRIBUTING.md', 'LIVE_COLLECTION.md', 'pyproject.toml', 'uv.lock', 'alembic.ini', 'compose.yaml.example', 'setup.ps1', 'start.ps1', 'end.ps1', 'setup_web.ps1', 'start_web.ps1', '.gitignore')
ROUTES = {
    'core': ('application', 'analysis', 'domain', 'reporting'),
    'web': ('presentation/web', 'deploy/web', 'tests/web'),
    'desktop': ('presentation/desktop', 'ui'),
    'marketplace': ('collection', 'marketplaces', 'collectors'),
    'testing': ('tests', '.github/workflows', 'scripts'),
    'ml': ('analysis/absa.py', 'analysis/semantic', 'ml'),
    'database': ('storage', 'cache', 'migrations'),
    'docs': ('docs', '.agents/skills', 'AGENTS.md'),
}
ENTRY = {
    'core': ('application/analysis_service.py', 'application/dto', 'application/jobs.py', 'application/scheduler.py', 'analysis/engine.py', 'analysis/content_metrics.py', 'reporting'),
    'web': ('presentation/web/app.py', 'presentation/web/runtime.py', 'presentation/web/static', 'tests/web', 'deploy/web', 'start_web.ps1'),
    'desktop': ('presentation/desktop/app.py', 'presentation/desktop/main_window.py', 'presentation/desktop/workers.py', 'presentation/desktop/visuals.py', 'presentation/desktop/variant_picker.py', 'ui/app.py'),
    'marketplace': ('collection/contracts.py', 'collection/registry.py', 'collection/marketplaces/wb', 'marketplaces/live', 'LIVE_COLLECTION.md'),
    'testing': ('tests/unit', 'tests/integration', 'tests/web', '.github/workflows', 'scripts/verify_clean_install.ps1', 'pyproject.toml'),
    'ml': ('analysis/absa.py', 'analysis/semantic', 'ml', 'docs/ML_ARCHITECTURE.md', 'docs/MODEL_CARD.md'),
    'database': ('storage', 'cache', 'migrations/versions', 'scripts/migrate_local_db.py', 'compose.yaml.example'),
    'docs': ('AGENTS.md', 'docs', 'README.md', 'Project.md', 'CONTRIBUTING.md', '.agents/skills'),
}
TEST_HINTS = {
    'core': ('architecture', 'statistical', 'semantic', 'content_metrics', 'task_queue', 'desktop_service', 'reporting', 'retry_queue', 'saved_and_restriction'),
    'web': ('web', 'architecture', 'saved_and_restriction', 'reporting'),
    'desktop': ('ui_', 'desktop', 'review_dialog', 'metric_labels', 'review_photos', 'card_assessment'),
    'marketplace': ('wb_', 'live_', 'dom_pool', 'collection', 'transport_denials', 'saved_and_restriction'),
    'ml': ('absa', 'semantic', 'content_metrics', 'review_feedback'),
    'database': ('storage', 'cache_policy', 'postgres', 'review_feedback', 'onboarding'),
}

def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.PIPE)


def safe(root, rel):
    p = Path(rel)
    if p.is_absolute() or '..' in p.parts:
        return False
    current = root
    for part in p.parts:
        current = current / part
        if current.is_symlink() or getattr(current, 'is_junction', lambda: False)():
            return False
        # Windows 3.12 junctions/reparse points (including non-symlink junctions).
        if current.exists() and getattr(current.lstat(), 'st_file_attributes', 0) & 0x400:
            return False
    return current.resolve().is_relative_to(root)


def eligible(rel):
    p = Path(rel)
    if any(x.lower() in DENIED or x.lower().startswith(('.venv', 'venv', '.env')) for x in p.parts):
        return False
    if re.search(r'(?:^|[/_.-])(secret|password|token|cookies|credentials|auth_state|storage_state)(?:[/_.-]|$)', rel, re.IGNORECASE):
        return False
    if rel.startswith('config/'):
        return rel.endswith('.example')
    return rel in TOP or p.suffix.lower() in {'.py', '.md', '.ps1', '.sh', '.toml', '.yaml', '.yml', '.js', '.css', '.html', '.example'}


def inventory(root):
    raw = git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', *SCOPES, *TOP)
    paths = {p.decode('utf-8') for p in raw.split(b'\0') if p}
    paths.update(p for p in TOP if (root / p).is_file())
    return sorted(p for p in paths if eligible(p) and safe(root, p) and (root / p).is_file())


def entries(root, category):
    result = []
    for value in ENTRY[category]:
        choices = (f'src/reviewlens/{value}', value)
        for p in choices:
            if safe(root, p) and (root / p).exists():
                result.append(p)
                break
    return result


def test_files(paths, category):
    if category == 'web':
        return [p for p in paths if p.startswith('tests/web/') and Path(p).name.startswith('test_')]
    if category == 'database':
        return [p for p in paths if p.startswith('tests/integration/') and Path(p).name.startswith('test_')]
    hints = TEST_HINTS.get(category, ())
    return [p for p in paths if p.startswith('tests/unit/') and Path(p).name.startswith('test_') and any(h in Path(p).name for h in hints)]


def render_map(root, paths):
    lines = ['# Карта репозитория ReviewLens', '', MARK, '', 'Генерируется из Git (имена существующих отслеживаемых и неигнорируемых файлов). Не является результатом тестирования.', 'Не читайте всё дерево. Начните с подходящего маршрута и его прямых зависимостей. Проверяйте фактические сигнатуры в коде.', '', '## Маршруты по задачам', '']
    for cat in SKILLS:
        lines += [f'### {cat} — $reviewlens-{cat}', '']
        lines += [f'- `{p}`' for p in entries(root, cat)] or ['- Нет найденных точек входа; уточните по Git.']
        tests = test_files(paths, cat)
        if tests:
            lines += ['- Тесты: ' + ', '.join(f'`{p}`' for p in tests) + '.']
        lines += ['']
    lines += ['## Индекс пакетов', '', '| Пакет/область | Файлов в индексе |', '|---|---:|']
    groups = {}
    for p in paths:
        parts = p.split('/')
        group = '/'.join(parts[:3]) if p.startswith('src/reviewlens/') else '/'.join(parts[:2]) if len(parts) > 1 else 'Корень'
        groups[group] = groups.get(group, 0) + 1
    lines += [f'| `{k}` | {v} |' for k, v in sorted(groups.items())]
    lines += ['', f'Всего: {len(paths)} файлов в ограниченном индексе. Фикстуры, история, окружения, веса, секреты и генерируемые данные не включены.', '', 'Обновление: `python scripts/codex_context.py map`. Проверка: `python scripts/codex_context.py check`.', '']
    return '\n'.join(lines)


def verify(root):
    errors = []
    for cat in SKILLS:
        path = root / '.agents' / 'skills' / f'reviewlens-{cat}' / 'SKILL.md'
        if not safe(root, path.relative_to(root)) or not path.is_file():
            errors.append(f'Missing skill: {cat}')
            continue
        s = path.read_text(encoding='utf-8-sig')
        front = re.match(r'\A---\nname: ([a-z0-9-]+)\ndescription: "([^"\n]+)"\n---\n', s)
        if not front or front[1] != f'reviewlens-{cat}' or not 1 <= len(front[2]) <= 1024:
            errors.append(f'Invalid skill metadata: {cat}')
        for rel in re.findall(r'^- Entry: `([^`]+)`$', s, re.MULTILINE):
            if not safe(root, rel) or not (root / rel).exists():
                errors.append(f'Stale entry in {cat}: {rel}')
        if not entries(root, cat):
            errors.append(f'No entry points: {cat}')
    for rel in ('AGENTS.md', 'docs/REPOSITORY_MAP.md', 'docs/TESTING.md', 'docs/CODEX_WORKFLOW.md', 'docs/ARCHITECTURE.md', 'docs/ROADMAP.md', 'docs/STATUS.md'):
        if not (root / rel).is_file():
            errors.append(f'Missing {rel}')
    if (root / 'AGENTS.md').is_file() and (root / 'AGENTS.md').stat().st_size > 12000:
        errors.append('AGENTS.md exceeds the project target of 12 KB')
    for p in ('AGENTS.md', *(f'.agents/skills/reviewlens-{cat}/SKILL.md' for cat in SKILLS)):
        r = subprocess.run(['git', '-C', str(root), 'check-ignore', '--no-index', '-q', '--', p], check=False)
        if r.returncode != 1:
            errors.append(f'Git ignore check failed or path ignored: {p}')
    for err in errors:
        print('ERROR:', err)
    if errors:
        return 1
    print('CONTEXT OK: 8 skills, metadata, entry points and Git visibility')
    expected = render_map(root, inventory(root))
    path = root / 'docs/REPOSITORY_MAP.md'
    if path.read_text(encoding='utf-8-sig') != expected:
        print('ERROR: repository map is stale; run scripts/codex_context.py map')
        return 1
    print('MAP OK')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('map', 'check', 'route'))
    parser.add_argument('category', nargs='?', choices=SKILLS)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.command == 'check':
        return verify(root)
    paths = inventory(root)
    if args.command == 'route':
        if args.category is None:
            parser.error('route requires a category')
        print(f'$reviewlens-{args.category}')
        print('\n'.join(entries(root, args.category)))
        print('\n'.join(test_files(paths, args.category)))
        return 0
    path = root / 'docs/REPOSITORY_MAP.md'
    if not safe(root, 'docs/REPOSITORY_MAP.md'):
        raise RuntimeError('Unsafe map path')
    if path.exists() and MARK not in path.read_text(encoding='utf-8-sig'):
        raise RuntimeError('Refusing to overwrite an unmanaged repository map')
    path.write_text(render_map(root, paths), encoding='utf-8', newline='\n')
    print(f'MAP UPDATED: {len(paths)} paths')
    return 0


if __name__ == '__main__':
    sys.exit(main())
