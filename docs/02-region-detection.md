# 地区识别链路与初始化阻塞

钱包的服务区域判定分散在至少四处：`CountryISOSelector`、`ServiceTypeTable`、
`SpayCommonUtils` 与系统属性、运营商 ISO。本机（埃及销售代码 `EGY`）被判定为 `US`，
与 `CN` 服务类型冲突，导致 GLD 服务地址请求返回空、初始化界面点击无响应。

## 一、地区问题与修复

修复前，Samsung Wallet 把服务类型识别为 `CN`，但国家选择器把 `EG` 对应的服务区域算成了 `US`，两者不一致导致 GLD 服务地址请求失败，初始化界面点击无响应：

```text
[CountryISOSelector] current country iso = EG
[SpayCommonUtils] current Service Type is CN
[SpayCommonUtils] current Device's region is US
[SpayCommonUtils] serviceType is not the same with device
resultString is empty.
requestGldGetServerUrl error
```

调用链：

```text
ServiceTypeManager.b() -> CN
CountryISOSelector.d(context) -> EG
ServiceTypeTable.b("EG") -> US
CN != US
```

因此只改系统设置里的 CSC，或只 hook 一个 Java 层国家方法，不一定能覆盖 Wallet 动态加载 DEX 中的实际判断。

## 修复方式

在 `com.samsung.android.spay`、`com.samsung.android.spayfw`、`com.samsung.android.samsungpay.gear` 三个进程内：

**1. 覆盖进程内系统属性**（hook `android.os.SystemProperties.get` / `android.os.SemSystemProperties.get` 中返回 `String` 的重载）

| 属性 | 返回 |
| --- | --- |
| `ro.csc.sales_code` | `CHC` |
| `ril.sales_code` | `CHC` |
| `ro.csc.omcnw_code` | `CHC` |
| `ro.csc.official_csc` | `CHC` |
| `ro.csc.csc_code` | `CHC` |
| `ro.csc.country_code` | `CN` |
| `ro.csc.countryiso_code` | `CN` |
| `gsm.sim.operator.iso-country` | `cn` |
| `gsm.operator.iso-country` | `cn` |

**2. 覆盖 SIM 与网络国家 ISO**

hook `TelephonyManager.getSimCountryIso()` 与 `getNetworkCountryIso()`，均返回 `cn`。

**3. 覆盖动态 DEX 中的国家选择逻辑**

Wallet 的部分业务类不是启动时就加载，所以同时 hook `ClassLoader.loadClass(...)` 与 `BaseDexClassLoader.findClass(...)`，类加载完成后立即给以下类安装业务 hook：

- `com.samsung.android.spay.common.util.CountryISOSelector`
- `com.samsung.android.spay.vas.transportcard.utils.TransitUtils`
- `com.samsung.rtsm.iface.RTsmIfaceManager`
- `com.samsung.rtsm.net.HttpUtil`
- `com.skms.android.agent.SKMSAgent$Stub$Proxy`

**4. `ServiceTypeTable.b(String)` 兜底**

输入为 `EG` 或 `EGY` 时直接返回 `CN`。即使动态类 hook 因版本差异没命中，服务区域仍会被修正。

实体机实测结果：

```text
[SystemProperties] SIM country iso value = CN
[SpayCommonUtils] current Service Type is CN
[SpayCommonUtils] current Device's region is CN
```
