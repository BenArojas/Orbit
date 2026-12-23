"""Pure sector ETF classification for IBKR Bloomberg taxonomy and RS catalogs."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

SECTOR_MAPPING_VERSION = 3

SectorMappingStatus = Literal["mapped", "etf", "unknown"]
SectorMappingSource = Literal["ibkr", "rs_catalog", "etf"]


@dataclass(frozen=True)
class SectorClassification:
    sector_etf: str | None
    status: SectorMappingStatus
    source: SectorMappingSource | None


_ETF_STOCK_TYPES: frozenset[str] = frozenset({
    "etf",
    "etp",
    "fund",
    "closed end fund",
    "mutual fund",
    "unit investment trust",
    "uit",
})

_FUND_PATTERNS: tuple[str, ...] = (
    r"\b(etf|etps?|etfs)\b",
    r"\b(equity|commodity|debt|fixed income|bond|index|closed end|exchange traded|alternative|allocation|money market)\s+funds?\b",
)

_ETF_NAME_PATTERNS: tuple[str, ...] = (
    r"\b(etf|etp|spdr|proshares|direxion|ishares|invesco|vaneck|graniteshares|defiance|select sector)\b",
)

# Ordered specifically so narrow IBKR categories override broad Bloomberg industries
# (e.g., REITs sit under Financial; Biotech/Pharma/Healthcare sit under Consumer, Non-cyclical;
# Gas utilities sit under Utilities; Semiconductors sit under Technology).
_SECTOR_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("semiconductor", "semiconductors"), "SMH"),
    (("real estate", "reit", "reits"), "XLRE"),
    (
        (
            "health",
            "healthcare",
            "pharma",
            "pharmaceutical",
            "pharmaceuticals",
            "biotech",
            "biotechnology",
            "medical",
            "hospital",
            "diagnostics",
            "life sciences",
        ),
        "XLV",
    ),
    (
        (
            "technology",
            "information technology",
            "software",
            "computer",
            "computers",
            "it services",
            "electronic components",
            "data processing",
            "cybersecurity",
            "office business equip",
            "tech",
        ),
        "XLK",
    ),
    (
        (
            "utilities",
            "utility",
            "electric utilities",
            "water utilities",
            "gas utilities",
            "gas distribution",
            "power generation",
        ),
        "XLU",
    ),
    (
        (
            "communication",
            "communications",
            "telecom",
            "telecommunications",
            "media",
            "entertainment",
            "broadcasting",
            "publishing",
            "advertising",
            "internet",
        ),
        "XLC",
    ),
    (
        (
            "financial",
            "financials",
            "finance",
            "bank",
            "banks",
            "banking",
            "insurance",
            "capital markets",
            "brokerage",
            "diversified finan",
            "savings loans",
            "private equity",
            "investment companies",
        ),
        "XLF",
    ),
    (
        (
            "energy",
            "oil",
            "gas",
            "petroleum",
            "pipelines",
            "coal",
            "refining",
            "drilling",
            "solar",
        ),
        "XLE",
    ),
    (
        (
            "consumer cyclical",
            "consumer discretionary",
            "retail",
            "auto",
            "automotive",
            "apparel",
            "lodging",
            "leisure",
            "restaurants",
            "home builders",
            "home furnishings",
            "gaming",
            "toys",
            "distribution wholesale",
            "airlines",
            "housewares",
        ),
        "XLY",
    ),
    (
        (
            "consumer defensive",
            "consumer staples",
            "consumer non cyclical",
            "food",
            "beverage",
            "beverages",
            "household products",
            "cosmetics",
            "personal care",
            "tobacco",
            "agriculture",
            "grocery",
            "supermarkets",
        ),
        "XLP",
    ),
    (
        (
            "industrial",
            "industrials",
            "aerospace",
            "defense",
            "machinery",
            "engineering",
            "construction",
            "transportation",
            "trucking",
            "railroads",
            "shipping",
            "building materials",
            "electrical compo",
            "packaging",
            "environmental control",
            "hand machine tools",
            "metal fabricate",
            "commercial services",
            "diversified manufac",
            "miscellaneous manufac",
        ),
        "XLI",
    ),
    (
        (
            "basic material",
            "basic materials",
            "materials",
            "chemicals",
            "mining",
            "metals",
            "iron",
            "steel",
            "gold",
            "silver",
            "copper",
            "forest products",
            "paper",
        ),
        "XLB",
    ),
)

_COMPILED_FUND = tuple(re.compile(pattern) for pattern in _FUND_PATTERNS)
_COMPILED_ETF_NAME = tuple(re.compile(pattern) for pattern in _ETF_NAME_PATTERNS)
_COMPILED_RULES: tuple[tuple[tuple[re.Pattern[str], ...], str], ...] = tuple(
    (tuple(re.compile(r"\b" + re.escape(word) + r"\b") for word in words), etf)
    for words, etf in _SECTOR_RULES
)


def normalize_sector_text(*parts: str | None) -> str:
    joined = " ".join(part for part in parts if part)
    cleaned = re.sub(r"[,/&\-_]+", " ", joined.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_fund_taxonomy(
    industry: str | None,
    category: str | None,
    subcategory: str | None,
    *,
    stock_type: str | None = None,
    long_name: str | None = None,
) -> bool:
    if normalize_sector_text(stock_type) in _ETF_STOCK_TYPES:
        return True
    norm_industry = normalize_sector_text(industry)
    if norm_industry in {"fund", "funds"}:
        return True
    combined = normalize_sector_text(industry, category, subcategory)
    if any(pattern.search(combined) for pattern in _COMPILED_FUND):
        return True
    if not combined and long_name:
        norm_name = normalize_sector_text(long_name)
        return any(pattern.search(norm_name) for pattern in _COMPILED_ETF_NAME)
    return False


def match_sector_etf(text: str) -> str | None:
    normalized = normalize_sector_text(text)
    if not normalized:
        return None
    for patterns, etf in _COMPILED_RULES:
        if any(pattern.search(normalized) for pattern in patterns):
            return etf
    return None


def classify_contract_sector(
    industry: str | None,
    category: str | None,
    subcategory: str | None,
    *,
    stock_type: str | None = None,
    long_name: str | None = None,
    fallback_sector: str | None = None,
) -> SectorClassification:
    if _is_fund_taxonomy(industry, category, subcategory, stock_type=stock_type, long_name=long_name):
        return SectorClassification(sector_etf=None, status="etf", source="etf")

    # Match industry + category first so narrow subcategory phrases (e.g. "Machinery-Electric Util")
    # never override an explicit Industrial/Financial/etc. industry & category.
    primary_etf = match_sector_etf(f"{industry or ''} {category or ''}")
    if primary_etf:
        return SectorClassification(sector_etf=primary_etf, status="mapped", source="ibkr")

    sub_etf = match_sector_etf(subcategory or "")
    if sub_etf:
        return SectorClassification(sector_etf=sub_etf, status="mapped", source="ibkr")

    if fallback_sector:
        catalog_etf = match_sector_etf(fallback_sector)
        if catalog_etf:
            return SectorClassification(sector_etf=catalog_etf, status="mapped", source="rs_catalog")

    return SectorClassification(sector_etf=None, status="unknown", source=None)


def refresh_cached_sector_fields(metadata: dict) -> tuple[dict, bool]:
    """Re-derive sector fields when cached metadata predates SECTOR_MAPPING_VERSION."""
    if metadata.get("sector_mapping_version", 1) >= SECTOR_MAPPING_VERSION:
        return metadata, False
    if metadata.get("sector_etf_source") == "override":
        updated = dict(metadata)
        updated["sector_mapping_version"] = SECTOR_MAPPING_VERSION
        return updated, True

    result = classify_contract_sector(
        metadata.get("industry"),
        metadata.get("category"),
        metadata.get("subcategory"),
        stock_type=metadata.get("stock_type"),
        long_name=metadata.get("companyHeader"),
    )
    updated = dict(metadata)
    updated["sector_etf"] = result.sector_etf
    updated["sector_etf_source"] = result.source
    updated["sector_mapping_status"] = result.status
    updated["sector_mapping_version"] = SECTOR_MAPPING_VERSION
    return updated, True
