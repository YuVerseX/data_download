# ERA5 单层数据

脚本：[download_era5.py](../download_era5.py)。按日历月从 Copernicus CDS 下载区域 ERA5 单层数据，支持逐小时（`--mode hourly`，默认）和官方逐日平均（`--mode daily`）。使用前需按 [CDS API 指南](https://cds.climate.copernicus.eu/how-to-api) 配置 `%USERPROFILE%\.cdsapirc` 并在官网接受对应数据集条款。

## 用法示例

```powershell
# 查看下载计划与首个请求（离线，不创建目录）
python download_era5.py --start-date 2020-02-28 --end-date 2020-03-01 --bbox 110 112 10 12 -v u10 v10 msl -n

# 下载逐小时风与气压（默认输出 data/era5）
python download_era5.py 2023-2024 -v u10 v10 msl -o data/era5_wind

# 下载 CDS 官方逐日平均大气强迫（默认 12 变量，UTC 日界线）
python download_era5.py --mode daily 2020-2024 -o data/era5_daily
```

## 模式与默认变量

- `--mode hourly`（`reanalysis-era5-single-levels`）：默认 `u10 v10 msl sshf slhf ssr str`；`-v` 支持短名 `u10 v10 msl sshf slhf ssr str ewss nsss e tp` 或任意完整 CDS 变量名。
- `--mode daily`（`derived-era5-single-levels-daily-statistics`）：支持 `--time-zone`（如 `utc+08:00`）与 `--frequency`（`1_hourly`/`3_hourly`/`6_hourly`），`-v` 支持按日均通量率映射短名（如 `sshf`/`slhf`/`ssr`/`str`/`tp`/`e`/`t2m`/`d2m`/`siconc`）或完整 CDS 变量名，默认下载 12 个大气强迫变量：

| CDS 变量名 | 含义 | 单位 |
| --- | --- | --- |
| `10m_u_component_of_wind` / `10m_v_component_of_wind` | 10 m 纬向/经向风 | m s-1 |
| `2m_temperature` / `2m_dewpoint_temperature` | 2 m 气温 / 露点温度 | K |
| `mean_sea_level_pressure` | 海平面气压 | Pa |
| `mean_total_precipitation_rate` / `mean_evaporation_rate` | 总降水率 / 蒸发率 | kg m-2 s-1 |
| `mean_surface_sensible_heat_flux` / `mean_surface_latent_heat_flux` | 感热 / 潜热通量 | W m-2 |
| `mean_surface_net_short_wave_radiation_flux` / `mean_surface_net_long_wave_radiation_flux` | 地表净短波 / 净长波辐射 | W m-2 |
| `sea_ice_cover` | 海冰覆盖率 | 0–1 |

## 输出、符号与参考

- 默认区域 `--bbox 100 180 0 60`（顺序 `W E S N`），起始日期不早于 `1940-01-01`，默认输出 `data/era5`，按月保存为 `era5_<mode>_<起>_<止>.nc`；若 CDS 因混选瞬时量与累计量返回包含多个 `.nc` 的 ZIP，则原样保存为 `.zip`（单文件 ZIP 会自动解包为 `.nc`）。重跑自动校验文件头并跳过已有文件，`--overwrite` 强制重下并在 `.nc`/`.zip` 形态切换时自动清理旧后缀文件。
- 符号约定：热通量与辐射**向下为正**；蒸发通常为**负值**（水分离开地表），计算海洋 `P-E` 前须统一符号。`hourly` 中热量（J/m²）与风应力（N·s/m²）为前一小时累计量，计算 UTC 日均通量应取当天 01 时至次日 00 时共 24 个时次求和除以 86400。
- 近 3 个月内的日期可能包含尚未定稿的初步 ERA5T 数据，脚本会打印提示但不阻止下载。
- 若需大规模云端按变量/时间快速切片，可参考 Google Cloud 托管的 [ARCO-ERA5](https://github.com/google-research/arco-era5)（Zarr）。
- 官方文档：[ERA5 hourly](https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels) · [ERA5 daily statistics](https://cds.climate.copernicus.eu/datasets/derived-era5-single-levels-daily-statistics) · [ERA5 data documentation](https://confluence.ecmwf.int/spaces/CKB/pages/76414402/ERA5+data+documentation)。
