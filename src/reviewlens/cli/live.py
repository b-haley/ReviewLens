"""Probe candidate contracts or run actual analysis; never substitutes fixtures."""
import argparse
import asyncio
import json
import os
from dataclasses import asdict
from pathlib import Path

from reviewlens.config.loader import load_settings
from reviewlens.domain.enums import Marketplace
from reviewlens.marketplaces.live.contracts import LiveError, parse_input
from reviewlens.marketplaces.live.source import Storefront
from reviewlens.marketplaces.live.transport import LiveConfig, Transport
from reviewlens.ui.service import AnalysisRequest, analyze_request


async def execute(args):
    root = args.root.resolve()
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(root / "var/browser"))
    market, sku, value = parse_input(Marketplace(args.market), args.value)
    settings = load_settings(root)
    if args.probe:
        cfg = LiveConfig.load(root)
        if args.source_mode is not None:
            cfg = cfg.model_copy(update={"source_mode": args.source_mode})
        from reviewlens.marketplaces.live.dom_pool import probe_dom, use_dom

        if use_dom(cfg, sku, args.value):
            await probe_dom(
                root,
                cfg,
                market,
                sku,
                args.value,
                args.reviews,
                settings,
            )
            return
        t = Transport(cfg, market, print, root=root)
        try:
            t.trace("probe_started", sku=sku)
            source = Storefront(t)
            products = await source.discover(sku, value, 1, 1)
            if not products:
                raise LiveError("Не найдено ни одной карточки")
            product = products[0]
            if sku is None:
                product = await source.detail(product.sku, product.path)
            page = await source.page(product, None)
            print(json.dumps({"marketplace": market.value, "sku": product.sku,
                              "imt_id": product.pool, "received": len(page.reviews),
                              "attributed": sum(r.sku == product.sku for r in page.reviews),
                              "transport": sorted(source.transports), "coverage_confirmed": False}, ensure_ascii=False))
            t.trace("probe_finished", sku=product.sku, count=len(page.reviews))
            print("LIVE CONTRACT PROBE OK (one review response; not full coverage)")
        except Exception as exc:
            t.trace("probe_stopped", error=type(exc).__name__)
            raise
        finally:
            await t.close()
        return
    request = AnalysisRequest(market, args.value, "://" in args.value,
                              1 if sku is not None else args.cards, args.reviews, live=True,
                              source_mode=args.source_mode)
    result = await analyze_request(root, request, print, settings=settings)
    print(json.dumps(asdict(result), ensure_ascii=False, indent=2, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=["wb", "ozon"], required=True)
    parser.add_argument("value", help="Product URL, article or query")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--cards", type=int, default=1)
    parser.add_argument("--reviews", type=int, default=200)
    parser.add_argument("--probe", action="store_true", help="Read one review response without database writes")
    parser.add_argument("--source-mode", choices=["auto", "http", "browser"], default=None,
                        help="Select transport before collection; server restrictions still apply")
    args = parser.parse_args()
    try:
        asyncio.run(execute(args))
    except LiveError as exc:
        print(f"LIVE ERROR: {exc}")
        return 1
    except Exception:
     raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# ReviewLens stage 10.1 patch applied

# ReviewLens stage 10.2 diagnostics applied

# ReviewLens stage 10.7
