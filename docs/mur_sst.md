# GHRSST MUR L4 海表温度（v4.1）

脚本：[download_mur_sst.py](../download_mur_sst.py)。通过 NASA CMR 查询每日 granule，并经 PO.DAAC OPeNDAP（DAP4）服务端裁剪下载 `MUR-JPL-L4-GLOB-v4.1`（0.01° 日均基础海温）区域子集。

## 默认配置

- Collection：`C1996881146-POCLOUD`（`MUR-JPL-L4-GLOB-v4.1`，2002-06-01 起），DOI：[10.5067/GHGMR-4FJ04](https://doi.org/10.5067/GHGMR-4FJ04)。
- 日期：支持年份（如 `2020`、`2020-2022`、`2020,2022`，省略时默认当年）或 `--start-date`/`--end-date`。
- 区域：默认南海 `105 125 0 25`（`W E S N`，OPeNDAP 经度轴 `[-179.99, 180.00]`，单段切片不支持 `E > 180`）。
- 变量：默认 `analysed_sst analysis_error mask`（另可选 `sea_ice_fraction`），可用 `-v/--variables` 修改。
- 输出：`data/mur_sst/<YYYY>/MUR_SST_<YYYYMMDD>.nc4`。
- 依赖：`requests`、`tqdm`、`h5py`。

## 认证与用法

需配置 NASA Earthdata Bearer token（优先级：`--token-file` > 环境变量 `EARTHDATA_TOKEN` > `~/.edl_token`），可在 [Earthdata Login](https://urs.earthdata.nasa.gov) 生成。

```powershell
# 预检查（仅查公开 CMR 目录，不校验 token、不建目录）
python download_mur_sst.py 2024 -n

# 按年份或日期区间并发下载
python download_mur_sst.py 2020-2022 --bbox 105 125 0 25 -j 4 -o data/mur_sst
python download_mur_sst.py --start-date 2024-01-01 --end-date 2024-01-31 -o data/mur_sst
```

常用参数：`-j/--jobs`（1–8，默认 4）、`-v/--variables`、`--overwrite`、`-n/--dry-run`。

## 数据说明、恢复与替代方案

- `analysed_sst` 为基础海表温度（`SSTfnd`，单位 K）；按整数底层读取时需应用 `scale_factor`、`add_offset` 与缺测值。
- 下载写入 `.part` 后经 `h5py` 检查变量、坐标维度和网格大小后原子替换，重跑自动跳过已完成日期；遇到 HTTP 401/403 立即中止剩余任务。退出码：`0` 成功，`1` 失败，`2` 参数错误，`130` 中断。
- 官方替代：可使用 NASA `earthaccess` 或 AWS Open Data 上的 MUR Zarr 镜像直接按区域切片读取。
