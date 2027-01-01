# doubao-skills-hub

Doubao Agent 技能（Skill）集合，每个子目录是一个可独立安装的技能。

## 目录

| 技能 | 说明 |
|---|---|
| [sspanel-purchase](skills/sspanel-purchase/) | SSPanel-UIM 面板登录、充值出码、后台监控到账、自动购买套餐并取回订阅链接 |
| [protocol-recovery](skills/protocol-recovery/) | 接口协议还原：用「AI 接管环境 + 最少人工样本 + 单变量差分 + 逐字节验证」把签名/加密/token/挑战式交互还原为可独立运行的纯协议实现，附差分与验证脚本 |
| [protocol-orchestrator](skills/protocol-orchestrator/) | 协议还原调度：判型 → 分派专项 → 三段交付（本地运行 / 协议回放 / 验收报告），并含环境层（纯算法/代码执行/补环境/取证）与接单归口（筛单/报价构成/风险分层/交付清单） |
| [captcha-handling](skills/captcha-handling/) | 人机校验对齐：判形态 → 录 ≥3 次成功交互 → 参数化（位移/时长/轨迹/事件）→ 连续轮次对照，附归因表与验收报告模板；优先降触发率而非堆重试 |

## 安装

1. 把对应技能整个文件夹复制到目标环境的用户技能目录 `.user_skills/` 下，保证 `SKILL.md` 位于该技能目录的第一层。
2. 安装依赖（按需）：

   ```bash
   pip install requests pillow
   ```

3. 技能不含账号密码与登录态，使用时在目标环境重新 `login` 即可。

## 说明

- 会话与凭证存放在运行环境的 `~/.cache/sspanel-purchase/`，不随仓库提交。
- 更换面板站点时，通过 `--base` / `--gateway` 或环境变量 `SSPANEL_BASE` / `SSPANEL_GATEWAY` 指定。
- protocol-recovery / protocol-orchestrator / captcha-handling 三个技能都要求目标为自有或已获授权系统，脚本自带离线自检，一致率不足会拒绝联网。
