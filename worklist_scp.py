"""
DICOM Worklist SCP
- 内存存储，无数据库，30分钟自动过期
- C-FIND 动态 Modality 匹配：DR/DX/CR 均可响应
- 品牌预设从 brands.json 加载，可自由增加
- GB18030 编码
"""
import json
import os
import sys
import threading
import time
import logging
from datetime import datetime
from copy import deepcopy

log = logging.getLogger(__name__)

# ── 品牌预设加载 ──────────────────────────────────────────

def _brands_path():
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "brands.json")


def load_brand_presets() -> dict:
    """从 brands.json 加载品牌预设，过滤掉 _ 开头的注释键"""
    path = _brands_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return {k: v for k, v in raw.items() if not k.startswith("_")}
    except FileNotFoundError:
        log.warning(f"brands.json 不存在: {path}，使用内置通用预设")
        return {"通用": {
            "modality_aliases": ["DR", "DX", "CR"],
            "charset": "ISO_IR 58",
            "patient_id_tag": "cardno",
            "station_ae": "",
        }}
    except Exception as e:
        log.error(f"brands.json 加载失败: {e}")
        return {}


# 模块级缓存，tray.py 导入时使用
BRAND_PRESETS: dict = load_brand_presets()


def resolve_cfg(user_cfg: dict) -> dict:
    """
    合并品牌预设 + 用户自定义配置。
    ae_title / dicom_port 由 user_cfg（config.json）决定，品牌预设不覆盖这两个字段。
    """
    presets = load_brand_presets()
    brand   = user_cfg.get("brand_preset", "通用")
    default = presets.get("通用", {})
    preset  = deepcopy(presets.get(brand, default))
    # 品牌预设中移除 ae_title / dicom_port，始终以 user_cfg 为准
    preset.pop("ae_title", None)
    preset.pop("dicom_port", None)
    preset.update({k: v for k, v in user_cfg.items() if not k.startswith("_")})
    return preset


# ── 内存 Worklist 存储 ────────────────────────────────────

class WorklistStore:
    """
    key = accession_number
    value = {"datasets": [ds_DR, ds_DX, ...], "expire": float}
    每个患者存多个 Dataset（对应 modality_aliases 里每种 Modality 一条）
    """
    def __init__(self, ttl_minutes=30):
        self._lock = threading.Lock()
        self._items = {}
        self._ttl = ttl_minutes * 60
        threading.Thread(target=self._cleanup_loop, daemon=True).start()

    def add(self, accession: str, datasets: list):
        with self._lock:
            self._items[accession] = {
                "datasets": datasets,
                "expire": time.time() + self._ttl,
            }
        log.info(f"Worklist 新增: {accession} ({len(datasets)} 条Modality)，队列共 {len(self._items)} 人")

    def remove(self, accession: str):
        with self._lock:
            self._items.pop(accession, None)

    def query(self, req_modality: str = "") -> list:
        """
        返回匹配的 Dataset 列表。
        req_modality 为空 → 返回所有；
        否则只返回 Modality 匹配的条目。
        """
        now = time.time()
        result = []
        with self._lock:
            for v in self._items.values():
                if v["expire"] <= now:
                    continue
                for ds in v["datasets"]:
                    if not req_modality:
                        result.append(ds)
                    else:
                        try:
                            if ds.ScheduledProcedureStepSequence[0].Modality == req_modality:
                                result.append(ds)
                        except Exception:
                            result.append(ds)
        return result

    def count(self) -> int:
        now = time.time()
        with self._lock:
            return sum(1 for v in self._items.values() if v["expire"] > now)

    def _cleanup_loop(self):
        while True:
            time.sleep(60)
            now = time.time()
            with self._lock:
                expired = [k for k, v in self._items.items() if v["expire"] <= now]
                for k in expired:
                    del self._items[k]
            if expired:
                log.info(f"Worklist 清理过期: {expired}")


_store = WorklistStore(ttl_minutes=30)

def get_store() -> WorklistStore:
    return _store


# ── AccessionNumber 生成 ──────────────────────────────────

class AccessionGenerator:
    """
    timestamp : prefix + 时间戳，如 ABC20260318120000123
    sequence  : prefix + 自增，如 ABC10000
    """
    def __init__(self, mode="timestamp", prefix="", start=10000):
        self._mode = mode
        self._prefix = prefix
        self._seq = start
        self._lock = threading.Lock()

    def next(self) -> str:
        if self._mode == "sequence":
            with self._lock:
                val = f"{self._prefix}{self._seq}"
                self._seq += 1
            return val
        ts = datetime.now().strftime("%Y%m%d%H%M%S%f")[:17]
        return f"{self._prefix}{ts}"


# ── Dataset 构建 ──────────────────────────────────────────

def _make_dataset(card_data: dict, accession: str, modality: str, cfg: dict):
    """为单个 Modality 构建一个 DICOM Dataset"""
    from pydicom.dataset import Dataset
    from pydicom.uid import generate_uid

    ds = Dataset()
    ds.is_implicit_VR = False
    ds.is_little_endian = True

    charset = cfg.get("charset", "ISO_IR 58")
    ds.SpecificCharacterSet = charset

    # 患者信息
    ds.PatientName      = card_data.get("name", "") or ""
    id_tag              = cfg.get("patient_id_tag", "cardno")
    ds.PatientID        = card_data.get(id_tag, "") or ""
    ds.PatientBirthDate = card_data.get("born", "") or ""
    raw_sex             = card_data.get("sex", "")
    ds.PatientSex       = "M" if raw_sex == "男" else ("F" if raw_sex == "女" else "O")

    # 检查信息
    ds.AccessionNumber           = accession
    ds.ReferringPhysicianName    = cfg.get("referring_physician", "") or ""
    ds.StudyInstanceUID          = generate_uid()
    ds.RequestedProcedureID      = accession
    ds.RequestedProcedureDescription = cfg.get("procedure_description", "") or ""
    ds.RequestedProcedurePriority     = "ROUTINE"
    ds.ImagingServiceRequestComments  = ""

    # Scheduled Procedure Step
    sps = Dataset()
    sps.ScheduledStationAETitle             = ""   # 不填 station_ae，避免 DR 设备因 AE 不匹配查不到
    sps.ScheduledProcedureStepStartDate     = datetime.now().strftime("%Y%m%d")
    sps.ScheduledProcedureStepStartTime     = datetime.now().strftime("%H%M%S")
    sps.Modality                            = modality
    sps.ScheduledPerformingPhysicianName    = ""
    sps.ScheduledProcedureStepDescription   = cfg.get("procedure_description", "") or ""
    sps.ScheduledProcedureStepID            = accession
    sps.RequestedContrastAgent              = ""
    sps.PreMedication                       = ""
    sps.AnatomicalOrientationType           = ""

    ds.ScheduledProcedureStepSequence = [sps]
    return ds


def build_worklist_datasets(card_data: dict, accession: str, cfg: dict) -> list:
    """
    为 modality_aliases 中每种 Modality 各建一个 Dataset，返回列表。
    同一患者多条，DR 设备查 DR、DX 设备查 DX，互不干扰。
    """
    aliases = cfg.get("modality_aliases", ["DR", "DX", "CR"])
    return [_make_dataset(card_data, accession, m, cfg) for m in aliases]


# ── C-FIND 处理 ───────────────────────────────────────────

# 全局引用，供 handler 访问当前 cfg
_current_cfg: dict = {}

def _handle_cfind(event):
    """
    动态 Modality 匹配：
    - 请求方指定了 Modality → 只返回匹配的
    - 请求方 Modality 为空  → 返回全部
    """
    try:
        req_modality = ""
        try:
            sps_seq = event.identifier.ScheduledProcedureStepSequence
            if sps_seq:
                req_modality = getattr(sps_seq[0], "Modality", "") or ""
        except Exception:
            pass

        log.info(f"C-FIND from {event.assoc.requestor.address}  Modality={req_modality or '(any)'}")

        items = _store.query(req_modality)
        log.info(f"返回 {len(items)} 条")

        for ds in items:
            yield 0xFF00, ds

    except Exception as e:
        log.error(f"C-FIND 处理异常: {e}")


# ── SCP 服务 ──────────────────────────────────────────────

class WorklistSCP:
    def __init__(self, user_cfg: dict):
        self._cfg = resolve_cfg(user_cfg)
        self._ae  = None
        self._running = False
        self._stopped_event = threading.Event()
        self._stopped_event.set()   # 初始视为已停止

    def start(self):
        if self._running:
            return
        global _current_cfg
        _current_cfg = self._cfg

        from pynetdicom import AE, evt
        from pynetdicom.sop_class import ModalityWorklistInformationFind

        ae_title = self._cfg.get("ae_title", "WDWORKLIST")
        port     = int(self._cfg.get("dicom_port", 11112))

        # 端口占用检测
        import socket
        import tkinter as tk
        from tkinter import messagebox
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                def _alert():
                    r = tk.Tk(); r.withdraw()
                    messagebox.showerror(
                        "Worklist SCP 启动失败",
                        f"端口 {port} 已被占用，无法启动 Worklist SCP。\n\n"
                        "请检查是否有其他程序占用该端口，\n或在配置文件中修改 dicom_port。"
                    )
                    r.destroy()
                threading.Thread(target=_alert, daemon=True).start()
                log.error(f"端口 {port} 已被占用，Worklist SCP 启动失败")
                return

        self._ae = AE(ae_title=ae_title)
        self._ae.add_supported_context(ModalityWorklistInformationFind)
        self._stopped_event.clear()

        def _serve():
            try:
                self._ae.start_server(("", port), block=True,
                                      evt_handlers=[(evt.EVT_C_FIND, _handle_cfind)])
            finally:
                self._stopped_event.set()

        threading.Thread(target=_serve, daemon=True).start()

        self._running = True
        brand = self._cfg.get("brand_preset", "通用")
        aliases = self._cfg.get("modality_aliases", [])
        log.info(f"Worklist SCP 启动: AE={ae_title} port={port} brand={brand} modality={aliases}")
        print(f"Worklist SCP 启动: AE={ae_title}  port={port}  品牌={brand}  Modality={aliases}")

    def stop(self, wait: bool = True, timeout: float = 3.0):
        """停止 SCP，wait=True 时阻塞等待端口真正释放（最多 timeout 秒）"""
        if self._ae:
            try:
                self._ae.shutdown()
            except Exception:
                pass
            if wait:
                self._stopped_event.wait(timeout)
        self._running = False
        print("Worklist SCP 已停止")

    @property
    def running(self):
        return self._running

    def get_brand(self) -> str:
        return self._cfg.get("brand_preset", "通用")
