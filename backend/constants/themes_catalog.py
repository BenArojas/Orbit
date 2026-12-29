"""Curated liquid market themes catalog and default scoring thresholds."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CuratedThemeDef:
    id: str
    name: str
    benchmark_symbol: str
    category: str
    constituents: tuple[str, ...]


DEFAULT_ENTRY_MAX_ATR: float = 2.0
DEFAULT_ENTRY_MIN_ATR: float = -0.5
DEFAULT_TRIM_MIN_ATR: float = 5.0
DEFAULT_BREADTH_FLOOR_PCT: float = 45.0
DEFAULT_MIN_PRICE_USD: float = 10.0
DEFAULT_MIN_AVG_DOLLAR_VOL: float = 20_000_000.0
TOP_LEADER_RANK_CUTOFF: int = 5
BENCHMARK_SYMBOL: str = "SPY"

# 32 liquid thematic/industry ETFs covering core US equity leadership groups.
CURATED_THEMES: tuple[CuratedThemeDef, ...] = (
    CuratedThemeDef(
        id="cybersecurity",
        name="Cybersecurity",
        benchmark_symbol="CIBR",
        category="Technology",
        constituents=("CRWD", "PANW", "FTNT", "ZS", "NET", "CYBR", "OKTA", "S", "CHKP", "GEN", "TENB", "VRNS"),
    ),
    CuratedThemeDef(
        id="biotech",
        name="Biotech",
        benchmark_symbol="IBB",
        category="Healthcare",
        constituents=("INSM", "ARGX", "PCVX", "VRTX", "REGN", "ALNY", "EXEL", "BBIO", "NTRA", "SMMT", "HALO", "SRPT"),
    ),
    CuratedThemeDef(
        id="nuclear_power",
        name="Nuclear & Power",
        benchmark_symbol="URA",
        category="Energy & Grid",
        constituents=("CEG", "VST", "GEV", "CCJ", "TLN", "NRG", "SMR", "OKLO", "BWXT", "LEU", "NXE", "UEC"),
    ),
    CuratedThemeDef(
        id="semiconductors",
        name="Semiconductors",
        benchmark_symbol="SMH",
        category="Technology",
        constituents=("NVDA", "AVGO", "TSM", "AMD", "MRVL", "MU", "KLAC", "LRCX", "AMAT", "ASML", "ARM", "MPWR"),
    ),
    CuratedThemeDef(
        id="software_cloud",
        name="Software & Cloud",
        benchmark_symbol="IGV",
        category="Technology",
        constituents=("PLTR", "APP", "NOW", "MSFT", "ORCL", "CRM", "SNOW", "DDOG", "HUBS", "MDB", "TEAM", "INTU"),
    ),
    CuratedThemeDef(
        id="aerospace_defense",
        name="Aerospace & Defense",
        benchmark_symbol="ITA",
        category="Industrials",
        constituents=("HWM", "GE", "RTX", "RKLB", "AXON", "TDG", "LMT", "NOC", "GD", "HEI", "CW", "KTOS"),
    ),
    CuratedThemeDef(
        id="gold_miners",
        name="Gold Miners",
        benchmark_symbol="GDX",
        category="Materials",
        constituents=("AEM", "NEM", "WPM", "FNV", "GOLD", "KGC", "AU", "GFI", "RGLD", "PAAS", "AGI", "HL"),
    ),
    CuratedThemeDef(
        id="homebuilders",
        name="Homebuilders",
        benchmark_symbol="XHB",
        category="Consumer",
        constituents=("DHI", "LEN", "PHM", "TOL", "NVR", "BLD", "BLDR", "HD", "LOW", "WSM", "TREX", "MAS"),
    ),
    CuratedThemeDef(
        id="regional_banks",
        name="Regional Banks",
        benchmark_symbol="KRE",
        category="Financials",
        constituents=("CFG", "RF", "HBAN", "KEY", "FITB", "MTB", "WAL", "EWBC", "ZION", "CMA", "FHN", "SNV"),
    ),
    CuratedThemeDef(
        id="capital_markets",
        name="Capital Markets",
        benchmark_symbol="KCE",
        category="Financials",
        constituents=("GS", "MS", "BLK", "KKR", "APO", "BX", "ARES", "SCHW", "IBKR", "HOOD", "CME", "ICE"),
    ),
    CuratedThemeDef(
        id="fintech_payments",
        name="FinTech & Payments",
        benchmark_symbol="FINX",
        category="Financials",
        constituents=("V", "MA", "SOFI", "AFRM", "TOST", "SQ", "PYPL", "COIN", "NU", "FISV", "GPN", "BILL"),
    ),
    CuratedThemeDef(
        id="medical_devices",
        name="Medical Devices",
        benchmark_symbol="IHI",
        category="Healthcare",
        constituents=("ISRG", "BSX", "SYK", "ABT", "MDT", "EW", "IDXX", "DXCM", "PODD", "RMD", "PEN", "GEHC"),
    ),
    CuratedThemeDef(
        id="pharma_glp1",
        name="Large-Cap Pharma",
        benchmark_symbol="PPH",
        category="Healthcare",
        constituents=("LLY", "NVO", "ABBV", "JNJ", "MRK", "AZN", "BMY", "GILD", "AMGN", "ZTS", "VTRS", "TEVA"),
    ),
    CuratedThemeDef(
        id="oil_gas_ep",
        name="Oil & Gas E&P",
        benchmark_symbol="XOP",
        category="Energy",
        constituents=("XOM", "CVX", "EOG", "FANG", "COP", "DVN", "OXY", "TRGP", "EQT", "CTRA", "EXE", "PR"),
    ),
    CuratedThemeDef(
        id="oil_services",
        name="Energy Services",
        benchmark_symbol="OIH",
        category="Energy",
        constituents=("SLB", "BKR", "HAL", "FTI", "WFRD", "CHX", "NOV", "VAL", "TDW", "NE", "LBRT", "PTEN"),
    ),
    CuratedThemeDef(
        id="metals_mining",
        name="Metals & Copper",
        benchmark_symbol="XME",
        category="Materials",
        constituents=("FCX", "SCCO", "STLD", "NUE", "AA", "CLF", "CRS", "ATI", "CMC", "MP", "TECK", "RS"),
    ),
    CuratedThemeDef(
        id="solar_clean_energy",
        name="Solar & Clean Energy",
        benchmark_symbol="TAN",
        category="Energy & Grid",
        constituents=("FSLR", "NXT", "ENPH", "SEDG", "RUN", "ARRY", "SHLS", "CSIQ", "JKS", "HASI"),
    ),
    CuratedThemeDef(
        id="ai_networking",
        name="Data Center & Networking",
        benchmark_symbol="DTCR",
        category="Technology",
        constituents=("ANET", "VRT", "COHR", "LITE", "CIEN", "CSCO", "SMCI", "DELL", "HPE", "CLS", "FN", "CRDO"),
    ),
    CuratedThemeDef(
        id="internet_digital",
        name="Internet & Platforms",
        benchmark_symbol="FDN",
        category="Technology",
        constituents=("META", "AMZN", "NFLX", "GOOGL", "SPOT", "SHOP", "UBER", "RDDT", "TTD", "DUOL", "DASH", "PINS"),
    ),
    CuratedThemeDef(
        id="robotics_automation",
        name="Robotics & Industrial Tech",
        benchmark_symbol="BOTZ",
        category="Industrials",
        constituents=("SYM", "ROK", "EMR", "ETN", "PH", "AME", "CGNX", "TER", "ZBRA", "NVDA", "ISRG", "ABB"),
    ),
    CuratedThemeDef(
        id="industrials_infra",
        name="Infrastructure & Machinery",
        benchmark_symbol="PAVE",
        category="Industrials",
        constituents=("URI", "PWR", "EME", "FIX", "CAT", "DE", "VMC", "MLM", "FAST", "TT", "CARR", "CSL"),
    ),
    CuratedThemeDef(
        id="transportation",
        name="Transportation & Logistics",
        benchmark_symbol="IYT",
        category="Industrials",
        constituents=("UNP", "CSX", "NSC", "ODFL", "SAIA", "XPO", "FDX", "UPS", "DAL", "UAL", "EXPD", "JBHT"),
    ),
    CuratedThemeDef(
        id="travel_leisure",
        name="Travel & Hospitality",
        benchmark_symbol="PEJ",
        category="Consumer",
        constituents=("RCL", "CCL", "BKNG", "EXPE", "ABNB", "HLT", "MAR", "LVS", "WYNN", "DAL", "UAL", "NCLH"),
    ),
    CuratedThemeDef(
        id="retail_consumer",
        name="Retail & Brands",
        benchmark_symbol="XRT",
        category="Consumer",
        constituents=("WMT", "COST", "DECK", "ONON", "ANF", "GAP", "TJX", "ROST", "ULTA", "LULU", "BOOT", "BURL"),
    ),
    CuratedThemeDef(
        id="utilities_power",
        name="Regulated Utilities",
        benchmark_symbol="XLU",
        category="Utilities",
        constituents=("NEE", "SO", "DUK", "AEP", "SRE", "D", "EXC", "PEG", "XEL", "PCG", "ED", "WEC"),
    ),
    CuratedThemeDef(
        id="insurance",
        name="Insurance",
        benchmark_symbol="KIE",
        category="Financials",
        constituents=("PGR", "CB", "TRV", "ALL", "HIG", "WRB", "AIG", "MET", "PRU", "AFL", "ACGL", "AJG"),
    ),
    CuratedThemeDef(
        id="consumer_staples",
        name="Consumer Staples",
        benchmark_symbol="XLP",
        category="Defensive",
        constituents=("PG", "KO", "PEP", "PM", "MO", "CL", "MDLZ", "KMB", "SYY", "KR", "GIS", "MNST"),
    ),
    CuratedThemeDef(
        id="reits_real_estate",
        name="Real Estate & Data REITs",
        benchmark_symbol="VNQ",
        category="Real Estate",
        constituents=("EQIX", "DLR", "PLD", "AMT", "WELL", "SPG", "O", "PSA", "IRM", "CBRE", "SBAC", "EXR"),
    ),
    CuratedThemeDef(
        id="crypto_digital",
        name="Crypto & Digital Assets",
        benchmark_symbol="BITQ",
        category="Financials",
        constituents=("COIN", "MSTR", "MARA", "CLSK", "IREN", "RIOT", "CORZ", "HOOD", "WULF", "CIFR"),
    ),
    CuratedThemeDef(
        id="china_internet",
        name="China Internet",
        benchmark_symbol="KWEB",
        category="International",
        constituents=("BABA", "PDD", "JD", "BIDU", "TCOM", "NTES", "FUTU", "BILI", "BEKE", "LI"),
    ),
    CuratedThemeDef(
        id="emerging_markets",
        name="Emerging Markets",
        benchmark_symbol="EEM",
        category="International",
        constituents=("TSM", "MELI", "NU", "SE", "GRAB", "VALE", "PBR", "INFY", "HDB", "IBN"),
    ),
    CuratedThemeDef(
        id="small_cap_growth",
        name="Small-Cap Growth",
        benchmark_symbol="IWO",
        category="Broad Style",
        constituents=("FTAI", "MOD", "EAT", "IESC", "TMDX", "CAVA", "SFM", "DUOL", "ASTS", "IONQ", "APP", "HIMS"),
    ),
)

CURATED_THEMES_BY_ID: dict[str, CuratedThemeDef] = {t.id: t for t in CURATED_THEMES}
