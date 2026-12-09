# NOAA / PO.DAAC ACSPO 红外 L3S SST（v2.81）

脚本：[download_acspo_l3s.py](../download_acspo_l3s.py)。通过 NASA CMR 查询每日 granule，并经 PO.DAAC OPeNDAP（DAP4）服务端区域裁剪下载 `L3S_LEO_DY-STAR-v2.81`（0.02°，保留云洞），仅传输请求区域子集。

## 默认配置

- Collection：`C2805339147-POCLOUD`（`L3S_LEO_DY-STAR-v2.81`，2000-02-24 起）。
- 区域：默认 `137 160 23 41`（`W E S N`，OPeNDAP 经度轴为 `[-180, 180]`，单段切片不支持 `E > 180`）；首次运行时读取一次 `lat/lon` 轴自动确定切片索引。
- 变量：默认 `sea_surface_temperature sses_bias sses_standard_deviation quality_level l2p_flags`，可用 `-v/--variables` 修改。
- 输出：`data/acspo_l3s/<YYYY>/ACSPO_L3S_<YYYYMMDD>.nc4`。
- 依赖：`requests`、`tqdm`、`numpy`、`h5py`。

## 认证与用法

需配置 NASA Earthdata Bearer token（优先级：`--token-file` > 环境变量 `EARTHDATA_TOKEN` > `~/.edl_token`），可在 [Earthdata Login](https://urs.earthdata.nasa.gov) 生成。

```powershell
# 预检查（仅查公开 CMR 目录，不校验 token、不建目录）
python download_acspo_l3s.py 2024 -n

# 按年份或日期区间并发下载
python download_acspo_l3s.py 2020-2024 --bbox 137 160 23 41 -j 4 -o data/acspo_l3s
python download_acspo_l3s.py --start-date 2024-01-01 --end-date 2024-01-10 -o data/acspo_l3s
```

常用参数：`-j/--jobs`（1–8，默认 4）、`-v/--variables`、`--overwrite`、`-n/--dry-run`。

## 校验、恢复与替代方案

- 下载写入同目录 `.part` 临时文件，经 `h5py` 检查目标变量、坐标轴及窗口维度大小均匹配后原子替换正式 `.nc4`，失败自动清理临时文件。
- 重跑自动跳过已通过校验的日期；遇到 HTTP 401/403 立即中止剩余任务。退出码：`0` 成功，`1` 失败，`2` 参数错误，`130` 中断。
- 官方替代：可使用 NASA `earthaccess` 或 PO.DAAC Data Subscriber 批量拉取整文件。
