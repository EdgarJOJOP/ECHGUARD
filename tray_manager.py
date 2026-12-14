#!/usr/bin/env python3
"""
Windows 系统托盘与开机自启动支持
====================================
只在 Windows 上启用；其它平台 ``TrayController.start()`` 直接返回 False。

功能：
  - 托盘图标：控制台窗口最小化后自动隐藏到托盘；
  - 右键菜单：打开窗口 / 开机自启动（可勾选）/ 退出；
  - 开机自启动：写入当前用户注册表
    ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``，
    值名 ``ECHGUARD``，命令指向**当前正在运行的可执行文件**
    （源码运行时为 pythonw.exe + main.py）。

本模块不修改任何业务逻辑，托盘启动失败不影响 DNS 服务。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional

from runtime_paths import executable_path

logger = logging.getLogger("echguard.tray")

IS_WINDOWS = sys.platform == "win32"

AUTOSTART_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "ECHGUARD"
TRAY_NAME = "ECHGUARD"
TRAY_TITLE = "ECHGUARD"

SW_HIDE = 0
SW_SHOW = 5
SW_RESTORE = 9


def is_compiled() -> bool:
    """当前是否为 Nuitka / PyInstaller 等编译后的独立程序。"""
    if globals().get("__compiled__") or getattr(sys, "frozen", False):
        return True
    main_module = sys.modules.get("__main__")
    return bool(getattr(main_module, "__compiled__", None))


def _find_main_script() -> Optional[Path]:
    """源码运行时找到 main.py；找不到返回 None。"""
    candidates: List[Path] = []
    if sys.argv and sys.argv[0]:
        candidates.append(Path(sys.argv[0]))
    main_module = sys.modules.get("__main__")
    if main_module is not None:
        main_file = getattr(main_module, "__file__", None)
        if main_file:
            candidates.append(Path(main_file))
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_file() and resolved.suffix.lower() == ".py":
            return resolved
    return None


def build_launch_command(
    compiled: bool,
    executable: str,
    script: Optional[Path],
) -> List[str]:
    """根据是否编译及脚本路径生成启动命令（纯函数，便于测试）。"""
    exe = Path(executable)
    if compiled or script is None:
        return [str(exe)]
    python = exe.with_name("pythonw.exe")
    if not python.is_file():
        python = exe
    return [str(python), str(script)]


def current_launch_command() -> List[str]:
    """返回用于开机自启动的当前程序启动命令。"""
    compiled = is_compiled()
    script = None if compiled else _find_main_script()
    executable = str(executable_path()) if compiled else sys.executable
    return build_launch_command(compiled, executable, script)


def build_autostart_command() -> str:
    """返回可写入注册表 Run 值的命令行字符串（自动处理路径引号）。"""
    return subprocess.list2cmdline(current_launch_command())


class AutostartManager:
    """当前用户开机自启动（HKCU Run）读写。"""

    def __init__(
        self,
        value_name: str = AUTOSTART_VALUE_NAME,
        key_path: str = AUTOSTART_KEY_PATH,
        command_provider: Callable[[], str] = build_autostart_command,
    ) -> None:
        self._value_name = value_name
        self._key_path = key_path
        self._command_provider = command_provider

    def command(self) -> str:
        return self._command_provider()

    def existing_command(self) -> Optional[str]:
        """读取现有命令；不存在/非字符串/读取失败返回 None。"""
        if not IS_WINDOWS:
            return None
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, self._key_path, 0, winreg.KEY_READ
            ) as key:
                value, _ = winreg.QueryValueEx(key, self._value_name)
        except FileNotFoundError:
            return None
        except OSError as exc:
            if getattr(exc, "winerror", None) == 2:
                return None
            logger.warning("读取开机自启动注册表失败: %s", exc)
            return None
        if isinstance(value, str):
            return value
        return None

    def is_enabled(self) -> bool:
        """当前运行文件的命令是否恰好已写入 Run 值。"""
        try:
            return self.existing_command() == self.command()
        except Exception as exc:  # 防御：命令生成失败也不弹出异常
            logger.debug("判断开机自启动状态失败: %s", exc)
            return False

    def enable(self) -> None:
        """开启开机自启动（覆盖同名旧值）。"""
        if not IS_WINDOWS:
            raise RuntimeError("开机自启动仅支持 Windows")
        import winreg

        command = self.command()
        if not command:
            raise ValueError("无法生成开机自启动命令")
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, self._key_path, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, self._value_name, 0, winreg.REG_SZ, command)

    def disable(self) -> bool:
        """关闭开机自启动；值本来不存在时返回 False。"""
        if not IS_WINDOWS:
            raise RuntimeError("开机自启动仅支持 Windows")
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, self._key_path, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, self._value_name)
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            if getattr(exc, "winerror", None) == 2:
                return False
            raise

    def toggle(self) -> bool:
        """切换开机自启动并返回切换后的状态。"""
        if self.is_enabled():
            self.disable()
        else:
            self.enable()
        return self.is_enabled()


class WinConsole:
    """对 Win32 控制台窗口的薄封装（可注入假实现用于测试）。"""

    def __init__(self, kernel32: Any = None, user32: Any = None) -> None:
        self._kernel32 = kernel32
        self._user32 = user32

    def _apis(self) -> Any:
        if self._kernel32 is None or self._user32 is None:
            import ctypes

            if self._kernel32 is None:
                self._kernel32 = ctypes.windll.kernel32
            if self._user32 is None:
                self._user32 = ctypes.windll.user32
        return self._kernel32, self._user32

    def hwnd(self) -> int:
        if not IS_WINDOWS:
            return 0
        kernel32, _ = self._apis()
        try:
            return int(kernel32.GetConsoleWindow() or 0)
        except Exception:
            return 0

    def is_minimized(self, hwnd: int) -> bool:
        _, user32 = self._apis()
        return bool(user32.IsIconic(hwnd))

    def hide(self, hwnd: int) -> None:
        _, user32 = self._apis()
        user32.ShowWindow(hwnd, SW_HIDE)

    def show(self, hwnd: int) -> None:
        _, user32 = self._apis()
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.ShowWindow(hwnd, SW_RESTORE)
        try:
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass


class TrayController:
    """托盘图标、右键菜单与控制台最小化监听。"""

    def __init__(
        self,
        on_exit: Callable[[], None],
        *,
        title: str = TRAY_TITLE,
        name: str = TRAY_NAME,
        autostart: Optional[AutostartManager] = None,
        project_root: Optional[str] = None,
        console: Optional[WinConsole] = None,
        tray_module: Any = None,
        image_factory: Optional[Callable[[], Any]] = None,
        watch_console: bool = True,
        watch_interval: float = 0.5,
    ) -> None:
        self._on_exit = on_exit
        self._title = title
        self._name = name
        self._autostart = autostart or AutostartManager()
        self._project_root = (
            Path(project_root) if project_root else Path(__file__).resolve().parent
        )
        self._console = console or WinConsole()
        self._tray_module = tray_module
        self._image_factory = image_factory
        self._watch_console = watch_console
        self._watch_interval = max(0.05, float(watch_interval))

        self._icon: Any = None
        self._started = False
        self._stop_event = threading.Event()
        self._console_thread: Optional[threading.Thread] = None
        self._hidden_to_tray = False
        self._exiting = False

    # ---------------- 启动 / 停止 ----------------

    def start(self) -> bool:
        """启动托盘；失败只记录日志并返回 False，不中断主程序。"""
        if not IS_WINDOWS:
            return False
        if self._started:
            return True
        try:
            tray = self._tray_module
            if tray is None:
                import pystray as tray  # type: ignore
            image = self._load_icon_image()
            menu = self._build_menu(tray)
            icon = tray.Icon(self._name, image, self._title, menu)
            icon.run_detached()
            self._icon = icon
            self._stop_event.clear()
            self._started = True
            if self._watch_console:
                thread = threading.Thread(
                    target=self._watch_console_loop,
                    name="echguard-tray-console",
                    daemon=True,
                )
                self._console_thread = thread
                thread.start()
            logger.info("系统托盘已启动（右键托盘图标可设置开机自启动）")
            return True
        except Exception as exc:
            logger.warning("系统托盘启动失败，程序继续运行: %s", exc)
            self._icon = None
            self._started = False
            return False

    def stop(self) -> None:
        """移除托盘图标并停止监听线程（可重复调用）。"""
        self._stop_event.set()
        icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()
            except Exception as exc:
                logger.debug("停止托盘图标异常: %s", exc)
        thread = self._console_thread
        self._console_thread = None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._started = False

    # ---------------- 菜单动作 ----------------

    def show_window(self) -> bool:
        """恢复/显示控制台窗口。"""
        try:
            hwnd = self._console.hwnd()
            if not hwnd:
                self._notify("当前没有可显示的窗口", self._title)
                return False
            self._console.show(hwnd)
            self._hidden_to_tray = False
            return True
        except Exception as exc:
            logger.warning("打开窗口失败: %s", exc)
            self._notify("打开窗口失败: %s" % exc, self._title)
            return False

    def is_autostart_enabled(self) -> bool:
        try:
            return self._autostart.is_enabled()
        except Exception as exc:
            logger.debug("读取开机自启动状态异常: %s", exc)
            return False

    def toggle_autostart(self) -> bool:
        """切换开机自启动并返回切换后的状态。"""
        try:
            enabled = self._autostart.toggle()
        except Exception as exc:
            logger.warning("切换开机自启动失败: %s", exc)
            self._notify("开机自启动设置失败: %s" % exc, self._title)
            return self.is_autostart_enabled()
        self._update_menu()
        self._notify(
            "开机自启动已开启" if enabled else "开机自启动已关闭",
            self._title,
        )
        return enabled

    def exit(self) -> None:
        """退出：通知主程序异步停止，再移除托盘。"""
        if self._exiting:
            return
        self._exiting = True
        try:
            self._on_exit()
        except Exception as exc:
            logger.warning("退出回调异常: %s", exc)
        self.stop()

    # ---------------- 控制台最小化监听 ----------------

    def _watch_console_loop(self) -> None:
        while not self._stop_event.wait(self._watch_interval):
            self._check_console_once()

    def _check_console_once(self) -> None:
        """检测一次控制台是否被最小化；最小化则隐藏到托盘。"""
        try:
            hwnd = self._console.hwnd()
            if not hwnd:
                return
            if self._hidden_to_tray:
                return
            if self._console.is_minimized(hwnd):
                self._hidden_to_tray = True
                self._console.hide(hwnd)
                self._notify(
                    "已最小化到托盘，右键托盘图标可打开窗口、设置开机自启动或退出",
                    self._title,
                )
        except Exception as exc:
            logger.debug("检测控制台最小化状态异常: %s", exc)

    # ---------------- 内部辅助 ----------------

    def _notify(self, message: str, title: Optional[str] = None) -> None:
        icon = self._icon
        if icon is None:
            return
        try:
            icon.notify(message, title or self._title)
        except Exception as exc:
            logger.debug("托盘通知失败: %s", exc)

    def _update_menu(self) -> None:
        icon = self._icon
        if icon is None:
            return
        try:
            icon.update_menu()
        except Exception as exc:
            logger.debug("刷新托盘菜单失败: %s", exc)

    def _build_menu(self, tray: Any) -> Any:
        Menu = tray.Menu
        MenuItem = tray.MenuItem
        return Menu(
            MenuItem("打开窗口", self._menu_show_window, default=True),
            MenuItem(
                "开机自启动",
                self._menu_toggle_autostart,
                checked=self._menu_autostart_checked,
            ),
            Menu.SEPARATOR,
            MenuItem("退出", self._menu_exit),
        )

    def _load_icon_image(self) -> Any:
        if self._image_factory is not None:
            return self._image_factory()
        from PIL import Image, ImageDraw  # type: ignore

        icon_path = self._project_root / "assets" / "ECHGUARD.ico"
        if icon_path.is_file():
            try:
                with Image.open(icon_path) as image:
                    return image.convert("RGBA")
            except Exception as exc:
                logger.debug("加载托盘图标 %s 失败，改用内置图标: %s", icon_path, exc)
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((2, 2, 62, 62), fill=(27, 94, 180, 255), outline=(255, 255, 255, 255), width=3)
        try:
            draw.text((15, 25), "DNS", fill=(255, 255, 255, 255))
        except Exception:
            pass
        return image

    def _menu_show_window(self, icon: Any = None, item: Any = None) -> None:
        self.show_window()

    def _menu_toggle_autostart(self, icon: Any = None, item: Any = None) -> None:
        self.toggle_autostart()

    def _menu_autostart_checked(self, item: Any = None) -> bool:
        return self.is_autostart_enabled()

    def _menu_exit(self, icon: Any = None, item: Any = None) -> None:
        self.exit()

    # 供测试/外部查询
    @property
    def running(self) -> bool:
        return self._started

    @property
    def hidden_to_tray(self) -> bool:
        return self._hidden_to_tray
