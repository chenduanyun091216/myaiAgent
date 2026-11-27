# MyAIAgent

MyAIAgent 是可独立安装的数据工作台与智能对话平台。第一次文本对话只需要平台自己的 MySQL、Redis，以及一个支持 Chat Completions 的模型服务。知识库、业务数据源和 GPU 均为可选项。

## 1. 准备环境

在 macOS 或 Linux 上解压源码包，进入包含 `start.sh` 的目录。准备 Python 3.12、uv、MySQL 8 和独立的 Redis 实例。已有这些服务可直接使用。例如在装有 Homebrew 的新 Mac 上，可运行：

```sh
brew install uv mysql redis
brew services start mysql
brew services start redis
```

在 MySQL 本机用管理账号运行 `mysql -u root -p`，为平台创建专用空库和账号。保存第二条语句返回的随机密码，下一步会用到。如果数据库部署在另一台主机，请把账号的 localhost 换成应用实际的来源主机。

```sql
CREATE DATABASE myai CHARACTER SET utf8mb4;
CREATE USER 'myai'@'localhost' IDENTIFIED BY RANDOM PASSWORD;
GRANT ALL PRIVILEGES ON myai.* TO 'myai'@'localhost';
```

## 2. 初始化并启动

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
sh start.sh --init
sh start.sh
```

首次初始化按提示填写 MySQL、Redis 地址和密码，回车接受方括号中的默认值。安装器生成此安装独享的密钥，写入仅当前用户可读的 `.env`。随后输入自选管理员用户名和密码。用户名以字母开头，密码用 8–64 个 ASCII 字符，包含字母、数字和符号。若服务地址有误，编辑同一份 `.env` 后重新运行初始化，保留已生成的密钥。备份时请一并保存该文件、系统库和 `.myai-state/`。

打开 [管理台](http://127.0.0.1:28091/myai/manager)，用刚创建的账号登录。以后直接运行 `sh start.sh`。端口已占用时，可用 `MYAI_APP_PORT=28092 sh start.sh` 并相应更改浏览器地址。

## 3. 接入模型，发送第一条消息

1. 打开「管理 → 系统管理 → 系统配置」，进入「模型配置」，选择「新增连接」。
2. 填写名称、协议、Base URL、模型 ID 和 API Key。使用云服务时填写供应商提供的地址、精确模型 ID 和自己的 Key。Base URL 填到 API 根路径，程序会追加 `/chat/completions`。
3. 本机 Ollama 示例：先用 `ollama list` 确认已安装的对话模型，服务应在运行。协议选「OpenAI 兼容」，Base URL 填 `http://127.0.0.1:11434/v1`，模型 ID 填列表里的完整名称（如 `deepseek-llm:7b`）。本地无鉴权服务可在 API Key 栏填 `ollama`。
4. 点击「保存连接」，能力选「文本」，点击「测试已保存连接」。通过后，用途选「Chat」，点击「设为默认」。
5. 打开「智能对话」，新建对话，选择「直接对话」，发送“17 加 25 等于几？”。页面显示模型回答即完成首次验证。

容器部署、首位管理员创建和备份见[安装说明](docs/migration/installation.md)。查询自己的业务数据库时，再按[数据源说明](docs/migration/business-sources.md)添加连接。
