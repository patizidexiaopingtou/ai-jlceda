#!/usr/bin/env python3
"""独立审计 dfm_handoff.py 生成的任务单、回执与报告的证据完整性。

只读取文件、解析 JSON 与校验 ZIP，不执行外部命令，不修改输入，也不代替人工放行。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

MODES = ("parse", "run", "inspect")
BASES = ("core_red", "silk_red", "advisory_red")
COUNT_KEYS = ("core_red_count", "silk_red_count", "advisory_red_count", "warn_count")
ITEM_KEYS = tuple(b + "_items" for b in BASES)
RED_COUNT_KEYS = COUNT_KEYS[:3]
RECEIPT_KEYS = {
    "board", "mode", "rc", "source", "command", "log", "report", "sha256",
    "native", "blocked", "overall", *COUNT_KEYS, *BASES,
}
HEX_RE = re.compile(r"^[0-9a-f]{64}$")
PYTHON_RE = re.compile(r"^python[0-9.]*(?:\.exe)?$", re.IGNORECASE)
DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_sha(value):
    return isinstance(value, str) and HEX_RE.match(value) is not None


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_resolve(path, base=None):
    try:
        p = Path(path)
        if not p.is_absolute() and base is not None:
            p = base / p
        return p.resolve(strict=False)
    except (OSError, TypeError, ValueError):
        return None


def _same_path(a, b):
    if a is None or b is None:
        return False
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def _within(path, base):
    if path is None or base is None:
        return False
    try:
        a = os.path.normcase(str(path))
        b = os.path.normcase(str(base))
        return os.path.commonpath([a, b]) == b
    except ValueError:
        return False


def _reject_constant(value):
    raise ValueError("JSON 含非法常量 " + value)


def _unique_object(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("JSON 含重复键 " + str(key))
        data[key] = value
    return data


def _load_json(path, label):
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        return None, "%s 无法读取: %s" % (label, e.strerror or e)
    if not raw.strip():
        return None, "%s 为空" % label
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "%s 不是 UTF-8" % label
    try:
        data = json.loads(text, object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant)
    except (ValueError, RecursionError) as e:
        return None, "%s JSON 非法: %s" % (label, e)
    if not isinstance(data, dict):
        return None, "%s 不是 JSON 对象" % label
    return data, None


def _check_command(receipt, mode, category, stored, root, result_root, errors):
    cmd = receipt.get("command")
    if not isinstance(cmd, list) or not all(isinstance(v, str) for v in cmd):
        errors.append("回执 command 不是字符串列表")
        return
    lengths = {"parse": 7, "run": 11, "inspect": 13}
    if mode not in lengths:
        return
    if len(cmd) != lengths[mode]:
        errors.append("回执 command 参数数量与模式不符")
        return
    if not PYTHON_RE.match(Path(cmd[0]).name):
        errors.append("回执 command 解释器异常")
    if cmd[1] != "-B":
        errors.append("回执 command 未使用 -B")
    if cmd[3] != mode:
        errors.append("回执 command 模式不匹配")
    tool = _safe_resolve(cmd[2], root)
    expected_tool = _safe_resolve(stored.get("tool"), root)
    if not _same_path(tool, expected_tool):
        errors.append("回执 command 工具路径不匹配")
    source = stored.get("source")
    expected_report = _safe_resolve(result_root / "report.json")

    if mode == "run":
        if cmd[4] != "--gerber" or cmd[5] != source:
            errors.append("回执 command 输入源不匹配")
        if cmd[6] != "--out-dir" or cmd[8] != "--strict-silk" or cmd[9] != "--json-out":
            errors.append("回执 command 选项与 run 不符")
        out_dir = _safe_resolve(cmd[7], root)
        if not _within(out_dir, result_root) or not _same_path(
                out_dir, _safe_resolve(result_root / "native")):
            errors.append("回执 command 输出目录越界或不匹配")
        report_arg = cmd[10]
    else:
        if cmd[4] != source:
            errors.append("回执 command 输入源不匹配")
        if mode == "inspect":
            if cmd[5] != "--category" or cmd[6] != category:
                errors.append("回执 command 分类不匹配")
            if cmd[7] != "--board-json" or cmd[8] != stored.get("board"):
                errors.append("回执 command 板级输入不匹配")
            if cmd[9] != "--severity" or cmd[10] != "ALL" or cmd[11] != "--json-out":
                errors.append("回执 command 选项与 inspect 不符")
            report_arg = cmd[12]
        else:
            if cmd[5] != "--json-out":
                errors.append("回执 command 选项与 parse 不符")
            report_arg = cmd[6]

    report_path = _safe_resolve(report_arg, root)
    if not _within(report_path, result_root) or not _same_path(
            report_path, expected_report):
        errors.append("回执 command 报告路径越界或不匹配")


def _check_zip(path, errors):
    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if not infos:
                errors.append("原生 dfm.zip 为空")
                return
            has_file = False
            for info in infos:
                name = info.filename
                if (not name or "\x00" in name or name.startswith("/")
                        or name.startswith("\\") or DRIVE_RE.match(name)):
                    errors.append("dfm.zip 含非法路径: " + repr(name))
                    return
                if ".." in name.replace("\\", "/").split("/"):
                    errors.append("dfm.zip 含越界路径: " + repr(name))
                    return
                if not info.is_dir():
                    has_file = True
            if not has_file:
                errors.append("dfm.zip 不含文件")
                return
            bad = zf.testzip()
            if bad is not None:
                errors.append("dfm.zip CRC 校验失败: " + str(bad))
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError,
            NotImplementedError, EOFError) as e:
        errors.append("dfm.zip 无效: %s" % e)


def _check_report(data, mode, receipt, rc, rc_valid, blocked, errors):
    if not data:
        errors.append("报告为空")
    overall = data.get("overall")
    if "overall" in data:
        if not isinstance(overall, str) or not overall.strip():
            errors.append("报告 overall 非法")
        elif overall not in ("PASS", "PASS_WITH_WARN", "BLOCK"):
            errors.append("报告 overall 取值非法: " + overall)
        if "overall" in receipt:
            if not isinstance(receipt["overall"], str) or receipt["overall"] != overall:
                errors.append("回执 overall 与报告不一致")
    elif "overall" in receipt:
        errors.append("回执 overall 无报告依据")
    if mode != "inspect" and "overall" not in data:
        errors.append("报告缺少 overall")

    for key in COUNT_KEYS:
        if key in data:
            value = data[key]
            if not _is_int(value) or value < 0:
                errors.append("报告 %s 非法" % key)
            if key in receipt:
                rv = receipt[key]
                if not _is_int(rv) or not _is_int(value) or rv != value:
                    errors.append("回执 %s 与报告不一致" % key)
            else:
                errors.append("回执缺少 %s" % key)
        elif key in receipt:
            errors.append("回执 %s 无报告依据" % key)

    categories = {}
    for key in ITEM_KEYS:
        base = key[:-6]
        if key not in data:
            if base in receipt:
                errors.append("回执 %s 无报告依据" % base)
            continue
        items = data[key]
        cats = None
        if not isinstance(items, list):
            errors.append("报告 %s 非法" % key)
        else:
            cats = []
            valid_items = True
            for item in items:
                cat = item.get("category") if isinstance(item, dict) else None
                if not isinstance(cat, str) or not cat.strip():
                    errors.append("报告 %s 条目缺少 category" % key)
                    valid_items = False
                    break
                cats.append(cat)
            if not valid_items:
                cats = None
        if cats is not None:
            categories[base] = cats
            if base in receipt:
                rv = receipt[base]
                if (not isinstance(rv, list) or rv != cats
                        or not all(isinstance(v, str) for v in rv)):
                    errors.append("回执 %s 与报告不一致" % base)
            else:
                errors.append("回执缺少 %s" % base)

    for base in BASES:
        count_key, item_key = base + "_count", base + "_items"
        if (count_key in data and item_key in data
                and _is_int(data[count_key]) and isinstance(data[item_key], list)
                and data[count_key] != len(data[item_key])):
            errors.append("报告 %s 与条目数不一致" % count_key)

    if mode != "inspect":
        if "overall" not in receipt or any(k not in data for k in COUNT_KEYS + ITEM_KEYS):
            errors.append("缺少汇总证据")
        core = bool(data.get("core_red_count"))
        silk = bool(data.get("silk_red_count"))
        warn = bool(data.get("warn_count") or data.get("advisory_red_count") or silk)
        expected = "BLOCK" if core or (mode == "run" and silk) else ("PASS_WITH_WARN" if warn else "PASS")
        if overall != expected:
            errors.append("结论与原始红项、警告或严格丝印模式不一致")
        if rc_valid and rc != int(expected == "BLOCK"):
            errors.append("报告与退出码不一致")
        if "warn_items" in data and (not isinstance(data["warn_items"],list) or
                len(data["warn_items"]) != data.get("warn_count")):
            errors.append("警告计数不一致")
    elif rc != 0:
        errors.append("inspect 未成功")
    if mode == "inspect":
        results = data.get("results")
        if not isinstance(results, dict):
            errors.append("inspect 报告缺少 results 字典")
        elif not results:
            errors.append("inspect 报告 results 为空")


def verify(folder):
    """校验任务目录，返回 valid/status/errors；只读审计，不代表人工放行。"""
    errors = []

    def invalid():
        return {"valid": False, "status": "INVALID", "errors": errors}

    root = _safe_resolve(folder)
    if root is None:
        errors.append("任务目录非法")
        return invalid()
    try:
        root = Path(folder).resolve(strict=True)
    except (OSError, ValueError):
        errors.append("任务目录不存在")
        return invalid()
    if not root.is_dir():
        errors.append("任务路径不是目录")
        return invalid()

    job_file = _safe_resolve(root / "job.json")
    if not _within(job_file, root) or job_file is None or not job_file.is_file():
        errors.append("缺少有效的 job.json")
        return invalid()
    job, err = _load_json(job_file, "job.json")
    if err:
        errors.append(err)
        return invalid()

    board, mode, category, files = (
        job.get("board"), job.get("mode"), job.get("category"), job.get("files"))
    if not isinstance(mode, str) or mode not in MODES:
        errors.append("任务模式非法")
        mode = None
    if (not isinstance(board, str) or not board
            or not all(c.isalnum() or c in "-_.+" for c in board)):
        errors.append("任务板号非法")
    if mode == "inspect":
        if not isinstance(category, str) or not category.strip():
            errors.append("inspect 缺少分类")
    elif category is not None:
        errors.append("非 inspect 任务不应含分类")

    if not isinstance(files, dict):
        errors.append("任务 files 非法")
        files = {}
    expected_inputs = {"source", "tool", "worker"}
    if mode == "inspect":
        expected_inputs.add("board")
    extra = set(files) - expected_inputs
    missing = expected_inputs - set(files)
    if extra:
        errors.append("任务含未知输入: " + ", ".join(sorted(extra)))
    if missing:
        errors.append("任务缺少输入: " + ", ".join(sorted(missing)))

    stored, declared = {}, {}
    for name in expected_inputs:
        entry = files.get(name)
        if not isinstance(entry, dict):
            if name in files:
                errors.append("输入 %s 条目非法" % name)
            continue
        path_value, sha_value = entry.get("path"), entry.get("sha256")
        if not isinstance(path_value, str) or not path_value.strip():
            errors.append("输入 %s 路径非法" % name)
            continue
        if not _is_sha(sha_value):
            errors.append("输入 %s 哈希格式非法" % name)
            continue
        stored[name] = path_value
        declared[name] = sha_value
        resolved = _safe_resolve(path_value, root)
        if resolved is None:
            errors.append("输入 %s 路径非法" % name)
            continue
        try:
            resolved = resolved.resolve(strict=True)
        except (OSError, ValueError):
            errors.append("输入 %s 不存在" % name)
            continue
        if not resolved.is_file():
            errors.append("输入 %s 不是普通文件" % name)
            continue
        try:
            actual = _sha256(resolved)
        except OSError as e:
            errors.append("输入 %s 无法读取: %s" % (name, e))
            continue
        if actual != sha_value:
            errors.append("输入 %s 哈希不一致" % name)
    if (mode == "run" and stored.get("source")
            and Path(stored["source"]).name.lower() == "dfm.zip"):
        errors.append("run 任务不应以 dfm.zip 为输入源")

    result_lex = root / "result"
    result_root = _safe_resolve(result_lex)
    if result_root is None or not _within(result_root, root) or _same_path(result_root, root):
        errors.append("result 路径越界")
        return invalid()
    try:
        result_root = result_lex.resolve(strict=True)
    except (OSError, ValueError):
        errors.append("缺少 result 目录")
        return invalid()
    if not _within(result_root, root) or not result_root.is_dir():
        errors.append("result 目录非法或越界")
        return invalid()

    receipt_file = _safe_resolve(result_root / "receipt.json")
    if (receipt_file is None or not _within(receipt_file, result_root)
            or not receipt_file.is_file()):
        errors.append("缺少有效的 result/receipt.json")
        return invalid()
    receipt, err = _load_json(receipt_file, "回执")
    if err:
        errors.append(err)
        return invalid()

    unknown = set(receipt) - RECEIPT_KEYS
    if unknown:
        errors.append("回执含未知字段: " + ", ".join(sorted(unknown)))
    if receipt.get("board") != board:
        errors.append("回执板号与任务不一致")
    if receipt.get("mode") != mode:
        errors.append("回执模式与任务不一致")
    if "source" in declared and receipt.get("source") != declared["source"]:
        errors.append("回执源哈希与任务不一致")

    rc = receipt.get("rc")
    rc_valid = _is_int(rc) and rc in (0, 1, 2)
    if not rc_valid:
        errors.append("回执退出码非法")
    blocked = "blocked" in receipt
    if blocked or rc == 2:
        errors.append("工具阻塞，证据不完整")
    if blocked:
        if not isinstance(receipt["blocked"], str) or not receipt["blocked"].strip():
            errors.append("回执 blocked 字段非法")
        if rc_valid and rc != 2:
            errors.append("blocked 回执退出码应为 2")

    _check_command(receipt, mode, category, stored, root, result_root, errors)

    log_path = _safe_resolve(receipt.get("log"), root) if isinstance(
        receipt.get("log"), str) else None
    if (not _within(log_path, result_root) or not _same_path(
            log_path, _safe_resolve(result_root / "execution.log"))):
        errors.append("回执日志路径非法或越界")
    elif not log_path.is_file():
        errors.append("缺少执行日志 result/execution.log")

    report_lex = result_root / "report.json"
    report_res = _safe_resolve(report_lex)
    report_escape = report_res is None or not _within(report_res, result_root)
    if report_escape:
        errors.append("报告路径越界")
    report_exists = (not report_escape and report_res.is_file())
    report_declared = "report" in receipt
    sha_declared = "sha256" in receipt
    report_data = None
    if report_declared != sha_declared:
        errors.append("回执报告路径与结果哈希登记不完整")
    if report_declared:
        declared_report = _safe_resolve(receipt.get("report"), root)
        can_read = (not report_escape and _within(declared_report, result_root)
                    and _same_path(declared_report, report_res))
        if not can_read:
            errors.append("回执报告路径非法或越界")
        if not report_exists:
            errors.append("回执登记的报告文件缺失")
        if sha_declared:
            expected_hash = receipt.get("sha256")
            if not _is_sha(expected_hash):
                errors.append("回执结果哈希格式非法")
            elif report_exists:
                try:
                    actual_hash = _sha256(report_res)
                except OSError as e:
                    errors.append("报告无法读取: %s" % e)
                else:
                    if actual_hash != expected_hash:
                        errors.append("结果哈希不一致")
        if can_read and report_exists:
            report_data, err = _load_json(report_res, "报告")
            if err:
                errors.append(err)
                report_data = None
    else:
        if report_exists:
            errors.append("存在报告但回执未登记")

    native_lex = result_root / "native" / "dfm-result" / "dfm.zip"
    native_res = _safe_resolve(native_lex)
    native_escape = native_res is None or not _within(native_res, result_root)
    if native_escape:
        errors.append("原生结果路径越界")
    native_exists = (not native_escape and native_res.is_file())
    native_declared = "native" in receipt
    if native_declared != native_exists:
        errors.append("回执原生结果登记与文件不一致")
    if native_declared:
        expected_native = receipt.get("native")
        if not _is_sha(expected_native):
            errors.append("原生结果哈希格式非法")
        if native_exists:
            try:
                actual_native = _sha256(native_res)
            except OSError as e:
                errors.append("原生结果无法读取: %s" % e)
            else:
                if actual_native != expected_native:
                    errors.append("原生结果哈希不一致")
            _check_zip(native_res, errors)
    if mode == "run" and not blocked and not native_exists:
        errors.append("run 缺少原生 dfm.zip")

    if report_data is not None:
        _check_report(report_data, mode, receipt, rc, rc_valid, blocked, errors)

    if report_data is None and not blocked:
        errors.append("缺少有效报告且回执未标记 blocked")

    if errors:
        return invalid()
    overall = report_data.get("overall") if report_data is not None else None
    if blocked or report_data is None or rc == 2 or overall == "BLOCK":
        status = "BLOCK"
    elif mode == "inspect":
        status = "INSPECTED"
    else:
        status = overall
    return {"valid": True, "status": status, "errors": []}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="dfm_handoff 生成的任务目录")
    args = parser.parse_args(argv)
    try:
        result = verify(args.folder)
    except Exception as e:  # 保证 CLI 始终输出 JSON 且异常非零
        result = {"valid": False, "status": "INVALID",
                  "errors": ["校验异常: " + str(e)]}
    try:
        print(json.dumps(result, ensure_ascii=False))
    except UnicodeEncodeError:
        print(json.dumps(result, ensure_ascii=True))
    if not result["valid"]:
        return 2
    if result["status"] == "BLOCK":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
