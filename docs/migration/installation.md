# 独立安装与配置

## 本地安装

从[首次安装与第一条对话](../../README.md)开始。启动器读取项目根目录的私有 `.env`，已导出的环境变量优先。全新安装默认使用生产配置和回环地址。已有测试安装保留原来的测试密钥、附件目录和端口；再次初始化不会重置已有管理员。源码包使用 RapidOCR 安装包自带的 OCR 权重；需要替换模型时可提供完整的 `OCRmodels/`。嵌入模型在首次使用向量功能时加载。

## 生产容器

在解压后的源码根目录运行 `./build_docker.sh`。首次构建可回车使用 `latest`，按目标服务器选择 amd64 或 arm64，选择更新依赖基础镜像；仅在需要迁移镜像时选择导出。脚本只把生产配置交给 Docker。准备独立的 MySQL 空库和 Redis。部署文件中的数据库与 Redis 主机须能从应用容器访问；若它们也运行在 Docker 中，可将三个容器加入同一个用户自定义网络，通过容器名连接。将生产变量从部署环境导出，参照 [环境变量清单](../../.env.example) 用 `-e` 传入。启动脚本会把传入的 Docker 选项交给 `docker run` 并设置生产模式。

```sh
./run_docker.sh \
  -e MYAI_MYSQL_HOST -e MYAI_MYSQL_PORT -e MYAI_MYSQL_USER \
  -e MYAI_MYSQL_PASSWORD -e MYAI_MYSQL_DATABASE \
  -e MYAI_REDIS_HOST -e MYAI_REDIS_PORT -e MYAI_REDIS_PASSWORD -e MYAI_REDIS_DB \
  -e MYAI_COOKIE_AES_KEY -e MYAI_MANAGER_SESSION_SECRET -e MYAI_CONFIG_MASTER_KEY
```

也可从 `.env.example` 复制一份权限为 0600 的生产配置文件，填入 MySQL、Redis 连接参数，并按文件内的命令分别生成三项密钥。使用自定义标签、同一 Docker 网络和环境文件时，例如：

```sh
MYAI_IMAGE_TAG=release ./run_docker.sh --network myai-net --env-file /path/to/production.env
docker inspect --format '{{.State.Health.Status}}' myaiagent-app
docker exec myaiagent-app python -m runtime.container_main --readinesscheck
```

将 `release` 和 `myai-net` 替换为实际构建标签和已有网络名。健康状态达到 `healthy`，且就绪命令退出码为 0，说明应用、MySQL 和 Redis 均可用。在 Apple Silicon 上验证 AMD64 镜像时，可向启动脚本传入 `--platform linux/amd64`。这种方式使用指令仿真，耗时不宜用于原生 x86 服务器容量估算。

容器启动并就绪后，在部署主机执行以下命令，按提示创建首位管理员，然后打开 [管理台](http://127.0.0.1:28091/myai/manager)。容器内的模型地址从容器自身解析；Docker Desktop 连接宿主机 Ollama 时使用 `http://host.docker.internal:11434/v1`，并确保该服务允许容器访问。使用新版本的 OCR 镜像时，构建菜单选择「更新依赖基础镜像」。

```sh
docker exec -it myaiagent-app python -m scripts.init_database
```

### 多 worker 部署

单容器默认运行一个 Web worker。需要两个 Web worker 时，在生产环境文件中增加 `MYAI_GUNICORN_WORKERS=2`，然后按上文启动。容器入口会初始化系统库并启动容器内的 Chroma 服务、独立调度与后台任务进程，再启动 Gunicorn。多个 Web worker 共用平台 MySQL、Redis 和持久化目录。容器入口会将内部 Chroma 地址传给各进程。

```sh
docker exec myaiagent-app python -m runtime.container_main --readinesscheck
docker top myaiagent-app
docker restart --timeout 60 myaiagent-app
```

重启会中断正在执行的请求。待就绪检查再次返回 0 后，用原管理员登录，检查已保存的模型连接和已完成的会话，再发送下一条消息。重建容器时继续使用同一系统库、数据卷及原密钥。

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
