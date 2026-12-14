"""运行时路径解析（源码运行 / Nuitka 单文件运行 / Nuitka 目录运行）。

本项目的发布形态是「一个可执行文件 + config.yaml + logs」：

* ``APP_DIR``：用户可见的目录，存放 ``config.yaml``、运行时生成 ``logs`` 和
  自动生成的 ``certs/``。源码运行时就是项目根目录；Nuitka 单文件（--onefile）
  运行时是 exe 所在目录，而不是 Nuitka 的临时解包目录。
* ``RESOURCE_DIR``：只读资源所在目录，存放打包进程序的 ``rules/``、``assets/``
  等。源码运行时与 ``APP_DIR`` 相同；Nuitka 单文件运行时是临时解包目录
  （程序退出后自动删除，不会在 exe 旁边留下任何文件）。证书不在此处打包。

注意：Nuitka 单文件运行时 ``sys.executable`` 指向临时解包目录里的 python.exe，
不能用来定位当前目录；``__compiled__.containing_dir``（缺失时用
``__compiled__.original_argv0``）才是原始 exe 所在目录。
"""

from pathlib import Path
import sys


def _compiled_object():
    """返回 Nuitka 注入到 __main__ 的编译对象；源码运行时返回 None。"""
    main_module = sys.modules.get("__main__")
    return getattr(main_module, "__compiled__", None)


def _compiled_app_dir(compiled) -> Path:
    containing_dir = getattr(compiled, "containing_dir", None)
    if containing_dir:
        return Path(str(containing_dir)).resolve()
    original_argv0 = getattr(compiled, "original_argv0", None)
    if original_argv0:
        return Path(str(original_argv0)).resolve().parent
    if sys.argv and sys.argv[0]:
        return Path(sys.argv[0]).resolve().parent
    return Path.cwd().resolve()


def app_dir() -> Path:
    """返回可执行文件（或源码 main.py）所在目录。"""
    compiled = _compiled_object()
    if compiled is not None:
        return _compiled_app_dir(compiled)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_dir() -> Path:
    """返回打包资源目录（单文件模式下是临时解包目录）。"""
    return Path(__file__).resolve().parent


APP_DIR = app_dir()
RESOURCE_DIR = resource_dir()


def is_compiled_program() -> bool:
    """当前是否为 Nuitka / PyInstaller 等编译后的独立程序。"""
    return _compiled_object() is not None or bool(getattr(sys, "frozen", False))


def executable_path() -> Path:
    """返回用户双击/启动的原始程序路径。

    Nuitka 单文件模式下 ``sys.executable`` 是临时解包目录里的 python.exe，
    不能用于开机自启动、提权重启或自我重启；这里统一返回原始程序。
    """
    compiled = _compiled_object()
    if compiled is not None:
        original_argv0 = getattr(compiled, "original_argv0", None)
        if original_argv0:
            return Path(str(original_argv0)).resolve()
        if sys.argv and sys.argv[0]:
            return Path(sys.argv[0]).resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    return Path(sys.executable).resolve()


def launch_argv() -> list:
    """返回重新启动当前程序所需的完整 argv。"""
    if is_compiled_program():
        command = [str(executable_path())]
        if sys.argv:
            command.extend(sys.argv[1:])
        return command
    return [sys.executable] + list(sys.argv)


def resolve_app_path(value) -> Path:
    """把相对路径解析到 APP_DIR（例如 config.yaml、logs）。"""
    path = Path(str(value)).expanduser()
    if path.is_absolute():
        return path
    return APP_DIR / path


def resolve_resource_path(value) -> Path:
    """把相对资源路径解析到 APP_DIR 或打包资源目录。

    用户可以在 exe 旁边放同名文件覆盖内置资源（先查 APP_DIR）；
    没有覆盖时使用打进可执行文件的资源（RESOURCE_DIR）。
    """
    path = Path(str(value)).expanduser()
    if path.is_absolute():
        return path
    app_candidate = APP_DIR / path
    if app_candidate.exists():
        return app_candidate
    return RESOURCE_DIR / path


def describe_paths() -> str:
    """返回便于诊断的路径说明（不用于正常业务逻辑）。"""
    return "APP_DIR={0}; RESOURCE_DIR={1}".format(APP_DIR, RESOURCE_DIR)
