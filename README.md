# CardInput — 身份证读卡托盘工具

> 适用于 Windows 7 SP1 32位 / Windows 10/11 的系统托盘身份证读卡程序。  
> 支持将身份证信息自动填入任意软件表单，或推送至 DICOM Worklist 供 DR 设备查询。

---

## 功能特性

- 系统托盘常驻，绿/灰/红三色图标直观显示运行状态
- 两种工作模式，右键菜单一键切换：
  - **文本框输入模式** — 模拟键盘将身份证信息依次填入当前焦点窗口
  - **Worklist (DICOM) 模式** — 启动内置 SCP 服务，DR 设备通过 C-FIND 查询患者信息
- 支持 5 款主流国产身份证读卡器（新中新 / 精伦 / 华视 / 德卡 / 中控），JSON 配置驱动，可自由扩展
- 支持 7 款 DR 品牌预设（万东 / 深图 / 开普 / 联影 / GE / 锐珂 / 通用），可自由扩展
- 同一患者自动生成 DR / DX / CR 三条 Worklist 记录，兼容不同 Modality 的设备
- 30 分钟自动过期清理，防止旧数据干扰
- 30 秒防重复刷卡窗口，避免同一张卡连续触发
- 日志按天滚动，保留最近 7 天
- 开机自启（写注册表）
- 单实例保护，防止重复启动
- 支持热重载配置（右键 → 重新加载配置）
- Win7 SP1 32位兼容打包

---

## 截图

> 系统托盘右键菜单示意（绿色 = 运行中，Worklist 模式显示队列人数）

```
身份证读卡 - 运行中  (3人待检)
├── 启动读卡
├── 停止读卡
├── 读卡器 ▶  新中新 ● / 精伦 / 华视 / 德卡 / 中控
├── 工作模式 ▶  文本框输入 / Worklist (DICOM) ●
├── DR品牌 ▶  通用 ● / 万东 / 深图 / 开普 / 联影 / GE / 锐珂
├── 开机自启 ✓
├── 打开配置
├── 重新加载配置
└── 退出
```

---

## 快速上手

### 1. 环境要求

- Python 3.8.10 32位（Win7 兼容）
- 读卡器厂商提供的 HTTP API 服务（需提前启动）

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置

编辑 `config.json`，主要字段：

| 字段 | 说明 | 默认值 |
|------|------|--------|
| `mode` | 工作模式：`input` / `worklist` | `input` |
| `reader` | 读卡器品牌，见 `readers.json` | `新中新` |
| `wait_time` | 长轮询等待秒数 | `5` |
| `beep` | 刷卡成功是否蜂鸣 | `false` |
| `worklist.ae_title` | SCP 对外 AE Title | `WDWORKLIST` |
| `worklist.dicom_port` | SCP 监听端口 | `11112` |
| `worklist.brand_preset` | DR 品牌预设，见 `brands.json` | `通用` |
| `worklist.accession_mode` | AccessionNumber 生成方式：`timestamp` / `sequence` | `timestamp` |
| `worklist.accession_prefix` | AccessionNumber 前缀，如 `ABC` | `""` |

### 4. 运行

```bash
python tray.py
```

### 5. 打包为 exe（Win7 兼容）

```bash
python build_win7.py
```

输出 `dist\CardInput.exe`（正式版）和 `dist\CardInput_debug.exe`（带控制台调试版），将整个 `dist\` 文件夹复制到目标机器运行即可。

---

## 文本框输入模式配置

`config.json` 中 `fields` 数组控制填写哪些字段、以什么顺序、用什么方式：

```jsonc
{
  "type": "card",        // card=读卡数据 | static=固定值 | now=当前时间
  "key": "name",         // 身份证字段名
  "label": "姓名",
  "send": true,          // false=跳过不填
  "input_type": "text",  // text | skip | select | date_split
  "switch_key": "tab",   // 填完后按什么键切换到下一个字段
  "format": "%Y-%m-%d"   // 日期格式化（type=card 日期字段 或 type=now）
}
```

可用的身份证字段：`name` / `sex` / `born` / `cardno` / `address` / `nation` / `police` / `userlifeb` / `userlifee`

---

## 添加新读卡器

复制 `readers.json` 中的示例块，填写实际接口参数：

```jsonc
"我的读卡器": {
    "port": 8080,
    "api_path": "/api/read",
    "success_field": "code",
    "success_value": 0,
    "nested": "data",
    "map": {
        "name": "partyName",
        "cardno": "certNumber",
        ...
    },
    "sex_map": {"1": "男", "2": "女"}
}
```

保存后右键 → **重新加载配置** 即可生效，无需重启。

---

## 添加新 DR 品牌

复制 `brands.json` 中的示例块：

```jsonc
"新品牌": {
    "modality_aliases": ["DR", "DX"],
    "charset": "ISO_IR 58",
    "patient_id_tag": "cardno",
    "procedure_description": "DR摄影"
}
```

---

## 日志

| 文件 | 内容 |
|------|------|
| `logs/error.log` | 错误日志，按天滚动，保留 7 天 |
| `logs/record.log` | 刷卡记录（姓名 + 年龄），按天滚动，保留 7 天 |
| `logs/accession_seq.txt` | sequence 模式下的 AccessionNumber 当前序号（防重启重复） |

---

## 依赖说明

| 包 | 用途 |
|----|------|
| `pystray` | 系统托盘 |
| `Pillow` | 托盘图标绘制 |
| `requests` | 读卡器 HTTP API |
| `pyautogui` | 模拟键盘输入（文本框模式） |
| `pyperclip` | 剪贴板中文输入 |
| `pynetdicom` | DICOM Worklist SCP |
| `pydicom` | DICOM Dataset 构建 |

---

## Win7 兼容说明

- Python 3.8.10 32位（支持 Win7 的最后一个版本）
- PyInstaller 4.10（支持 Win7 的最高版本）
- 打包脚本自动复制 `api-ms-win*.dll` 和 `ucrtbase.dll`，解决 Win7 缺少 UCRT 的问题
- 如目标机器仍报 dll 缺失，请安装 [KB2999226](https://support.microsoft.com/kb/2999226) 补丁

---

## License

MIT
