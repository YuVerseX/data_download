#!/usr/bin/env python3
"""使用 Copernicus Marine Toolbox 按卫星与年份下载并裁剪 L3 沿轨 1 Hz SLA（008_062）。"""
from __future__ import annotations

import argparse, logging, math, re, sys, tempfile, time
from pathlib import Path

PRODUCT_ID = "SEALEVEL_GLO_PHY_L3_MY_008_062"
DATASET_TEMPLATE = "cmems_obs-sl_glo_phy-ssh_my_{mission}-l3-duacs_PT1S"
DEFAULT_MISSIONS = ("alg", "c2", "c2n", "h2a", "h2ag", "h2b", "j2", "j2g", "j2n", "j3", "j3n", "s3a", "s3b", "s6a-lr", "swon")
DEFAULT_BBOX = (137.0, 160.0, 23.0, 41.0)
KEEP_VARS = ("sla_filtered", "sla_unfiltered", "mdt", "lwe", "dac", "ocean_tide", "internal_tide", "track", "cycle")
_SECRET_RE = re.compile(r"(?i)((?:token|key|password|secret|signature|authorization)[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+)[^\s&'\";]+")
LOG = logging.getLogger("cmems_sla_l3")


def mask_error(exc: BaseException) -> str:
    msg = _SECRET_RE.sub(r"\1***", str(exc)).strip()
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def parse_years(text: str) -> list[int]:
    years: set[int] = set()
    for part in (p.strip() for p in text.split(",") if p.strip()):
        m = re.fullmatch(r"(\d{4})(?:\s*-\s*(\d{4}))?", part)
        if not m:
            raise argparse.ArgumentTypeError(f"无法解析年份 {part!r}，示例：2020 / 2020-2024 / 2020,2022")
        first, last = int(m[1]), int(m[2] or m[1])
        if first > last or first < 1993:
            raise argparse.ArgumentTypeError(f"年份无效：{part!r}（需 >= 1993 且起始 <= 结束）")
        years.update(range(first, last + 1))
    if not years:
        raise argparse.ArgumentTypeError("未指定有效年份")
    return sorted(years)


def crop_nc_to_df(path: Path, mission: str, bbox: tuple[float, float, float, float]):
    import numpy as np, pandas as pd, xarray as xr

    west, east, south, north = bbox
    with xr.open_dataset(path) as ds:
        if not {"latitude", "longitude", "time"}.issubset(ds.variables):
            return None
        lat = ds["latitude"].values
        lon64 = ds["longitude"].values.astype(np.float64, copy=False)
        with np.errstate(invalid="ignore"):
            lon_cmp = ((lon64 - west) % 360.0) + west
            lon_cmp = np.where(lon_cmp >= west + 360.0, west, lon_cmp)
        mask = np.isfinite(lat) & np.isfinite(lon_cmp) & (lat >= south) & (lat <= north) & (lon_cmp >= west) & (lon_cmp <= east)
        if not np.any(mask):
            return None
        idx = np.nonzero(mask)[0]
        cols: dict[str, object] = {
            "time": ds["time"].values[idx],
            "latitude": lat[idx].astype(np.float32),
            "longitude": lon_cmp[idx].astype(np.float32),
            "mission": mission,
        }
        for name in KEEP_VARS:
            if name in ds.variables and ds[name].ndim == 1 and ds[name].size == lat.size:
                vals = ds[name].values[idx]
                cols[name] = vals.astype(np.float32) if np.issubdtype(vals.dtype, np.floating) else vals
        return pd.DataFrame(cols)


def verify_parquet(path: Path) -> bool:
    try:
        import pandas as pd
        df = pd.read_parquet(path, columns=["time", "latitude", "longitude"])
        return len(df) > 0 and {"time", "latitude", "longitude"}.issubset(df.columns)
    except Exception:
        return False


def check_get_response(res, dry_run: bool = False) -> str:
    st = str(getattr(res.status, "value", res.status))
    if st == "003":
        return "empty"
    if st not in (("000", "001") if dry_run else ("000",)):
        raise RuntimeError(f"CMEMS 返回状态 {st}: {getattr(res, 'message', '')}")
    not_found = getattr(res, "files_not_found", None) or []
    if not_found:
        raise RuntimeError(f"有 {len(not_found)} 个文件未成功获取，例如: {not_found[:3]}")
    return "ok"


def process_mission_year(
    cm, mission: str, year: int, bbox: tuple[float, float, float, float],
    output_dir: Path, dataset_version: str | None, dry_run: bool, overwrite: bool,
) -> tuple[str, int]:
    target = output_dir / f"SLA_L3_{mission}_{year}.parquet"
    if target.exists() and target.stat().st_size > 0 and not overwrite:
        if verify_parquet(target):
            LOG.info("跳过 %s（已校验）", target.name)
            return "skipped", 0
        if not dry_run:
            LOG.warning("已有文件损坏或为空，重下：%s", target.name)

    kwargs: dict[str, object] = {"dataset_id": DATASET_TEMPLATE.format(mission=mission), "filter": f"*/{year}/*", "disable_progress_bar": True}
    if dataset_version:
        kwargs["dataset_version"] = dataset_version

    if dry_run:
        res = cm.get(**kwargs, dry_run=True)
        if check_get_response(res, dry_run=True) == "empty":
            return "empty", 0
        files = getattr(res, "files", None) or []
        total_mb = float(getattr(res, "total_size", 0.0) or 0.0)
        if files:
            print(f"  {mission:6s} {year}: {len(files):3d} 个全球日文件（约 {total_mb:.1f} MB）")
        return ("planned" if files else "empty"), len(files)

    import pandas as pd

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".sla-{mission}-{year}-", dir=output_dir) as tmp:
        tmp_path = Path(tmp)
        res = cm.get(**kwargs, output_directory=str(tmp_path), no_directories=True, overwrite=True)
        if check_get_response(res) == "empty":
            LOG.info("%s %d 无数据", mission, year)
            return "empty", 0
        files = sorted(tmp_path.glob("*.nc"))
        if not files:
            raise RuntimeError(f"CMEMS 返回成功但临时目录未生成 .nc 文件（{mission} {year}）")
        frames = [df for f in files if (df := crop_nc_to_df(f, mission, bbox)) is not None and not df.empty]
        if not frames:
            LOG.info("%s %d 区域内无观测点（扫描 %d 文件）", mission, year, len(files))
            return "empty", 0
        merged = pd.concat(frames, ignore_index=True)
        merged.sort_values("time", inplace=True, kind="mergesort")
        partial = target.with_suffix(".parquet.part")
        try:
            merged.to_parquet(partial, index=False, compression="zstd")
            partial.replace(target)
        finally:
            if partial.exists():
                partial.unlink(missing_ok=True)
        LOG.info("保存 %s（%d 点，来自 %d 文件，%.2f MiB）", target.name, len(merged), len(files), target.stat().st_size / 1048576)
        return "done", len(merged)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="按卫星与年份下载 CMEMS 沿轨 1 Hz L3 SLA（008_062）并裁剪为 Parquet。")
    p.add_argument("years", type=parse_years, help="年份，如 2020 / 2020-2024 / 2020,2022")
    p.add_argument("--missions", nargs="+", default=list(DEFAULT_MISSIONS), help=f"卫星代号列表，默认 {' '.join(DEFAULT_MISSIONS)}")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=list(DEFAULT_BBOX), help="区域 W E S N，默认 137 160 23 41")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/cmems_sla_l3"), help="输出目录，默认 data/cmems_sla_l3")
    p.add_argument("--dataset-version", default=None, help="可选：固定 CMEMS 数据集版本")
    p.add_argument("--retries", type=int, default=3, help="单任务最大尝试次数，默认 3")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅联网查询文件列表，不下载、不建目录")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的 Parquet 文件")
    p.add_argument("--stop-on-error", action="store_true", help="任一任务失败即停止")
    p.add_argument("--no-progress", action="store_true", help="关闭进度条")
    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    w, e, s, n = args.bbox
    if not all(math.isfinite(v) for v in args.bbox) or not (-180 <= w < e <= 360 and (e - w) <= 360 and -90 <= s < n <= 90):
        p.error("bbox 要求 -180 <= W < E <= 360、E - W <= 360 且 -90 <= S < N <= 90")
    if args.retries < 1:
        p.error("--retries 必须 >= 1")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    missions = list(dict.fromkeys(args.missions))
    tasks = [(m, y) for y in args.years for m in missions]
    output = args.output.expanduser().resolve()
    print(f"产品: {PRODUCT_ID} | 区域: {w} {e} {s} {n} | 任务: {len(tasks)} ({'预检查' if args.dry_run else output})")
    counts = {"done": 0, "skipped": 0, "empty": 0, "planned": 0, "failed": 0}
    try:
        import copernicusmarine as cm
        logging.getLogger("copernicusmarine").setLevel(logging.WARNING)
        if not args.dry_run:
            import numpy, pandas, pyarrow, xarray  # noqa: F401
        bar = None
        if not (args.no_progress or args.dry_run or not sys.stderr.isatty()):
            from tqdm import tqdm
            bar = tqdm(tasks, unit="task")
        try:
            for mission, year in (bar if bar is not None else tasks):
                if bar is not None:
                    bar.set_postfix_str(f"{mission} {year}")
                ok = False
                for attempt in range(1, args.retries + 1):
                    try:
                        status, _ = process_mission_year(cm, mission, year, (w, e, s, n), output, args.dataset_version, args.dry_run, args.overwrite)
                        counts[status] += 1
                        ok = True
                        break
                    except Exception as exc:
                        LOG.error("失败 %s %d（第 %d/%d 次）: %s", mission, year, attempt, args.retries, mask_error(exc))
                        if attempt < args.retries:
                            time.sleep(min(2 ** attempt, 30))
                if not ok:
                    counts["failed"] += 1
                    if args.stop_on_error:
                        break
        finally:
            if bar is not None:
                bar.close()
    except KeyboardInterrupt:
        print("\n已中断。已完成的 Parquet 文件已保留，重跑将自动跳过。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"运行失败: {mask_error(exc)}", file=sys.stderr)
        return 1
    print("汇总:", counts)
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
