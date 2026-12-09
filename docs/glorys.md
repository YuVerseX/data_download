# GLORYS12V1 全球海洋再分析

脚本：[download_glorys.py](../download_glorys.py)（逐日场）、[download_glorys_static.py](../download_glorys_static.py)（配套静态网格）。均通过 Copernicus Marine Toolbox 服务端裁剪下载，需先运行 `copernicusmarine login`。

## 逐日再分析（`download_glorys.py`）

- 数据集：`cmems_mod_glo_phy_my_0.083deg_P1D-m`（1993 年起，1/12°，50 层）。
- 默认区域：`105 125 0 25`（南海，`W E S N`），默认全深度。
- 默认变量：`thetao so uo vo zos`（位温 °C、盐度 1e-3、东/北向流速 m/s、海表高度 m）。
- 默认分片与输出：`--chunk monthly`，保存至 `data/glorys/GLORYS12V1_daily_YYYY_MM.nc`（`--chunk yearly` 保存为 `GLORYS12V1_daily_YYYY.nc`）。

```powershell
# 联网估算 2020 年单变量小区域大小（不下载、不建目录）
python download_glorys.py 2020 --bbox 110 111 10 11 -v zos -n

# 按月下载 2020-2022 年默认区域全深度
python download_glorys.py 2020-2022 -o data/glorys

# 按年下载并限制水深 0-500 m
python download_glorys.py 2020 --chunk yearly -z 0 -Z 500 -o data/glorys
```

月度文件无需合并，可直接用 `xarray` 按连续时间轴读取：

```python
import xarray as xr
ds = xr.open_mfdataset("data/glorys/GLORYS12V1_daily_2020_*.nc", combine="by_coords")
```

## 静态网格（`download_glorys_static.py`）

静态字段只需下载一次，不指定年份，默认跟随最新目录版本（可用 `--dataset-version` 固定）。

- 数据集：`cmems_mod_glo_phy_my_0.083deg_static`（50 层）。
- 默认区域：`105 125 0 25`（`W E S N`）。
- 输出至 `data/glorys_static/`，共三个文件：
  - `GLORYS12V1_static_bathy.nc`：`deptho`、`deptho_lev`、50 层 `mask`
  - `GLORYS12V1_static_coords.nc`：`e1t`、`e2t`、一维 50 层标准层厚 `e3t`
  - `GLORYS12V1_static_mdt.nc`：平均动力地形 `mdt`

```powershell
# 联网估算静态网格大小
python download_glorys_static.py --bbox 105 125 0 25 -n

# 下载全部三部分静态网格
python download_glorys_static.py --bbox 105 125 0 25 -o data/glorys_static
```

## 数据说明与参考

- `e3t` 为一维标准层厚，海底截断层的实际厚度需结合 `deptho` 计算；`mask` 与 `e3t` 的深度坐标存在微小浮点差异，组合使用时建议按层序对齐。
- 官方产品：[GLOBAL_MULTIYEAR_PHY_001_030](https://data.marine.copernicus.eu/product/GLOBAL_MULTIYEAR_PHY_001_030/description)（DOI: [10.48670/moi-00021](https://doi.org/10.48670/moi-00021)）
- 质量文档：[CMEMS-GLO-QUID-001-030.pdf](https://documentation.marine.copernicus.eu/QUID/CMEMS-GLO-QUID-001-030.pdf)
