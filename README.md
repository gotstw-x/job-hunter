# job-hunter

> AI 驱动的岗位监控 + 定制简历生成工具

自动监控 Greenhouse / Lever / 公司官网招聘页，匹配到合适岗位时即时推送，并一键生成贴合 JD 的 CV（PDF + DOCX）。

---

## 快速开始

### 1. 克隆 & 安装依赖

```bash
git clone <your-repo>
cd job-hunter

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium      # 官网爬虫需要
```

### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env，填入 ANTHROPIC_API_KEY 和推送渠道配置
```

### 3. 填写求职偏好

编辑 `config.yaml`：
- `preferences.target_roles` → 目标岗位方向
- `targets.greenhouse` / `targets.lever` → 要监控的公司
- `preferences.match_threshold` → AI 匹配分数门槛（0-10）

### 4. 填写个人经历

编辑 `user_profile/experience.yaml`，填入你的真实工作经历。
这是简历生成的原始素材，填写越详细，生成质量越高。

### 5. 运行

```bash
# 测试：立即采集一次
python main.py --now

# 查看采集到的岗位
python main.py --list

# 为某个岗位生成简历（job_id 前几位即可）
python main.py --resume abc123

# 生产：启动定时调度
python main.py
```

---

## 云端部署（Fly.io 免费层）

```bash
# 安装 flyctl
curl -L https://fly.io/install.sh | sh

# 初始化（已有 fly.toml，直接部署）
fly auth login
fly apps create job-hunter-yourname

# 创建持久化数据卷
fly volumes create job_hunter_data --size 1 --region sin
fly volumes create job_hunter_output --size 1 --region sin

# 注入敏感配置
fly secrets set ANTHROPIC_API_KEY=sk-ant-xxxxx
fly secrets set TELEGRAM_BOT_TOKEN=xxxxx
fly secrets set TELEGRAM_CHAT_ID=xxxxx

# 部署
fly deploy
```

部署后用 `fly logs` 查看运行日志。

---

## 项目结构

```
job-hunter/
├── main.py                    # 程序入口
├── config.yaml                # 主配置（偏好 + 监控目标）
├── requirements.txt
├── Dockerfile
├── fly.toml                   # Fly.io 部署配置
├── .env.example               # 环境变量模板
├── user_profile/
│   └── experience.yaml        # 个人经历档案（简历素材）
├── src/
│   ├── config.py              # 配置加载器
│   ├── database.py            # 数据库模型 & CRUD
│   ├── scheduler.py           # 流水线编排 & 调度
│   ├── collectors/
│   │   ├── base.py            # 采集器抽象基类
│   │   ├── greenhouse.py      # Greenhouse API 采集器
│   │   ├── lever.py           # Lever API 采集器
│   │   └── web_scraper.py     # Playwright 官网爬虫
│   ├── matcher/
│   │   └── ai_matcher.py      # Claude AI 岗位评分
│   ├── notifier/
│   │   ├── telegram_notifier.py
│   │   └── email_notifier.py
│   └── resume/
│       ├── generator.py       # AI 简历内容生成
│       ├── docx_writer.py     # DOCX 输出
│       └── pdf_writer.py      # PDF 输出
├── data/                      # SQLite 数据库 + 日志（gitignore）
└── output/                    # 生成的简历文件（gitignore）
```

---

## 常见问题

**Q：如何添加更多监控公司？**

在 `config.yaml` 的 `targets` 下添加对应条目：
- Greenhouse：从岗位 URL 提取 token，如 `boards.greenhouse.io/anthropic` → `anthropic`
- Lever：从 URL 提取 slug，如 `jobs.lever.co/scale-ai` → `scale-ai`
- 官网：填写 `websites` 块，需要调试 CSS 选择器

**Q：AI 匹配分数太高/太低，推送太多/太少？**

调整 `config.yaml` 里的 `preferences.match_threshold`（默认 6.5）。

**Q：简历生成的内容不准确？**

在 `user_profile/experience.yaml` 里补充更多细节，尤其是数据指标。
也可以在 `config.yaml` 的 `resume.style_hint` 里加入风格指引。

---

## 注意事项

- 官网爬虫受目标网站反爬策略影响，如频繁失败可降低 `scheduler.interval_hours`
- 所有简历内容基于你的真实经历生成，AI 不会虚构数据
- API 费用估算：每次运行约消耗 50-200 个岗位的评分，Claude API 费用极低（约 $0.01/次）
