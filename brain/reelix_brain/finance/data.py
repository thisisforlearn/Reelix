"""Market data access for the Reelix finance engine.

The market data lives in a read-only MetaTrader-style text tree::

    D:/data-stocks-read-only-not-delete-anything/
        US -TXT-FORMATE/data/daily/us/...        stocks & ETFs
        WORLD-TXT-FORMATE/data/daily/world/...    indices, bonds, currencies ...
        macroTXT-FORMATE/data/daily/macro/...    macro series

Every file is a CSV with the header
``<TICKER>,<PER>,<DATE>,<TIME>,<OPEN>,<HIGH>,<LOW>,<CLOSE>,<VOL>,<OPENINT>``
and rows such as ``AADR.US,D,20100721,000000,21.79,21.79,21.44,21.44,48366,0``.

The TICKER column is authoritative: file names only *look* like the ticker
(``aapl.us.txt`` holds ``AAPL.US``), so the symbol index is built by reading the
first data line of every file.  That index is cached in-process; the full tree
is never scanned twice per process.

Nothing here ever writes to the data tree.
"""

from __future__ import annotations

import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

DATA_ROOT = Path("D:/data-stocks-read-only-not-delete-anything")

#: Sub-trees of DATA_ROOT that hold the daily CSVs.
_TREE_DIRS = (
    Path("US -TXT-FORMATE/data/daily/us"),
    Path("WORLD-TXT-FORMATE/data/daily/world"),
    Path("macroTXT-FORMATE/data/daily/macro"),
)

_CSV_COLUMNS = ["TICKER", "PER", "DATE", "TIME", "OPEN", "HIGH", "LOW", "CLOSE", "VOL", "OPENINT"]

_SCHEMA = {
    "date": pl.Datetime,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "openint": pl.Float64,
}

#: Large, liquid US names used when a topic mentions no ticker.
_LIQUID_US = (
    "AAPL.US",
    "MSFT.US",
    "NVDA.US",
    "AMZN.US",
    "GOOGL.US",
    "META.US",
    "TSLA.US",
    "JPM.US",
    "SPY.US",
    "QQQ.US",
)

# Common English words that are also ticker symbols (A, ALL, NOW, ...): they
# must not turn an ordinary topic sentence into a stock pick.
_STOPWORDS = frozenset(
    """
    A ABOUT AFTER AGAIN ALL ALSO AND ANY ARE AS AT BE BEEN BEFORE BUT BY CAN
    COULD DID DO DOES DOWN EACH EVEN EVER EVERY FOR FROM GET GIVE GO GOOD GREAT
    HAD HAS HAVE HE HER HERE HIM HIS HOW IF IN INTO IS IT ITS JUST KNOW LIKE
    LONG LOOK MADE MAKE MANY MAY ME MORE MOST MUCH MUST MY NEW NEXT NO NOT NOW
    OF OFF ON ONE ONLY OR OTHER OUR OUT OVER OWN PART SAME SAY SEE SHE SHOULD
    SO SOME STILL SUCH TAKE THAN THAT THE THEIR THEM THEN THERE THESE THEY
    THING THINK THIS THOSE THREE THROUGH TIME TO TODAY TOO TWO UNDER UP US USE
    USED VERY WANT WAS WAY WE WELL WERE WHAT WHEN WHERE WHICH WHILE WHO WHY
    WILL WITH WITHOUT WOULD YEAR YEARS YOU YOUR
    """.split()
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9^][A-Za-z0-9.^_\-]*")

_LOCK = threading.Lock()
_INDEX_CACHE: dict[str, dict] = {}
_FILES_CACHE: dict[str, list[Path]] = {}
_FILENAME_CACHE: dict[str, dict[str, list[Path]]] = {}


def _empty_frame() -> pl.DataFrame:
    return pl.DataFrame(schema=_SCHEMA)


def _txt_files(root: Path) -> list[Path]:
    """All CSV files under *root*, deterministic order.

    When *root* is the real data root the three known trees are scanned; any
    other directory (a sub-tree, a test fixture) is scanned recursively.
    """
    key = str(root)
    with _LOCK:
        cached = _FILES_CACHE.get(key)
    if cached is not None:
        return list(cached)

    dirs = [root / rel for rel in _TREE_DIRS]
    existing = [d for d in dirs if d.is_dir()]
    files: list[Path] = []
    if existing:
        for d in existing:
            files.extend(d.rglob("*.txt"))
    elif root.is_dir():
        files.extend(root.rglob("*.txt"))
    result = sorted(p for p in files if p.is_file())

    with _LOCK:
        _FILES_CACHE[key] = result
    return list(result)


def _read_ticker(path: Path) -> str | None:
    """Read the authoritative TICKER from the first data row of *path*."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(1024)
    except OSError:
        return None
    for line in head.decode("latin-1").splitlines():
        line = line.strip()
        if not line or line.startswith("<"):
            continue
        ticker = line.split(",", 1)[0].strip()
        return ticker or None
    return None


def _scan(root: Path) -> dict:
    """Build (or fetch) the ticker -> path index for *root*."""
    key = str(root)
    with _LOCK:
        cached = _INDEX_CACHE.get(key)
    if cached is not None:
        return cached

    files = _txt_files(root)
    tickers: list[str | None] = []
    if files:
        workers = min(32, max(4, (os.cpu_count() or 4) * 4))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            tickers = list(pool.map(_read_ticker, files))
    else:
        tickers = []

    paths: dict[str, Path] = {}
    for ticker, path in zip(tickers, files):
        if ticker and ticker not in paths:
            paths[ticker] = path
    index = {"symbols": sorted(paths), "paths": paths}

    with _LOCK:
        _INDEX_CACHE.setdefault(key, index)
        return _INDEX_CACHE[key]


def _filename_index(root: Path) -> dict[str, list[Path]]:
    """File-name stem (upper case) -> paths.  Cheap: no file contents read."""
    key = str(root)
    with _LOCK:
        cached = _FILENAME_CACHE.get(key)
    if cached is not None:
        return cached
    index: dict[str, list[Path]] = {}
    for path in _txt_files(root):
        index.setdefault(path.stem.upper(), []).append(path)
    with _LOCK:
        _FILENAME_CACHE[key] = index
    return index


def _resolve(symbol: str, root: Path) -> Path | None:
    """Find the file for *symbol* using file names, validated against TICKER."""
    token = str(symbol).strip().upper()
    if not token:
        return None
    index = _filename_index(root)
    variants = [token]
    if "." not in token:
        variants.append(token + ".US")
    for variant in variants:
        for path in index.get(variant, ()):
            ticker = _read_ticker(path)
            if ticker and ticker.upper() in (token, variant):
                return path
    return None


def list_symbols(root: Path = DATA_ROOT) -> list[str]:
    """Every ticker id under *root*, sorted.  Cached in-process."""
    return list(_scan(Path(root))["symbols"])


def load_symbol(symbol: str, root: Path = DATA_ROOT) -> pl.DataFrame:
    """Load one symbol as a clean OHLCV frame.

    Returns columns ``date`` (Datetime), ``open``, ``high``, ``low``, ``close``,
    ``volume`` and ``openint`` (all Float64), sorted by date and deduplicated.
    An empty file yields an empty frame with the same schema.
    """
    root = Path(root)
    path = _resolve(symbol, root)
    if path is None:
        # File name did not match: fall back to the authoritative TICKER index.
        index = _scan(root)
        token = str(symbol).strip().upper()
        path = index["paths"].get(token)
        if path is None and "." not in token:
            path = index["paths"].get(token + ".US")
    if path is None:
        raise KeyError(f"unknown symbol {symbol!r} under {root}")
    return _load_frame(path)


def _load_frame(path: Path) -> pl.DataFrame:
    try:
        raw = pl.read_csv(
            path,
            has_header=True,
            new_columns=_CSV_COLUMNS,
            infer_schema_length=0,
            truncate_ragged_lines=True,
            ignore_errors=True,
            encoding="utf8-lossy",
        )
    except (pl.exceptions.PolarsError, OSError):
        return _empty_frame()

    if raw.height == 0:
        return _empty_frame()

    df = raw.select(
        pl.col("DATE")
        .cast(pl.Utf8)
        .str.strip_chars()
        .str.strptime(pl.Datetime, format="%Y%m%d", strict=False)
        .alias("date"),
        pl.col("OPEN").cast(pl.Float64, strict=False).alias("open"),
        pl.col("HIGH").cast(pl.Float64, strict=False).alias("high"),
        pl.col("LOW").cast(pl.Float64, strict=False).alias("low"),
        pl.col("CLOSE").cast(pl.Float64, strict=False).alias("close"),
        pl.col("VOL").cast(pl.Float64, strict=False).alias("volume"),
        pl.col("OPENINT").cast(pl.Float64, strict=False).alias("openint"),
    ).drop_nulls(["date", "open", "high", "low", "close"])

    if df.height == 0:
        return _empty_frame()

    return (
        df.with_columns(
            pl.col("volume").fill_null(0.0),
            pl.col("openint").fill_null(0.0),
        )
        .select(list(_SCHEMA))
        .unique(subset="date", keep="last")
        .sort("date")
    )


def pick_symbol(topic: str, root: Path = DATA_ROOT) -> str:
    """Pick a symbol for a video topic.

    Only explicit mentions are trusted: ``$AAPL`` or an ALL-CAPS ticker of at
    least two characters.  Prose words like "cost" or "cat" must never silently
    become Costco or Caterpillar.  Without a ticker we default to the S&P 500
    ETF (SPY), not a hash-picked single stock.
    """
    text = str(topic or "")
    seen: set[str] = set()
    for match in _TOKEN_RE.findall(text):
        token = match.upper()
        if token in seen or token in _STOPWORDS or len(token) < 2:
            continue
        seen.add(token)
        if not (match.isupper() or match.startswith("$")):
            continue
        path = _resolve(token, root)
        if path is not None:
            ticker = _read_ticker(path)
            if ticker:
                return ticker

    for default in ("SPY.US", "QQQ.US"):
        path = _resolve(default, root)
        if path is not None:
            return _read_ticker(path) or default

    symbols = list_symbols(root)
    if not symbols:
        raise KeyError(f"no symbols found under {root}")
    return sorted(symbols)[0]
