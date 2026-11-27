# MyAIAgent 安装与开发入口

MyAIAgent 使用独立的系统 MySQL、Redis 和本地状态目录。Web 入口为 `/myai/manager`，JSON API 使用 `/myai/apijson`。业务查询与写入使用在系统配置中登记的 MySQL 数据源。

- [从空库安装与恢复](../migration/installation.md)
- [数据源、配置版本与读写权限](../migration/business-sources.md)
- [新旧系统表映射](../migration/system-table-mapping.md)
- [隔离验证和待验收项](../migration/validation.md)
- [模型连接与用量](08-LLM网关、限流与调用缓存.md)
- [嵌入应用接入](24-嵌入式智能对话接入.md)

容器构建与运行入口为 `build_docker.sh` 和 `run_docker.sh`。运行前读取安装指南，准备独立数据库、Redis、状态路径与凭据。基础 OCR 挂载 `OCRmodels/` 中的三项文字识别资源。容器构建与运行的实测状态见验收记录。
