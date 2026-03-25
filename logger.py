"""
日志模块
- error.log   : 错误日志，按天滚动，保留最近 7 天
- record.log  : 刷卡记录，姓名+年龄，每天首条前插入日期分隔
"""
import os
import sys
import traceback
from datetime import datetime, date, timedelta


def _log_dir():
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    d = os.path.join(base, "logs")
    os.makedirs(d, exist_ok=True)
    return d


def _log_path(name):
    return os.path.join(_log_dir(), name)


def _rotate(base_name: str, keep_days: int = 7):
    """
    将当前日志重命名为 base_name.YYYY-MM-DD，删除超过 keep_days 的旧文件。
    仅在文件存在且非空时执行。
    """
    path = _log_path(base_name)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return
    today = date.today().strftime("%Y-%m-%d")
    rotated = _log_path(f"{base_name}.{today}")
    # 同一天不重复 rotate
    if not os.path.exists(rotated):
        try:
            os.rename(path, rotated)
        except Exception:
            pass
    # 清理过期文件
    cutoff = date.today() - timedelta(days=keep_days)
    log_dir = _log_dir()
    for fname in os.listdir(log_dir):
        if not fname.startswith(base_name + "."):
            continue
        date_part = fname[len(base_name) + 1:]
        try:
            file_date = datetime.strptime(date_part, "%Y-%m-%d").date()
            if file_date < cutoff:
                os.remove(os.path.join(log_dir, fname))
        except ValueError:
            pass


# 记录上次 rotate 的日期，避免同一天多次 rotate
_last_rotate_date: dict = {}


def _maybe_rotate(base_name: str):
    today = date.today().strftime("%Y-%m-%d")
    if _last_rotate_date.get(base_name) != today:
        _rotate(base_name)
        _last_rotate_date[base_name] = today


def log_error(msg: str, exc: Exception = None):
    """写入错误日志（按天滚动，保留 7 天）"""
    _maybe_rotate("error.log")
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"[{ts}] {msg}"]
    if exc:
        lines.append(traceback.format_exc())
    lines.append("")
    with open(_log_path("error.log"), "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


def _calc_age(born_str: str) -> str:
    """born_str 格式 yyyymmdd，返回年龄字符串"""
    try:
        born = datetime.strptime(born_str, "%Y%m%d").date()
        today = date.today()
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        return str(age)
    except Exception:
        return "?"


# 记录当天已写入日期标题的标志（内存中，重启后重新判断文件末尾）
_last_record_date = None


def log_card(name: str, born_str: str):
    """写入刷卡记录（按天滚动，保留 7 天）"""
    global _last_record_date

    _maybe_rotate("record.log")

    today_str = date.today().strftime("%Y-%m-%d")
    age = _calc_age(born_str)
    record_path = _log_path("record.log")

    need_date = False
    if _last_record_date != today_str:
        need_date = True
        if os.path.exists(record_path):
            try:
                with open(record_path, "r", encoding="utf-8") as rf:
                    content = rf.read().rstrip()
                if content.endswith(f"── {today_str} ──"):
                    need_date = False
            except Exception:
                pass
        _last_record_date = today_str

    with open(record_path, "a", encoding="utf-8") as f:
        if need_date:
            f.write(f"\n── {today_str} ──\n")
        ts = datetime.now().strftime("%H:%M:%S")
        f.write(f"{ts}  {name}  {age}岁\n")

    print(f"[记录] {name} {age}岁")
