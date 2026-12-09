#!/usr/bin/env python3
"""通过 NASA CMR 与 OPeNDAP（DAP4）服务端裁剪下载 PO.DAAC ACSPO L3S 红外 SST（v2.81）。"""
from __future__ import annotations

import argparse, base64, concurrent.futures as futures, datetime as dt, importlib.util, json, math, os, random, re, sys, threading, time, urllib.parse
from pathlib import Path

import requests
from tqdm import tqdm

COLLECTION, SHORT_NAME = "C2805339147-POCLOUD", "L3S_LEO_DY-STAR-v2.81"
CMR_URL = "https://cmr.earthdata.nasa.gov/search/granules.json"
OPENDAP_BASE = f"https://opendap.earthdata.nasa.gov/collections/{COLLECTION}/granules"
DEFAULT_TOKEN = Path.home() / ".edl_token"
DEFAULT_VARS = ("sea_surface_temperature", "sses_bias", "sses_standard_deviation", "quality_level", "l2p_flags")
_H5_LOCK, _SESS_LOCK, _LOCAL = threading.Lock(), threading.Lock(), threading.local()
_SESSIONS: list[requests.Session] = []
_SECRET_RE = re.compile(r"(?i)((?:token|apikey|api_key|key|password|secret|signature|authorization)\s*[=:]\s*(?:bearer\s+|basic\s+)?|bearer\s+|basic\s+)[^\s&'\";]+")


def mask(err: object) -> str:
    return _SECRET_RE.sub(r"\1***", str(err))


def get_session(token: str) -> requests.Session:
    if (s := getattr(_LOCAL, "s", None)) is None:
        s = requests.Session()
        s.headers.update({"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"})
        _LOCAL.s = s
        with _SESS_LOCK:
            _SESSIONS.append(s)
    return s


def validate_bbox(b: list[float]) -> tuple[float, float, float, float]:
    w, e, s, n = b
    if not all(math.isfinite(v) for v in b) or not (-180 <= w < e <= 360 and (e - w) <= 360 and -90 <= s < n <= 90):
        raise ValueError("bbox 须为 W E S N，满足 -180<=W<E<=360、E-W<=360 且 -90<=S<N<=90")
    if e > 180:
        raise ValueError("ACSPO OPeNDAP 经度轴为 [-180, 180]，单段切片不支持 E > 180")
    return w, e, s, n


def resolve_ranges(years_str: str | None, start_date: str | None, end_date: str | None) -> list[tuple[dt.date, dt.date]]:
    if start_date or end_date:
        if years_str or not (start_date and end_date):
            raise ValueError("--start-date 与 --end-date 须成对使用且不能与年份同用")
        s, e = dt.date.fromisoformat(start_date), dt.date.fromisoformat(end_date)
        if s > e or s < dt.date(2000, 1, 1):
            raise ValueError("日期范围无效或早于 2000-01-01")
        return [(s, e)]
    if not years_str:
        raise ValueError("请指定年份（如 2024 或 2016-2025）或 --start-date/--end-date")
    years: set[int] = set()
    for part in years_str.split(","):
        if not (m := re.fullmatch(r"\s*(\d{4})(?:\s*-\s*(\d{4}))?\s*", part)):
            raise ValueError("年份格式应为 YYYY、YYYY-YYYY 或 YYYY,YYYY")
        a, b = int(m[1]), int(m[2] or m[1])
        if not 2000 <= a <= b <= 2100:
            raise ValueError("年份需有序且 >= 2000")
        years.update(range(a, b + 1))
    return [(dt.date(y, 1, 1), dt.date(y, 12, 31)) for y in sorted(years)]


def load_token(explicit: Path | None) -> str:
    if explicit is not None:
        explicit = explicit.expanduser()
        if not explicit.is_file():
            raise RuntimeError(f"指定的 token 文件不存在：{explicit}")
    env = "" if explicit else os.environ.get("EARTHDATA_TOKEN", "").strip()
    path = explicit or DEFAULT_TOKEN
    token = env or (path.read_text(encoding="utf-8").strip() if path.is_file() else "")
    if not token:
        raise RuntimeError(f"未找到有效 Earthdata token：{path}（或设置 EARTHDATA_TOKEN）")
    try:
        p = token.split(".")[1]
        exp = dt.datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))["exp"], dt.timezone.utc)
        if exp <= dt.datetime.now(dt.timezone.utc):
            raise RuntimeError(f"Earthdata token 已于 {exp:%Y-%m-%d %H:%M} UTC 过期，请到 https://urs.earthdata.nasa.gov 重新生成")
    except RuntimeError:
        raise
    except Exception:
        pass
    return token


def search_granules(sess: requests.Session, s: dt.date, e: dt.date, retries: int, timeout: int) -> list[tuple[str, str]]:
    out, s_str, e_str, page = {}, s.strftime("%Y%m%d"), e.strftime("%Y%m%d"), 1
    while True:
        params = {"collection_concept_id": COLLECTION, "temporal": f"{s}T00:00:00Z,{e}T23:59:59Z", "page_size": 500, "page_num": page}
        for i in range(1, retries + 1):
            try:
                r = sess.get(CMR_URL, params=params, timeout=timeout)
                if r.status_code in (400, 401, 403, 404):
                    raise ValueError(f"CMR 查询失败：HTTP {r.status_code}")
                r.raise_for_status()
                entries = r.json().get("feed", {}).get("entry", [])
                break
            except ValueError:
                raise
            except Exception as exc:
                if i == retries:
                    raise RuntimeError(f"CMR 查询失败：{mask(exc)}") from exc
                time.sleep(min(20, 2 ** i) + random.uniform(0, 0.5))
        if not entries:
            break
        for ent in entries:
            title = str(ent.get("title", ""))
            if (m := re.match(r"(\d{8})", title)) and s_str <= m[1] <= e_str:
                out[m[1]] = title
        if len(entries) < 500:
            break
        page += 1
    return sorted(out.items())


def resolve_grid_window(sess: requests.Session, title: str, bbox: tuple[float, float, float, float], retries: int, timeout: int) -> tuple[int, int, int, int]:
    import numpy as np
    axes: dict[str, np.ndarray] = {}
    for axis in ("lat", "lon"):
        url = f"{OPENDAP_BASE}/{title}.dap.csv?{urllib.parse.urlencode({'dap4.ce': f'/{axis}'})}"
        for i in range(1, retries + 1):
            try:
                r = sess.get(url, timeout=timeout)
                if r.status_code in (401, 403):
                    raise PermissionError(f"OPeNDAP 认证失败（HTTP {r.status_code}），请检查 token / PO.DAAC 授权")
                if r.status_code in (400, 404):
                    raise ValueError(f"OPeNDAP 网格查询失败（HTTP {r.status_code}）")
                r.raise_for_status()
                text = r.text
                break
            except (PermissionError, ValueError):
                raise
            except Exception as exc:
                if i == retries:
                    raise RuntimeError(f"OPeNDAP {axis} 轴查询失败：{mask(exc)}") from exc
                time.sleep(min(20, 2 ** i) + random.uniform(0, 0.5))
        axes[axis] = np.asarray([float(ln.split(",")[-1]) for raw in text.splitlines() if (ln := raw.strip()) and (ln[0].isdigit() or ln[0] == "-")], dtype=np.float64)
    w, e, s, n = bbox
    if e > 180 and float(axes["lon"].max()) <= 180:
        raise RuntimeError("ACSPO OPeNDAP 经度轴为 [-180, 180]，单段切片不支持 E > 180")
    li, lj = np.nonzero((axes["lat"] >= s) & (axes["lat"] <= n))[0], np.nonzero((axes["lon"] >= w) & (axes["lon"] <= e))[0]
    if li.size == 0 or lj.size == 0:
        raise RuntimeError(f"bbox {bbox} 落在 ACSPO 网格之外")
    return int(li.min()), int(li.max()), int(lj.min()), int(lj.max())


def verify_nc4(path: Path, variables: tuple[str, ...], win: tuple[int, int, int, int]) -> bool:
    import h5py
    i0, i1, j0, j1 = win
    with _H5_LOCK:
        try:
            with h5py.File(path, "r") as f:
                return all(v in f and f[v].shape and all(d > 0 for d in f[v].shape) for v in (*variables, "lat", "lon", "time")) and f["lat"].shape == (i1 - i0 + 1,) and f["lon"].shape == (j1 - j0 + 1,)
        except OSError:
            return False


def download_one(title: str, target: Path, ce: str, variables: tuple[str, ...], win: tuple[int, int, int, int], token: str, overwrite: bool, retries: int, timeout: int, stop: threading.Event) -> tuple[str, int]:
    if stop.is_set():
        return "aborted", 0
    if not overwrite and target.exists() and verify_nc4(target, variables, win):
        return "skipped", 0
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.part")
    url = f"{OPENDAP_BASE}/{title}.dap.nc4?{urllib.parse.urlencode({'dap4.ce': ce})}"
    sess, last_err = get_session(token), "unknown error"
    for i in range(1, retries + 1):
        if stop.is_set():
            return "aborted", 0
        try:
            with sess.get(url, stream=True, timeout=timeout) as r:
                if r.status_code in (401, 403):
                    stop.set()
                    raise PermissionError(f"HTTP {r.status_code} 认证失败，请检查 token / PO.DAAC EULA")
                if r.status_code in (400, 404):
                    raise ValueError(f"HTTP {r.status_code}")
                r.raise_for_status()
                with partial.open("wb") as f:
                    for chunk in r.iter_content(256 * 1024):
                        if stop.is_set():
                            return "aborted", 0
                        if chunk:
                            f.write(chunk)
            if verify_nc4(partial, variables, win):
                size = partial.stat().st_size
                partial.replace(target)
                return "done", size
            last_err = "HDF5 完整性或维度校验失败"
        except (PermissionError, ValueError):
            raise
        except Exception as exc:
            last_err = mask(exc)
        finally:
            partial.unlink(missing_ok=True)
        if i < retries and not stop.is_set():
            stop.wait(min(30, 2 ** i) + random.uniform(0, 1))
    raise RuntimeError(last_err)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=f"通过 OPeNDAP 区域裁剪下载 PO.DAAC {SHORT_NAME} 红外 SST。")
    p.add_argument("years", nargs="?", help="年份，如 2024 或 2016-2025")
    p.add_argument("--start-date", help="起始日期 YYYY-MM-DD（含）")
    p.add_argument("--end-date", help="结束日期 YYYY-MM-DD（含）")
    p.add_argument("--bbox", nargs=4, type=float, metavar=("W", "E", "S", "N"), default=[137.0, 160.0, 23.0, 41.0], help="裁剪区域 W E S N")
    p.add_argument("-v", "--variables", nargs="+", default=list(DEFAULT_VARS), help="下载变量列表")
    p.add_argument("-o", "--output", "--output-dir", dest="output", type=Path, default=Path("data/acspo_l3s"), help="输出目录（默认 data/acspo_l3s）")
    p.add_argument("--token-file", type=Path, default=None, help="Earthdata token 文件（默认 ~/.edl_token）")
    p.add_argument("-j", "--jobs", type=int, default=4, help="并发下载数（1-8，默认 4）")
    p.add_argument("--retries", type=int, default=4, help="重试次数（默认 4）")
    p.add_argument("--timeout", type=int, default=90, help="单次请求超时秒数（默认 90）")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的有效文件")
    p.add_argument("-n", "--dry-run", action="store_true", help="仅查 CMR 目录并输出计划，不下载、不建目录")
    args = p.parse_args(argv)
    try:
        bbox, ranges = validate_bbox(args.bbox), resolve_ranges(args.years, args.start_date, args.end_date)
        variables = tuple(dict.fromkeys(v.strip() for item in args.variables for v in item.split(",") if v.strip()))
        if not variables or args.retries < 1 or args.timeout < 1:
            raise ValueError("变量不能为空，--retries 和 --timeout 须 >= 1")
        if not 1 <= args.jobs <= 8:
            raise ValueError("--jobs 须在 1-8 之间")
    except ValueError as exc:
        p.error(str(exc))

    output = args.output.expanduser().resolve()
    granules: list[tuple[str, str]] = []
    try:
        with requests.Session() as cmr:
            for s, e in ranges:
                items = search_granules(cmr, s, e, args.retries, args.timeout)
                print(f"  CMR {SHORT_NAME} {s}..{e}: {len(items)} 天")
                granules.extend(items)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"错误：{mask(exc)}", file=sys.stderr)
        return 1
    if not granules:
        print("未找到匹配的 granule。", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"DRY-RUN 合计：{len(granules)} 天 | bbox={list(bbox)} | 输出目录={output}")
        return 0
    for pkg in ("numpy", "h5py"):
        if importlib.util.find_spec(pkg) is None:
            print(f"缺少依赖 {pkg}，请安装：python -m pip install -r requirements.txt", file=sys.stderr)
            return 1
    try:
        token = load_token(args.token_file)
        with requests.Session() as s_init:
            s_init.headers.update({"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"})
            i0, i1, j0, j1 = resolve_grid_window(s_init, granules[0][1], bbox, args.retries, args.timeout)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"初始化失败：{mask(exc)}", file=sys.stderr)
        return 1

    win = (i0, i1, j0, j1)
    box = f"[{i0}:1:{i1}][{j0}:1:{j1}]"
    ce = ";".join([*(f"/{v}[0:1:0]{box}" for v in variables), f"/lat[{i0}:1:{i1}]", f"/lon[{j0}:1:{j1}]", "/time[0:1:0]"])
    print(f"OPeNDAP 窗口：lat[{i0}:{i1}], lon[{j0}:{j1}]")

    stop, counts, total_bytes, aborted, auth_err = threading.Event(), {"done": 0, "skipped": 0, "failed": 0, "aborted": 0}, 0, False, None
    ex = futures.ThreadPoolExecutor(max_workers=args.jobs)
    fmap: dict[futures.Future[tuple[str, int]], str] = {}
    try:
        fmap = {ex.submit(download_one, t, output / d[:4] / f"ACSPO_L3S_{d}.nc4", ce, variables, win, token, args.overwrite, args.retries, args.timeout, stop): d for d, t in granules}
        for fut in tqdm(futures.as_completed(fmap), total=len(fmap), unit="day", disable=None):
            try:
                st, nb = fut.result()
                counts[st] += 1
                total_bytes += nb
            except PermissionError as exc:
                auth_err, aborted = str(exc), True
                stop.set()
                tqdm.write(f"[FATAL] {fmap[fut]}: {exc}", file=sys.stderr)
                break
            except Exception as exc:
                counts["failed"] += 1
                tqdm.write(f"[ERR] {fmap[fut]}: {mask(exc)}", file=sys.stderr)
    except KeyboardInterrupt:
        stop.set()
        aborted = True
        print("\n已中断，重跑可续传。", file=sys.stderr)
        return 130
    finally:
        still: set[futures.Future[tuple[str, int]]] = set()
        if aborted:
            stop.set()
            for fut in fmap:
                fut.cancel()
            running = [fut for fut in fmap if not fut.done()]
            if running:
                _, still = futures.wait(running, timeout=5.0)
            ex.shutdown(wait=not still, cancel_futures=True)
        else:
            ex.shutdown(wait=True)
        if not still:
            with _SESS_LOCK:
                for s in _SESSIONS:
                    s.close()
                _SESSIONS.clear()
    print(f"完成：{counts}，共下载 {total_bytes / 1e6:.1f} MB")
    return 1 if (auth_err or counts["failed"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
