"""Unit tests for IBKR Bloomberg sector mapping, ETF classification, and cache upgrades."""
from __future__ import annotations

import pytest

from domain.sector_mapping import (
    SECTOR_MAPPING_VERSION,
    classify_contract_sector,
    refresh_cached_sector_fields,
)


@pytest.mark.parametrize(
    ("industry", "category", "subcategory", "expected_etf"),
    [
        ("Consumer, Cyclical", "Retail", "Retail-Apparel/Shoe", "XLY"),
        ("Consumer, Non-cyclical", "Food", "Food-Misc/Diversified", "XLP"),
        ("Consumer, Non-cyclical", "Biotechnology", "Medical-Biomedical/Gene", "XLV"),
        ("Consumer, Non-cyclical", "Pharmaceuticals", "Medical-Drugs", "XLV"),
        ("Consumer, Non-cyclical", "Healthcare-Products", "Medical Instruments", "XLV"),
        ("Financial", "REITS", "REITS-Warehouse/Industr", "XLRE"),
        ("Financial", "Diversified Finan Serv", "Finance-Invest Bnkr/Brkr", "XLF"),
        ("Utilities", "Gas", "Gas-Distribution", "XLU"),
        ("Utilities", "Electric", "Electric-Integrated", "XLU"),
        ("Energy", "Oil&Gas", "Oil Comp-Explor&Prodtn", "XLE"),
        ("Technology", "Semiconductors", "Semiconductor Components", "SMH"),
        ("Technology", "Software", "Applications Software", "XLK"),
        ("Communications", "Internet", "Web Portals/ISP", "XLC"),
        ("Industrial", "Aerospace/Defense", "Aerospace/Defense", "XLI"),
        ("Industrial", "Machinery-Constr&Mining", "Machinery-Electric Util", "XLI"),
        ("Basic Materials", "Chemicals", "Chemicals-Specialty", "XLB"),
    ],
)
def test_ibkr_bloomberg_strings_map_to_expected_sector_etf(industry, category, subcategory, expected_etf):
    result = classify_contract_sector(industry, category, subcategory)
    assert result.sector_etf == expected_etf
    assert result.status == "mapped"
    assert result.source == "ibkr"


@pytest.mark.parametrize(
    ("industry", "category", "subcategory"),
    [
        ("Funds", "Equity Fund", "Sector Fund-Technology"),
        ("Funds", "Commodity Fund", "Commodity Fund"),
        ("", "Closed-end Funds", "Equity Fund"),
    ],
)
def test_funds_and_etfs_classify_as_etf_instead_of_unclassified(industry, category, subcategory):
    result = classify_contract_sector(industry, category, subcategory)
    assert result.sector_etf is None
    assert result.status == "etf"
    assert result.source == "etf"


@pytest.mark.parametrize(
    ("stock_type", "long_name"),
    [
        ("ETF", "SS SPDR S&P 500 ETF TRUST-US"),
        ("ETF", "PROSHARES ULTRA SPACEX"),
        ("CLOSED-END FUND", "GABELLI EQUITY TRUST"),
        ("", "DIREXION DLY SPCX BUL 2X ETF"),
        ("", "SS TECHNOLOGY SELECT SECTOR"),
    ],
)
def test_ibkr_stock_type_and_long_name_classify_etfs_even_when_industry_is_blank(stock_type, long_name):
    result = classify_contract_sector("", "", "", stock_type=stock_type, long_name=long_name)
    assert result.sector_etf is None
    assert result.status == "etf"
    assert result.source == "etf"


def test_rs_catalog_fallback_labels_source_explicitly():
    result = classify_contract_sector("", "", "", fallback_sector="Financial Services")
    assert result.sector_etf == "XLF"
    assert result.status == "mapped"
    assert result.source == "rs_catalog"

    unknown = classify_contract_sector("", "", "", fallback_sector=None)
    assert unknown.sector_etf is None
    assert unknown.status == "unknown"
    assert unknown.source is None


def test_refresh_cached_sector_fields_upgrades_v1_rows_and_preserves_overrides():
    stale_cyclical = {
        "conid": 100,
        "symbol": "NKE",
        "industry": "Consumer, Cyclical",
        "category": "Apparel",
        "subcategory": "Footwear",
        "sector_etf": None,
        "sector_etf_source": None,
        "sector_mapping_status": "unknown",
    }
    upgraded, changed = refresh_cached_sector_fields(stale_cyclical)
    assert changed is True
    assert upgraded["sector_etf"] == "XLY"
    assert upgraded["sector_etf_source"] == "ibkr"
    assert upgraded["sector_mapping_status"] == "mapped"
    assert upgraded["sector_mapping_version"] == SECTOR_MAPPING_VERSION

    # Second pass is a no-op once at current version
    again, changed_again = refresh_cached_sector_fields(upgraded)
    assert changed_again is False
    assert again["sector_etf"] == "XLY"

    # Owner override is preserved
    overridden = {
        "conid": 200,
        "symbol": "IREN",
        "industry": "Financial",
        "sector_etf": "WGMI",
        "sector_etf_source": "override",
        "sector_mapping_status": "override",
    }
    kept, kept_changed = refresh_cached_sector_fields(overridden)
    assert kept_changed is True
    assert kept["sector_etf"] == "WGMI"
    assert kept["sector_etf_source"] == "override"
