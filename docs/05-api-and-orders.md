# 请求面：端点、apiCode 与订单生命周期

钱包的交通卡请求并行存在三套通道：PMT（`payment/v1.0/pmt/transit/*`）、
NFCOS（`shpmt/v1/nfcos/*`）与 C2S（`transcardcmn/v1/c2s/*`）。同一业务动作在
不同卡种下走不同通道，取消订单尤为明显：三条通道对同一笔订单的响应并不一致。
本节给出可复现的端点与接口码对照、请求体字段命名差异，以及实测响应。

## 通道与接口码

NFCOS 与 C2S 的对照来自 dex 静态解析（`tools/dex_api_map.py`）；PMT 的路径字符串
存在于 `classes12.dex`，但调用点通过常量池间接引用，接口码取自实体机请求日志。
两类来源在下表中已标注。

### NFCOS — `ApiRequesterSH`

| apiCode | 端点 | 方法 | 来源 |
| --- | --- | --- | --- |
| 4501 | `shpmt/v1/nfcos/biz/makeorder` | `v` | 静态 |
| 4502 | `shpmt/v1/nfcos/biz/getunfinishedorder` | `g` | 静态 |
| 4503 | `shpmt/v1/nfcos/biz/cancelorder` | `d` | 静态 |
| 4505 | `shpmt/v1/nfcos/tsm/startapdu` | `w` | 静态 |
| 4506 | `shpmt/v1/nfcos/tsm/postapduresult` | `FudanManagerV2.b` | 静态 |
| 4508 | `shpmt/v1/nfcos/biz/getorderdetail` | `i` | 静态 |
| 4509 | `shpmt/v1/nfcos/biz/getbizresult` | `u` | 静态 |

### C2S — `ApiCmnRequester`

| apiCode | 端点 | 方法 | 来源 |
| --- | --- | --- | --- |
| 5005 | `transcardcmn/v1/c2s/otp/request` | `a` | 静态 |
| 5006 | `transcardcmn/v1/c2s/otp/verification` | `b` | 静态 |
| 5007 | `transcardcmn/v1/c2s/order/apply` | `w` | 静态 |
| 5008 | `transcardcmn/v1/c2s/card/init-request` | `q` | 静态 |
| 5009 | `transcardcmn/v1/c2s/card/next-request` | `KeweiTsmManager.a` | 静态 |
| 5010 | `transcardcmn/v1/c2s/card/activation` | `c` | 静态 |
| 5017 | `transcardcmn/v1/c2s/order/cancel` | `d` | 静态 |

### PMT — `payment/v1.0/pmt/transit/*`

| apiCode | 端点 | 来源 |
| --- | --- | --- |
| 4019 | `payment/v1.0/pmt/transit/getunfinishedorder` | 实测日志 |
| 4021 | `payment/v1.0/pmt/transit/cancelorder` | 实测日志 |

同一命名空间下还存在 `makeorder`、`deletecard`、`startapduaction`、`nextapduaction`、
`getorderlist`、`getorderdetail`、`orderrefundapply`、`deviceeligibilitycheck`、
`activecard`、`auth-token`、`checkWaitTime`、`getinvoicecode`、`getpaymentstatus`、
`otprequest`、`otpverification`、`pushaction`，接口码未逐一确认。

## 请求体字段命名

三套通道的字段风格不同，混用会导致服务端取到空值：

| 通道 | 字段 |
| --- | --- |
| PMT | `instance_id`、`tsm_id`、`order_no`、`bill_type`（下划线） |
| NFCOS cancelorder | `tsmId`、`instanceId`、`orderNo`、`orderType="438"`（驼峰） |
| NFCOS getunfinishedorder | `tsmId`、`instanceId`、`orderType`（驼峰） |
| C2S order/cancel | `instanceId`、`tsmId`、`orderNo`（驼峰） |

`getunfinishedorder` 的 PMT 请求体示例（实测，泉城通，`tsm_id=908`）：

```json
{"instance_id":"A000000632010105535A4B5700000531","bill_type":5,"tsm_id":"908"}
```

响应：

```json
{"order_no":"SJ261028155631319000157932523804","city_code":"00000531",
 "bill_type":5,"order_status":"IN_PROGRESS",
 "instance_id":"A000000632010105535A4B5700000531"}
```

## 订单生命周期

```text
点选卡片
  └─ makeorder ──────────────► 服务端建单（order_no）
       ├─ startapdu / postapduresult 循环（APDU 下发 → eSE 执行 → 回传结果）
       ├─ activecard（激活）
       └─ 任一步失败 ─────────► 订单保持 IN_PROGRESS，进入「未完成订单」
下次进入卡片页
  └─ getunfinishedorder ─────► 返回未完成订单 → 客户端续做或提示「下载失败」
```

失败订单不会自动释放。客户端可见的表现是卡片停在「下载失败 / 重试」状态，
而钱包 UI 不提供删除入口（卡片详情页右上角菜单仅有「客服」）。

## 取消订单的三条通道（实测）

对同一笔泉城通订单（`order_no=SJ261028155631319000157932523804`，`tsm_id=908`），
分别经三条通道发送取消请求：

| 通道 | apiCode | 服务端响应 |
| --- | --- | --- |
| PMT transit cancelorder | 4021 | `PMT5N9999`（HTTP 500，内部错误） |
| NFCOS cancelorder | 4503 | `5902 Order status is illegal` |
| C2S order/cancel | 5017 | `TRANSCARD_CMN_0000 Success` |

C2S 通道返回成功后，再次调用 `getunfinishedorder` 返回空对象 `{}`，服务端订单
已移除。但钱包本地仍渲染该卡片条目——条目来自本地卡片缓存，与订单状态解耦，
需重新同步后才会消失。

结论：能取消订单的通道与卡种绑定，不存在一条通用通道。对以 PMT 通道下单的卡
（如泉城通），有效的取消通道反而是 C2S（5017）。

## 拦截面（可观测点）

| 作用域 | 类与方法 | 时机 | 用途 |
| --- | --- | --- | --- |
| `spay` | `SystemProperties.get(String)` / `SemSystemProperties.get(String)` | before | 属性覆盖 |
| `spay` | `TelephonyManager.getSimCountryIso()` / `getNetworkCountryIso()` | before | 地区 |
| `spay` | `CountryISOSelector.d(...)` / `b(...)` | before | 地区 |
| `spay` | `ServiceTypeTable.b(String)` | before | 服务类型 |
| `spay` | `TransitUtils.L()` / `K(int, String)` | before | 交通卡门禁 |
| `spay` | `RTsmIfaceManager.init(Context, String, String, Env, String)` | before | RTSM 型号注入 |
| `spay` | `HttpUtil.a(String, String, String, String)` → `Map` | before/after | 请求头 |
| `spay` | `SKMSAgent$Stub$Proxy.jobExecutorManager(...)` → `String` | after | eSE 返回码 |
| `spay` | `CommonRequester` / `ApiRequesterSH` 请求方法 | before/after | 请求体与 apiCode |
| `spay` | `wl1.x(CommonRequester, JSONObject, int, callback, String)` | before/after | 实际发送点 |
| `spay` | `CommonRequester$1.handleMessage(Message)` | before | CIF 响应 → 错误码 |
| `spay` | `CommonCIFRequest.setBody(...)` | before | 加密请求体 |
| `skms` | `SemServiceManager.open()` → `int` | before/after | eSE 会话准入 |
| `skms` | `SemServiceManager.send(byte[])` → `byte[]` | after | 唯一明文 APDU 位置 |

匹配重载时按返回类型过滤：`SystemProperties.get` 有返回 `int` 与 `String` 的重载，
`CountryISOSelector` 有返回 `Country` 与 `String` 的重载，混用会抛类型错误。

`deliverResponse` 定义在 volley 基类而非请求子类，`getDeclaredMethods()` 无法命中，
需沿 superclass 链查找。
