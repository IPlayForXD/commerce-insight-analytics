# ModelScope 创空间部署

## 部署结构

ModelScope 只需要一个 Streamlit 创空间：

```text
app.py
→ 启动同容器 FastAPI 127.0.0.1:8010
→ 运行 Streamlit 页面
→ 连接 Neon PostgreSQL
→ 调用 DeepSeek API
```

不再依赖 Render。

## 创空间配置

1. 在 ModelScope 创建 Streamlit 创空间；
2. 将本 GitHub 仓库同步到创空间 Git 仓库；
3. 入口文件保持 `app.py`；
4. 根据 `requirements.txt` 安装依赖。

## 环境变量/Secrets

必须在创空间环境中配置，不要提交到 Git：

```dotenv
DATABASE_URL=<Neon connection string>
DEEPSEEK_API_KEY=<DeepSeek key>
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEMO_ACCESS_CODE=DEMO2026
API_BASE_URL=http://127.0.0.1:8010
SEED_DEMO_DATA=false
RUN_RATE_LIMIT_PER_HOUR=20
UPLOAD_RATE_LIMIT_PER_HOUR=5
```

Neon 数据已经单独导入，因此公网容器不下载 Olist 原始 CSV。

首次导入 Olist 后，在本地连接同一个 Neon 数据库构建分析事实表：

```powershell
.\.venv\Scripts\python.exe .\scripts\build_olist_fact.py
```

事实表不存在时应用仍可运行，但会回退到较慢的原始多表查询。

更新公开空间：

```powershell
.\.venv\Scripts\python.exe .\scripts\deploy_modelscope.py
```

脚本会读取本地 `.env` 中的敏感配置、上传代码、更新 Studio Secrets，并触发重新部署。公开演示码默认由 `PUBLIC_DEMO_ACCESS_CODE` 覆盖，缺省值为 `DEMO2026`。

## 公网保护

- 所有 API（除健康检查）需要 `X-Demo-Access-Code`；
- 页面先要求输入演示访问码；
- 每个 IP/访客会话每小时最多 20 次分析、5 次上传；
- 通用上传数据绑定浏览器会话，不向其他访客展示；
- 分析任务只接受固定模板；
- AI 不执行任意代码或任意 SQL。

## 局限

- ModelScope 免费 CPU 需要排队或受资源限制；
- 应用重启后，本地报告文件可能丢失，但数据库运行记录保留；
- 演示访问码不是企业级身份认证；
- 真正商业多租户需要登录、RBAC、对象存储和独立数据库角色。

