# CMEMS 多源融合海表盐度与密度（015_013）

脚本：[download_cmems_sss.py](../download_cmems_sss.py)。通过 Copernicus Marine Toolbox 服务端裁剪获取 L4 逐日或逐月海表盐度与密度，按自然年保存 NetCDF。需先运行 `copernicusmarine login`。

## 默认配置

- 产品：`MULTIOBS_GLO_PHY_S_SURFACE_MYNRT_015_013`（1993-01-01 起，0.125° 网格），采用现行活跃 `-m` 数据集 ID：
  - 日产品：`cmems_obs-mob_glo_phy-sss_my_multi_P1D-m`（MY）/ `cmems_obs-mob_glo_phy-sss_nrt_multi_P1D-m`（NRT）
  - 月产品：`cmems_obs-mob_glo_phy-sss_my_multi_P1M-m`（MY）/ `cmems_obs-mob_glo_phy-sss_nrt_multi_P1M-m`（NRT）
- 区域：`100 180 0 60`（西北太平洋，`W E S N`）。
- 变量：`sos sos_error dos dos_error sea_ice_fraction`。
- 来源与输出：`--source auto`（默认优先 MY，超出覆盖自动回退 NRT），输出至 `data/cmems_sss/CMEMS_SSS_SSD_<my|nrt>_<daily|monthly>_<开始日>_<结束日>.nc`。

## 常用命令

```powershell
# 联网估算单月日产品大小（不下载、不建目录）
python download_cmems_sss.py --start-date 2024-01-01 --end-date 2024-01-31 -n

# 下载 2020-2024 年默认区域与变量
python download_cmems_sss.py --start-date 2020-01-01 --end-date 2024-12-31 -o data/cmems_sss

# 下载月产品并指定 NRT 来源
python download_cmems_sss.py --start-date 2025-01-01 --end-date 2025-12-31 --frequency monthly --source nrt -o data/cmems_sss
```

常用特有参数：`--start-date`、`--end-date`（必填，首尾含）、`--frequency daily|monthly`、`--source auto|my|nrt`、`--dataset-version`（需配合 `my` 或 `nrt`）。

## 数据说明与参考

- `sos` 为海表实用盐度（1e-3），`dos` 为海表密度（kg/m³），`*_error` 为对应估计误差，`sea_ice_fraction` 为海冰覆盖率。
- `--source auto` 在 MY 未覆盖目标时段时自动切换 NRT；若需精准衔接 MY 截止日，可分两段显式指定 `--source my` 与 `--source nrt`。
- 官方产品：[MULTIOBS_GLO_PHY_S_SURFACE_MYNRT_015_013](https://data.marine.copernicus.eu/product/MULTIOBS_GLO_PHY_S_SURFACE_MYNRT_015_013/description)
- 用户手册：[CMEMS-MOB-PUM-015-013.pdf](https://documentation.marine.copernicus.eu/PUM/CMEMS-MOB-PUM-015-013.pdf)
