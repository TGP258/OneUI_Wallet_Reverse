# 分析工具

仓库内只包含两个自写的只读工具，不依赖 jadx、apktool 或任何商业反编译套件。
两者都直接解析 dex 二进制，可在没有 GUI 的环境下批量运行。

## 环境

- Python 3.9+，仅标准库
- 待分析的 dex 目录（从 APK 的 `classes*.dex` 解出即可）

## dexlocate.py

按方法定位指定字符串的引用点，并打印同一方法内的整数常量——用于回答
「这个接口在哪个类、哪个方法里发出去，apiCode 是多少」。

```bash
python tools/dexlocate.py
```

脚本末尾的 `targets` 列表即待查字符串；按需替换后运行。输出形如：

```text
  [shpmt/v1/nfcos/biz/cancelorder]
    Lcom/samsung/android/spay/vas/transportcard/utils/network/ApiRequesterSH;
      -> d(Lcom/.../ApiRequesterCallback;Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V
    ints: [4503]
```

## dex_api_map.py

全量扫描 dex，输出「端点 → 类 / 方法 / apiCode」对照表，支持 Markdown、JSON
与纯列表三种格式。

```bash
python tools/dex_api_map.py <dex-dir> --format md --out api-map.md
python tools/dex_api_map.py <dex-dir> --format json
```

端点候选限定为以下命名空间，避免把 SDK 与第三方库的 URL 混入：

```text
payment/  shpmt/  transcardcmn/  sptsm/  smps_server_sems_api/
spay/     cup-adapter/  wdt/  identity/  nfcos/
```

### 实现要点

1. **指令宽度表**。Dalvik 每条指令占用的 16 位码元数量随 opcode 变化。若按固定
   步长扫描，会把指令操作数误读成 `const-string`，产生大量假阳性（曾导致把
   databinding 生成类的构造函数误判为请求方法）。工具内置 256 项宽度表，按真实
   边界推进。
2. **字符串索引一次装载**。先扫字符串表筛出候选，再逐方法解码比对，避免对每个
   方法重复遍历字符串池。
3. **只读**。不写回 dex，不做重打包。

### 已知局限

- 通过常量池静态字段引用的端点（如 PMT 系列）不会出现在结果中，需要结合运行日志
  才能确定接口码。
- 混淆后的方法名为单字母，只能靠调用关系与常量推断语义。
- 不解析注解与 `static_values`，因此无法还原纯常量类。

## 结合实体机日志

静态解析只能给出「哪条路径、哪个码」，要确认服务端行为必须结合设备侧日志：

```bash
adb logcat -c
adb logcat -v time | grep -E "RTsmIface|HttpUtil|SpayRegionFix|SKMS|EseController"
```

关键字段：`apdu_code`、`apdu_msg`、`resultCode`、`order_no`、`tsm_id`、`instance_id`。
