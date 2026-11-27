# MyAIAgent 开发约定

使用独立 MySQL、Redis 和状态目录。迁移范围与验证见 [实施记录](docs/migration/validation.md)。

# MyAIAgent 项目开发与验收规范

本文件记录 MyAIAgent 当前的模块职责、兼容边界和验证方法。通用工程方法由 `$project-development-standards` skill 提供。发生冲突时，用户当前明确要求优先；本文件不得扩大任务范围。

## 协作与修改范围

- 修改前检查 `git status --short`、相关 diff、调用方、配置和已有测试。保留工作树现有改动，不执行无范围重置、清理、覆盖或删除。
- 用户声明由其本人或其他任务并行修改的路径应视为外部所有：不编辑、不格式化、不重命名、不移动；不要运行会自动发现并执行这些路径下测试的宽泛 runner。改用明确列出的独立模块测试，并在验收记录中说明范围。
- “分析、评估、只读验证”不修改代码、配置、数据或外部状态。实现任务遵循“复现 → 最小修复 → 定向回归 → 必要的真实链路验收”。
- 只删除本次改动产生且已证明无调用方的代码。历史兼容入口、动态引用或测试替身未证明可删时保留并记录。

## 应用入口与模块职责

生产 ASGI 应用由 `wsgi.py` 暴露，Gunicorn 配置为 `gunicorn.conf.py`，应用创建、中间件和 lifespan 位于 `run.py`。后台资源应在应用 lifespan 中幂等启动并按反向顺序关闭；一个释放步骤失败时，仍须继续释放其余资源。

- `views/` 处理 HTTP、认证/权限、请求解析、依赖装配和响应编排。复杂业务、SQL 策略和外部协议实现放在服务或适配模块。
- `models/chat/` 负责会话、附件上下文、SQL/RAG 证据与编排、生成、历史摘要、响应组装和 SSE。保留历史更新顺序、取消/断流行为、错误帧与已验证事实。
- `models/vector/` 按列表、文档、集合、导入执行、导入进程和任务状态拆分职责。父/worker 生命周期、Redis 状态与清理必须保持可观测、幂等和可测试。
- `models/workflow/` 负责定义校验、运行调度和 worker 协调。运行租约过期后标记失败并提示手动重跑；不得自动重放节点。上传字节仅在进程内时，重启不能恢复输入；外部副作用也不能回滚，不能声称“恰好一次”。
- `common_tools/` 承载管理台常用工具的服务规则和视图边界。SQL 类型、单语句、危险操作和权限检查以服务端为准；前端检查不能替代后端校验。
- `client/` 适配 MySQL、Oracle、Redis、ChromaDB、LLM 等外部依赖。协议变化优先收敛在适配层。
- `templates/manager/` 管理页面结构和脚本装载；`static/manager/` 按页面/功能放置 CSS、JS 和资源。保留经典脚本的加载顺序、全局符号、DOM ID、`data-*`、主题和请求契约。
- `test/` 按领域组织 Python、函数式和 JavaScript 回归；`docs/` 分别维护功能、架构、安全、运维和验收证据。

## 实现与兼容原则

- 做能解释的最小改动。先写可以复现问题的测试；重构按稳定职责拆分，不为了文件数或单函数行数制造空壳层。
- 保持 API、权限、SSE、会话历史、文件输出、旧配置和 Manager 交互兼容。修改路由时同步检查鉴权、代理、OpenAPI、调用方、测试和文档。
- 数据库值必须参数绑定；表名、列名和排序字段使用白名单或安全引用。定义空结果、无变化、部分失败、超时、取消、重试、锁冲突及清理失败语义。
- 涉及多进程/多 worker、调度、队列、缓存或后台线程时，检查原子认领、幂等、租约/心跳、重启恢复、资源上限和失败清理。单进程 mock 不能证明分布式行为。
- Common Tools SQL 判定应按所选方言识别注释、字符串、语句分隔符和危险子句；CTE 顶层必须确认是只读查询。不能仅用原始文本关键词替代语法结构检查。对不受 SQL 解析器支持的方言语法，不宣称端到端查询通过。
- 未经隔离兼容验证不得升级有存储格式或行为变化的依赖。没有已确认修复版本的公告应记录实际调用路径和部署边界，不能把本地路径缓解写成依赖已修复。
- 密钥、Cookie、Token、数据库口令、连接串和私有业务数据只从环境或安全配置取得；不得写入源码、日志、测试产物或部署示例。

## API 与加密契约

- 业务 JSON API 使用 `/myai/apijson/{模块}/...`，管理 JSON API 使用 `/myai/apijson/manager/{模块}/...`。页面、静态资源和 Swagger 继续使用 `/myai/manager/...`。
- 适用的 JSON 请求体须在服务端进入业务处理器前按现有 AES-ECB/PKCS7/Base64 协议解密，并验证 `X-Request-Encrypted: AES`。请求密钥优先使用应用配置 `cookie_aes_key`，再按现有环境配置回退；密钥无效时明确失败，禁止明文写入兜底。
- JSON 响应是否解密由 `X-Data-Encrypted: AES` 独立决定，不能从请求状态推断。响应信封、分页字段、加密字段范围、SSE 逐事件 `data`、multipart/文件/页面例外及专用凭据加密按现行协议执行。
- 请求/响应加密白名单分别维护。过渡期旧路径继续兼容；读取接口 GET→POST 迁移保留已确认例外。修改这些契约前核对新旧路径、代理、Swagger、Manager fetch、外部调用说明和测试。
- 路径映射、加密豁免与完整协议以 [接口统一与响应加密验收](docs/development/13-接口统一与响应加密验收.md) 和 [Swagger 接口文档与开发规范](docs/development/11-Swagger接口文档与开发规范.md) 为准；不要在本文件复制另一份易过期的路径清单。

## Manager 页面验收

- UI 以真实页面中可读、对齐、可操作为完成标准。检查默认、焦点、禁用、加载、成功、失败、空结果、长文本、窄屏和主题状态；列表应在正确的内部容器滚动。
- 按钮及其图标、文字等内容必须在按钮外边框内水平和垂直居中；固定尺寸控件应清除会挤压内容区的默认内边距，并通过真实渲染几何确认内容中心与边框中心一致。
- 修改模板或静态脚本后核对资源版本/缓存策略和装载顺序，硬刷新页面。对尺寸或遮挡问题使用真实渲染几何信息验证。
- macOS 上用 Codex 验收时，优先通过浏览器控制工具连接已打开的 Chrome 标签页，避免从 Codex 命令环境直接启动 Chrome（包括无界面模式）。若启动在 `_RegisterApplication` 处以 `SIGABRT` 退出，停止用同一命令重试，改用已打开的浏览器标签页；无法连接时记录验收受阻。见 [Codex 问题 #30043](https://github.com/openai/codex/issues/30043)。
- 浏览器认证、系统锁屏、策略或本地地址限制阻止访问时，记录“浏览器验收受阻”。Node、模板解析、HTTP 200 或源码检查均不能替代真实页面交互。

## 验证与证据

默认 Python 解释器为 `./.venv/bin/python`。按改动选择最小充分验证：

```bash
# 完整非 Docker 回归；会递归发现 test/ 下的 Python 与 JavaScript 用例
./.venv/bin/python scripts/run_tests.py

# 工作流定向回归
PYTHONPATH=. ./.venv/bin/python -m unittest \
  test.workflow.workflow_service_test \
  test.workflow.workflow_contract_test \
  test.workflow.workflow_api_test \
  test.workflow.workflow_iteration_test
node test/workflow/workflow_editor_test.js

# 调度编辑器回归
node test/scheduler/scheduler_editor_test.js

# 最终差异检查
git diff --check
```

- `scripts/run_tests.py` 会递归扫描 `test/`，适用范围有并行工作时不要直接运行；应明确排除外部所有的目录和测试，并记录排除范围。
- 修改 Python 至少运行受影响模块编译和回归；修改 JavaScript 运行 `node --check` 与对应回归；修改模板执行 Jinja 解析或应用启动验证。
- 使用 Redis/MySQL/Oracle/ChromaDB、文件系统、LLM 或多进程集成测试时，优先使用隔离实例和临时目录，记录清理结果；不得清空或迁移用户服务数据。
- 以下 opt-in 集成测试只有在对应服务是本次新建的隔离实例后才设置环境变量并运行：`test.vector.import_slot_redis_test` 使用 `JXAI_TEST_IMPORT_REDIS_PORT`，`test.manager.wichat_realtime_test` 使用 `WICHAT_TEST_REDIS_PORT`，`test.manager.wichat_mysql_sync_test` 使用 `WICHAT_TEST_MYSQL_SOCKET`（仅接受 `/private/tmp/wichat-mysql-qa.*` 下的 socket），`test.workflow.workflow_recovery_mysql_test` 使用 `WORKFLOW_TEST_MYSQL_SOCKET`（仅接受 `/private/tmp/workflow-mysql-qa.*` 下的 socket）。不得将这些变量指向应用配置或用户正在运行的 Redis/MySQL。
- Docker 构建、镜像或容器测试是独立验收项。用户要求本轮不测 Docker 时不得启动或构建；修改 Dockerfile 的源码检查不能写成容器验收通过。
- 浏览器、隔离集成、容器和生产性能证据分别报告。生产冷/热数据、P95/P99、CPU/RSS、真实模型质量或认证页面未测时明确标为未验收。

## 文档与交付

- 行为、配置、路由、安全或验收边界变化后更新相应功能文档和索引。当前重构基线见 [全面复盘记录](docs/development/14-项目全面复盘与重构记录.md)、[依赖审查清单](docs/development/15-依赖审查清单.md) 和 [验证记录](docs/audits/20261014-validation.md)。进度百分比是带证据边界的估算，不代表缺陷清零。
- 交付说明改了什么、原因、执行了哪些测试、真实链路覆盖到哪一层、剩余风险是什么。不要把旧全量通过记录说成本轮重跑，也不要用未执行的 Docker/生产/浏览器检查推断通过。
- 提交前检查 `git diff --check`、敏感信息、临时文件和差异范围；确认每项改动能对应到用户要求、兼容修复或必要测试。
