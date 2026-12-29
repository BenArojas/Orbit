"""Pure emerging-cluster detection from unmapped RS leaders."""
from __future__ import annotations

import re
from typing import Any


def detect_emerging_clusters(
    rs_records: list[dict[str, Any]],
    mapped_top_symbols: set[str],
    *,
    min_percentile: int = 85,
    min_cluster_size: int = 3,
    max_clusters: int = 4,
) -> list[dict[str, Any]]:
    """Group high-RS stocks not in active top themes by sector/industry tag."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for rec in rs_records:
        sym = str(rec.get("symbol") or "").strip().upper()
        pct = rec.get("published_percentile")
        group = str(rec.get("industry") or rec.get("sector") or "").strip()
        if not sym or sym in mapped_top_symbols or not group:
            continue
        if not isinstance(pct, (int, float)) or pct < min_percentile:
            continue
        buckets.setdefault(group, []).append({"symbol": sym, "pct": float(pct)})

    clusters: list[dict[str, Any]] = []
    for label, members in buckets.items():
        if len(members) < min_cluster_size:
            continue
        members.sort(key=lambda m: m["pct"], reverse=True)
        avg_pct = sum(m["pct"] for m in members) / len(members)
        slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "cluster"
        clusters.append({
            "id": f"cluster_{slug}",
            "label": label,
            "symbols": [m["symbol"] for m in members[:8]],
            "avg_rs_percentile": round(avg_pct, 1),
            "stock_count": len(members),
        })

    clusters.sort(key=lambda c: (c["stock_count"], c["avg_rs_percentile"]), reverse=True)
    return clusters[:max_clusters]
