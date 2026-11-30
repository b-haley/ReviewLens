# ReviewLens stage 10.6: extract already visible WB review cards.
# No live calls, no database migrations, no automatic bypass of server restrictions.
[CmdletBinding()]
param(
    [string]$Root = (Get-Location).Path,
    [switch]$Preview,
    [switch]$SkipChecks
)
$ErrorActionPreference = 'Stop'
$Root = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
$python = Join-Path $Root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Local .venv missing.' }
& $python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'ReviewLens requires Python 3.12 in the project .venv.' }
$previewFlag = if ($Preview) { '1' } else { '0' }
$installer = @'
import ast
import base64
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(sys.argv[1]).resolve()
PREVIEW = sys.argv[2] == '1'
MARK = '# ReviewLens 10.6: visible WB review observations'
BASE = 'src/reviewlens/marketplaces/live/'
changes = {}

def replace(text, old, new):
    if text.count(old) != 1:
        raise SystemExit(f'Conflict: expected 1 match, got {text.count(old)}: {old[:300]}')
    return text.replace(old, new, 1)

def update(rel, edit):
    p = ROOT / rel
    old = p.read_text(encoding='utf-8-sig')
    if MARK in old:
        print('UNCHANGED', rel)
        return
    new = edit(old).rstrip() + '\n\n' + MARK + '\n'
    ast.parse(new, filename=rel)
    changes[rel] = new

def new_file(rel, content):
    content = base64.b64decode(content).decode('utf-8')
    ast.parse(content, filename=rel)
    p = ROOT / rel
    if p.exists():
        if p.read_text(encoding='utf-8-sig') != content and MARK not in p.read_text(encoding='utf-8-sig'):
            raise SystemExit(f'Conflict: existing {rel}')
        print('UNCHANGED', rel)
    else:
        changes[rel] = content

def patch_transport(s):
    if '# ReviewLens 10.5: observe final main document' not in s:
        raise SystemExit('Stage 10.5 required')
    s = replace(s, '        self.cfg, self.market, self.progress = cfg, market, progress\n', '        self.cfg, self.market, self.progress = cfg, market, progress\n        self.root = root\n')
    s = replace(s, 'async def browser(self, page_url: str, match: Callable[[str], bool], *, dom=None) -> dict:', 'async def browser(self, page_url: str, match: Callable[[str], bool], *, dom=None, dom_fallback=None) -> dict:')
    s = replace(s, '                challenge_deadline = 0.0\n                while time.monotonic() < deadline or challenge_active:\n                    self.progress("Playwright: ожидание данных страницы…")', '                challenge_deadline = 0.0\n                last_progress = -float("inf")\n                while time.monotonic() < deadline or challenge_active:\n                    if time.monotonic() - last_progress >= 5:\n                        self.progress("Playwright: ожидание данных страницы…")\n                        last_progress = time.monotonic()')
    s = replace(s, '                raise ContractError("Браузер не получил проверяемые данные; контракт страницы требует проверки")', '''                # Only read the already-rendered successful document. Never initiate requests here.
                if (dom_fallback is not None and not restricted and not challenge_active
                        and not page.is_closed() and main_documents and main_documents[-1].status == 200
                        and same_document(main_documents[-1].url, page_url)
                        and allowed_url(page.url, self.market)):
                    message = await dom_fallback(page)
                    if message:
                        raise ContractError(message)
                raise ContractError("Браузер не получил проверяемые данные; контракт страницы требует проверки")''')
    return s

def patch_source(s):
    # Use a separate import independent of Ruff's grouping/line wrapping.
    tree = ast.parse(s)
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == 'reviewlens.marketplaces.live.browser_dom':
            lines = s.splitlines(keepends=True)
            lines.insert(node.end_lineno, 'from reviewlens.marketplaces.live.wb_visible import capture_visible_page, save_snapshot\n')
            s = ''.join(lines)
            break
    else:
        raise SystemExit('Conflict: browser_dom import missing')
    s = replace(s, '                target = self.cfg.wb_reviews_url.format(pool=pool)\n                data = await self.t.browser(', '''                target = self.cfg.wb_reviews_url.format(pool=pool)

                async def visible_fallback(page):
                    snapshot = await capture_visible_page(page, product.sku)
                    if snapshot is None:
                        self.t.trace("wb_visible_reviews_missing", sku=product.sku)
                        return None
                    count = snapshot["count"]
                    self.t.trace("wb_visible_reviews_observed", sku=product.sku, count=count,
                                 text_count=snapshot["text_count"], attribution_confirmed=False)
                    message = f"WB: найдено {count} видимых отзывов, но их ID и SKU не подтверждены."
                    if self.t.root is not None:
                        path = save_snapshot(self.t.root, snapshot)
                        message += f" Выборка сохранена: var/diagnostics/wb-visible/{path.name}."
                    return message + " Score артикула не рассчитан."

                data = await self.t.browser(''')
    s = replace(s, '                    dom=lambda page: wb_review_dom(page, product.sku),\n', '                    dom=lambda page: wb_review_dom(page, product.sku),\n                    dom_fallback=visible_fallback,\n')
    return s

update(BASE + 'transport.py', patch_transport)
update(BASE + 'source.py', patch_source)
new_file('src/reviewlens/marketplaces/live/wb_visible.py', 'IiIiUmVhZCBhbHJlYWR5IHJlbmRlcmVkIFdCIHJldmlldyBjYXJkcywgd2l0aG91dCBhc3NpZ25pbmcgdW5rbm93biBJRHMgb3IgU0tVcy4iIiIKCmltcG9ydCBhcmdwYXJzZQppbXBvcnQganNvbgppbXBvcnQgcmUKZnJvbSBjb2xsZWN0aW9ucyBpbXBvcnQgQ291bnRlcgpmcm9tIGRhdGV0aW1lIGltcG9ydCBVVEMsIGRhdGV0aW1lCmZyb20gcGF0aGxpYiBpbXBvcnQgUGF0aApmcm9tIHVybGxpYi5wYXJzZSBpbXBvcnQgdXJsc3BsaXQKZnJvbSB1dWlkIGltcG9ydCB1dWlkNAoKZnJvbSBiczQgaW1wb3J0IEJlYXV0aWZ1bFNvdXAKCklURU0gPSAnW2RhdGEtdGVzdGlkPSJmZWVkYmFja3MtbGlzdC1pdGVtIl0nCk1BWF9IVE1MX0JZVEVTID0gMTZfMDAwXzAwMApNQVhfUk9XUyA9IDEwMDAKCgpkZWYgd2JfcGFnZV9za3UodXJsOiBzdHIpIC0+IGludCB8IE5vbmU6CiAgICBwYXJ0cyA9IHVybHNwbGl0KHVybCkKICAgIGlmIHBhcnRzLnNjaGVtZSAhPSAiaHR0cHMiIG9yIHBhcnRzLm5ldGxvYyBub3QgaW4geyJ3d3cud2lsZGJlcnJpZXMucnUiLCAid2lsZGJlcnJpZXMucnUifToKICAgICAgICByZXR1cm4gTm9uZQogICAgbWF0Y2ggPSByZS5mdWxsbWF0Y2gociIvY2F0YWxvZy8oWzAtOV0rKS9mZWVkYmFja3MvPyIsIHBhcnRzLnBhdGgpCiAgICByZXR1cm4gaW50KG1hdGNoLmdyb3VwKDEpKSBpZiBtYXRjaCBlbHNlIE5vbmUKCgpkZWYgX3RleHQobm9kZSwgc2VsZWN0b3I6IHN0cikgLT4gc3RyIHwgTm9uZToKICAgIGVsZW1lbnQgPSBub2RlLnNlbGVjdF9vbmUoc2VsZWN0b3IpCiAgICByZXR1cm4gZWxlbWVudC5nZXRfdGV4dCgiICIsIHN0cmlwPVRydWUpIG9yIE5vbmUgaWYgZWxlbWVudCBlbHNlIE5vbmUKCgpkZWYgcGFyc2VfdmlzaWJsZV9odG1sKGh0bWw6IHN0ciwgKiwgcGFnZV9za3U6IGludCB8IE5vbmUgPSBOb25lKSAtPiBkaWN0OgogICAgIiIiT2JzZXJ2YXRpb25zIG9ubHk6IG5vIHN0YWJsZSByZXZpZXcgSUQsIGV4YWN0IHRpbWVzdGFtcCwgb3IgU0tVIGluZmVycmVkLiIiIgogICAgaWYgbGVuKGh0bWwuZW5jb2RlKCJ1dGYtOCIpKSA+IE1BWF9IVE1MX0JZVEVTOgogICAgICAgIHJhaXNlIFZhbHVlRXJyb3IoIkhUTUwgc25hcHNob3QgZXhjZWVkcyBjb25maWd1cmVkIHNpemUgYm91bmQiKQogICAgc291cCA9IEJlYXV0aWZ1bFNvdXAoaHRtbCwgImh0bWwucGFyc2VyIikKICAgIGNhcmRzID0gc291cC5zZWxlY3QoSVRFTSwgbGltaXQ9TUFYX1JPV1MgKyAxKQogICAgcm93cyA9IFtdCiAgICBmb3Igbm9kZSBpbiBjYXJkc1s6TUFYX1JPV1NdOgogICAgICAgIHJhdGluZ3MgPSB7CiAgICAgICAgICAgIGludChjbHNbNDpdKQogICAgICAgICAgICBmb3Igc3RhciBpbiBub2RlLnNlbGVjdCgiLnN0YXJzLWxpbmUiKQogICAgICAgICAgICBmb3IgY2xzIGluIHN0YXIuZ2V0KCJjbGFzcyIsIFtdKQogICAgICAgICAgICBpZiByZS5mdWxsbWF0Y2gociJzdGFyWzEtNV0iLCBjbHMpCiAgICAgICAgfQogICAgICAgIGJvZHlfcGFydHMgPSBbXQogICAgICAgIGZvciBib2R5IGluIG5vZGUuc2VsZWN0KCdbaXRlbXByb3A9InJldmlld0JvZHkiXScpOgogICAgICAgICAgICAjIEtlZXAgb25seSByZXZpZXdCb2R5OyBuZXZlciBzZWxsZXIgcmVwbGllcyBvciBVSSBleHBhbnNpb24gbGFiZWxzLgogICAgICAgICAgICBmb3IgZXh0cmEgaW4gYm9keS5zZWxlY3QoJ1tkYXRhLWZlZWRiYWNrLXRleHQtdHJhaWxpbmddLCBidXR0b24sIFtjbGFzcyo9InVwZGF0ZWQtLSJdJyk6CiAgICAgICAgICAgICAgICBleHRyYS5kZWNvbXBvc2UoKQogICAgICAgICAgICB2YWx1ZSA9IGJvZHkuZ2V0X3RleHQoIiAiLCBzdHJpcD1UcnVlKQogICAgICAgICAgICBpZiB2YWx1ZToKICAgICAgICAgICAgICAgIGJvZHlfcGFydHMuYXBwZW5kKHZhbHVlKQogICAgICAgIHBhcmFtcyA9IFtdCiAgICAgICAgZm9yIHBhcmFtIGluIG5vZGUuc2VsZWN0KCdbY2xhc3MqPSJwYXJhbXNJdGVtLS0iXScpOgogICAgICAgICAgICB2YWx1ZSA9IHBhcmFtLmdldF90ZXh0KCIgIiwgc3RyaXA9VHJ1ZSkKICAgICAgICAgICAgaWYgdmFsdWUgYW5kIHZhbHVlICE9ICLCtyIgYW5kIG5vdCBwYXJhbS5zZWxlY3Rfb25lKCdbY2xhc3MqPSJjb2xvclRleHQtLSJdJyk6CiAgICAgICAgICAgICAgICBwYXJhbXMuYXBwZW5kKHZhbHVlKQogICAgICAgIHRhZ3MgPSBbXQogICAgICAgIGZvciBncm91cCBpbiBub2RlLnNlbGVjdCgnW2NsYXNzKj0iY29udGVudC0tIl0gW2NsYXNzKj0iY29udGFpbmVyLS0iXScpOgogICAgICAgICAgICB0aXRsZSA9IF90ZXh0KGdyb3VwLCAnW2NsYXNzKj0idGl0bGUtLSJdJykKICAgICAgICAgICAgaWYgdGl0bGUgaW4geyLQn9C70Y7RgdGLINGC0L7QstCw0YDQsCIsICLQnNC40L3Rg9GB0Ysg0YLQvtCy0LDRgNCwIn06CiAgICAgICAgICAgICAgICB0YWdzLmFwcGVuZCh7ImxhYmVsIjogdGl0bGUsICJ2YWx1ZXMiOiBbbGkuZ2V0X3RleHQoIiAiLCBzdHJpcD1UcnVlKSBmb3IgbGkgaW4gZ3JvdXAuc2VsZWN0KCJsaSIpXX0pCiAgICAgICAgcm93cy5hcHBlbmQoewogICAgICAgICAgICAicG9zaXRpb24iOiBsZW4ocm93cykgKyAxLAogICAgICAgICAgICAicmV2aWV3X2lkIjogTm9uZSwKICAgICAgICAgICAgInJldmlld19za3UiOiBOb25lLAogICAgICAgICAgICAicmF0aW5nIjogbmV4dChpdGVyKHJhdGluZ3MpKSBpZiBsZW4ocmF0aW5ncykgPT0gMSBlbHNlIE5vbmUsCiAgICAgICAgICAgICJkYXRlX2Rpc3BsYXkiOiBfdGV4dChub2RlLCAnW2NsYXNzKj0iaXRlbURhdGVXcmFwcGVyLS0iXScpLAogICAgICAgICAgICAiY29sb3JfZGlzcGxheSI6IF90ZXh0KG5vZGUsICdbY2xhc3MqPSJjb2xvclRleHQtLSJdJyksCiAgICAgICAgICAgICJ2YXJpYW50X3BhcmFtc19kaXNwbGF5IjogcGFyYW1zLAogICAgICAgICAgICAidGV4dCI6ICJcbiIuam9pbihib2R5X3BhcnRzKSBvciBOb25lLAogICAgICAgICAgICAidGFncyI6IHRhZ3MsCiAgICAgICAgICAgICJzZWxsZXJfcmVwbHlfcHJlc2VudCI6IGJvb2wobm9kZS5zZWxlY3Rfb25lKCdbY2xhc3MqPSJzZWxsZXJSZXBseVRleHQtLSJdJykpLAogICAgICAgIH0pCiAgICBjb3VudHMgPSBDb3VudGVyKHJvd1sicmF0aW5nIl0gZm9yIHJvdyBpbiByb3dzKQogICAgcmV0dXJuIHsKICAgICAgICAic2NoZW1hX3ZlcnNpb24iOiAxLAogICAgICAgICJtYXJrZXRwbGFjZSI6ICJ3YiIsCiAgICAgICAgInNvdXJjZSI6ICJ2aXNpYmxlX2RvbV9vYnNlcnZhdGlvbiIsCiAgICAgICAgInBhZ2Vfc2t1IjogcGFnZV9za3UsCiAgICAgICAgIm9ic2VydmVkX2F0IjogZGF0ZXRpbWUubm93KFVUQykuaXNvZm9ybWF0KCksCiAgICAgICAgImNvdmVyYWdlX2NvbmZpcm1lZCI6IEZhbHNlLAogICAgICAgICJhdHRyaWJ1dGlvbl9jb25maXJtZWQiOiBGYWxzZSwKICAgICAgICAiZWxpZ2libGVfZm9yX3NrdV9zY29yZSI6IEZhbHNlLAogICAgICAgICJ0cnVuY2F0ZWQiOiBsZW4oY2FyZHMpID4gTUFYX1JPV1MsCiAgICAgICAgImNvdW50IjogbGVuKHJvd3MpLAogICAgICAgICJ0ZXh0X2NvdW50Ijogc3VtKGJvb2wocm93WyJ0ZXh0Il0pIGZvciByb3cgaW4gcm93cyksCiAgICAgICAgInJhdGluZ19jb3VudHMiOiB7c3RyKHIpOiBjb3VudHNbcl0gZm9yIHIgaW4gcmFuZ2UoMSwgNil9LAogICAgICAgICJ1bnJhdGVkX2NvdW50IjogY291bnRzW05vbmVdLAogICAgICAgICJyZXZpZXdzIjogcm93cywKICAgIH0KCgpkZWYgc2F2ZV9zbmFwc2hvdChyb290OiBQYXRoLCBzbmFwc2hvdDogZGljdCkgLT4gUGF0aDoKICAgIGZvbGRlciA9IHJvb3QgLyAidmFyIiAvICJkaWFnbm9zdGljcyIgLyAid2ItdmlzaWJsZSIKICAgIGZvbGRlci5ta2RpcihwYXJlbnRzPVRydWUsIGV4aXN0X29rPVRydWUpCiAgICBwYXRoID0gZm9sZGVyIC8gZiJ3Yi17c25hcHNob3RbJ3BhZ2Vfc2t1J10gb3IgJ3Vua25vd24nfS17dXVpZDQoKS5oZXh9Lmpzb24iCiAgICB3aXRoIHBhdGgub3BlbigieCIsIGVuY29kaW5nPSJ1dGYtOCIpIGFzIGhhbmRsZToKICAgICAgICBqc29uLmR1bXAoc25hcHNob3QsIGhhbmRsZSwgZW5zdXJlX2FzY2lpPUZhbHNlLCBpbmRlbnQ9MikKICAgIHJldHVybiBwYXRoCgoKYXN5bmMgZGVmIGNhcHR1cmVfdmlzaWJsZV9wYWdlKHBhZ2UsIHNrdTogaW50KSAtPiBkaWN0IHwgTm9uZToKICAgIGlmIHBhZ2UuaXNfY2xvc2VkKCkgb3Igd2JfcGFnZV9za3UocGFnZS51cmwpICE9IHNrdToKICAgICAgICByZXR1cm4gTm9uZQogICAgIyBObyBuYXZpZ2F0aW9uLCBzY3JvbGxpbmcsIGNsaWNrcywgbmV0d29yayByZXBsYXkgb3IgY2hhbGxlbmdlIGFjY2Vzcy4KICAgIGh0bWwgPSBhd2FpdCBwYWdlLmxvY2F0b3IoSVRFTSArICI6dmlzaWJsZSIpLmV2YWx1YXRlX2FsbCgKICAgICAgICAiZWxzID0+IGVscy5zbGljZSgwLCAxMDAxKS5tYXAoZWwgPT4gZWwub3V0ZXJIVE1MKS5qb2luKCcnKSIKICAgICkKICAgIHNuYXBzaG90ID0gcGFyc2VfdmlzaWJsZV9odG1sKGh0bWwsIHBhZ2Vfc2t1PXNrdSkKICAgIGlmIHBhZ2UuaXNfY2xvc2VkKCkgb3Igd2JfcGFnZV9za3UocGFnZS51cmwpICE9IHNrdToKICAgICAgICByZXR1cm4gTm9uZQogICAgcmV0dXJuIHNuYXBzaG90IGlmIHNuYXBzaG90WyJjb3VudCJdIGVsc2UgTm9uZQoKCmRlZiBtYWluKCkgLT4gaW50OgogICAgcGFyc2VyID0gYXJncGFyc2UuQXJndW1lbnRQYXJzZXIoZGVzY3JpcHRpb249X19kb2NfXykKICAgIHBhcnNlci5hZGRfYXJndW1lbnQoImh0bWwiLCB0eXBlPVBhdGgpCiAgICBwYXJzZXIuYWRkX2FyZ3VtZW50KCItLXJvb3QiLCB0eXBlPVBhdGgsIGRlZmF1bHQ9UGF0aC5jd2QoKSkKICAgIGFyZ3MgPSBwYXJzZXIucGFyc2VfYXJncygpCiAgICBpZiBhcmdzLmh0bWwuc3RhdCgpLnN0X3NpemUgPiBNQVhfSFRNTF9CWVRFUzoKICAgICAgICBwYXJzZXIuZXJyb3IoIkhUTUwgZXhjZWVkcyBzaXplIGJvdW5kIikKICAgIGh0bWwgPSBhcmdzLmh0bWwucmVhZF90ZXh0KGVuY29kaW5nPSJ1dGYtOC1zaWciKQogICAgIyBUaGUgYnJvd3NlcidzIHNhdmVkLWZyb20gY29tbWVudCBjYW4gaWRlbnRpZnkgdGhlIHBhZ2UsIG5vdCBpbmRpdmlkdWFsIHJldmlld3MuCiAgICBzYXZlZCA9IHJlLnNlYXJjaChyIjwhLS1ccypzYXZlZCBmcm9tIHVybD1cKFxkK1wpKFteXHNdKykiLCBodG1sWzoyMDQ4XSkKICAgIHNrdSA9IHdiX3BhZ2Vfc2t1KHNhdmVkLmdyb3VwKDEpKSBpZiBzYXZlZCBlbHNlIE5vbmUKICAgIHNuYXBzaG90ID0gcGFyc2VfdmlzaWJsZV9odG1sKGh0bWwsIHBhZ2Vfc2t1PXNrdSkKICAgIGlmIG5vdCBzbmFwc2hvdFsiY291bnQiXToKICAgICAgICBwYXJzZXIuZXJyb3IoIk5vIFdCIHJldmlldyBjYXJkcyBmb3VuZCIpCiAgICBwYXRoID0gc2F2ZV9zbmFwc2hvdChhcmdzLnJvb3QucmVzb2x2ZSgpLCBzbmFwc2hvdCkKICAgIHByaW50KGpzb24uZHVtcHMoe2s6IHYgZm9yIGssIHYgaW4gc25hcHNob3QuaXRlbXMoKSBpZiBrICE9ICJyZXZpZXdzIn0sIGVuc3VyZV9hc2NpaT1GYWxzZSkpCiAgICBwcmludChmIkRPTSBzbmFwc2hvdDoge3BhdGh9IikKICAgIHJldHVybiAwCgoKaWYgX19uYW1lX18gPT0gIl9fbWFpbl9fIjoKICAgIHJhaXNlIFN5c3RlbUV4aXQobWFpbigpKQoKIyBSZXZpZXdMZW5zIDEwLjY6IHZpc2libGUgV0IgcmV2aWV3IG9ic2VydmF0aW9ucwo=')
new_file('tests/unit/test_wb_visible.py', 'IiIiT2ZmbGluZSBET00gY29udHJhY3QgdGVzdHM7IG5vIHJlYWwgdXNlciBkYXRhIGVtYmVkZGVkLiIiIgpmcm9tIHVuaXR0ZXN0Lm1vY2sgaW1wb3J0IEFzeW5jTW9jaywgTW9jawoKaW1wb3J0IHB5dGVzdAoKZnJvbSByZXZpZXdsZW5zLmRvbWFpbi5lbnVtcyBpbXBvcnQgTWFya2V0cGxhY2UKZnJvbSByZXZpZXdsZW5zLm1hcmtldHBsYWNlcy5saXZlLmNvbnRyYWN0cyBpbXBvcnQgQWNjZXNzRGVuaWVkLCBDb250cmFjdEVycm9yCmZyb20gcmV2aWV3bGVucy5tYXJrZXRwbGFjZXMubGl2ZS50cmFuc3BvcnQgaW1wb3J0IERFTklFRCwgTGl2ZUNvbmZpZywgVHJhbnNwb3J0CmZyb20gcmV2aWV3bGVucy5tYXJrZXRwbGFjZXMubGl2ZS53Yl92aXNpYmxlIGltcG9ydCBwYXJzZV92aXNpYmxlX2h0bWwsIHdiX3BhZ2Vfc2t1CgoKZGVmIHRlc3RfdmlzaWJsZV9jYXJkc19rZWVwX3VuYXR0cmlidXRlZF9hbmRfZXhjbHVkZV9zZWxsZXIoKToKICAgIGh0bWwgPSAnJyc8dWwgZGF0YS10ZXN0aWQ9ImZlZWRiYWNrcy1jb21tZW50cy1saXN0Ij48bGkgZGF0YS10ZXN0aWQ9ImZlZWRiYWNrcy1saXN0LWl0ZW0iPgogICAgICA8bWV0YSBpdGVtcHJvcD0iYXV0aG9yIiBjb250ZW50PSJURVNUX1BFUlNPTiI+PG1ldGEgaXRlbXByb3A9Iml0ZW1SZXZpZXdlZCIgY29udGVudD0iIj4KICAgICAgPHNwYW4gY2xhc3M9InN0YXJzLWxpbmUgc3RhcjUiPjwvc3Bhbj48c3BhbiBjbGFzcz0ic3RhcnMtbGluZSBzdGFyNSI+PC9zcGFuPgogICAgICA8c3BhbiBjbGFzcz0iaXRlbURhdGVXcmFwcGVyLS1hYmMiPtCh0LXQs9C+0LTQvdGPLCAxMDowMDwvc3Bhbj4KICAgICAgPHAgaXRlbXByb3A9InJldmlld0JvZHkiPkJ1eWVyIHRleHQ8c3BhbiBkYXRhLWZlZWRiYWNrLXRleHQtdHJhaWxpbmc9InRydWUiPtCV0YnRkTwvc3Bhbj48L3A+CiAgICAgIDxwIGNsYXNzPSJzZWxsZXJSZXBseVRleHQtLWFiYyI+U2VsbGVyIHRleHQ8L3A+CiAgICAgIDxkaXYgY2xhc3M9ImNvbnRlbnQtLXgiPjxkaXYgY2xhc3M9ImNvbnRhaW5lci0teCI+PHNwYW4gY2xhc3M9InRpdGxlLS14Ij7Qn9C70Y7RgdGLINGC0L7QstCw0YDQsDwvc3Bhbj48dWw+PGxpPtC60LDRh9C10YHRgtCy0L48L2xpPjwvdWw+PC9kaXY+PC9kaXY+CiAgICAgIDwvbGk+PC91bD4nJycKICAgIHJlc3VsdCA9IHBhcnNlX3Zpc2libGVfaHRtbChodG1sLCBwYWdlX3NrdT00MikKICAgIGFzc2VydCByZXN1bHRbImNvdW50Il0gPT0gMQogICAgYXNzZXJ0IHJlc3VsdFsicmF0aW5nX2NvdW50cyJdWyI1Il0gPT0gMQogICAgYXNzZXJ0IHJlc3VsdFsicmV2aWV3cyJdWzBdWyJ0ZXh0Il0gPT0gIkJ1eWVyIHRleHQiCiAgICBhc3NlcnQgcmVzdWx0WyJyZXZpZXdzIl1bMF1bInJldmlld19za3UiXSBpcyBOb25lCiAgICBhc3NlcnQgcmVzdWx0WyJyZXZpZXdzIl1bMF1bInJldmlld19pZCJdIGlzIE5vbmUKICAgIGFzc2VydCByZXN1bHRbInJldmlld3MiXVswXVsidGFncyJdWzBdWyJ2YWx1ZXMiXSA9PSBbItC60LDRh9C10YHRgtCy0L4iXQogICAgYXNzZXJ0IHJlc3VsdFsiZWxpZ2libGVfZm9yX3NrdV9zY29yZSJdIGlzIEZhbHNlCiAgICBhc3NlcnQgIlRFU1RfUEVSU09OIiBub3QgaW4gc3RyKHJlc3VsdCkKICAgIGFzc2VydCAiU2VsbGVyIHRleHQiIG5vdCBpbiBzdHIocmVzdWx0KQoKCmRlZiB0ZXN0X2NvbmZsaWN0aW5nX3JhdGluZ19pc19ub3RfZ3Vlc3NlZCgpOgogICAgcmVzdWx0ID0gcGFyc2VfdmlzaWJsZV9odG1sKCc8bGkgZGF0YS10ZXN0aWQ9ImZlZWRiYWNrcy1saXN0LWl0ZW0iPjxzcGFuIGNsYXNzPSJzdGFycy1saW5lIHN0YXIxIj48L3NwYW4+PHNwYW4gY2xhc3M9InN0YXJzLWxpbmUgc3RhcjUiPjwvc3Bhbj48L2xpPicpCiAgICBhc3NlcnQgcmVzdWx0WyJ1bnJhdGVkX2NvdW50Il0gPT0gMQogICAgYXNzZXJ0IHJlc3VsdFsidGV4dF9jb3VudCJdID09IDAKCgpkZWYgdGVzdF9wYWdlX2lkZW50aXR5KCk6CiAgICBhc3NlcnQgd2JfcGFnZV9za3UoImh0dHBzOi8vd3d3LndpbGRiZXJyaWVzLnJ1L2NhdGFsb2cvNDIvZmVlZGJhY2tzP2ltdElkPTQzIikgPT0gNDIKICAgIGFzc2VydCB3Yl9wYWdlX3NrdSgiaHR0cHM6Ly9ldmlsLmV4YW1wbGUvY2F0YWxvZy80Mi9mZWVkYmFja3MiKSBpcyBOb25lCiAgICBhc3NlcnQgd2JfcGFnZV9za3UoImh0dHBzOi8vd3d3LndpbGRiZXJyaWVzLnJ1L2NhdGFsb2cvNDIvZGV0YWlsLmFzcHgiKSBpcyBOb25lCgoKIyBCcm93c2VyIG1vY2s6IG9ubHkgYSBzdWNjZXNzZnVsIG1haW4gZG9jdW1lbnQgbWF5IHJlYWNoIHRoZSBmYWxsYmFjay4KCgpAcHl0ZXN0Lm1hcmsuYXN5bmNpbwpAcHl0ZXN0Lm1hcmsucGFyYW1ldHJpemUoInN0YXR1cyIsIFsyMDAsIDQwM10pCmFzeW5jIGRlZiB0ZXN0X3Zpc2libGVfZmFsbGJhY2tfb25seV9hZnRlcl9zdWNjZXNzKGNvbmZpZ19yb290LCBtb25rZXlwYXRjaCwgc3RhdHVzKToKICAgIGZyb20gcGxheXdyaWdodCBpbXBvcnQgYXN5bmNfYXBpCgogICAgY2ZnID0gTGl2ZUNvbmZpZy5sb2FkKGNvbmZpZ19yb290KS5tb2RlbF9jb3B5KHVwZGF0ZT17ImJyb3dzZXJfb2JzZXJ2ZV9zZWNvbmRzIjogMH0pCiAgICB0ID0gVHJhbnNwb3J0KGNmZywgTWFya2V0cGxhY2UuV0IsIGxhbWJkYSBfOiBOb25lLCByb290PWNvbmZpZ19yb290KQogICAgdXJsID0gImh0dHBzOi8vd3d3LndpbGRiZXJyaWVzLnJ1L2NhdGFsb2cvNDIvZmVlZGJhY2tzP2ltdElkPTQzIgogICAgcGFnZSA9IE1vY2sodXJsPXVybCkKICAgIHBhZ2UuaXNfY2xvc2VkLnJldHVybl92YWx1ZSA9IEZhbHNlCiAgICBldmVudHMgPSB7fQogICAgcGFnZS5vbi5zaWRlX2VmZmVjdCA9IGxhbWJkYSBuYW1lLCBjYWxsYmFjazogZXZlbnRzLnVwZGF0ZSh7bmFtZTogY2FsbGJhY2t9KQogICAgZG9jID0gTW9jayhzdGF0dXM9c3RhdHVzLCB1cmw9dXJsLCBmcmFtZT1wYWdlLm1haW5fZnJhbWUsIHJlcXVlc3Q9TW9jayhyZXNvdXJjZV90eXBlPSJkb2N1bWVudCIpLAogICAgICAgICAgICAgICBoZWFkZXJzPXsiY29udGVudC10eXBlIjogInRleHQvaHRtbCJ9KQoKICAgIGFzeW5jIGRlZiBnb3RvKCphcmdzLCAqKmt3YXJncyk6CiAgICAgICAgZXZlbnRzWyJyZXNwb25zZSJdKGRvYykKICAgICAgICByZXR1cm4gZG9jCgogICAgcGFnZS5nb3RvID0gQXN5bmNNb2NrKHNpZGVfZWZmZWN0PWdvdG8pCiAgICBjb250ZXh0ID0gTW9jayhuZXdfcGFnZT1Bc3luY01vY2socmV0dXJuX3ZhbHVlPXBhZ2UpKQogICAgYnJvd3NlciA9IE1vY2sobmV3X2NvbnRleHQ9QXN5bmNNb2NrKHJldHVybl92YWx1ZT1jb250ZXh0KSwgY2xvc2U9QXN5bmNNb2NrKCkpCiAgICBtYW5hZ2VyID0gQXN5bmNNb2NrKCkKICAgIG1hbmFnZXIuX19hZW50ZXJfXy5yZXR1cm5fdmFsdWUgPSBNb2NrKGNocm9taXVtPU1vY2sobGF1bmNoPUFzeW5jTW9jayhyZXR1cm5fdmFsdWU9YnJvd3NlcikpKQogICAgbW9ua2V5cGF0Y2guc2V0YXR0cihhc3luY19hcGksICJhc3luY19wbGF5d3JpZ2h0IiwgbGFtYmRhOiBtYW5hZ2VyKQogICAgZmFsbGJhY2sgPSBBc3luY01vY2socmV0dXJuX3ZhbHVlPSJWaXNpYmxlIHNuYXBzaG90IHNhdmVkOyBTS1UgdW5jb25maXJtZWQiKQogICAgdHJ5OgogICAgICAgIGlmIHN0YXR1cyA9PSAyMDA6CiAgICAgICAgICAgIHdpdGggcHl0ZXN0LnJhaXNlcyhDb250cmFjdEVycm9yLCBtYXRjaD0iVmlzaWJsZSBzbmFwc2hvdCBzYXZlZCIpOgogICAgICAgICAgICAgICAgYXdhaXQgdC5icm93c2VyKHVybCwgbGFtYmRhIF86IEZhbHNlLCBkb21fZmFsbGJhY2s9ZmFsbGJhY2spCiAgICAgICAgICAgIGZhbGxiYWNrLmFzc2VydF9hd2FpdGVkX29uY2Vfd2l0aChwYWdlKQogICAgICAgIGVsc2U6CiAgICAgICAgICAgIHdpdGggcHl0ZXN0LnJhaXNlcyhBY2Nlc3NEZW5pZWQpOgogICAgICAgICAgICAgICAgYXdhaXQgdC5icm93c2VyKHVybCwgbGFtYmRhIF86IEZhbHNlLCBkb21fZmFsbGJhY2s9ZmFsbGJhY2spCiAgICAgICAgICAgIGZhbGxiYWNrLmFzc2VydF9ub3RfYXdhaXRlZCgpCiAgICAgICAgcGFnZS5nb3RvLmFzc2VydF9hd2FpdGVkX29uY2UoKQogICAgICAgIGJyb3dzZXIuY2xvc2UuYXNzZXJ0X2F3YWl0ZWRfb25jZSgpCiAgICBmaW5hbGx5OgogICAgICAgIERFTklFRC5wb3AoTWFya2V0cGxhY2UuV0IsIE5vbmUpCiAgICAgICAgYXdhaXQgdC5jbG9zZSgpCgojIFJldmlld0xlbnMgMTAuNjogdmlzaWJsZSBXQiByZXZpZXcgb2JzZXJ2YXRpb25zCg==')

for rel in changes:
    print('WILL UPDATE' if (ROOT / rel).exists() else 'WILL CREATE', rel)
if PREVIEW or not changes:
    print('PREVIEW OK' if PREVIEW else 'ALREADY INSTALLED')
    sys.exit(0)
backup = ROOT / 'var/backups' / ('stage10_6-' + uuid4().hex)
for rel in changes:
    path = ROOT / rel
    if path.exists():
        dest = backup / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
print('BACKUP', backup)
written = []
try:
    for rel, content in changes.items():
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + '.stage10_6.tmp')
        tmp.write_text(content, encoding='utf-8', newline='\n')
        os.replace(tmp, p)
        written.append(rel)
        print('WRITTEN', rel)
except OSError:
    for rel in reversed(written):
        dest = ROOT / rel
        old = backup / rel
        if old.exists():
            shutil.copy2(old, dest)
        else:
            dest.unlink(missing_ok=True)
    raise
print(f'STAGE 10.6 FILES READY ({len(written)} written)')

'@
$temp = Join-Path ([System.IO.Path]::GetTempPath()) ('reviewlens-stage106-' + [guid]::NewGuid().ToString('N') + '.py')
try {
    [System.IO.File]::WriteAllText($temp, $installer, [System.Text.UTF8Encoding]::new($false))
    & $python $temp $Root $previewFlag
    if ($LASTEXITCODE -ne 0) { throw 'Installer stopped; check output.' }
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
}
if ($Preview -or $SkipChecks) { return }
Push-Location -LiteralPath $Root
try {
    & $python -m ruff check src/reviewlens/marketplaces/live/transport.py src/reviewlens/marketplaces/live/source.py src/reviewlens/marketplaces/live/wb_visible.py tests/unit/test_wb_visible.py --select I001,RUF100 --fix
    if ($LASTEXITCODE -ne 0) { throw 'Import check failed; files preserved.' }
    & $python -m ruff check src tests migrations
    if ($LASTEXITCODE -ne 0) { throw 'Ruff check failed; files preserved.' }
    & $python -m pytest tests/unit -q
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed; files preserved.' }
} finally { Pop-Location }
