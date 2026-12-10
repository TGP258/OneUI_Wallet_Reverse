# OneUI Wallet Reverse

三星钱包（Samsung Wallet，`com.samsung.android.spay`）5.5.9x 的静态分析与实机验证记录。

目标只有一个：弄清**外版三星设备在中国区开通交通卡、银行卡、门卡时，究竟卡在哪一层**。
本仓库不提供绕过方案，只提供可复核的证据、可复现的工具与已证伪的假设清单。

![target](https://img.shields.io/badge/Wallet-5.5.95-1428A0)
![fw](https://img.shields.io/badge/Pay%20Framework-16.5.79-1428A0)
![platform](https://img.shields.io/badge/One%20UI-8-1428A0)
![docs](https://img.shields.io/badge/docs-7%20chapters-4C8C2B)
![license](https://img.shields.io/badge/license-MIT-green)

## 一句话结论

分界线不是「卡属于哪家 TSM」，而是：**这张卡的下卡流程，是否需要服务端为当前 eSE
现场生成会话密钥并注入 ARAC 密钥。**

需要（泉城通、上海通，经三星 SPTSM 下发）→ 失败于 `SPTSM3N2005 session generate failed`；
不需要（琴岛通、北京一卡通，走 app2app 预发卡或已有密钥关系）→ 成功。

## 交通卡链路

```mermaid
flowchart TD
    A[点选卡片] --> B{客户端门禁<br/>TransitUtils.L / K}
    B -- 拦截 --> X[入口/迁移被拦]
    B -- 放行 --> C[订单层<br/>makeorder]
    C --> D{服务端设备准入<br/>型号 / instanceId}
    D -- 拒绝 --> Y[3010 / 999 / N2001]
    D -- 放行 --> E{建域与密钥注入<br/>createAMSD → putKeyARACIns}
    E -- 服务端生成会话 --> Z[SPTSM3N2005]
    E -- 放行 --> F[APDU 下发<br/>startapdu / postapduresult]
    F --> G[activecard]
    G --> H[卡片可用]
    E -.失败残留.-> I[未完成订单<br/>IN_PROGRESS]
    I -.取消.-> J[PMT 500 / NFCOS 5902 / C2S Success]
```

## 已研究部分

| 主题 | 覆盖内容 | 状态 |
| --- | --- | --- |
| [架构与包结构](docs/01-architecture.md) | 12 个 dex、进程模型、交通卡关键类、六个发卡方管理器的方法差异 | 完成 |
| [地区识别](docs/02-region-detection.md) | `CountryISOSelector` / `ServiceTypeTable` / 属性链路、初始化阻塞成因 | 完成 |
| [交通卡门禁](docs/03-transit-gates.md) | `TransitUtils.L()`、`K(int,String)` 掩码、RTSM 准入、`Build.MODEL` 第四通道 | 完成 |
| [eSE 链路](docs/04-ese-chain.md) | SKMS attestation、`90202009`、`encryptedAllowList`、`SPTSM3N2005`、银联 `1000111207` | 完成 |
| [请求面](docs/05-api-and-orders.md) | 三套通道端点与 apiCode、字段命名差异、订单生命周期与取消实测 | 完成 |
| [工具](docs/06-tooling.md) | `dexlocate.py`、`dex_api_map.py`、指令宽度表实现要点 | 完成 |
| [时间线](docs/07-timeline.md) | 七个阶段、变量分离实验、八条被证伪的假设 | 完成 |

## 关键发现

1. **地区判定是四处叠加的**。`CountryISOSelector`、`ServiceTypeTable`、运营商 ISO、
   系统属性各自参与判定，只改一处不足以恢复初始化。

2. **型号有四条通道**。RTSM `init` 参数、`HttpUtil` 请求头、进程内 `Build.MODEL`、
   `ro.product.*` 系列属性。前两条生效后服务端仍看到真实型号，补全后 `3010` 才消失。

3. **`90202009` 的根因在 SKMS 后端**，不是 eSE 不可用。SKMS 侧发起 attestation 时，
   第二步 `CONTINUEATTESTATION` 返回 `90202009`；后端未下发 `encryptedAllowList`。

4. **`SPTSM3N2005` 时服务端未下发任何 APDU**（`commands=[]`）。客户端全程未触碰芯片，
   是服务端在生成会话密钥时拒绝——这一点排除了「本地 eSE 写失败」的解释。

5. **发卡方管理器的方法集不同**。`BeijingTsmManager` 仅 10 个方法，走 app2app 预发卡；
   `KeweiTsmManager` 41 个方法，含 `enroll` / `deleteSSD` / `createSSD` 全集。这是
   「同一账号内不同卡结果不同」的代码级原因。

6. **订单取消没有通用通道**。同一笔订单：PMT（4021）返回 500、NFCOS（4503）返回
   `5902 Order status is illegal`、C2S（5017）返回 `TRANSCARD_CMN_0000 Success`。

7. **字段命名不一致**。PMT 用下划线（`instance_id` / `tsm_id` / `order_no`），
   NFCOS 与 C2S 用驼峰（`instanceId` / `tsmId` / `orderNo`）。混用会使服务端取到空值。

## 分析方法

静态侧不依赖 jadx 或 apktool，直接解析 dex 二进制；动态侧用 `logcat` 与 SKMS HTTP
探针交叉验证。

```bash
# 端点 → 类 / 方法 / apiCode
python tools/dex_api_map.py <dex-dir> --format md --out api-map.md

# 指定字符串的引用点与同方法常量
python tools/dexlocate.py
```

工具的局限与实现要点见 [docs/06-tooling.md](docs/06-tooling.md)。

## 边界

- 结论基于 `SM-S911B`（One UI 8，Wallet 5.5.95）单机实测，不同 CSC、不同 Wallet
  版本的方法名与错误码可能变化。
- 未做服务端侧验证。涉及服务端内部状态（如 `encryptedAllowList` 为何被扣发）的部分
  只能给出行为级证据，不能给出实现级证明。
- 仓库不含 APK、dex、卡密钥或任何可复现的支付数据。

## 关联项目

- [SamsungPayFix](https://github.com/TGP258/SamsungPay_Fix)：基于本仓库结论实现的
  LSPosed 模块，负责地区修正与设备身份伪装。

## 免责声明

本项目为互操作性与故障诊断研究，仅用于自有设备。不得用于伪造支付凭证、绕过
发卡方风控或侵犯他人账户。引用其中的错误码与端点时请保留出处。

## 许可

MIT License，见 [LICENSE](LICENSE)。
