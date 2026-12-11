# data_download

海洋与大气科研数据下载脚本集，每个数据源对应一个独立脚本。所有命令在仓库根目录运行，完整参数见 `python <脚本名> --help`，各数据源的官方工具与开源替代见 [docs/download_references.md](docs/download_references.md)。

## 脚本清单

| 数据集 | 脚本 | 说明文档 | 数据源与获取方式 | 默认输出目录 |
| --- | --- | --- | --- | --- |
| GLORYS12V1 逐日再分析 | [download_glorys.py](download_glorys.py) | [docs/glorys.md](docs/glorys.md) | CMEMS `001_030` · Toolbox 服务端裁剪 | `data/glorys` |
| GLORYS12V1 静态网格 | [download_glorys_static.py](download_glorys_static.py) | [docs/glorys.md](docs/glorys.md) | CMEMS `001_030` static · Toolbox 服务端裁剪 | `data/glorys_static` |
| DUACS L4 海平面与地转流 | [download_duacs.py](download_duacs.py) | [docs/duacs.md](docs/duacs.md) | CMEMS `008_047` · Toolbox 服务端裁剪 | `data/duacs` |
| CMEMS L3 沿轨 1 Hz SLA | [download_cmems_sla_l3.py](download_cmems_sla_l3.py) | [docs/cmems_sla_l3.md](docs/cmems_sla_l3.md) | CMEMS `008_062` · Toolbox 下载全球日文件后本地裁剪为 Parquet | `data/cmems_sla_l3` |
| CMEMS L4 盐度与密度 | [download_cmems_sss.py](download_cmems_sss.py) | [docs/cmems_sss.md](docs/cmems_sss.md) | CMEMS `015_013`（MY/NRT）· Toolbox 服务端裁剪 | `data/cmems_sss` |
| CMEMS ARMOR3D 三维温盐流 | [download_armor3d.py](download_armor3d.py) | [docs/armor3d.md](docs/armor3d.md) | CMEMS `015_012`（MY/NRT）· Toolbox 服务端裁剪 | `data/armor3d` |
| OSTIA REP L4 SST | [download_ostia_rep.py](download_ostia_rep.py) | [docs/ostia_rep.md](docs/ostia_rep.md) | CMEMS `010_011` · Toolbox 服务端裁剪 | `data/ostia_rep` |
| GHRSST MUR L4 SST | [download_mur_sst.py](download_mur_sst.py) | [docs/mur_sst.md](docs/mur_sst.md) | NASA PO.DAAC v4.1 · CMR + OPeNDAP (DAP4) 服务端裁剪 | `data/mur_sst` |
| NOAA ACSPO L3S SST | [download_acspo_l3s.py](download_acspo_l3s.py) | [docs/acspo_l3s.md](docs/acspo_l3s.md) | NASA PO.DAAC v2.81 · CMR + OPeNDAP (DAP4) 服务端裁剪 | `data/acspo_l3s` |
| REMSS 微波 L3U SST | [download_remss_mw_sst.py](download_remss_mw_sst.py) | [docs/remss_mw_sst.md](docs/remss_mw_sst.md) | NASA PO.DAAC AMSR2/GMI · CMR + HTTPS 全球日文件本地裁剪 | `data/remss_mw_sst` |
| RSS CCMP V3.1 海表风场 | [download_ccmp.py](download_ccmp.py) | [docs/ccmp.md](docs/ccmp.md) | RSS 公开 HTTPS · 全球日文件本地裁剪（可选 UTC 日均） | `data/ccmp` |
| ESA CCI SSS v5.5 | [download_cci_sss.py](download_cci_sss.py) | [docs/cci_sss.md](docs/cci_sss.md) | CEDA THREDDS · OPeNDAP (`netCDF4`) 服务端裁剪 | `data/cci_sss` |
| ERA5 单层再分析 | [download_era5.py](download_era5.py) | [docs/era5.md](docs/era5.md) | Copernicus CDS · API 服务端裁剪（`hourly` / `daily`） | `data/era5` |
| Argo 剖面观测 | [download_argo.py](download_argo.py) | [docs/argo.md](docs/argo.md) | Ifremer GDAC · 公开索引筛选 + 剖面并发下载 | `data/argo` |
| NOAA GDP 15 m 漂流浮标 | [download_gdp_drifters.py](download_gdp_drifters.py) | [docs/gdp_drifters.md](docs/gdp_drifters.md) | NOAA AOML ERDDAP · TableDAP 服务端筛选并输出 Parquet | `data/gdp_drifters` |
| SCSORA 南海逐日再分析 | [download_scsora.py](download_scsora.py) | [docs/scsora.md](docs/scsora.md) | HelloSea 公开 HTTPS · 整年原件（Range + ETag 续传） | `data/scsora` |

## 安装与快速开始

```powershell
conda create -n data_download python=3.12
conda activate data_download
python -m pip install -r requirements.txt

# 先用 -n 预检查（不下载数据，不创建输出目录）
python download_cci_sss.py --start-date 2020-01-01 --end-date 2020-01-05 -n

# 确认计划后再实际下载
python download_cci_sss.py --start-date 2020-01-01 --end-date 2020-01-05 -o data/cci_sss
```

完整依赖说明见 [requirements.txt](requirements.txt)，数据与凭据忽略规则见 [.gitignore](.gitignore)。

## 统一 CLI 约定

所有脚本遵循以下共用规则，单产品文档仅补充各自特有参数：

- **区域范围 `--bbox W E S N`**：空格分隔 4 个浮点数，统一校验 `-180 <= W < E <= 360`、`E - W <= 360` 且 `-90 <= S < N <= 90`。其中 `download_mur_sst.py`、`download_acspo_l3s.py`、`download_cci_sss.py` 的 OPeNDAP 经度轴为 `[-180, 180]`，单段服务端裁剪不支持 `E > 180`；`download_gdp_drifters.py` 跨日界线时自动拆分为两段 ERDDAP 查询合并；`download_scsora.py` 下载整年原件，不提供 `--bbox`。
- **输出目录 `-o/--output`**：所有脚本均兼容 `--output-dir` 并支持 `~` 路径展开，默认写入 `data/<dataset>`。更换区域、变量、深度或模式时请使用独立目录，避免与已有文件混用。
- **并发参数 `-j/--jobs`**：支持并发下载的脚本统一使用 `-j/--jobs` 控制线程数（范围见下文并发对照表，越界报参数错误）。
- **跳过与覆盖 `--overwrite`**：重跑同一命令时自动校验并跳过已有有效文件；传入 `--overwrite` 强制重下并覆盖。
- **预检查 `-n/--dry-run`**：仅输出任务计划或体积估算，不下载数据正文，且**不创建输出目录**。
- **退出码**：`0` 全部成功，`1` 认证失败、下载失败、缺依赖或源站缺日，`2` 参数错误，`130` 用户 `Ctrl+C` 中断。
- **原子落盘与单实例**：下载均先写入同卷临时文件（`.part` 或同目录临时子目录），校验通过后原子替换正式文件。**同一输出目录同一时间仅运行一个实例**，避免临时文件与目标文件竞争。
- **代理配置**：统一读取标准环境变量 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`、`NO_PROXY`（无单独的 `--proxy` 参数）。PowerShell 示例：

```powershell
# 启用代理（仅作用于当前终端会话，按本机端口修改）
$env:HTTP_PROXY = 'http://127.0.0.1:10808'
$env:HTTPS_PROXY = $env:HTTP_PROXY
$env:ALL_PROXY = $env:HTTP_PROXY
$env:NO_PROXY = 'localhost,127.0.0.1,::1'

# 切换直连（NO_PROXY='*' 可避免 Python 继承 Windows 系统代理）
Remove-Item Env:HTTP_PROXY,Env:HTTPS_PROXY,Env:ALL_PROXY -ErrorAction SilentlyContinue
$env:NO_PROXY = '*'
```

## 认证配置

| 认证体系 | 适用脚本 | 配置方式 |
| --- | --- | --- |
| Copernicus Marine (CMEMS) | `download_glorys.py`、`download_glorys_static.py`、`download_duacs.py`、`download_cmems_sla_l3.py`、`download_cmems_sss.py`、`download_armor3d.py`、`download_ostia_rep.py` | 注册 CMEMS 账号后执行 `copernicusmarine login` |
| NASA Earthdata | `download_mur_sst.py`、`download_acspo_l3s.py`、`download_remss_mw_sst.py` | 在 [Earthdata Login](https://urs.earthdata.nasa.gov) 生成 Bearer token，按优先级读取：`--token-file` > 环境变量 `EARTHDATA_TOKEN` > `~/.edl_token` |
| Copernicus CDS (API v2) | `download_era5.py` | 注册 CDS 账号并在数据集页面接受条款，按 [CDS API 指南](https://cds.climate.copernicus.eu/how-to-api) 配置 `~/.cdsapirc`（v2 Personal Access Token，填写 `url` 与 `key`） |
| 公开免认证 | `download_ccmp.py`、`download_cci_sss.py`、`download_argo.py`、`download_gdp_drifters.py`、`download_scsora.py` | 无需账号或凭据 |

## `-n/--dry-run` 行为对照

所有脚本在 `-n/--dry-run` 下均不下载数据正文、不创建输出目录，但联网行为分为离线与元数据查询两类：

| 脚本 | 联网状态 | `-n/--dry-run` 实际操作 |
| --- | --- | --- |
| `download_era5.py` | 离线 | 打印分月计划、未压缩体积估算与首个 CDS 请求体，不读取 `.cdsapirc`、不提交任务 |
| `download_glorys.py`、`download_glorys_static.py`、`download_duacs.py`、`download_cmems_sss.py`、`download_armor3d.py`、`download_ostia_rep.py` | 联网（需 CMEMS 登录） | 调用 Toolbox `subset(..., dry_run=True)` 查询远端元数据并估算下载体积 |
| `download_cmems_sla_l3.py` | 联网（需 CMEMS 登录） | 调用 Toolbox `get(..., dry_run=True)` 列出匹配卫星的全球日文件数量与总大小 |
| `download_mur_sst.py`、`download_acspo_l3s.py`、`download_remss_mw_sst.py` | 联网（公开 CMR，不验 token） | 查询 NASA CMR granule 清单并汇总待处理文件数 |
| `download_ccmp.py` | 联网（公开） | 查询 RSS 月目录并统计可用天数与缺失日期 |
| `download_cci_sss.py` | 联网（公开） | 查询 CEDA THREDDS XML 目录并统计可用天数与缺失日期 |
| `download_argo.py` | 条件联网（公开） | 本地存在 7 天内有效索引时离线复用；否则临时拉取全局压缩索引（数十 MiB，退出后自动清理）并输出统计 |
| `download_gdp_drifters.py` | 联网（公开） | 查询 AOML ERDDAP `allDatasets` 实时覆盖范围并打印各年份路由方案 |
| `download_scsora.py` | 联网（公开） | 向源站发送 HTTP `HEAD` 查询年度文件大小与本地续传进度 |

## 并发、下载量与恢复

下表标明了各脚本的并发能力与实际网络传输范围。注意标记为**先下全球/整文件**的脚本，网络流量远大于本地裁剪后的输出体积，需预留临时空间。

| 脚本 | 并发能力 | 传输范围与体积特征 | 中断与重跑恢复 |
| --- | --- | --- | --- |
| `download_glorys.py` | 串行（按月/年文件） | 服务端按 bbox/变量/深度裁剪 | 校验非空文件跳过；单月失败可重跑补齐 |
| `download_glorys_static.py` | 串行（3 个静态文件） | 服务端按 bbox 裁剪 | 校验非空文件跳过 |
| `download_duacs.py` | 串行（按年文件） | 服务端按 bbox/变量裁剪 | 校验非空文件跳过 |
| `download_cmems_sla_l3.py` | 串行（按卫星×年份） | **先下全球 1 Hz 日文件**至临时目录，裁剪合并为 Parquet 后清理 | 校验已有 Parquet 核心列非空可读后跳过 |
| `download_cmems_sss.py` | 串行（按年文件） | 服务端按 bbox/变量裁剪 | 校验非空文件跳过；`auto` 自动从 MY 回退 NRT |
| `download_armor3d.py` | 串行（按 MY/NRT 整段或年/月） | 服务端按 bbox/变量/深度裁剪（长时段自动选 `arco-time-series` 降流量） | 校验非空文件跳过；`auto` 自动识别 MY 截止日并拆分 MY/NRT |
| `download_ostia_rep.py` | 串行（按月/年文件） | 服务端按 bbox/变量裁剪 | 校验非空文件跳过 |
| `download_mur_sst.py` | `-j/--jobs`（1–8，默认 4） | OPeNDAP 服务端裁剪 | `h5py` 校验结构后跳过；401/403 立即中止 |
| `download_acspo_l3s.py` | `-j/--jobs`（1–8，默认 4） | OPeNDAP 服务端裁剪 | `h5py` 校验结构后跳过；401/403 立即中止 |
| `download_remss_mw_sst.py` | `-j/--jobs`（1–12，默认 4） | **先下全球 L3U 日文件**，本地裁剪为压缩 NetCDF4 后清理 | 校验 SST 非空后跳过；401/403 立即中止 |
| `download_ccmp.py` | `-j/--jobs`（1–8，默认 4） | **先下全球 6h 日文件**，本地裁剪后清理（`--keep-global` 可保留） | 校验后跳过；缺日均时直接复用已有区域 6h 文件 |
| `download_cci_sss.py` | 串行（按日） | CEDA OPeNDAP 服务端裁剪 | 校验 8 变量非空后跳过；缺日告警并继续 |
| `download_era5.py` | 串行（按月） | CDS 服务端按 bbox/变量裁剪 | 校验 NetCDF/ZIP 文件头后跳过 |
| `download_argo.py` | `-j/--jobs`（1–16，默认 4） | 按匹配剖面拉取单个 `.nc`（另需下载全局索引） | 校验 `Content-Length`、gzip 完整性与 NetCDF/HDF5 魔数；失败项记入 `failed.txt` |
| `download_gdp_drifters.py` | 串行（按月查询、按年合并） | ERDDAP TableDAP 服务端时空筛选（跨日界线自动两段查询），按年存 Parquet | 校验已有年度 Parquet 非空可读后跳过 |
| `download_scsora.py` | 串行（按年） | **整年原件（约 172 GiB/年）**，无区域裁剪 | 保留 `.part` 并按 `Range` + `ETag` 断点续传 |
