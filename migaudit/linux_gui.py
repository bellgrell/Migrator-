"""Linux 原生窗口（GTK3 + WebKit2GTK）内嵌本地 Web 控制台。

方案 A：保留原生窗口，不打开浏览器；窗口内是同一套本地 Web UI。
"""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional


APP_TITLE = "MigraAudit · 数据迁移审计平台"


def _project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _backend_python(root: str) -> str:
    override = os.environ.get("MIGAUDIT_BACKEND_PYTHON", "").strip()
    if override and os.path.isfile(override) and os.access(override, os.X_OK):
        return override
    venv = os.path.join(root, ".venv", "bin", "python")
    if os.path.isfile(venv) and os.access(venv, os.X_OK):
        return venv
    return sys.executable


def _health(url: str, timeout: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=0.5) as response:
                data = json.loads(response.read().decode("utf-8"))
                if data.get("app") == "MigraAudit":
                    return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


class Backend:
    def __init__(self, root: str, data_dir: str):
        self.root = root
        self.data_dir = data_dir
        self.port = _free_port()
        self.process: Optional[subprocess.Popen] = None
        self.log_path = os.path.join(data_dir, "linux-gui-backend.log")
        self.log = None

    def start(self) -> str:
        os.makedirs(self.data_dir, exist_ok=True)
        self.log = open(self.log_path, "ab", buffering=0)
        command = [
            _backend_python(self.root), "-m", "migaudit", "serve",
            "--host", "127.0.0.1", "--port", str(self.port), "--data-dir", self.data_dir,
        ]
        self.process = subprocess.Popen(
            command, cwd=self.root, stdin=subprocess.DEVNULL, stdout=self.log,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        url = f"http://127.0.0.1:{self.port}"
        if not _health(url):
            self.stop()
            raise RuntimeError(f"本地审计服务未启动，日志：{self.log_path}")
        return url

    def stop(self) -> None:
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            except Exception:
                try:
                    process.terminate()
                except Exception:
                    pass
        if self.log is not None:
            try:
                self.log.close()
            except Exception:
                pass
            self.log = None


def _export_filename(uri: str) -> str:
    parsed = urllib.parse.urlparse(uri)
    query = urllib.parse.parse_qs(parsed.query)
    fmt = str((query.get("format") or ["html"])[0]).lower()
    if fmt not in ("html", "csv", "json", "pdf"):
        fmt = "html"
    match = re.search(r"/runs/([^/]+)/export", parsed.path)
    run_id = match.group(1) if match else "report"
    run_id = re.sub(r"[^A-Za-z0-9_.-]", "_", run_id)
    return f"migaudit_{run_id}.{fmt}"


def save_export(parent, uri: str) -> None:
    """下载导出文件到 ~/Downloads，不依赖系统浏览器。"""
    from gi.repository import Gtk

    downloads = os.path.expanduser("~/Downloads")
    try:
        os.makedirs(downloads, exist_ok=True)
    except OSError:
        pass
    folder = downloads if os.path.isdir(downloads) else os.path.expanduser("~")
    filename = _export_filename(uri)
    stem, ext = os.path.splitext(filename)
    path = os.path.join(folder, filename)
    counter = 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem}-{counter}{ext}")
        counter += 1
    try:
        request = urllib.request.Request(uri, headers={"User-Agent": "MigraAudit-native-export"})
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
        if not payload:
            raise RuntimeError("导出内容为空 / empty export")
        with open(path, "wb") as handle:
            handle.write(payload)
    except Exception as exc:
        dialog = Gtk.MessageDialog(
            parent=parent,
            message_type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE,
            text="导出失败 / Export failed",
        )
        dialog.format_secondary_text(str(exc))
        dialog.run()
        dialog.destroy()
        return
    dialog = Gtk.MessageDialog(
        parent=parent,
        message_type=Gtk.MessageType.INFO,
        buttons=Gtk.ButtonsType.NONE,
        text="导出完成 / Export complete",
    )
    dialog.add_button("关闭", Gtk.ResponseType.CLOSE)
    dialog.add_button("打开文件", Gtk.ResponseType.OK)
    dialog.format_secondary_text(path)
    response = dialog.run()
    dialog.destroy()
    if response == Gtk.ResponseType.OK:
        try:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def main() -> int:
    try:
        import gi
        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gdk, Gtk, WebKit2
    except Exception as exc:
        sys.stderr.write(
            "无法加载 GTK3 / WebKit2GTK。\n"
            "Ubuntu/Debian: sudo apt install python3-gi gir1.2-webkit2-4.1 libgtk-3-0\n"
            f"详情: {exc}\n"
        )
        return 2

    checked = Gtk.init_check()
    display_ok = checked[0] if isinstance(checked, tuple) else bool(checked)
    if not display_ok:
        sys.stderr.write("没有可用的图形显示。请在远程桌面/本地桌面启动。\n")
        return 2

    root = os.environ.get("MIGAUDIT_ROOT") or _project_root()
    data_dir = os.environ.get("MIGAUDIT_DATA_DIR") or os.path.join(root, "data")
    backend = Backend(root, data_dir)
    try:
        url = backend.start()
    except Exception as exc:
        dialog = Gtk.MessageDialog(
            message_type=Gtk.MessageType.ERROR, buttons=Gtk.ButtonsType.CLOSE,
            text="MigraAudit 启动失败",
        )
        dialog.format_secondary_text(str(exc))
        dialog.run()
        dialog.destroy()
        return 1

    window = Gtk.Window(title=APP_TITLE)
    window.set_default_size(1440, 960)
    window.set_position(Gtk.WindowPosition.CENTER)
    icon = os.path.join(root, "packaging", "migraaudit.png")
    if os.path.isfile(icon):
        try:
            window.set_icon_from_file(icon)
        except Exception:
            pass

    webview = WebKit2.WebView()
    try:
        webview.get_settings().set_enable_page_cache(False)
    except Exception:
        pass
    webview.load_uri(url)
    window.add(webview)

    def on_decide_policy(_webview, decision, decision_type):
        if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri() or ""
            if "/export" in uri:
                save_export(window, uri)
                decision.ignore()
                return True
        return False

    webview.connect("decide-policy", on_decide_policy)

    def on_key(_window, event):
        control = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        if control and event.keyval in (Gdk.KEY_r, Gdk.KEY_R):
            webview.reload()
            return True
        if control and event.keyval in (Gdk.KEY_q, Gdk.KEY_Q):
            window.destroy()
            return True
        if event.keyval == Gdk.KEY_F11:
            if window.get_window() is not None:
                if window.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                    window.unfullscreen()
                else:
                    window.fullscreen()
            return True
        return False

    window.connect("key-press-event", on_key)
    window.connect("destroy", lambda _w: Gtk.main_quit())
    window.show_all()
    try:
        Gtk.main()
    finally:
        backend.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
