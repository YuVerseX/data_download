# CMEMS ARMOR3D 三维温盐流与混合层深度（015_012）

脚本：[download_armor3d.py](../download_armor3d.py)。通过 Copernicus Marine Toolbox 服务端裁剪获取 ARMOR3D L4 多源融合三维温盐、地转流与混合层深度，默认按 MY/NRT 整段（`--chunk stream`）保存 NetCDF 以最小化远端 Zarr 分块传输量。需先运行 `copernicusmarine login`。

## 默认配置

- 产品：`MULTIOBS_GLO_PHY_TSUV_3D_MYNRT_015_012`（1993-01-01 起，0.125° 水平网格，50 个标准深度层），采用现行活跃 `-m` 数据集 ID：
  - 日产品：`cmems_obs-mob_glo_phy_my_0.125deg_P1D-m`（MY）/ `cmems_obs-mob_glo_phy_nrt_0.125deg_P1D-m`（NRT）
  - 月产品：`cmems_obs-mob_glo_phy_my_0.125deg_P1M-m`（MY）/ `cmems_obs-mob_glo_phy_nrt_0.125deg_P1M-m`（NRT）
- 区域：`100 180 0 60`（西北太平洋，`W E S N`）。
- 变量：`to so ugo vgo mlotst`（可选加 `zo`）。
- 分片与来源：默认 `--chunk stream`、`--source auto` 与 `--service auto`（启动时自动查询 MY 覆盖截止日并在截止日处拆分为 MY 与 NRT 两段，跨度 `>= 90` 天自动走 `arco-time-series`，相对按月拉取节省约 4 倍网络流量），输出至 `data/armor3d/ARMOR3D_<my|nrt>_<daily|monthly>_<开始日>_<结束日>.nc`。

## 常用命令

```powershell
# 联网估算黑潮延伸区（外扩 0.25° 缓冲、0-1250 m）2024-2025 整段路由与体积（不下载、不建目录）
python download_armor3d.py --start-date 2024-01-01 --end-date 2025-12-31 --bbox 137.75 159.50 23.75 40.25 -z 0 -Z 1250 -n

# 正式下载黑潮延伸区 2024-2025 逐日三维场（仅 2 个文件：MY 2024-01..2025-06 + NRT 2025-07..2025-12，压缩级别 4）
python download_armor3d.py --start-date 2024-01-01 --end-date 2025-12-31 --bbox 137.75 159.50 23.75 40.25 -z 0 -Z 1250 --compression 4 -o data/armor3d

# 若网络不稳定想拆更细，可改用 --chunk yearly（仍自动在 MY 截止日拆分）或 --chunk monthly
python download_armor3d.py --start-date 2024-01-01 --end-date 2025-12-31 --chunk yearly --bbox 137.75 159.50 23.75 40.25 -z 0 -Z 1250 --compression 4 -o data/armor3d
```

常用特有参数：`--start-date`、`--end-date`（必填，首尾含）、`--chunk stream|yearly|monthly`、`--service auto|arco-time-series|arco-geo-series`、`-z/--min-depth`、`-Z/--max-depth`、`--frequency daily|monthly`、`--source auto|my|nrt`、`--dataset-version`（需配合 `my` 或 `nrt`）。

## 数据说明与参考

- `to` 为三维海水位温（°C，注意不同于 GLORYS 的 `thetao`），`so` 为三维实用盐度（PSU），`ugo`/`vgo` 为三维地转流速（m/s），`mlotst` 为混合层深度（m），`zo` 为三维位势高度（m）。
- ARMOR3D 水平网格为 `0.125°`；若后续需双线性插值到更细网格（如 `1/12°`），建议 `--bbox` 四周外扩约 `0.25°`、`-Z` 略大于目标最深评估层以防边界缺测。
- 官方产品：[MULTIOBS_GLO_PHY_TSUV_3D_MYNRT_015_012](https://data.marine.copernicus.eu/product/MULTIOBS_GLO_PHY_TSUV_3D_MYNRT_015_012/description)
- 用户手册：[CMEMS-MOB-PUM-015-012.pdf](https://documentation.marine.copernicus.eu/PUM/CMEMS-MOB-PUM-015-012.pdf)
