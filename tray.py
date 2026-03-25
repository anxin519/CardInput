import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import winreg
from tkinter import messagebox

import requests
import pystray
from PIL import Image, ImageDraw

from logger import log_error, log_card
from worklist_scp import load_brand_presets

# ── 配置加载 ──────────────────────────────────────────────

def _base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

CONFIG_FILE = os.path.join(_base_dir(), "config.json")

def load_config() -> dict:
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(cfg: dict):
    """整体写入（用于首次初始化或完整覆写）"""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=4)


def patch_config(**kwargs):
    """只更新指定字段，保留文件中其余内容（包括用户手写格式）"""
    try:
        cfg = load_config()
    except Exception:
        cfg = {}
    for key, value in kwargs.items():
        if isinstance(value, dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    save_config(cfg)

# ── 读卡器预设加载 ────────────────────────────────────────

def load_reader_presets() -> dict:
    path = os.path.join(_base_dir(), "readers.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return {k: v for k, v in raw.items() if not k.startswith("_")}
    except FileNotFoundError:
        return {"新中新": _default_xinzhongxin()}
    except Exception as e:
        log_error("readers.json 加载失败", e)
        return {"新中新": _default_xinzhongxin()}

def _default_xinzhongxin():
    return {
        "port": 8989, "api_path": "/api/ReadMsg", "version_path": "/api/Version",
        "method": "get", "params": {"NoPhoto": 1}, "wait_param": "waitTime",
        "success_field": "code", "success_value": "0", "nested": "",
        "map": {"name":"name","sex":"sex","born":"born","cardno":"cardno",
                "address":"address","nation":"nation","police":"police",
                "userlifeb":"userlifeb","userlifee":"userlifee"},
        "sex_map": {}, "beep_path": "/api/Beep",
    }

# ── 读卡器适配层（通用，由 readers.json 驱动）────────────

class ReaderAdapter:
    def __init__(self, preset: dict, wait_time: int = 5):
        self._p = preset
        self._wait_time = wait_time
        port = preset.get("port", 8989)
        base = f"http://localhost:{port}"
        self.api_url  = base + preset.get("api_path", "/api/ReadMsg")
        ver_path      = preset.get("version_path", "")
        self.ver_url  = (base + ver_path) if ver_path else self.api_url
        beep_path     = preset.get("beep_path", "")
        self.beep_url = (base + beep_path) if beep_path else None

    def build_params(self) -> dict:
        params = dict(self._p.get("params", {}))
        wp = self._p.get("wait_param", "")
        if wp:
            params[wp] = self._wait_time
        return params

    def check(self) -> bool:
        try:
            r = requests.get(self.ver_url, timeout=2)
            raw = r.json()
            return self._is_success(raw)
        except Exception:
            return False

    def _is_success(self, raw: dict) -> bool:
        field = self._p.get("success_field", "code")
        expected = self._p.get("success_value", "0")
        val = raw.get(field)
        # 兼容数字和字符串比较
        return val == expected or str(val) == str(expected)

    def normalize(self, raw: dict):
        """返回统一内部格式 dict，或 None（无有效数据）"""
        if not self._is_success(raw):
            return None
        nested = self._p.get("nested", "")
        src = raw.get(nested, {}) if nested else raw
        if not isinstance(src, dict):
            return None
        fmap    = self._p.get("map", {})
        sex_map = self._p.get("sex_map", {})
        result  = {}
        for internal, raw_key in fmap.items():
            result[internal] = str(src.get(raw_key, "") or "")
        # 性别映射
        if sex_map and result.get("sex"):
            result["sex"] = sex_map.get(result["sex"], result["sex"])
        return result

    def poll_interval(self) -> float:
        """短轮询间隔（长轮询读卡器返回 0）"""
        if self._p.get("wait_param"):
            return 0.5   # 长轮询，正常等待
        return float(self._p.get("poll_interval", 1))



# ── 开机自启 ──────────────────────────────────────────────

REG_KEY  = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_NAME = "CardInput"

def _exe_path():
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(__file__)

def is_autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
            val, _ = winreg.QueryValueEx(k, REG_NAME)
            return val == f'"{_exe_path()}"'
    except FileNotFoundError:
        return False

def set_autostart(enable: bool):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enable:
            winreg.SetValueEx(k, REG_NAME, 0, winreg.REG_SZ, f'"{_exe_path()}"')
        else:
            try:
                winreg.DeleteValue(k, REG_NAME)
            except FileNotFoundError:
                pass

# ── 图标生成 ──────────────────────────────────────────────

def make_icon(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), fill=color)
    return img

ICON_GREEN = make_icon("#4CAF50")
ICON_GRAY  = make_icon("#9E9E9E")
ICON_RED   = make_icon("#F44336")

def open_config():
    subprocess.Popen(["notepad.exe", CONFIG_FILE])

# ── 核心读卡线程 ──────────────────────────────────────────

class CardReader:
    def __init__(self, app):
        self._app = app
        self._thread = None
        self._stop_event = threading.Event()
        self.running = False
        self._api_ok = True
        self._acc_gen = None

    def start(self):
        if self.running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.running = True

    def stop(self):
        self._stop_event.set()
        self.running = False

    def _set_api_state(self, ok: bool):
        if ok == self._api_ok:
            return
        self._api_ok = ok
        self._app.set_icon_state("run" if ok else "error")

    def _wait_for_api(self, adapter: ReaderAdapter, config: dict):
        self._set_api_state(False)
        def _alert():
            r = tk.Tk(); r.withdraw()
            messagebox.showwarning(
                "身份证读卡 - 连接失败",
                "无法连接刷卡器 API。\n\n请手动启动读卡器服务，\n程序将自动重新连接，无需重启。"
            )
            r.destroy()
        threading.Thread(target=_alert, daemon=True).start()
        while not self._stop_event.is_set():
            time.sleep(5)
            if adapter.check():
                self._set_api_state(True)
                print("API 已恢复，继续读卡...")
                return True
        return False

    # ── 文本框输入模式 ────────────────────────────────────

    def _do_input(self, config, data):
        import pyautogui, pyperclip

        def send_text(text):
            pyperclip.copy(text); pyautogui.hotkey("ctrl", "v")

        def do_switch(key):
            if not key: return
            if key == "tab": pyautogui.press("tab")
            elif key == "enter": pyautogui.press("enter")
            else: pyautogui.press(key)

        def input_field(item, value, global_switch):
            itype   = item.get("input_type", "text")
            fswitch = item.get("switch_key", global_switch)
            if itype == "skip":
                do_switch(fswitch); return
            if itype == "select":
                mapped = item.get("select_map", {}).get(value, value)
                send_text(mapped); time.sleep(0.15); do_switch(fswitch); return
            if itype == "date_split":
                born = value if len(value) == 8 and value.isdigit() else None
                if born:
                    pyperclip.copy(born[:4]); pyautogui.hotkey("ctrl", "v")
                    time.sleep(0.15); pyautogui.press("tab"); time.sleep(0.1)
                    pyperclip.copy(born[4:6]); pyautogui.hotkey("ctrl", "v")
                    time.sleep(0.15); pyautogui.press("tab"); time.sleep(0.1)
                    pyperclip.copy(born[6:]); pyautogui.hotkey("ctrl", "v")
                    time.sleep(0.15); do_switch(fswitch)
                else:
                    send_text(value); time.sleep(0.15); do_switch(fswitch)
                return
            send_text(value); time.sleep(0.15); do_switch(fswitch)

        def resolve_value(item, card_data):
            src = item.get("type", "card")
            if src == "static": return item.get("value", "")
            if src == "now": return time.strftime(item.get("format", "%Y-%m-%d %H:%M:%S"))
            key   = item.get("key", "")
            value = card_data.get(key, "")
            fmt   = item.get("format", "")
            if item.get("input_type") == "date_split": return value
            if fmt and value and len(value) == 8 and value.isdigit():
                try:
                    from datetime import datetime
                    return datetime.strptime(value, "%Y%m%d").strftime(fmt)
                except ValueError:
                    pass
            return value

        switch_key = config.get("switch_key", "tab")
        interval   = config.get("interval", 0.2)
        for item in config.get("fields", []):
            if not item.get("send", False):
                if item.get("input_type") == "skip":
                    do_switch(item.get("switch_key", switch_key))
                    time.sleep(interval)
                continue
            value = resolve_value(item, data)
            if value or item.get("input_type") == "skip":
                input_field(item, str(value), switch_key)
                time.sleep(interval)

    # ── Worklist 写入模式 ─────────────────────────────────

    def _do_worklist(self, config, data):
        from worklist_scp import get_store, build_worklist_datasets, AccessionGenerator, resolve_cfg
        wl_cfg = resolve_cfg(config.get("worklist", {}))
        if self._acc_gen is None:
            self._acc_gen = AccessionGenerator(
                mode   = wl_cfg.get("accession_mode", "timestamp"),
                prefix = wl_cfg.get("accession_prefix", ""),
                start  = wl_cfg.get("accession_start", 10000),
            )
        accession = self._acc_gen.next()
        datasets  = build_worklist_datasets(data, accession, wl_cfg)
        get_store().add(accession, datasets)
        n = get_store().count()
        print(f"Worklist: {accession}  {data.get('name','')}  队列={n}人")
        self._app.set_icon_state("run")

    # ── 主循环 ────────────────────────────────────────────

    def _run(self):
        config    = load_config()
        mode      = config.get("mode", "input")
        reader_name = config.get("reader", "新中新")
        wait_time = config.get("wait_time", 5)
        beep      = config.get("beep", False)

        presets = load_reader_presets()
        preset  = presets.get(reader_name, list(presets.values())[0])
        adapter = ReaderAdapter(preset, wait_time)

        last_card_time = {}   # {cardno: last_process_time}  防重复 30 秒窗口
        DEDUP_WINDOW  = 30
        consec_fail  = 0
        MAX_FAIL = max(3, 15 // max(wait_time, 1))
        print(f"模式: {mode}  读卡器: {reader_name}  {adapter.api_url}")

        while not self._stop_event.is_set():
            try:
                resp = requests.get(adapter.api_url,
                    params=adapter.build_params(),
                    timeout=wait_time + 2)
                raw = resp.json()
                if consec_fail > 0:
                    consec_fail = 0
                    self._set_api_state(True)
            except Exception as e:
                consec_fail += 1
                if consec_fail >= MAX_FAIL:
                    log_error(f"API 连续失败 {consec_fail} 次", e)
                    consec_fail = 0
                    if not adapter.check():
                        if not self._wait_for_api(adapter, config):
                            break
                time.sleep(1)
                continue

            data = adapter.normalize(raw)
            if data:
                cardno = data.get("cardno", "")
                now_ts = time.time()
                last_ts = last_card_time.get(cardno, 0)
                if cardno and (now_ts - last_ts) >= DEDUP_WINDOW:
                    last_card_time[cardno] = now_ts
                    print(f"检测到身份证: {cardno}")
                    try:
                        log_card(data.get("name", ""), data.get("born", ""))
                    except Exception as e:
                        log_error("写刷卡记录失败", e)
                    try:
                        if mode == "worklist":
                            self._do_worklist(config, data)
                        else:
                            self._do_input(config, data)
                    except Exception as e:
                        log_error(f"处理失败 mode={mode}", e)
                    if beep and adapter.beep_url:
                        try:
                            requests.get(adapter.beep_url, params={"BeepTime": 200}, timeout=1)
                        except Exception:
                            pass
                    print("处理完成")
                else:
                    time.sleep(adapter.poll_interval())

        self.running = False


# ── 托盘应用 ──────────────────────────────────────────────

class TrayApp:
    def __init__(self):
        self.reader  = CardReader(self)
        self.icon    = None
        self._wl_scp = None

    def _get_mode(self):
        try: return load_config().get("mode", "input")
        except: return "input"

    def _get_brand(self):
        try: return load_config().get("worklist", {}).get("brand_preset", "通用")
        except: return "通用"

    def _get_reader(self):
        try: return load_config().get("reader", "新中新")
        except: return "新中新"

    def _start_wl_scp_if_needed(self):
        if self._get_mode() != "worklist":
            return
        if self._wl_scp and self._wl_scp.running:
            return
        try:
            from worklist_scp import WorklistSCP
            self._wl_scp = WorklistSCP(load_config().get("worklist", {}))
            self._wl_scp.start()
        except ImportError:
            log_error("pynetdicom 未安装，Worklist SCP 无法启动")
        except Exception as e:
            log_error("Worklist SCP 启动失败", e)

    def _stop_wl_scp(self):
        if self._wl_scp:
            self._wl_scp.stop()
            self._wl_scp = None

    def _restart_wl_scp(self):
        self._stop_wl_scp()
        time.sleep(0.3)
        self._start_wl_scp_if_needed()

    # ── 菜单构建 ─────────────────────────────────────────

    def build_menu(self):
        # 读卡器子菜单
        reader_presets = load_reader_presets()

        class ReaderChecker:
            def __init__(self_, r): self_._r = r
            def __call__(self_, item): return self._get_reader() == self_._r

        class ReaderAction:
            def __init__(self_, r): self_._r = r
            def __call__(self_, icon, item): self._set_reader(self_._r)

        reader_items = [
            pystray.MenuItem(r, ReaderAction(r), checked=ReaderChecker(r), radio=True)
            for r in reader_presets.keys()
        ]

        # DR 品牌子菜单
        brand_presets = load_brand_presets()

        class BrandChecker:
            def __init__(self_, b): self_._b = b
            def __call__(self_, item): return self._get_brand() == self_._b

        class BrandAction:
            def __init__(self_, b): self_._b = b
            def __call__(self_, icon, item): self._set_brand(self_._b)

        brand_items = [
            pystray.MenuItem(b, BrandAction(b), checked=BrandChecker(b), radio=True)
            for b in brand_presets.keys()
        ]

        return pystray.Menu(
            pystray.MenuItem("启动读卡", self.on_start,
                             enabled=lambda item: not self.reader.running),
            pystray.MenuItem("停止读卡", self.on_stop,
                             enabled=lambda item: self.reader.running),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("读卡器", pystray.Menu(*reader_items)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "工作模式",
                pystray.Menu(
                    pystray.MenuItem("文本框输入", self.on_mode_input,
                                     checked=lambda item: self._get_mode() == "input",
                                     radio=True),
                    pystray.MenuItem("Worklist (DICOM)", self.on_mode_worklist,
                                     checked=lambda item: self._get_mode() == "worklist",
                                     radio=True),
                )
            ),
            pystray.MenuItem("DR品牌", pystray.Menu(*brand_items),
                             enabled=lambda item: self._get_mode() == "worklist"),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("开机自启", self.on_toggle_autostart,
                             checked=lambda item: is_autostart()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("打开配置", self.on_open_config),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self.on_quit),
        )

    # ── 事件处理 ─────────────────────────────────────────

    def _set_reader(self, reader: str):
        try:
            cfg = load_config()
            presets = load_reader_presets()
            # 只在用户未自定义 port（即 port 与当前读卡器默认端口一致）时才同步
            current_reader = cfg.get("reader", "新中新")
            current_default_port = presets.get(current_reader, {}).get("port", 8989)
            new_default_port = presets.get(reader, {}).get("port", 8989)
            if cfg.get("port", current_default_port) == current_default_port:
                cfg["port"] = new_default_port
            cfg["reader"] = reader
            save_config(cfg)
        except Exception as e:
            log_error("切换读卡器失败", e); return
        # 重启读卡线程
        was_running = self.reader.running
        if was_running:
            self.reader.stop(); time.sleep(0.5)
            self.reader.start()
        print(f"已切换读卡器: {reader}")

    def _set_mode(self, mode: str):
        try:
            patch_config(mode=mode)
        except Exception as e:
            log_error("切换模式失败", e); return
        was_running = self.reader.running
        if was_running:
            self.reader.stop(); time.sleep(0.5)
        if mode == "worklist":
            self._start_wl_scp_if_needed()
        else:
            self._stop_wl_scp()
        if was_running:
            self.reader._acc_gen = None
            self.reader.start()
        print(f"已切换模式: {mode}")

    def _set_brand(self, brand: str):
        try:
            patch_config(worklist={"brand_preset": brand})
        except Exception as e:
            log_error("切换品牌失败", e); return
        if self._get_mode() == "worklist":
            was_running = self.reader.running
            if was_running:
                self.reader.stop(); time.sleep(0.3)
            self._restart_wl_scp()
            if was_running:
                self.reader._acc_gen = None
                self.reader.start()
        print(f"已切换品牌: {brand}")

    def on_mode_input(self, icon=None, item=None):    self._set_mode("input")
    def on_mode_worklist(self, icon=None, item=None): self._set_mode("worklist")

    def on_start(self, icon=None, item=None):
        self._start_wl_scp_if_needed()
        self.reader.start()
        self.set_icon_state("run")

    def on_stop(self, icon=None, item=None):
        self.reader.stop()
        self.set_icon_state("stop")

    def on_toggle_autostart(self, icon=None, item=None):
        try:
            set_autostart(not is_autostart())
        except Exception as e:
            log_error("设置开机自启失败", e)

    def on_open_config(self, icon=None, item=None):
        threading.Thread(target=open_config, daemon=True).start()

    def on_quit(self, icon=None, item=None):
        self.reader.stop()
        self._stop_wl_scp()
        self.icon.stop()

    def set_icon_state(self, state):
        icons  = {"run": ICON_GREEN, "stop": ICON_GRAY, "error": ICON_RED}
        titles = {"run": "身份证读卡 - 运行中", "stop": "身份证读卡 - 已停止",
                  "error": "身份证读卡 - API 不可用"}
        if self.icon:
            self.icon.icon = icons.get(state, ICON_GRAY)
            title = titles.get(state, "身份证读卡")
            if state == "run" and self._get_mode() == "worklist":
                try:
                    from worklist_scp import get_store
                    n = get_store().count()
                    title += f"  ({n}人待检)"
                except Exception:
                    pass
            self.icon.title = title

    def run(self):
        config = load_config()
        # 启动时尝试连接，失败则尝试启动 SynCard
        presets = load_reader_presets()
        reader_name = config.get("reader", "新中新")
        preset  = presets.get(reader_name, list(presets.values())[0])
        adapter = ReaderAdapter(preset, config.get("wait_time", 5))

        if not adapter.check():
            print("API 不可用，请手动启动读卡器服务")

        api_ok = adapter.check()
        self.icon = pystray.Icon(
            "card_reader",
            ICON_GREEN if api_ok else ICON_RED,
            "身份证读卡 - 运行中" if api_ok else "身份证读卡 - API 不可用",
            menu=self.build_menu()
        )
        self._start_wl_scp_if_needed()
        self.reader.start()
        self.icon.run()


if __name__ == "__main__":
    try:
        TrayApp().run()
    except KeyboardInterrupt:
        pass
