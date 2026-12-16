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

## 从 Surge 迁移到 Mihomo

把 Surge 上游标为 `format: surge`。Surge 产物原样镜像上游文件。Mihomo 产物保留可转换的规则，按原顺序写入 `classical` 规则集。Actions 日志会统计跳过的 `PROCESS-NAME`、`USER-AGENT`、`URL-REGEX`，以及带有 `$important` 或 `$badfilter` 的域名过滤条目。

可以用 `mihomo_url_overrides` 将特定 `URL-REGEX` 替换成精确域名规则。键填写原规则中 `URL-REGEX,` 后的内容。以下配置把 AI 列表里的 Gemini 跳转规则转换为 `DOMAIN,gemini.google.com`。

```yaml
ai:
  url: https://raw.githubusercontent.com/Coldvvater/Mononoke/master/Surge/Rules/AI.list
  format: surge
  mihomo_url_overrides:
    'https://www\.google\.com/.*continue=https://gemini\.google\.com.+': gemini.google.com
```

构建器按行转换 Surge 清单。每份上游下载上限为 32 MiB，转换上限为 100 万条，每份发布文件上限为 20 MB。

## 发布

工作流每天北京时间 06:17 运行，校验成功后把有变化的产物提交到 `published` 分支。构建失败时沿用上次发布的版本。

| 客户端 | jsDelivr 地址 |
| --- | --- |
| Mihomo | `https://cdn.jsdelivr.net/gh/jerryscript1401/proxy_rule@published/mihomo/amazon-cn.yaml` |
| Surge | `https://cdn.jsdelivr.net/gh/jerryscript1401/proxy_rule@published/surge/amazon-cn.list` |

Mihomo 规则提供器使用 `behavior: classical` 和 `format: yaml`。替换文件名即可引用其他规则集。jsDelivr 会从公开仓库读取文件，分支链接可能暂时返回缓存的版本。
