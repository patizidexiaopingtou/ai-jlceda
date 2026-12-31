#!/usr/bin/env python3
"""工程状态持久化：默认值、乐观锁浅合并、跨进程独占锁和原子替换。"""

import argparse
import contextlib
import errno
import json
import os
from collections.abc import Mapping
from pathlib import Path
import sys
import tempfile
import threading
import time

STATE_DIR = ".ai-jlceda"
STATE_FILE = "project.json"
LOCK_FILE = "project.lock"
LOCK_TIMEOUT = 30
_RETRY_SECONDS = 5
_RETRY_INTERVAL = 10 / 1000
_STATE_FIELDS = (
    ("constraints", dict),
    ("issues", list),
    ("decisions", list),
    ("verification", dict),
)
_THREAD_LOCK = threading.Lock()


class StateError(ValueError):
    """状态读写失败的基类。"""


class StateCorruptedError(StateError):
    """状态文件不是合法的 UTF-8 或不符合状态结构。"""


class RevisionConflictError(StateError):
    """期望 revision 与当前 revision 不一致。"""


class PatchError(StateError):
    """patch 不合法，例如包含 revision 或字段类型错误。"""


def _new_state():
    return {
        "revision": 0,
        "constraints": {},
        "issues": [],
        "decisions": [],
        "verification": {},
    }


def _state_paths(root):
    state_dir = Path(root) / STATE_DIR
    return state_dir, state_dir / STATE_FILE


def _reject_constant(token):
    raise ValueError("非法 JSON 常量: {}".format(token))


def _validated_state(data, path):
    if not isinstance(data, dict):
        raise StateCorruptedError(
            "状态文件损坏 ({}): 顶层必须是 JSON 对象".format(path)
        )
    revision = data.get("revision")
    if type(revision) is not int or revision < 0:
        raise StateCorruptedError(
            "状态文件损坏 ({}): revision 必须是非负整数".format(path)
        )
    state = dict(data)
    for key, expected_type in _STATE_FIELDS:
        if key not in state:
            state[key] = _new_state()[key]
        elif not isinstance(state[key], expected_type):
            kind = "JSON 对象" if expected_type is dict else "JSON 数组"
            raise StateCorruptedError(
                "状态文件损坏 ({}): {} 必须是{}".format(path, key, kind)
            )
    return state


def _read_bytes_with_retry(path):
    deadline = None
    while True:
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None
        except PermissionError as exc:
            if os.name != "nt" or not path.is_file():
                raise
            if (
                getattr(exc, "winerror", None) not in (5, 32, None)
                or exc.errno not in (errno.EACCES, errno.EAGAIN, None)
            ):
                raise
            if deadline is None:
                deadline = time.monotonic() + _RETRY_SECONDS
            if time.monotonic() >= deadline:
                raise
            time.sleep(_RETRY_INTERVAL)


def _decode_state(path):
    raw = _read_bytes_with_retry(path)
    if raw is None:
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StateCorruptedError(
            "状态文件损坏 ({}): 不是有效的 UTF-8: {}".format(path, exc)
        ) from exc
    try:
        data = json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise StateCorruptedError(
            "状态文件损坏 ({}): JSON 解析失败（第 {} 行第 {} 列）: {}".format(
                path, exc.lineno, exc.colno, exc.msg
            )
        ) from exc
    except ValueError as exc:
        raise StateCorruptedError(
            "状态文件损坏 ({}): {}".format(path, exc)
        ) from exc
    return _validated_state(data, path)


def load_state(root):
    """读取工程状态；文件缺失时返回全新默认状态。"""
    _, path = _state_paths(root)
    state = _decode_state(path)
    return _new_state() if state is None else state


@contextlib.contextmanager
def _exclusive_lock(state_dir):
    lock_path = state_dir / LOCK_FILE
    with _THREAD_LOCK:
        handle = open(str(lock_path), "a+b")
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                deadline = time.monotonic() + LOCK_TIMEOUT
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError as exc:
                        if exc.errno not in (
                            errno.EACCES,
                            errno.EAGAIN,
                            errno.EDEADLK,
                        ):
                            raise
                        if time.monotonic() >= deadline:
                            raise StateError(
                                "获取状态锁超时: {}".format(lock_path)
                            ) from exc
                        time.sleep(50 / 1000)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _replace_with_retry(source, target):
    if os.name != "nt":
        os.replace(source, target)
        return
    deadline = time.monotonic() + _RETRY_SECONDS
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError as exc:
            # Windows 上并发读者短暂占用目标文件时会产生共享冲突，稍后重试。
            if (
                getattr(exc, "winerror", None) not in (5, 32)
                or time.monotonic() >= deadline
            ):
                raise
            time.sleep(_RETRY_INTERVAL)


def _write_state_atomic(path, state):
    fd, temp_name = tempfile.mkstemp(
        prefix=".project.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(state, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(temp_name, str(path))
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _normalize_expected(expected_revision):
    if type(expected_revision) is not int or expected_revision < 0:
        raise StateError("expected_revision 必须是非负整数")
    return expected_revision


def _check_patch_keys(value):
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise PatchError("patch 的键必须是字符串")
            _check_patch_keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_patch_keys(item)


def _normalize_patch(patch):
    if not isinstance(patch, Mapping):
        raise PatchError("patch 必须是 JSON 对象（dict）")
    data = dict(patch)
    if "revision" in data:
        raise PatchError("patch 不得包含 revision 字段")
    _check_patch_keys(data)
    try:
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False)
        encoded.encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PatchError("patch 不是合法 JSON 数据: {}".format(exc)) from exc
    data = json.loads(encoded)
    for key, expected_type in _STATE_FIELDS:
        if key in data and not isinstance(data[key], expected_type):
            kind = "JSON 对象" if expected_type is dict else "JSON 数组"
            raise PatchError("patch.{} 必须是{}".format(key, kind))
    return data


def update_state(root, patch, expected_revision):
    """按乐观锁浅合并更新状态；仅替换 patch 明确给出的顶层字段。"""
    expected_revision = _normalize_expected(expected_revision)
    changes = _normalize_patch(patch)
    state_dir, path = _state_paths(root)
    state_dir.mkdir(parents=True, exist_ok=True)
    with _exclusive_lock(state_dir):
        current = load_state(root)
        if current["revision"] != expected_revision:
            raise RevisionConflictError(
                "revision 冲突: expected {}, actual {}".format(
                    expected_revision, current["revision"]
                )
            )
        updated = dict(current)
        updated.update(changes)
        updated["revision"] = current["revision"] + 1
        _write_state_atomic(path, updated)
        return updated


def _load_patch_file(filename):
    try:
        raw = Path(filename).read_bytes()
    except OSError as exc:
        raise StateError("无法读取 patch 文件 {}: {}".format(filename, exc)) from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StateError(
            "patch 文件 {} 不是有效 UTF-8: {}".format(filename, exc)
        ) from exc
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise StateError(
            "patch 文件 {} 不是有效 JSON（第 {} 行第 {} 列）: {}".format(
                filename, exc.lineno, exc.colno, exc.msg
            )
        ) from exc
    except ValueError as exc:
        raise StateError("patch 文件 {} 不是有效 JSON: {}".format(filename, exc)) from exc


def _print_json(stream, value):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        stream.flush()
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        stream.write(text)


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="project_state.py",
        description="读取或更新工程目录下的 .ai-jlceda/project.json",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("show", help="输出工程状态 JSON")
    show.add_argument("root", help="工程目录")

    update = commands.add_parser("update", help="按乐观锁浅合并 patch 并输出新状态")
    update.add_argument("root", help="工程目录")
    update.add_argument("--patch", required=True, metavar="FILE", help="JSON patch 文件")
    update.add_argument(
        "--expected", required=True, type=int, metavar="N", help="期望的 revision"
    )
    return parser


def main(argv=None):
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "show":
            result = load_state(args.root)
        else:
            patch = _load_patch_file(args.patch)
            result = update_state(args.root, patch, args.expected)
    except (StateError, OSError, UnicodeError) as exc:
        _print_json(sys.stderr, {"error": str(exc)})
        return 1
    _print_json(sys.stdout, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
