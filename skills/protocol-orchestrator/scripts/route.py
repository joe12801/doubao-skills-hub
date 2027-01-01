#!/usr/bin/env python3
"""把需求原文判型成专项，输出打分表与结论。

用法：
    python3 route.py "帮我看看某站的 sign 参数怎么算"
    python3 route.py --json "app 里的接口签名"      # 只输出机器可读结果
    python3 route.py --file request.txt

判据与 references/routing.md 一致：强信号 +3，弱信号 +1，否决信号出局，
最高分 ≥ threshold 才分派；同分按 tie_break 顺序。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "..", "references", "routing.json")


def load_config(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def score(text, config):
    text = text.lower()
    rows = []
    for name, rules in config["specialties"].items():
        strong = [w for w in rules.get("strong", []) if w.lower() in text]
        weak = [w for w in rules.get("weak", []) if w.lower() in text]
        veto = [w for w in rules.get("veto", []) if w.lower() in text]
        total = 3 * len(strong) + len(weak)
        rows.append(
            {
                "specialty": name,
                "score": 0 if veto else total,
                "raw_score": total,
                "strong": strong,
                "weak": weak,
                "veto": veto,
            }
        )
    return rows


def decide(rows, config):
    order = config["tie_break"]
    alive = [r for r in rows if not r["veto"]]
    if not alive:
        return None, "全部命中否决信号，停下来向用户核实形态，不要硬塞"
    best = max(r["score"] for r in alive)
    if best < config["threshold"]:
        fallback = "generic" if any(r["specialty"] == "generic" for r in alive) else None
        return fallback, "最高分低于阈值 %d，走通用六步兜底" % config["threshold"]
    tied = [r for r in alive if r["score"] == best]
    tied.sort(key=lambda r: order.index(r["specialty"]) if r["specialty"] in order else 99)
    picked = tied[0]["specialty"]
    reason = "得分 %d" % best
    if len(tied) > 1:
        reason += "，与 %s 平票，按 tie_break 取外层优先" % "/".join(
            r["specialty"] for r in tied[1:]
        )
    return picked, reason


def main(argv):
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if "--file" in argv:
        i = argv.index("--file")
        text = open(argv[i + 1], encoding="utf-8").read()
    else:
        text = " ".join(argv[1:]) if len(argv) > 1 else sys.stdin.read()
    if not text.strip():
        print("需要一段需求原文（命令行参数、--file 或 stdin）", file=sys.stderr)
        return 2

    config = load_config()
    rows = score(text, config)
    picked, reason = decide(rows, config)

    if as_json:
        print(json.dumps({"picked": picked, "reason": reason, "rows": rows}, ensure_ascii=False, indent=2))
        return 0

    print("信号打分")
    for r in sorted(rows, key=lambda r: -r["raw_score"]):
        marks = "veto=" + ",".join(r["veto"]) if r["veto"] else ""
        print(
            "  %-20s %2d  强 %-28s 弱 %-20s %s"
            % (r["specialty"], r["raw_score"], ",".join(r["strong"]) or "-", ",".join(r["weak"]) or "-", marks)
        )
    print("\n结论：%s（%s）" % (picked or "不分派", reason))
    if picked in ("native-verify", "miniapp-protocol"):
        print("提示：该专项未单独建包，按 references/mobile-entry.md 或 routing.md 的对应分支执行")
    print("前置：先过 case-contract 的授权门；未 granted 只能做离线样本")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))