# -*- coding: utf-8 -*-
"""为发行包准备 EXE 启动器与精简内嵌 Python 运行时（build_exe/）。

产物（已 .gitignore，不提交）：
    build_exe/launcher/星布谷地小助手.exe     C# WinExe 启动器（.NET Framework 4.x 自带，无黑框）
    build_exe/app.ico                          由 data/app_icon_store.webp 生成
    build_exe/runtime/                         精简 Python 3.12（只保留标准库 + numpy + Pillow）

用法：
    python build_exe.py            # 缺什么补什么
    python build_exe.py --force    # 全部重建
    python build_exe.py --check    # 只检查
"""
import os, sys, shutil, subprocess, time

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "build_exe")
RUNTIME = os.path.join(BUILD, "runtime")
LAUNCHER_DIR = os.path.join(BUILD, "launcher")
LAUNCHER = os.path.join(LAUNCHER_DIR, "星布谷地小助手.exe")
ICO = os.path.join(BUILD, "app.ico")
PY_SRC = r"C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python"
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

LAUNCHER_CS = r'''
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("星布谷地小助手")]
[assembly: AssemblyDescription("星布谷地小助手启动器")]
[assembly: AssemblyProduct("星布谷地小助手")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

class Program {
    [STAThread]
    static int Main(string[] args) {
        try {
            string exe = Assembly.GetExecutingAssembly().Location;
            string dir = Path.GetDirectoryName(exe);
            string py = Path.Combine(dir, "_runtime\\pythonw.exe");
            string app = Path.Combine(dir, "app.py");
            if (!File.Exists(py) || !File.Exists(app)) {
                MessageBox.Show("找不到程序运行文件。\n请先把压缩包完整解压到文件夹，再双击「星布谷地小助手.exe」。\n不要只单独复制 exe，也不要删除 _runtime 文件夹。",
                    "星布谷地小助手", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
            StringBuilder sb = new StringBuilder();
            sb.Append("\"").Append(app).Append("\"");
            for (int i = 0; i < args.Length; i++) {
                sb.Append(" \"").Append(args[i].Replace("\"", "\\\"")).Append("\"");
            }
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = py;
            psi.Arguments = sb.ToString();
            psi.WorkingDirectory = dir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            Process.Start(psi);
            return 0;
        } catch (Exception ex) {
            MessageBox.Show("启动失败：" + ex.Message, "星布谷地小助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
'''


def _ignore_stdlib(dir, names):
    skip = {"__pycache__", "site-packages", "test", "tests", "idlelib", "turtledemo", "tkinter", "ensurepip",
            "lib2to3", "pydoc_data", "venv"}
    return {n for n in names if n in skip or n.endswith(".pyc") or n.endswith(".pyo")}


def build_ico(force=False):
    if os.path.exists(ICO) and not force:
        return
    os.makedirs(BUILD, exist_ok=True)
    from PIL import Image
    im = Image.open(os.path.join(HERE, "data", "app_icon_store.webp")).convert("RGBA")
    # 居中裁成方形再导出多尺寸 ico
    s = min(im.width, im.height)
    im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width - s) // 2 + s, (im.height - s) // 2 + s))
    im.save(ICO, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def build_launcher(force=False):
    build_ico(force)
    if os.path.exists(LAUNCHER) and not force:
        return
    if not os.path.exists(CSC):
        raise SystemExit("找不到 csc.exe，无法编译 EXE 启动器：" + CSC)
    os.makedirs(LAUNCHER_DIR, exist_ok=True)
    src = os.path.join(BUILD, "launcher.cs")
    with open(src, "w", encoding="utf-8-sig") as f:
        f.write(LAUNCHER_CS)
    out = os.path.join(LAUNCHER_DIR, "launcher_build.exe")
    cmd = [CSC, "/nologo", "/target:winexe", "/optimize+", "/codepage:65001",
           "/reference:System.Windows.Forms.dll", "/reference:System.dll",
           "/win32icon:" + ICO, "/out:" + out, src]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise SystemExit("csc failed: " + (r.stdout + r.stderr).decode("gbk", "replace")[-800:])
    os.replace(out, LAUNCHER)


def build_runtime(force=False):
    if os.path.exists(os.path.join(RUNTIME, "pythonw.exe")) and not force:
        return
    if not os.path.isdir(PY_SRC):
        raise SystemExit("找不到 Python 运行时源：" + PY_SRC)
    if os.path.exists(RUNTIME):
        shutil.rmtree(RUNTIME)
    os.makedirs(os.path.join(RUNTIME, "Lib", "site-packages"), exist_ok=True)
    # 根目录：pythonw / python + dll + license
    for fn in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
               "vcruntime140_1.dll", "LICENSE.txt"):
        src = os.path.join(PY_SRC, fn)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(RUNTIME, fn))
    # DLLs（保留完整，ssl/sqlite/tk 之外的都在；体积约 17MB）
    shutil.copytree(os.path.join(PY_SRC, "DLLs"), os.path.join(RUNTIME, "DLLs"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "tcl*.dll", "tk*.dll", "*_tkinter.pyd"))
    # 标准库（去掉用不到的目录与 __pycache__）
    shutil.copytree(os.path.join(PY_SRC, "Lib"), os.path.join(RUNTIME, "Lib"), ignore=_ignore_stdlib, dirs_exist_ok=True)
    # 只需要的第三方包：numpy（含 numpy.libs）+ Pillow
    sp_src = os.path.join(PY_SRC, "Lib", "site-packages")
    sp_dst = os.path.join(RUNTIME, "Lib", "site-packages")
    for name in ("numpy", "numpy.libs", "PIL", "numpy-2.3.5.dist-info", "pillow-12.3.0.dist-info"):
        src = os.path.join(sp_src, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(sp_dst, name), ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "tests"), dirs_exist_ok=True)
    # 统计
    total = 0
    for root, _dirs, files in os.walk(RUNTIME):
        for fn in files:
            total += os.path.getsize(os.path.join(root, fn))
    print("runtime built: %.1f MB" % (total / 1048576.0))


def check():
    print("launcher:", os.path.exists(LAUNCHER), LAUNCHER)
    print("runtime:", os.path.exists(os.path.join(RUNTIME, "pythonw.exe")), RUNTIME)


def ensure_all(force=False):
    build_launcher(force)
    build_runtime(force)


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    else:
        t0 = time.time()
        ensure_all("--force" in sys.argv)
        check()
        print("done %.1fs" % (time.time() - t0))
