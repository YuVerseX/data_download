#!/usr/bin/env python3
"""从 NOAA AOML ERDDAP 按年下载 GDP 15 m 表层漂流浮标质控观测并保存为 Parquet。"""
from __future__ import annotations

import argparse
import calendar
import csv
import importlib.util
import io
import math
import random
import re
import sys
import time
import urllib.parse
from datetime import date
from pathlib import Path

import requests
from tqdm import tqdm

ERDDAP_SERVER = "https://erddap.aoml.noaa.gov/gdp/erddap"
DEFAULT_BBOX = (137.0, 160.0, 23.0, 41.0)
FATAL_HTTP = frozenset({400, 401, 403, 404, 410, 422})
STRING_COLS = ("ID", "WMO", "typebuoy")
FLOAT_MEASURE_COLS = ("ve", "vn", "err_lat", "err_lon", "err_ve", "err_vn", "sst", "err_sst")
MISSING_SENTINELS = frozenset({"", "nan", "none", "null", "-999", "-999.0", "-999999", "-999999.0"})
UNCERTAIN_SENTINELS = frozenset({"0", "0.0"})
DATASETS = {
    "hourly": {
        "id": "drifter_hourly_qc", "prefix": "GDP_hourly", "cadence_hours": 1,
        "vars": ("ID", "WMO", "time", "latitude", "longitude", "ve", "vn", "err_lat", "err_lon",
                 "err_ve", "err_vn", "sst", "err_sst", "flg_sst", "gap", "drogue_lost_date", "typebuoy"),
    },
    "6hour": {
        "id": "drifter_6hour_qc", "prefix": "GDP_6hour", "cadence_hours": 6,
        "vars": ("ID", "WMO", "time", "latitude", "longitude", "ve", "vn", "err_lat", "err_lon",
                 "sst", "err_sst", "drogue_lost_date", "typebuoy"),
    },
}


def parse_year_specs(specs: list[str] | str) -> list[int]:
    text = specs if isinstance(specs, str) else ",".join(specs)
    years: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", part)
        if not m:
            raise argparse.ArgumentTypeError("年份格式应为 YYYY、YYYY-YYYY 或 YYYY,YYYY")
        first, last = int(m[1]), int(m[2] or m[1])
        if not 1979 <= first <= last <= 2100:
            raise argparse.ArgumentTypeError("年份须有序且不早于 1979")
        years.update(range(first, last + 1))
    return sorted(years)


def validate_bbox(bbox: list[float]) -> tuple[float, float, float, float]:
    w, e, s, n = bbox
    if not all(math.isfinite(v) for v in bbox) or not (-180.0 <= w < e <= 360.0 and (e - w) <= 360.0 and -90.0 <= s < n <= 90.0):
        raise ValueError("bbox 须满足 -180 <= W < E <= 360、E - W <= 360 且 -90 <= S < N <= 90")
    return (w, e, s, n)


def lon_segments(w: float, e: float) -> list[tuple[float, float, bool]]:
    if e <= 180.0:
        return [(w, e, False)]
    if w >= 180.0:
        return [(w - 360.0, e - 360.0, False)]
    return [(w, 180.0, False), (-180.0, e - 360.0, True)]


def query_dataset_bounds(session: requests.Session, retries: int = 3, timeout: int = 30) -> dict[str, tuple[str, str]]:
    url, last_err = f"{ERDDAP_SERVER}/tabledap/allDatasets.csv?datasetID,minTime,maxTime", "未知错误"
    for attempt in range(1, retries + 1):
        try:
            r = session.get(url, timeout=timeout)
            if r.status_code in FATAL_HTTP:
                raise ValueError(f"HTTP {r.status_code} {r.reason}: {r.text[:200]}")
            r.raise_for_status()
            rows = list(csv.reader(io.StringIO(r.text)))
            if len(rows) < 3:
                raise RuntimeError("ERDDAP allDatasets 响应内容异常")
            idx = {name.strip(): i for i, name in enumerate(rows[0])}
            i_id, i_min, i_max = idx["datasetID"], idx["minTime"], idx["maxTime"]
            return {
                row[i_id].strip(): (row[i_min].strip(), row[i_max].strip())
                for row in rows[2:]
                if len(row) > max(i_id, i_min, i_max) and row[i_id].strip() in ("drifter_hourly_qc", "drifter_6hour_qc")
            }
        except ValueError:
            raise
        except Exception as exc:
            last_err = str(exc) or type(exc).__name__
        if attempt < retries:
            time.sleep(min(20, 2 ** attempt) + random.uniform(0, 1))
    raise RuntimeError(f"查询 ERDDAP 目录边界失败：{last_err}")


def resolve_dataset_for_year(year: int, choice: str, bounds: dict[str, tuple[str, str]] | None) -> str:
    if choice in ("hourly", "6hour"):
        return choice
    if bounds and "drifter_hourly_qc" in bounds:
        return "hourly" if bounds["drifter_hourly_qc"][1][:10] >= f"{year}-12-31" else "6hour"
    return "hourly" if year <= 2021 else "6hour"


def build_month_url(dataset_key: str, year: int, month: int, bbox: tuple[float, float, float, float],
                    lon_range: tuple[float, float] | None = None, strict_west: bool = False) -> str:
    spec, (w, e, s, n) = DATASETS[dataset_key], bbox
    if lon_range is None:
        lw, le, strict_west = lon_segments(w, e)[0]
    else:
        lw, le = lon_range
    last_day = calendar.monthrange(year, month)[1]
    t0, t1 = f"{year}-{month:02d}-01T00:00:00Z", f"{year}-{month:02d}-{last_day:02d}T23:59:59Z"
    op_w = ">" if strict_west else ">="
    query = f"{','.join(spec['vars'])}&time>={t0}&time<={t1}&latitude>={s}&latitude<={n}&longitude{op_w}{lw}&longitude<={le}"
    return f"{ERDDAP_SERVER}/tabledap/{spec['id']}.csvp?{urllib.parse.quote(query, safe=',&=:-TZ')}"


def _clean_erddap_df(raw_text: str, dataset_key: str):
    import pandas as pd

    df = pd.read_csv(io.StringIO(raw_text), dtype={c: "string" for c in STRING_COLS}, low_memory=False)
    sst_col = next((c for c in df.columns if c.split(" (")[0].strip() == "sst"), "")
    sst_kelvin = "kelvin" in sst_col.lower() or "(k)" in sst_col.lower()
    df.columns = [c.split(" (")[0].strip() for c in df.columns]
    for col in STRING_COLS:
        if col in df.columns:
            df[col] = df[col].astype("string")
    for col in FLOAT_MEASURE_COLS:
        if col in df.columns:
            vals = pd.to_numeric(df[col], errors="coerce")
            df[col] = vals.where((vals > -900.0) & (vals < 1e5))
    if "sst" in df.columns:
        if sst_kelvin:
            df["sst"] = df["sst"] - 273.15
        df["sst"] = df["sst"].where(df["sst"].between(-5.0, 45.0))
    if "err_sst" in df.columns:
        df["err_sst"] = df["err_sst"].where(df["err_sst"].between(0.0, 20.0))
    for vel in ("ve", "vn"):
        if vel in df.columns:
            df[vel] = df[vel].where(df[vel].between(-10.0, 10.0))
    df["source_dataset"] = DATASETS[dataset_key]["id"]
    df["cadence_hours"] = DATASETS[dataset_key]["cadence_hours"]
    return df


def _apply_drogue_status(merged):
    import pandas as pd

    merged["time"] = pd.to_datetime(merged["time"], format="ISO8601", utc=True, errors="coerce")
    raw = merged["drogue_lost_date"].astype("string").str.strip()
    raw_low = raw.str.lower()
    is_missing = raw.isna() | raw_low.isin(MISSING_SENTINELS)
    is_uncertain = raw_low.isin(UNCERTAIN_SENTINELS)
    parsed = pd.to_datetime(raw.where(~(is_missing | is_uncertain)), format="ISO8601", utc=True, errors="coerce")
    epoch0 = parsed.notna() & (parsed <= pd.Timestamp("1970-01-01T00:00:00Z"))
    bad = ~(is_missing | is_uncertain) & parsed.isna()
    if bad.any():
        print(f"  [WARN] {int(bad.sum())} 条异常 drogue_lost_date（示例: {raw[bad].unique()[:5].tolist()}），标记为无水帆",
              file=sys.stderr)
    parsed = parsed.mask(epoch0)
    merged["drogue_lost_date"] = parsed
    merged["drogue_status"] = is_missing | (parsed.notna() & (merged["time"] < parsed))
    return merged


def _fetch_segment(dataset_key: str, year: int, month: int, bbox: tuple[float, float, float, float],
                   lon_range: tuple[float, float], strict_west: bool,
                   retries: int, timeout: int, session: requests.Session):
    url = build_month_url(dataset_key, year, month, bbox, lon_range=lon_range, strict_west=strict_west)
    last_err = "未知错误"
    for attempt in range(1, retries + 1):
        try:
            r = session.get(url, timeout=timeout)
            if r.status_code == 404:
                if "no matching results" in r.text.lower():
                    return None
                raise ValueError(f"HTTP 404（非空结果响应）: {r.text[:200]}")
            if r.status_code in FATAL_HTTP:
                raise ValueError(f"HTTP {r.status_code} {r.reason}: {r.text[:200]}")
            r.raise_for_status()
            return _clean_erddap_df(r.text, dataset_key)
        except ValueError:
            raise
        except Exception as exc:
            last_err = str(exc) or type(exc).__name__
        if attempt < retries:
            time.sleep(min(20, 2 ** attempt) + random.uniform(0, 1))
    raise RuntimeError(f"{DATASETS[dataset_key]['id']} {year}-{month:02d} 失败：{last_err}")


def fetch_month(dataset_key: str, year: int, month: int, bbox: tuple[float, float, float, float],
                retries: int, timeout: int, session: requests.Session):
    import pandas as pd

    segs = lon_segments(bbox[0], bbox[1])
    parts = [df for lw, le, strict_w in segs
             if (df := _fetch_segment(dataset_key, year, month, bbox, (lw, le), strict_w, retries, timeout, session)) is not None and not df.empty]
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return pd.concat(parts, ignore_index=True).drop_duplicates(subset=["ID", "time"]).reset_index(drop=True)


def download_year(year: int, dataset_key: str, bbox: tuple[float, float, float, float],
                  output_dir: Path, drogued_only: bool, retries: int, timeout: int,
                  overwrite: bool, session: requests.Session) -> tuple[str, int]:
    import pandas as pd

    spec = DATASETS[dataset_key]
    target = output_dir / f"{spec['prefix']}_{year}.parquet"
    if target.exists() and not overwrite:
        try:
            existing = pd.read_parquet(target, columns=["ID", "time"])
            if len(existing) > 0:
                print(f"  [SKIP] {target.name} ({len(existing):,} 行)")
                return "skipped", len(existing)
        except Exception as exc:
            print(f"  [WARN] 已有文件 {target.name} 不可读（{exc}），重新下载", file=sys.stderr)

    output_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for month in tqdm(range(1, 13), desc=f"{spec['prefix']} {year}", unit="月", leave=False, disable=None):
        df = fetch_month(dataset_key, year, month, bbox, retries, timeout, session)
        if df is not None and not df.empty:
            frames.append(df)
    if not frames:
        print(f"  [EMPTY] {year} ({spec['id']}) 在 bbox={bbox} 内无数据")
        return "empty", 0

    merged = _apply_drogue_status(pd.concat(frames, ignore_index=True))
    if drogued_only:
        merged = merged[merged["drogue_status"]].reset_index(drop=True)
    if merged.empty:
        print(f"  [EMPTY] {year} ({spec['id']}) 过滤水帆后无数据")
        return "empty", 0

    part = target.with_name(target.name + ".part")
    try:
        merged.to_parquet(part, index=False, compression="zstd")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)

    n_vel = int((merged["ve"].notna() & merged["vn"].notna()).sum())
    t_min, t_max = merged["time"].min(), merged["time"].max()
    t0 = t_min.strftime("%Y-%m-%d") if pd.notna(t_min) else "N/A"
    t1 = t_max.strftime("%Y-%m-%d") if pd.notna(t_max) else "N/A"
    print(f"  [DONE] {target.name} [{spec['id']}]: {len(merged):,} 行 ({n_vel:,} 有效流速), "
          f"{merged['ID'].nunique()} 浮标, {t0}..{t1} ({target.stat().st_size / 1e6:.2f} MB)")
    return "done", len(merged)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="从 NOAA AOML ERDDAP 下载 GDP 15 m 质控漂流浮标（1h / 6h）。")
    p.add_argument("years", nargs="+", help="年份或区间，如 2022,2024-2025")
    p.add_argument("--dataset", choices=("auto", "hourly", "6hour"), default="auto", help="ERDDAP 表（默认 auto）")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=list(DEFAULT_BBOX),
                   help="经纬度范围 W E S N（默认 137 160 23 41，支持跨日界线自动两段查询）")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/gdp_drifters"), help="输出目录（默认 data/gdp_drifters）")
    p.add_argument("--all-drifters", action="store_true", help="保留全部浮标（默认仅保留带水帆样本）")
    p.add_argument("--retries", type=int, default=3, help="单月最大重试次数（默认 3）")
    p.add_argument("--timeout", type=int, default=90, help="HTTP 超时秒数（默认 90）")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效年度文件")
    p.add_argument("--stop-on-error", action="store_true", help="任一年份失败后立即停止")
    p.add_argument("-n", "--dry-run", action="store_true", help="查询覆盖范围并打印计划，不创建目录或下载")
    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    try:
        years, bbox = parse_year_specs(args.years), validate_bbox(args.bbox)
        if args.retries < 1 or args.timeout < 1:
            raise ValueError("--retries 与 --timeout 须为正整数")
    except (ValueError, argparse.ArgumentTypeError) as exc:
        p.error(str(exc))

    output = args.output.expanduser().resolve()
    try:
        if not args.dry_run:
            for pkg in ("pandas", "pyarrow"):
                if importlib.util.find_spec(pkg) is None:
                    print(f"缺少依赖 {pkg}，请安装：python -m pip install -r requirements.txt", file=sys.stderr)
                    return 1
        with requests.Session() as session:
            bounds = query_dataset_bounds(session, args.retries, min(30, args.timeout)) if (
                args.dataset == "auto" or args.dry_run) else None
            if args.dry_run:
                print("DRY-RUN：AOML ERDDAP 实时覆盖范围：")
                for ds_id, (t0, t1) in sorted((bounds or {}).items()):
                    print(f"  {ds_id:20s}: {t0} .. {t1}")
                segs = lon_segments(bbox[0], bbox[1])
                seg_desc = " + ".join(f"[{lw}, {le}]" for lw, le, _ in segs)
                print(f"  bbox={bbox} (ERDDAP 经度段: {seg_desc}) | drogued_only={not args.all_drifters} | sst=degree_C | output={output}")
                for y in years:
                    ds_key = resolve_dataset_for_year(y, args.dataset, bounds)
                    print(f"  {y} -> {DATASETS[ds_key]['id']} ({DATASETS[ds_key]['prefix']}_{y}.parquet)")
                return 0
            counts = {"done": 0, "skipped": 0, "empty": 0, "failed": 0}
            for y in years:
                ds_key = resolve_dataset_for_year(y, args.dataset, bounds)
                max_t = (bounds or {}).get(DATASETS[ds_key]["id"], ("", ""))[1]
                if max_t and max_t[:10] < f"{y}-01-01":
                    print(f"  [WARN] {DATASETS[ds_key]['id']} 仅覆盖至 {max_t}，早于 {y} ({date.today()})", file=sys.stderr)
                try:
                    st, _ = download_year(y, ds_key, bbox, output, not args.all_drifters,
                                          args.retries, args.timeout, args.overwrite, session)
                    counts[st] += 1
                except Exception as exc:
                    counts["failed"] += 1
                    print(f"  [ERR] {y} 失败：{exc}", file=sys.stderr)
                    if args.stop_on_error:
                        break
            if len(years) > 1 or counts["failed"]:
                print("汇总:", counts)
            return 1 if counts["failed"] else 0
    except KeyboardInterrupt:
        print("\n已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
