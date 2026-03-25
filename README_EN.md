# CardInput — ID Card Reader Tray Tool

> A system tray application for Windows 7 SP1 32-bit / Windows 10/11 that reads Chinese national ID cards and either auto-fills form fields or pushes patient data to a DICOM Worklist for DR equipment.

---

## Features

- System tray icon with three states: green (running) / gray (stopped) / red (API unavailable)
- Two working modes, switchable from the right-click menu:
  - **Form Input Mode** — simulates keyboard input to fill ID card data into any focused window
  - **Worklist (DICOM) Mode** — runs a built-in SCP service; DR devices query patient info via C-FIND
- Supports 5 mainstream Chinese ID card readers (Xinzhongxin / Jingrun / Huashi / Deka / ZKTeco), JSON-driven, easily extensible
- Supports 7 DR brand presets (Wandong / Shentou / Kaipule / United Imaging / GE / Carestream / Generic), easily extensible
- Automatically generates DR / DX / CR Worklist entries per patient for cross-modality compatibility
- 30-minute auto-expiry for Worklist entries
- 30-second deduplication window to prevent repeated processing of the same card
- Daily log rotation, retaining the last 7 days
- Autostart on boot (registry-based)
- Single-instance protection
- Hot-reload config (right-click → Reload Config)
- Windows 7 SP1 32-bit compatible packaging

---

## Menu Preview

```
ID Card Reader - Running  (3 pending)
├── Start Reading
├── Stop Reading
├── Reader ▶  Xinzhongxin ● / Jingrun / Huashi / Deka / ZKTeco
├── Mode ▶  Form Input / Worklist (DICOM) ●
├── DR Brand ▶  Generic ● / Wandong / Shentou / Kaipule / UIH / GE / Carestream
├── Start on Boot ✓
├── Open Config
├── Reload Config
└── Quit
```

---

## Quick Start

### 1. Requirements

- Python 3.8.10 32-bit (Win7 compatible)
- Reader vendor's HTTP API service (must be running before starting CardInput)

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configuration

Edit `config.json`. Key fields:

| Field | Description | Default |
|-------|-------------|---------|
| `mode` | Working mode: `input` / `worklist` | `input` |
| `reader` | Reader brand, see `readers.json` | `新中新` |
| `wait_time` | Long-poll wait time in seconds | `5` |
| `beep` | Beep on successful read | `false` |
| `worklist.ae_title` | SCP AE Title | `WDWORKLIST` |
| `worklist.dicom_port` | SCP listening port | `11112` |
| `worklist.brand_preset` | DR brand preset, see `brands.json` | `通用` |
| `worklist.accession_mode` | AccessionNumber mode: `timestamp` / `sequence` | `timestamp` |
| `worklist.accession_prefix` | AccessionNumber prefix, e.g. `ABC` | `""` |

### 4. Run

```bash
python tray.py
```

### 5. Build exe (Win7 compatible)

```bash
python build_win7.py
```

Outputs `dist\CardInput.exe` (production, no console) and `dist\CardInput_debug.exe` (with console for debugging). Copy the entire `dist\` folder to the target machine and run `CardInput.exe`.

---

## Form Input Mode

The `fields` array in `config.json` controls which fields are filled, in what order, and how:

```jsonc
{
  "type": "card",        // card=ID data | static=fixed value | now=current time
  "key": "name",         // ID card field name
  "label": "Name",
  "send": true,          // false=skip this field
  "input_type": "text",  // text | skip | select | date_split
  "switch_key": "tab",   // key to press after filling this field
  "format": "%Y-%m-%d"   // date format (for card date fields or type=now)
}
```

Available ID card fields: `name` / `sex` / `born` / `cardno` / `address` / `nation` / `police` / `userlifeb` / `userlifee`

---

## Adding a New Reader

Copy the template block in `readers.json` and fill in the actual API parameters:

```jsonc
"MyReader": {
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

Save the file and right-click → **Reload Config** — no restart needed.

---

## Adding a New DR Brand

Copy the template block in `brands.json`:

```jsonc
"NewBrand": {
    "modality_aliases": ["DR", "DX"],
    "charset": "ISO_IR 58",
    "patient_id_tag": "cardno",
    "procedure_description": "DR Imaging"
}
```

---

## Logs

| File | Content |
|------|---------|
| `logs/error.log` | Error log, daily rotation, 7-day retention |
| `logs/record.log` | Card read records (name + age), daily rotation, 7-day retention |
| `logs/accession_seq.txt` | Current AccessionNumber sequence (persisted to prevent duplicates after restart) |

---

## Dependencies

| Package | Purpose |
|---------|---------|
| `pystray` | System tray |
| `Pillow` | Tray icon rendering |
| `requests` | Reader HTTP API |
| `pyautogui` | Keyboard simulation (form input mode) |
| `pyperclip` | Clipboard-based Chinese text input |
| `pynetdicom` | DICOM Worklist SCP |
| `pydicom` | DICOM Dataset construction |

---

## Windows 7 Compatibility

- Python 3.8.10 32-bit (last version supporting Win7)
- PyInstaller 4.10 (last version supporting Win7)
- Build script automatically copies `api-ms-win*.dll` and `ucrtbase.dll` to resolve missing UCRT on Win7
- If DLL errors persist on the target machine, install [KB2999226](https://support.microsoft.com/kb/2999226)

---

## License

MIT
