# 贡献

## 先提 issue，再提 PR

- 发现问题先提 issue，用 `.github/ISSUE_TEMPLATE/` 里的模板，说清楚怎么复现。贴日志之前删掉里面的 token、密钥、地址和真实内容。
- 想加功能也先提 issue，说清楚要解决什么问题、建议怎么做。
- PR 尽量小，一次只做一件事；改动大先在 issue 里对一下方向。

## 改代码的规矩

- 改完跑一遍 `python3 -m unittest discover -s tests`，全部通过再交。CI（`.github/workflows/ci.yml`）会在每次 push 和 PR 上跑同一条命令。
- 设计上的决定（阈值、影子期、弱提示、衰减）见 `design-spec.md`，不要在 PR 里顺手改规格。改规格要先在 issue 里讨论。
- 不要提交 token、密钥、真实地址、真实日记或真实感觉原文。密钥只放环境变量，见 README 和 `SECURITY.md`。
- 改版时版本号三处一起改：`VERSION`、`pyproject.toml`、`CHANGELOG.md`（新条目记在 Unreleased 一节，发布时再落日期）。

## 安全问题

发现安全漏洞不要开公开 issue，按 `SECURITY.md` 里写的私密渠道报告。

## 行为准则

见 `CODE_OF_CONDUCT.md`：对事不对人，对新手友好。
