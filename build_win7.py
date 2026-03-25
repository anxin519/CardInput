# Win7 32位打包脚本
# - 打包为单文件 exe
# - 将 SysWOW64 的 ucrt dll 复制到 dist 目录，避免 Win7 缺 dll 报错
# - config.json / brands.json 也复制到 dist
# 用法: python build_win7.py
import os
import sys
import shutil
import subprocess
import glob

PY38     = sys.executable
# 32位系统 dll 在 System32，64位系统的32位dll 在 SysWOW64
if os.path.exists(r"C:\Windows\SysWOW64"):
    SYSDIR = r"C:\Windows\SysWOW64"
else:
    SYSDIR = r"C:\Windows\System32"
DIST_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist")

# ── 第一步：PyInstaller 打包 ──────────────────────────────
cmd = [
    PY38, "-m", "PyInstaller",
    "--onefile",
    "--windowed",
    "--name", "CardInput",
    "tray.py",
]
print("开始打包（正式版，无控制台）...")
subprocess.run(cmd, check=True)

# ── 调试版（保留控制台，方便排查启动失败）────────────────
cmd_debug = [
    PY38, "-m", "PyInstaller",
    "--onefile",
    "--name", "CardInput_debug",
    "tray.py",
]
print("开始打包（调试版，带控制台）...")
subprocess.run(cmd_debug, check=True)

# ── 第二步：复制 ucrt dll 到 dist\ ───────────────────────
dlls = glob.glob(os.path.join(SYSDIR, "api-ms-win*.dll"))
ucrt = os.path.join(SYSDIR, "ucrtbase.dll")
if os.path.exists(ucrt):
    dlls.append(ucrt)

print(f"\n从 {SYSDIR} 复制 {len(dlls)} 个 ucrt dll 到 dist\\...")
if len(dlls) == 0:
    print("警告: 未找到 api-ms-win*.dll，目标 Win7 可能需要手动安装 KB2999226 补丁")
for dll in dlls:
    shutil.copy2(dll, DIST_DIR)
print("dll 复制完成")

# ── 第三步：复制配置文件到 dist\ ─────────────────────────
for fname in ["config.json", "brands.json", "readers.json"]:
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), fname)
    if os.path.exists(src):
        shutil.copy2(src, DIST_DIR)
        print(f"复制配置: {fname}")

print("\n打包完成！")
print(f"输出目录: {DIST_DIR}")
print("将整个 dist\\ 文件夹复制到 Win7 电脑，运行 CardInput.exe 即可")
