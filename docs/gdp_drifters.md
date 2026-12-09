# NOAA GDP 15 m 漂流浮标

脚本：[download_gdp_drifters.py](../download_gdp_drifters.py)。从公开 NOAA AOML ERDDAP 按月拉取区域内 15 m 拖曳表层漂流浮标质控观测，清洗异常值与单位后按年保存为 zstd 压缩的 Parquet 文件，无需账号。

## 数据表与用法

- `--dataset hourly`（`drifter_hourly_qc`，1h v2.01）与 `--dataset 6hour`（`drifter_6hour_qc`，6h 延时质控）。
- `--dataset auto`（默认）：启动时查询 ERDDAP 实时覆盖边界，目标年份超出 `drifter_hourly_qc` 覆盖终点时自动切换 `drifter_6hour_qc`。最新可用起止日期以 `-n` 实时查询结果为准。

```powershell
# 查询实时覆盖范围与路由方案（不创建目录）
python download_gdp_drifters.py 2022,2024-2025 -n

# 下载黑潮区带水帆漂流浮标（默认输出 data/gdp_drifters）
python download_gdp_drifters.py 2022,2024-2025 --bbox 137 160 23 41

# 强制使用 6h 数据表并保留无水帆样本
python download_gdp_drifters.py 2023-2024 --dataset 6hour --all-drifters -o data/gdp_6h
```

## 清洗与恢复

- 默认区域 `--bbox 137 160 23 41`（`W E S N`，经度跨日界线 `E > 180` 时自动拆分为两段 ERDDAP 查询合并并按 `ID + time` 去重），默认输出 `data/gdp_drifters`，文件命名 `GDP_<hourly|6hour>_<YYYY>.parquet`。
- 清洗规则：固定 `ID`/`WMO`/`typebuoy` 为字符串列避免跨月类型冲突；清除 `-999999` 等填充值；按表头单位统一将 `sst` 转为 `degree_C` 并过滤物理越界值（`sst` 保留 `[-5, 45] °C`，`err_sst` 保留 `[0, 20]`，`ve`/`vn` 保留 `[-10, 10] m/s`）。
- 水帆判断：根据 `drogue_lost_date` 计算布尔列 `drogue_status`，默认仅保留带水帆样本（`--all-drifters` 保留全部）；ERDDAP 缺失值视为仍在位（`True`），零值/`1970-01-01T00:00:00Z`（官方定义为状态不确定）及无法解析的异常日期统一置 `NaT` 并保守标记为 `False`。
- 按年写 `.part` 原子落盘，重跑自动跳过已有非空年份，`--overwrite` 强制重下，`--stop-on-error` 可在任一年份失败时立即停止。

## 替代方案与来源

- 若需按轨迹拉格朗日结构批量加载和分析全球 GDP 漂流浮标数据集，推荐使用官方合作生态工具 [clouddrift](https://clouddrift.org/)。
- 数据源：[NOAA AOML GDP ERDDAP](https://erddap.aoml.noaa.gov/gdp/erddap/index.html)。
