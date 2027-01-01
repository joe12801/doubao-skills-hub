#!/usr/bin/env python3
"""样本差分工具：统计一组抓包样本中每个字段的形态，定位"变量"与"派生字段"。

用法：
  # 批量统计（推荐）：一组成功样本，看哪些字段恒定、哪些在变
  python3 sample_diff.py --group samples/ok.jsonl

  # 两份样本对比（成功 vs 失败）
  python3 sample_diff.py --pair samples/ok.jsonl#1 samples/bad.jsonl#1

  # 直接对比两个 JSON 文件
  python3 sample_diff.py --pair a.json b.json

输出：
  1) 字段形态表：路径 / 是否恒定 / 形态分类 / 示例值
  2) 候选动态字段：像时间戳、nonce、哈希、密文的字段，优先做单变量扰动

仅依赖标准库。
"""

import argparse
import base64
import json
import re
import sys
from collections import OrderedDict

HEX_RE = re.compile(r"^[0-9a-fA-F]+$")
B64_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")


def _try_load(path):
    raw = open(path, "r", encoding="utf-8", errors="replace").read()
    try:
        return json.loads(raw)
    except Exception:
        pass
    # 尝试逐行 JSONL
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    objs = []
    for ln in lines:
        try:
            objs.append(json.loads(ln))
        except Exception:
            objs.append(ln)
    if len(objs) == 1:
        return objs[0]
    return objs


def load_samples(spec):
    """spec 形如 path 或 path#index（1-based）。"""
    if "#" in spec:
        path, idx = spec.rsplit("#", 1)
        try:
            idx = int(idx)
        except ValueError:
            path, idx = spec, 1
    else:
        path, idx = spec, 1
    data = _try_load(path)
    if isinstance(data, list):
        if not data:
            raise SystemExit(f"[!] 文件为空：{path}")
        if idx < 1 or idx > len(data):
            raise SystemExit(f"[!] 索引越界：{path}#{idx}（共 {len(data)} 条）")
        return data[idx - 1]
    return data


def flatten(obj, prefix="", out=None):
    """把嵌套 dict/list 展平成 {路径: 值}。"""
    if out is None:
        out = OrderedDict()
    if isinstance(obj, dict):
        if not obj and prefix:
            out[prefix] = {}
        for k, v in obj.items():
            flatten(v, f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(obj, list):
        out[prefix or "<root>"] = json.dumps(obj, ensure_ascii=False)
        out[(prefix or "<root>") + ".__len__"] = len(obj)
    else:
        out[prefix or "<root>"] = obj
    return out


def classify(value, all_values):
    """给出一组取值下的形态判断。"""
    s = str(value)
    kinds = []
    if len(set(map(str, all_values))) == 1:
        return "恒定常量"
    if NUM_RE.match(s):
        n = float(s)
        if len(s) >= 10 and 1_000_000_000 <= n <= 4_000_000_000:
            kinds.append("疑似时间戳(秒)")
        elif len(s) >= 13 and 1_000_000_000_000 <= n <= 4_000_000_000_000:
            kinds.append("疑似时间戳(毫秒)")
        else:
            kinds.append("数值")
    if HEX_RE.match(s) and len(s) in (8, 16, 20, 32, 40, 48, 56, 64, 128):
        kinds.append(f"疑似哈希/hex({len(s)}位)")
    if B64_RE.match(s) and len(s) >= 8 and s.endswith("=") is not None:
        try:
            base64.b64decode(s + "=" * (-len(s) % 4), validate=False)
            if len(s) % 4 == 0 or s.endswith("="):
                kinds.append(f"疑似密文/base64({len(s)}位)")
        except Exception:
            pass
    if re.match(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-", s):
        kinds.append("UUID")
    if not kinds:
        if len(s) <= 24:
            kinds.append("短随机串")
        else:
            kinds.append(f"长字符串({len(s)}位)")
    return " + ".join(dict.fromkeys(kinds))


def run_group(paths):
    all_samples = []
    for p in paths:
        data = _try_load(p)
        if isinstance(data, list):
            all_samples.extend(data)
        else:
            all_samples.append(data)
    if len(all_samples) < 2:
        raise SystemExit("[!] 至少需要 2 条样本才能统计形态")

    flat_samples = [flatten(s) for s in all_samples]
    keys = OrderedDict()
    for fs in flat_samples:
        for k in fs:
            keys.setdefault(k, None)

    rows = []
    for k in keys:
        values = [fs.get(k, "<缺失>") for fs in flat_samples]
        uniq = list(dict.fromkeys(map(str, values)))
        form = classify(values[0], values) if values[0] != "<缺失>" else "缺失"
        constant = len(uniq) == 1
        rows.append((k, constant, form, uniq[:3], len(uniq)))

    print(f"样本数：{len(all_samples)}    字段数：{len(rows)}\n")
    print(f"{'字段路径':<42} {'恒定':<4} {'形态':<26} 示例")
    print("-" * 100)
    for k, constant, form, samples, n_uniq in rows:
        flag = "是" if constant else f"否({n_uniq})"
        example = " | ".join(str(v)[:28] for v in samples)
        print(f"{k[:42]:<42} {flag:<6} {form[:26]:<28} {example}")

    candidates = [r for r in rows if not r[1] and any(
        t in r[2] for t in ("时间戳", "哈希", "密文", "随机", "UUID"))]
    print("\n== 候选动态字段（优先做单变量扰动）==")
    if candidates:
        for k, _, form, samples, _ in candidates:
            print(f"  - {k}  [{form}]  e.g. {samples[0]}")
    else:
        print("  （无）——可能样本太少，或字段都被固定了")
    print("\n提示：恒定且长度 32/64 位的 hex 字段，很可能是常量盐或固定签名，直接抄下来。")


def run_pair(a_path, b_path):
    a = flatten(load_samples(a_path))
    b = flatten(load_samples(b_path))
    keys = list(dict.fromkeys(list(a) + list(b)))
    print(f"对比：{a_path}  vs  {b_path}\n")
    print(f"{'字段路径':<42} {'左':<24} {'右':<24}")
    print("-" * 96)
    diff_count = 0
    for k in keys:
        va, vb = a.get(k, "<缺失>"), b.get(k, "<缺失>")
        mark = " " if str(va) == str(vb) else "*"
        if mark == "*":
            diff_count += 1
        print(f"{mark}{k[:41]:<41} {str(va)[:23]:<24} {str(vb)[:23]:<24}")
    print(f"\n差异字段数：{diff_count}（* 标记为差异）")
    if diff_count == 1:
        print("只有 1 个差异字段 → 这就是强候选校验字段，优先还原它。")


def main():
    ap = argparse.ArgumentParser(description="抓包样本差分工具")
    ap.add_argument("--group", nargs="+", help="一组同动作样本文件（json/jsonl）")
    ap.add_argument("--pair", nargs=2, help="两份样本对比，支持 path#index")
    args = ap.parse_args()
    if not args.group and not args.pair:
        ap.print_help()
        sys.exit(1)
    if args.group:
        run_group(args.group)
    if args.pair:
        run_pair(args.pair[0], args.pair[1])


if __name__ == "__main__":
    main()
