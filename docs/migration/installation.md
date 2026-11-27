# 独立安装与配置

当前文档用于 MyAIAgent 隔离验收。完整发布条件见[验收记录](validation.md)。

## 本地安装

1. 准备独立的 MySQL 空 Schema 和 MyAIAgent 专用账号，并部署独立 Redis。MyAIAgent 负责系统表初始化。应用会检查系统库归属，并记录安装结构版本。
2. 将 [.env.example](../../.env.example) 中的参数填入本地 `.env`。分别生成浏览器接口 AES 密钥、会话签名密钥和配置静态加密主密钥。使用不同的随机值并保存至安装者控制的凭据库。
3. 安装 Python 3.12 依赖并使用本机命令创建首位管理员。命令会提示用户名和初始密码。

   ```sh
   uv venv --python 3.12 .venv
   uv pip install --python .venv/bin/python -r requirements.txt
   set -a
   . ./.env
   set +a
   PYTHONPATH=. .venv/bin/python scripts/init_database.py
   ./start.sh
   ```

4. 打开 [本地管理台](http://127.0.0.1:28091/myai/manager)。默认监听回环地址，WiChat、A宝和公开注册默认关闭。端口冲突由监听进程报错，启动脚本不会终止其他服务。
5. 本地状态默认记录在项目下的 `.myai-state/`，包含附件、工作流产物、Chroma 与日志，可按示例配置分别指定目录。

## 系统配置

进入「管理 → 系统管理 → 系统配置」。

- 模型配置支持 DeepSeek 和 OpenAI 兼容协议。新增连接后录入 Base URL、模型 ID 和 SK，并执行所需的文本、视觉或原生工具探测。文本探测通过后可设为 Chat 默认，工具探测通过后可设为 Agent 默认。新运行读取保存后的配置版本。轮换 SK 时填写新值，留空保留已有值。
- 数据源配置目前只接受 MySQL。填写主机、端口、业务库、业务账号、允许的表和用途。授权对普通用户生效，可按用户名或角色 ID 指定。试连执行连接、可见表和只读 SQL 检查。业务调用使用登记的数据源 ID。参见[业务入口与数据源](business-sources.md)。
- 禁用配置后对应解析入口会拒绝新调用。在卡片中查看引用，解除默认项或业务定义的关联后，可删除停用连接或清除凭据。
- SQL2API 使用具备该用途的 MySQL 连接。绑定连接后试运行，再发布并签发应用凭据。外部调用发送 `Authorization: Bearer <应用凭据>`，应用凭据仅显示一次。撤销会使旧凭据失效，下线会停止该发布路径。若请求或响应使用 AES，先将 UTF-8 字符串 `myai-sql2api-v1:<应用凭据>` 做 SHA-256，取十六进制摘要前 32 个 ASCII 字节作为 AES-256 密钥。JSON 请求使用 AES-ECB/PKCS7/Base64，并发送 `X-Request-Encrypted: AES`。

本地文件扩展默认授权 `http://127.0.0.1:28091`。使用自己的 HTTP 或 HTTPS 来源时，设置 `MYAI_EXTENSION_ORIGIN` 后运行 `.venv/bin/python scripts/package_agent_studio_local_extension.py`。页面请求仍须匹配 `/myai/manager`。两个压缩包已做清单与完整性检查，浏览器实际安装待验收。

## 备份与恢复步骤

隔离验收覆盖系统库逻辑备份、文件目录恢复、配置凭据解密和任务停用检查。

1. 停止该安装的 Web、调度器及 worker 后，记录源码版本、系统库逻辑转储、目录清单与文件校验和。备份对应的附件、工作流产物和向量目录。
2. 将安装配置和对应密钥通过受控渠道单独备份。恢复模型 SK 和数据源密码需要同一版本的配置主密钥。
3. 在新的隔离资源中还原同批次快照。校验系统库归属与版本、文件校验和、账号、模型及数据源引用，并验证凭据解密。确认读操作后再逐项启用任务。
4. 恢复按 MyAIAgent 运行 ID 核对外部写入。业务库的写操作需要独立确认和补偿。
