#!/usr/bin/env python3
"""逐字节签名验证工具：把还原出来的算法与抓包样本对齐，报告通过率与分歧位置。

用法：
  # 用自己写的算法模块验证（模块需暴露 sign(payload: dict) -> str）
  python3 sign_verify.py samples/ok.jsonl --module algo.py:sign --field sign

  # 黑盒拟合：自动尝试常见哈希/加密假设
  python3 sign_verify.py samples/ok.jsonl --field sign --guess

  # 只看某条样本的明文拼接结果（调试用）
  python3 sign_verify.py samples/ok.jsonl --field sign --show-plaintext

样本格式：一行一个 JSON，平铺字段，目标字段为待验证的签名/密文，
其余字段作为算法输入（以 "_meta" 开头的元字段会被忽略）。

判定要求：逐字节 100% 一致。不一致时输出首个分歧位置与诊断方向。
仅依赖标准库。
"""

import argparse
import base64
import hashlib
import hmac
import importlib.util
import json
import sys

META_PREFIX = "_meta"   # 只忽略 _meta / _meta_xxx 这类元字段，业务字段即使以下划线开头也参与签名


def load_samples(path):
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except Exception:
                continue
            if isinstance(obj, dict):
                out.append(obj)
    if not out:
        raise SystemExit(f"[!] 没读到有效样本：{path}")
    return out


def split_payload(sample, field):
    payload = {k: v for k, v in sample.items()
               if k != field and not k.startswith(META_PREFIX)}
    return payload


def to_pairs(payload, sort_keys=True, sep="&", kv_sep="=", skip_empty=True):
    items = [(k, v) for k, v in payload.items()
             if not (skip_empty and v in ("", None))]
    if sort_keys:
        items.sort(key=lambda kv: kv[0])
    return items


def join_orders(payload):
    """常见明文拼接顺序，逐个尝试。"""
    variants = {}
    items_sorted = to_pairs(payload, sort_keys=True)
    items_raw = to_pairs(payload, sort_keys=False)
    variants["k=v&(sorted)"] = "&".join(f"{k}={v}" for k, v in items_sorted)
    variants["k=v&(raw)"] = "&".join(f"{k}={v}" for k, v in items_raw)
    variants["k=v(concat, sorted)"] = "".join(f"{k}{v}" for k, v in items_sorted)
    variants["v(concat, sorted)"] = "".join(str(v) for _, v in items_sorted)
    variants["json(sorted)"] = json.dumps(dict(items_sorted), separators=(",", ":"),
                                          sort_keys=True, ensure_ascii=False)
    variants["json(raw)"] = json.dumps(payload, separators=(",", ":"),
                                       ensure_ascii=False)
    variants["urlencoded(sorted)"] = "&".join(
        f"{k}={v}" for k, v in items_sorted)
    return variants


def guess_candidates(payload):
    """生成 (名称, 结果) 的候选，覆盖最常见的低成本假设。"""
    cands = []
    for oname, plain in join_orders(payload).items():
        b = plain.encode()
        cands.append((f"md5[{oname}]", hashlib.md5(b).hexdigest()))
        cands.append((f"md5_upper[{oname}]", hashlib.md5(b).hexdigest().upper()))
        cands.append((f"sha1[{oname}]", hashlib.sha1(b).hexdigest()))
        cands.append((f"sha256[{oname}]", hashlib.sha256(b).hexdigest()))
        cands.append((f"sha256_upper[{oname}]", hashlib.sha256(b).hexdigest().upper()))
        cands.append((f"md5_b64[{oname}]",
                      base64.b64encode(hashlib.md5(b).digest()).decode()))
    return cands


def load_module(spec):
    if ":" not in spec:
        raise SystemExit("[!] --module 需形如 algo.py:sign")
    path, fn = spec.rsplit(":", 1)
    mod_spec = importlib.util.spec_from_file_location("user_algo", path)
    if mod_spec is None or mod_spec.loader is None:
        raise SystemExit(f"[!] 无法加载模块：{path}")
    mod = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(mod)
    f = getattr(mod, fn, None)
    if not callable(f):
        raise SystemExit(f"[!] 模块里找不到可调用函数：{fn}")
    return f


def first_diff(a, b):
    for i, (ca, cb) in enumerate(zip(a, b)):
        if ca != cb:
            return i
    if len(a) != len(b):
        return min(len(a), len(b))
    return -1


def diagnose(expect, got):
    if len(expect) != len(got):
        return (f"长度不同（期望 {len(expect)}，实际 {len(got)}）"
                "→ 优先怀疑明文拼接顺序/分隔符/是否含时间戳，或输出被截断。")
    d = first_diff(expect, got)
    if d == -1:
        return "完全一致"
    if d == 0:
        return "首字符即不同 → 怀疑密钥/盐值/算法族选错，或编码方式（hex vs utf8）不符。"
    if d % 4 == 0 or d in (8, 12, 16, 24, 32):
        return (f"首个分歧在第 {d} 位（对齐 4/8/16 块）"
                "→ 怀疑 CBC 模式 IV、分组 padding，或分段拼接顺序不同。")
    return f"首个分歧在第 {d} 位 → 前段一致说明框架对，检查盐值位置或尾部截断。"


def main():
    ap = argparse.ArgumentParser(description="逐字节签名验证")
    ap.add_argument("samples", help="样本 jsonl 文件")
    ap.add_argument("--field", required=True, help="待验证的目标字段名")
    ap.add_argument("--module", help="算法模块，形如 algo.py:sign")
    ap.add_argument("--guess", action="store_true", help="自动尝试常见哈希假设")
    ap.add_argument("--show-plaintext", action="store_true", help="打印明文拼接结果")
    ap.add_argument("--verbose", action="store_true", help="逐条打印结果")
    args = ap.parse_args()

    samples = load_samples(args.samples)
    payloads = [split_payload(s, args.field) for s in samples]
    expects = [str(s.get(args.field, "")) for s in samples]
    missing = sum(1 for e in expects if not e)
    print(f"样本数：{len(samples)}    目标字段：{args.field}"
          f"    缺失该字段：{missing}")
    if missing:
        print("[!] 有样本缺目标字段，检查 --field 或样本格式")

    if args.show_plaintext:
        for i, p in enumerate(payloads[:3], 1):
            print(f"\n-- 样本 {i} 明文候选 --")
            for name, plain in join_orders(p).items():
                print(f"  {name}: {plain[:160]}")

    if args.guess:
        print("\n== 黑盒拟合：尝试常见哈希假设 ==")
        scores = {}
        for p, exp in zip(payloads, expects):
            for name, val in guess_candidates(p):
                scores.setdefault(name, [0, 0])
                scores[name][1] += 1
                if val == exp:
                    scores[name][0] += 1
        ranked = sorted(scores.items(), key=lambda kv: -kv[1][0])
        for name, (ok, total) in ranked[:10]:
            if ok:
                print(f"  {ok}/{total}  {name}   <== 命中")
        best = ranked[0] if ranked else None
        if not best or best[1][0] == 0:
            print("  没有任何简单假设命中（0 通过）")
            print("  下一步：搜盐值/密钥 → 试 HMAC → 试 AES/DES/SM4 + base64"
                  " → 用 playbook.md 第 6 节诊断表")
        else:
            print(f"\n  最佳假设：{best[0]}（{best[1][0]}/{best[1][1]}）")
            if best[1][0] != best[1][1]:
                print("  部分命中说明还缺一个变量（常见：时间戳、固定 salt、大小写转换）")
        return

    if not args.module:
        ap.print_help()
        sys.exit(1)

    fn = load_module(args.module)
    ok = 0
    fails = []
    for i, (p, exp) in enumerate(zip(payloads, expects), 1):
        try:
            got = str(fn(p))
        except Exception as e:
            fails.append((i, exp, f"<异常: {e}>", f"算法抛异常：{e}"))
            continue
        if got == exp:
            ok += 1
            if args.verbose:
                print(f"  [{i}] PASS")
        else:
            fails.append((i, exp, got, diagnose(exp, got)))

    rate = ok / max(len(expects), 1) * 100
    print(f"\n通过率：{ok}/{len(expects)} = {rate:.1f}%")
    if fails:
        print("\n== 失败明细 ==")
        for i, exp, got, why in fails[:8]:
            print(f"  [{i}] 期望 {exp[:40]}…  实际 {got[:40]}…\n      诊断：{why}")
        if len(fails) > 8:
            print(f"  … 还有 {len(fails) - 8} 条")
        sys.exit(1)
    else:
        print("逐字节 100% 一致 ✅ —— 接下来做在线连续 N 轮（建议 ≥12）验证。")


if __name__ == "__main__":
    main()
