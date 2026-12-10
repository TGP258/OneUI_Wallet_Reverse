# 交通卡的客户端门禁

交通卡链路上的客户端关卡共四层：总门禁 `TransitUtils.L()`、旧卡迁移掩码
`TransitUtils.K()`、RTSM 设备准入、eSE/SKMS 返回码。前三层可在客户端覆盖，
第四层最终由服务端决定。另有一条容易被忽略的身份通道：`Build.MODEL`。

## 二、交通卡的几道关卡

## 第 1 层：中国交通卡总门禁 `TransitUtils.L()`

Wallet 日志里的 `isTransitSupportedCHN()` 在 `5.5.95` 中没有保留可读方法名，实际总门禁是：

```text
com.samsung.android.spay.vas.transportcard.utils.TransitUtils.L(): boolean
```

开关 `Restore China transit entry` 打开后，该方法执行前返回 `true`，恢复交通卡菜单、Deep Link 和部分 Activity 入口。不影响服务端的发卡资格判定。已在实体机验证：

```text
SpayRegionFix: TransitUtils.L -> true (experimental setting)
```

## 第 2 层：旧卡迁移掩码 `TransitUtils.K(4/0x40, ...)`

交通卡页面列出的是账号中可迁移的旧卡。点击某张卡时，`TransitSupportCardsActivity.G()` 的 `TRANSIFER` 分支依次调用 `K(4, instanceId)` 与 `K(0x40, instanceId)`。

`K()` 要求 `TransitUtils.t() == 1`、检查 `ro.boot.carrierid`、再读取 `instanceIdCommon` 对应的整数位掩码，只有 `requestedMask & storedMask != 0` 才返回 `true`。本机这两个存储位均为 `0`，所以必然失败并弹 `transfer_not_support_dialog_descr`。

开关 `Fake transfer eligibility` 打开后，仅当第一个参数为 `4` 或 `0x40` 时返回 `true`，其他 `K()` 调用不受影响。

## 第 3 层：RTSM 设备准入

绕过前两层后，点击琴岛通、上海交通卡或泉城通都会进入真实下载链，服务端按型号拒绝：

```text
[RTsmIface] startScript, cmd: createAMSD
[HttpUtil] apdu_code=SPTSM3N2009
[HttpUtil] apdu_msg="[R-SDK] access control failed:SM-S911B"
[KeweiManager] create AMSD result:[30000005]
```

同一条链上 eSE 本身是通的：

```text
[EseController] isSPayESEServiceEnabled() : true
[SKMSUtils] ***** SEService is connected
ESEFramework: eseLoad() SCP03 SUPPORT
```

所以主因不是 eSE 不可用，而是服务端不认 `SM-S911B`。开关 `Spoof device model as SM-S9110` 打开后，模块在设备身份这条链上做全覆盖：

| 位置 | 行为 |
| --- | --- |
| `RTsmIfaceManager.init(Context, String, ...)` | 第 2 个参数（型号）改为 `SM-S9110` |
| `HttpUtil.a(...)` 返回的请求头 Map | `x-sptsm-model` 改为 `SM-S9110` |
| `Build.MODEL`（进程内静态字段） | 改为 `SM-S9110` |
| `ro.product.model` / `ro.product.model_for_attestation` / `ro.product.odm.model` / `ro.product.vendor.model` / `ro.product.vendor_dlkm.model` / `ro.product.system.model` / `ro.product.system_dlkm.model` / `ro.product.system_ext.model` / `ro.product.product.model` / `ro.product.bootimage.model` | 改为 `SM-S9110` |
| `ro.boot.sales_code` / `persist.audio.sales_code` | 改为 `CHC` |

`ro.product.board` 是 `kalama`（SM8550 平台），国行与外版一致，因此**不覆盖**。

## 第 4 层：eSE / SKMS 返回码

开关 `Spoof eSE result code` 打开后，模块 hook SKMS 客户端代理：

```text
com.skms.android.agent.SKMSAgent$Stub$Proxy.jobExecutorManager(...): String
```

凡是返回值里包含 eSE 错误码 `90202009` 的，替换成成功码 `00000001`。这是**只改 Wallet 进程内看到的返回值**，真实 eSE 不会被修改，也不会伪造 CPLC、SE 证书或 TSM 成功结果。

注意：实体机上观测到的 `jobExecutorManager()` 返回值并不总是错误码，例如：

```text
SpayRegionFix: SKMS jobExecutorManager raw result: true
```

模块会在开关打开时把首次拿到的原始返回值打印出来，用来确认匹配方式是否正确。若真实返回值是 JSON 之类的复合结构，代码用 `contains` + `replace` 处理，不是全等比较。

## 2.13 身份伪装补全：Build.MODEL 是被漏掉的第四条通道（2026-11-22）

之前三条通道（属性 / 请求体 / 请求头）都被证实"无效"，真正原因这次挖清了：
**`x-smps-model-id` 和 URL 查询参数 `modelName` 读的是 `android.os.Build.MODEL` 静态字段**，
`CommonSdkUtils.d()` 首次调用时把它缓存进静态字段 `c`，此后所有请求都用缓存值：

```java
// CommonSdkUtils.d()
if (TextUtils.isEmpty(CommonSdkUtils.c)) { CommonSdkUtils.c = Build.MODEL; }
```

resetprop 改不动它（进程启动时已缓存），Xposed 的静态字段覆盖则可以。但模块原有的
`spoofBuildModel()` 只挂在 RTSM init 钩子里——**触发太晚**，`CommonSdkUtils.c` 早已缓存。

修复：新增 `installEarlyBuildModelHook()`，挂在 `Instrumentation.callApplicationOnCreate`
的 before（此时 Application Context 已就绪、ContentProvider 已安装、而 Wallet 业务代码
一行未跑），开关开启时第一时间把 `Build.MODEL` 改为 SM-S9110。新增设置项 `build_model`
（留空 = SM-S9110）。

**实测生效**（Volley 出口探针）：

| 通道 | 之前 | 之后 |
| --- | --- | --- |
| `wallet-enabler?modelName=` | SM-S911B | **SM-S9110** |
| `managers?...&modelName=` | SM-S911B | **SM-S9110** |
| `initialization?...modelName=` | SM-S911B | **SM-S9110** |
| `x-smps-model-detail-id` | SM-S911BLIEEGY | **SM-S9110ZKDCHC** |
| `x-smps-sales-cd` | — | **CHC** |

效果立竿见影：**3010 "Can't find useable device type" 彻底消失**，
`init RTsmIfaceManager Result: resultCode: 0 (init success!)`，流程第一次推进到
`createSSD → putKeyARACIns`。
