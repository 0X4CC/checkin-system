# 班级早读自助签到系统

课程论文《AI 编程助手的两重角色与学习者的验证责任》中签到系统案例的代码版本。系统用于班级早读签到：学生输入当轮签到码，选择自己的名字完成签到；班长在后台开关轮次、查看未到名单、补签并导出统计。

> 本仓库是**已脱敏的课程案例代码**，不包含真实学生数据、数据库文件、服务器地址、SSH 信息、部署密钥或管理员密码。`data/`、`.env`、`deploy/` 和交接文档均未纳入版本库。

## 功能

- 学生手机自助签到，无需注册账号
- 每天可进行多轮签到，每轮独立计时、独立记录、独立导出
- 三种签到码模式：每轮随机码、动态口令、固定码
- 基础防代签：同轮重复拦截、同一手机同一轮只能签一人、时间/IP/UA 记录、限流
- 网络外标记：未连接校园网的学生会被标记，班长核对，但不拦截签到
- 班长手动开始/结束每一轮
- 未签到名单、一键补签、迟到/请假/缺勤标记、撤销
- 名单批量导入、历史记录按轮次查看、按学生出勤统计、CSV 导出
- 每日自动备份（备份脚本不在本仓库中）

## 技术栈

```text
手机浏览器 ── HTTP ──> Nginx ──> 静态页面
                         └────> /api 反代 ──> Gunicorn ──> Flask ──> SQLite
```

- 后端：Python 3.12 / Flask 3 / Gunicorn
- 数据库：SQLite（WAL 模式）
- 前端：原生 HTML/CSS/JS，无框架、无 CDN、无构建步骤
- 时区：固定 UTC+8

## 本地运行

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate
# Linux / macOS
# source .venv/bin/activate

pip install -r requirements.txt

# Windows
set SECRET_KEY=dev-only-change-me
set CHECKIN_DB=data/local.db
# Linux / macOS
# export SECRET_KEY=dev-only-change-me
# export CHECKIN_DB=data/local.db

python -m flask --app wsgi init-db
python -m flask --app wsgi set-password
python -m flask --app wsgi run --debug
```

打开 <http://127.0.0.1:5000/> 是学生端，<http://127.0.0.1:5000/admin> 是管理后台。

`SECRET_KEY` 和数据库路径都可以用环境变量覆盖；不要把真实密钥写进代码或提交到仓库。

## 测试

```bash
pip install pytest
pytest -q
```

测试使用临时 SQLite 数据库和合成姓名，不依赖真实班级数据。

## 目录

```text
checkin/           Flask 应用、API、数据库与鉴权
static/            学生端与管理端静态页面
tests/             API 与数据库迁移测试
deploy/            原部署脚本（未纳入本仓库）
docs/              原使用说明与交接文档（未纳入本仓库）
data/              本地数据库目录（已 gitignore）
wsgi.py            WSGI 入口
requirements.txt   Python 依赖
```

## 安全与隐私

- 本项目是课程案例，不是生产级系统；正式使用需要 HTTPS、反向代理、访问控制、备份和日志审计。
- 不要使用默认 `SECRET_KEY`，不要在公开仓库提交 `.env`、数据库、学生名单或管理员密码。
- 仓库中的姓名均为测试用合成数据；真实签到数据已脱敏，未上传。

## 与论文的关系

本仓库对应论文 3.3 节的签到系统案例，用于说明“AI 作为纯执行者、缺少验证责任”时可能出现的角色错位。仓库只保留可运行的代码与测试，不包含论文中提到的生产事故数据。
