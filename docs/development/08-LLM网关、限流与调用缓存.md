# 模型连接、限流与用量

管理员在系统配置保存模型连接，支持 DeepSeek 和 OpenAI 兼容的 Chat Completions。Chat、原生 Agent 和 NL2SQL 分别配置默认连接。Agent 连接需要通过原生工具探测。

调用在开始时解析连接 ID 与版本。凭据按安装主密钥加密保存；浏览器列表返回连接信息和能力状态。含附件、工具结果或授权业务上下文的模型请求不写入响应缓存。Agent 使用原生工具协议，思考型模型的工具轮次字段仅在调用链内回传。

参见 [独立安装与配置](../migration/installation.md) 与 [迁移验收记录](../migration/validation.md)。
