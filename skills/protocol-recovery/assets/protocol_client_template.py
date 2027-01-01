#!/usr/bin/env python3
"""纯协议客户端模板 —— 复制到项目里改三处即可用。

改哪里：
  1. BASE / ENDPOINT        目标接口
  2. __init__ 里的 headers  固定头与 UA
  3. sign_payload()         替换成还原出来的签名算法

设计要点：
  - 不依赖浏览器，只用 requests + 标准库
  - 会话复用（cookie 自动保持），签名可插拔
  - 内建限速、指数退避重试、结构化日志
  - 自带离线自检：拿历史样本对一遍，通过率不是 100% 就别发真实请求
"""

import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

import requests

log = logging.getLogger("client")


# ---------------------------------------------------------------- 1. 配置
@dataclass
class Config:
    base_url: str = "https://example.com"
    endpoint: str = "/api/action"
    timeout: float = 10.0
    min_interval: float = 1.5          # 两次请求最小间隔（秒）
    max_retries: int = 3
    verify_tls: bool = True
    headers: Dict[str, str] = field(default_factory=lambda: {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json, text/plain, */*",
    })


# ---------------------------------------------------------------- 2. 算法
def sign_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """还原出来的算法放这里。

    返回要真正发出去的参数字典（含 sign/timestamp 等）。
    注释里务必标清每个参数的出处，未验证的假设写 [推测]。
    """
    import hashlib

    params = dict(payload)
    params["_t"] = str(int(time.time() * 1000))          # [已验证] 毫秒时间戳
    plain = "&".join(f"{k}={params[k]}" for k in sorted(params))
    salt = "REPLACE_ME_WITH_REAL_SALT"                  # [已验证] 来源：bundle 第 N 行
    params["sign"] = hashlib.md5((plain + "&key=" + salt).encode()).hexdigest().lower()
    return params


# ---------------------------------------------------------------- 3. 客户端
class Client:
    def __init__(self, cfg: Optional[Config] = None,
                 signer: Callable[[Dict[str, Any]], Dict[str, Any]] = sign_payload):
        self.cfg = cfg or Config()
        self.signer = signer
        self.s = requests.Session()
        self.s.headers.update(self.cfg.headers)
        self._last = 0.0

    def _wait(self):
        gap = self.cfg.min_interval - (time.time() - self._last)
        if gap > 0:
            time.sleep(gap + random.uniform(0, 0.3))     # 轻微抖动，别做机械节拍
        self._last = time.time()

    def request(self, payload: Dict[str, Any], method: str = "POST") -> Dict[str, Any]:
        url = self.cfg.base_url + self.cfg.endpoint
        data = self.signer(payload)
        last_err = None
        for attempt in range(1, self.cfg.max_retries + 1):
            self._wait()
            try:
                if method.upper() == "GET":
                    r = self.s.get(url, params=data, timeout=self.cfg.timeout,
                                   verify=self.cfg.verify_tls)
                else:
                    r = self.s.post(url, data=data, timeout=self.cfg.timeout,
                                    verify=self.cfg.verify_tls)
                log.info("HTTP %s attempt=%d len=%d", r.status_code, attempt, len(r.content))
                if r.status_code in (429, 503):
                    raise RuntimeError(f"限流/不可用：{r.status_code}")
                if r.status_code >= 400:
                    log.warning("失败响应：%s %s", r.status_code, r.text[:300])
                    return {"_status": r.status_code, "_raw": r.text}
                try:
                    return r.json()
                except ValueError:
                    return {"_status": r.status_code, "_raw": r.text}
            except Exception as e:                        # 网络抖动 / 限流
                last_err = e
                backoff = min(2 ** attempt, 30) + random.uniform(0, 1)
                log.warning("重试 %d/%d：%s，等待 %.1fs", attempt,
                            self.cfg.max_retries, e, backoff)
                time.sleep(backoff)
        raise RuntimeError(f"请求最终失败：{last_err}")

    # ---------------------------------------------------------- 4. 离线自检
    def self_check(self, samples_path: str, field: str = "sign") -> float:
        """拿历史样本离线核对算法。通过率必须 100%，否则别上线。"""
        ok = total = 0
        with open(samples_path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                sb = json.loads(ln)
                expect = str(sb.pop(field, ""))
                got = str(self.signer(sb).get(field, ""))
                total += 1
                ok += int(got == expect)
        rate = ok / max(total, 1) * 100
        log.info("离线自检：%d/%d = %.1f%%", ok, total, rate)
        if rate != 100.0:
            log.error("未达 100%%，禁止发真实请求。用 sign_verify.py 查分歧位置。")
        return rate


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    c = Client()
    rate = c.self_check("samples/ok.jsonl", "sign")
    if rate == 100.0:
        print(c.request({"user": "demo", "pwd": "demo"}))
