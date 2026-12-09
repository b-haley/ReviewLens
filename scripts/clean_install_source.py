"""Copy tracked source into an isolated folder without local state or credentials."""

import argparse
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from scripts.prepare_local import prepare_local

NEW_FILES = (
    "scripts/clean_install_source.py",
    "scripts/verify_clean_install.ps1",
    "scripts/pack_absa.ps1",
    "tests/unit/test_onboarding_hardening.py",
    "tests/unit/conftest.py",
)

NEW_FILES = tuple(sorted(set(NEW_FILES) | {'migrations/versions/0005_marketplace_ids.py', 'src/reviewlens/analysis/content_metrics.py', 'src/reviewlens/application/analysis_service.py', 'src/reviewlens/application/async_cancel.py', 'src/reviewlens/application/jobs.py', 'src/reviewlens/application/scheduler.py', 'src/reviewlens/application/serialization.py', 'src/reviewlens/collection/__init__.py', 'src/reviewlens/collection/contracts.py', 'src/reviewlens/collection/marketplaces/__init__.py', 'src/reviewlens/collection/marketplaces/wb/__init__.py', 'src/reviewlens/collection/marketplaces/wb/adapter.py', 'src/reviewlens/collection/marketplaces/wb/browser_dom.py', 'src/reviewlens/collection/marketplaces/wb/completion.py', 'src/reviewlens/collection/marketplaces/wb/contracts.py', 'src/reviewlens/collection/marketplaces/wb/diagnostics.py', 'src/reviewlens/collection/marketplaces/wb/dom_pool.py', 'src/reviewlens/collection/marketplaces/wb/fixture_collector.py', 'src/reviewlens/collection/marketplaces/wb/fixtures.py', 'src/reviewlens/collection/marketplaces/wb/identity.py', 'src/reviewlens/collection/marketplaces/wb/integration.py', 'src/reviewlens/collection/marketplaces/wb/live_flow.py', 'src/reviewlens/collection/marketplaces/wb/live_normalization.py', 'src/reviewlens/collection/marketplaces/wb/normalization.py', 'src/reviewlens/collection/marketplaces/wb/observations.py', 'src/reviewlens/collection/marketplaces/wb/schemas.py', 'src/reviewlens/collection/marketplaces/wb/source.py', 'src/reviewlens/collection/marketplaces/wb/synthetic.py', 'src/reviewlens/collection/marketplaces/wb/transport.py', 'src/reviewlens/collection/marketplaces/wb/wb_fast.py', 'src/reviewlens/collection/marketplaces/wb/wb_variants.py', 'src/reviewlens/collection/marketplaces/wb/wb_visible.py', 'src/reviewlens/collection/registry.py', 'src/reviewlens/presentation/__init__.py', 'src/reviewlens/presentation/cli/__init__.py', 'src/reviewlens/presentation/cli/analyze.py', 'src/reviewlens/presentation/cli/app.py', 'src/reviewlens/presentation/cli/database.py', 'src/reviewlens/presentation/cli/doctor.py', 'src/reviewlens/presentation/cli/live.py', 'src/reviewlens/presentation/cli/wb.py', 'src/reviewlens/presentation/desktop/__init__.py', 'src/reviewlens/presentation/desktop/app.py', 'src/reviewlens/presentation/desktop/card_assessment.py', 'src/reviewlens/presentation/desktop/controls.py', 'src/reviewlens/presentation/desktop/feedback_dialog.py', 'src/reviewlens/presentation/desktop/main_window.py', 'src/reviewlens/presentation/desktop/presentation.py', 'src/reviewlens/presentation/desktop/product_header.py', 'src/reviewlens/presentation/desktop/review_dialog.py', 'src/reviewlens/presentation/desktop/variant_picker.py', 'src/reviewlens/presentation/desktop/visuals.py', 'src/reviewlens/presentation/desktop/workers.py', 'src/reviewlens/reporting/labels.py', 'tests/unit/test_architecture_v2.py'}))
NEW_FILES = tuple(sorted(set(NEW_FILES) | {"AGENTS.md", "docs/ARCHITECTURE_V2.md"}))
RETIRED_FILES = frozenset(('src/reviewlens/analysis/authors.py', 'src/reviewlens/analysis/features.py', 'src/reviewlens/analysis/media.py', 'src/reviewlens/analysis/near_duplicates/clustering.py', 'src/reviewlens/analysis/near_duplicates/minhash.py', 'src/reviewlens/analysis/near_duplicates/simhash.py', 'src/reviewlens/analysis/semantic/similarity.py', 'src/reviewlens/analysis/statistics.py', 'src/reviewlens/analysis/temporal.py', 'src/reviewlens/application/ports/embeddings.py', 'src/reviewlens/application/ports/events.py', 'src/reviewlens/application/ports/marketplace.py', 'src/reviewlens/application/services/analysis_service.py', 'src/reviewlens/application/services/job_service.py', 'src/reviewlens/application/services/result_query_service.py', 'src/reviewlens/cache/service.py', 'src/reviewlens/cli/jobs.py', 'src/reviewlens/collectors/card_collector.py', 'src/reviewlens/collectors/collection_plan.py', 'src/reviewlens/collectors/discovery.py', 'src/reviewlens/collectors/review_collector.py', 'src/reviewlens/grouping/assignment.py', 'src/reviewlens/grouping/classifier.py', 'src/reviewlens/grouping/resolver.py', 'src/reviewlens/grouping/validation.py', 'src/reviewlens/marketplaces/common/browser_client.py', 'src/reviewlens/marketplaces/common/http_client.py', 'src/reviewlens/marketplaces/common/pagination.py', 'src/reviewlens/marketplaces/common/rate_limiter.py', 'src/reviewlens/marketplaces/common/url_parser.py', 'src/reviewlens/marketplaces/synthetic/adapter.py', 'src/reviewlens/marketplaces/wb/client.py', 'src/reviewlens/marketplaces/wb/parser.py', 'src/reviewlens/normalization/cards.py', 'src/reviewlens/normalization/timestamps.py', 'src/reviewlens/normalization/variants.py', 'src/reviewlens/observability/metrics.py', 'src/reviewlens/observability/redaction.py', 'src/reviewlens/orchestration/cancellation.py', 'src/reviewlens/orchestration/pipeline.py', 'src/reviewlens/orchestration/progress.py', 'src/reviewlens/presentation.py', 'src/reviewlens/reporting/csv_exporter.py', 'src/reviewlens/reporting/html_exporter.py', 'src/reviewlens/reporting/json_exporter.py', 'src/reviewlens/scoring/card_scorer.py', 'src/reviewlens/scoring/confidence.py', 'src/reviewlens/scoring/explanations.py', 'src/reviewlens/scoring/group_scorer.py', 'src/reviewlens/scoring/normalization.py', 'src/reviewlens/scoring/review_scorer.py', 'src/reviewlens/ui/main_window.py'))

# reviewlens-web-source-files-v1
NEW_FILES = tuple(sorted(set(NEW_FILES) | {
    '.github/workflows/web-tests.yml',
    'deploy/web/install-linux.sh',
    'deploy/web/nginx.conf.example',
    'deploy/web/reviewlens.service.example',
    'deploy/web/web.env.example',
    'docs/WEB.md',
    'setup_web.ps1',
    'src/reviewlens/presentation/web/__init__.py',
    'src/reviewlens/presentation/web/__main__.py',
    'src/reviewlens/presentation/web/app.py',
    'src/reviewlens/presentation/web/runtime.py',
    'src/reviewlens/presentation/web/dashboard.py',
    'src/reviewlens/reporting/dashboard_style.py',
    'src/reviewlens/reporting/card_assessment.py',
    'src/reviewlens/presentation/web/static/app.js',
    'src/reviewlens/presentation/web/static/index.html',
    'src/reviewlens/presentation/web/static/style.css',
    'start_web.ps1',
    'tests/web/test_web.py',
}))


# Web saved snapshot source and regression tests (local-only).
NEW_FILES = tuple(sorted(set(NEW_FILES) | {"src/reviewlens/collection/marketplaces/wb/saved_snapshot.py", "tests/web/test_saved_and_restriction.py"}))

def copy_source(root: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(destination)
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    names = {name.decode("utf-8") for name in tracked.split(b"\0") if name}
    destination.mkdir(parents=True)
    for name in sorted(names | set(NEW_FILES)):
        if name in RETIRED_FILES and not (root / name).exists():
            continue
        rel = PurePosixPath(name)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("Invalid source path")
        first = rel.parts[0]
        if (first in {"data", "artifacts", "var", "models", "backups", ".git", "compose.yaml"}
                or first.startswith((".venv", ".env")) and name != ".env.example"
                or first in {"config", ".vscode"} and not name.endswith(".example")):
            continue
        source = root / name
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"Missing or unsafe tracked source: {name}")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def configure(destination: Path, main_port: int, test_port: int) -> None:
    if main_port == test_port or not all(1024 < p < 65536 for p in (main_port, test_port)):
        raise ValueError("Invalid isolated ports")
    prepare_local(destination)
    config = destination / "config/database.yaml"
    content = config.read_text(encoding="utf-8")
    content = content.replace("port: 15432", f"port: {main_port}", 1)
    content = content.replace("test_port: 15433", f"test_port: {test_port}", 1)
    config.write_text(content, encoding="utf-8")
    with (destination / ".env").open("a", encoding="utf-8") as env:
        env.write(f"REVIEWLENS_DATABASE__PORT={main_port}\nREVIEWLENS_DATABASE__TEST_PORT={test_port}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--ports", nargs=2, type=int)
    args = parser.parse_args()
    copy_source(Path(__file__).resolve().parents[1], args.destination)
    if args.ports:
        configure(args.destination, *args.ports)
