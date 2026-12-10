# 钱包架构与包结构

分析对象为 Samsung Wallet `com.samsung.android.spay` 5.5.95（配套 `com.samsung.android.spayfw`
16.5.79 与安全服务 `com.skms.android.agent`）。本节记录运行环境、APK 分包结构、
进程职责与交通卡相关的关键类，作为后续章节的索引。

## 分析环境

| 项目 | 值 |
| --- | --- |
| 设备 | Samsung `SM-S911B`（`dm1q`，平台 `kalama`） |
| Android | 17（API 37），One UI 8 |
| Samsung Wallet | `5.5.95` |
| Samsung Pay Framework | `16.5.79` |
| 原始 CSC / 国家 ISO | `EGY` / `EG` |
| 目标服务区域 | `CN`（国行 `SM-S9110`） |
| 分析方式 | 反编译 dex + 静态指令解析 + 实体机 logcat + SKMS HTTP 探针 |

## APK 结构

```text
spay.apk (233 MB)
├── classes.dex … classes12.dex     12 个 dex，合计约 357 MB
├── lib/arm64-v8a/                  原生库（RTSM SDK、eSE 桥接）
├── assets/                         168 个资源（卡面模板、城市配置、TLV 脚本）
└── AndroidManifest.xml             二进制 AXML
```

业务代码分包并不按功能域组织，同一个业务模块的类会分散在多个 dex 中。定位接口
常量时不能只查单个 dex，应遍历全部 `classes*.dex`（`tools/dex_api_map.py` 已按此实现）。

## 进程模型

| 进程 | 包 | 职责 |
| --- | --- | --- |
| 主进程 | `com.samsung.android.spay` | 钱包 UI、卡片管理、交通卡业务、网络请求发起 |
| 框架库 | `com.samsung.android.spayfw` | 以库形式加载进主进程，提供 Token/支付核心能力 |
| 安全服务 | `com.skms.android.agent:remote` | eSE 访问、设备认证（attestation）、密钥下发 |
| 支付鉴权 | `com.samsung.android.spayauth` | 生物识别/支付确认（按需拉起） |

SKMS 运行在 `system` uid 下，访问 eSE 的能力不在钱包进程内。这一点决定了任何
eSE 层面的拦截都必须进入 SKMS 作用域，仅 hook 钱包进程无法观测 APDU。

## 交通卡相关关键类

| 类 | 作用 |
| --- | --- |
| `vas.transportcard.utils.TransitUtils` | 总门禁 `L()`、旧卡迁移掩码 `K(int, String)` |
| `vas.transportcard.TransitSupportCardsActivity` | 可迁移卡片列表与点击分发 |
| `vas.transportcard.controller.framework.AbstractTsmManager` | 发卡方管理器基类，定义 70 个生命周期方法 |
| `...framework.snowball.SnowballTsmManager` | 雪球 TSM |
| `...framework.kewei.KeweiTsmManager` | 科翼/科伟 TSM |
| `...framework.fudan.FudanManagerV2` | 复旦微 TSM |
| `...framework.laser.LaserManagerV2` | 交通联合/激光 TSM |
| `...framework.beijing.BeijingTsmManager` | 北京市政一卡通（app2app 通道） |
| `vas.transportcard.utils.network.ApiRequesterSH` | NFCOS 通道请求（`shpmt/v1/nfcos/*`） |
| `vas.transportcard.utils.network.ApiCmnRequester` | C2S 通道请求（`transcardcmn/v1/c2s/*`） |
| `vas.transportcard.utils.network.ApiRequesterCallback` | 请求回调接口 |
| `com.samsung.rtsm.iface.RTsmIfaceManager` | RTSM/SPTSM SDK 入口，域名与型号在此注入 |
| `com.samsung.rtsm.iface.HttpUtil` | SPTSM 请求头组装（`x-sptsm-*`） |
| `com.samsung.android.spay.common.volleyhelper.CommonCIFRequest` | 加密请求体与 CIF 响应封装 |

## 发卡方管理器的方法差异

同一业务动作在不同发卡方下由不同实现承担，这是「同一账号内不同卡结果不同」的
代码级原因。方法集合对照：

| 管理器 | 方法数 | 是否含 `enroll` | 是否含 `deleteSSD` | 是否含 `app2app*` |
| --- | ---: | --- | --- | --- |
| `BeijingTsmManager` | 10 | 否 | 否 | 是（`app2appPreIssueCard` / `app2appDeleteCard` / `app2appTopup`） |
| `SnowballTsmManager` | 27 | 是 | 否 | 否 |
| `LaserManagerV2` | 23 | 是 | 否 | 否 |
| `KeweiTsmManager` | 41 | 是 | 是 | 是 |
| `FudanManagerV2` | 27 | 是 | 是 | 否 |

`BeijingTsmManager` 只有 10 个方法，走的是应用间（app2app）预发卡 + 激活，不经过
`createSSD` / `putKey` 的建域流程；`KeweiTsmManager` 与 `FudanManagerV2` 具备完整的
建域与删域方法。两条路径对 eSE 的要求不同，详见 [04-ese-chain.md](04-ese-chain.md)。
