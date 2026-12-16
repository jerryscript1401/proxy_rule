# Proxy Rule

GitHub Actions 定时拉取上游，生成 Mihomo 和 Surge 规则集。默认清单包含 AmazonCN、Privacy 和 Google。

## 设置上游

编辑 [sources.yaml](sources.yaml)，或在仓库 **Settings → Secrets and variables → Actions → Variables** 新建 **RULE_SOURCES**，把相同格式的完整 YAML 清单粘贴进去。变量有值时覆盖文件。可以在 **Actions → Publish rules → Run workflow** 立即构建。

```yaml
amazon-cn:
  url: https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/Surge/AmazonCN/AmazonCN.list
  format: surge
  license_url: https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/LICENSE
```

`format` 可选 `auto`、`surge` 或 `mihomo`，默认自动识别。默认生成两种格式，也可以设 `targets: [mihomo]`。可用 `license_url` 随产物发布上游许可证。

## 发布

工作流每天北京时间 06:17 运行，校验成功后把有变化的产物提交到 `published` 分支。构建失败时沿用上次发布的版本。

| 客户端 | jsDelivr 地址 |
| --- | --- |
| Mihomo | `https://cdn.jsdelivr.net/gh/jerryscript1401/proxy_rule@published/mihomo/amazon-cn.yaml` |
| Surge | `https://cdn.jsdelivr.net/gh/jerryscript1401/proxy_rule@published/surge/amazon-cn.list` |

Mihomo 规则提供器使用 `behavior: classical` 和 `format: yaml`。替换文件名即可引用其他规则集。jsDelivr 会从公开仓库读取文件，分支链接可能暂时返回缓存的版本。
