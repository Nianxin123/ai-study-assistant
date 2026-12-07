# 知页 · AI 学习助手

一个类似 NotebookLM 的本地 AI 学习助手。上传 PDF、Word、PPT 等资料后，它会解析内容、替你编排每日学习计划，并基于这些资料回答问题——每条回答都带引用，可以回到原文核对。

后端使用 **Python + FastAPI + LangChain**，前端使用 **Vue 3 + Vite**，所有资料与聊天记录都保存在本机。

## 功能

- **多学习项目**：可以创建多个相互独立的学习项目，例如「数据结构」「英语听力」。每个项目拥有自己的资料库、学习计划与对话记录，切换项目时互不干扰；不再需要的项目可以连同其中的资料、计划和聊天记录一起删除，包括最后一个项目在内。
- **多格式资料解析**：支持 PDF、DOCX、PPTX、TXT、Markdown，自动提取标题、章节、页码/幻灯片编号与表格文本。
- **每日学习计划**：可选择 5 / 7 / 14 / 21 天的学习周期，自动把资料分配到每天。每天会先列出 3–5 个**核心知识点**（概念名、解释与原文页码/章节），再据此给出学习目标、具体任务、原文关键句和引用；任务可勾选，进度自动统计。不会用“精读第 X 页”这类空泛安排代替真正的学习内容。
- **基于资料的问答**：中文友好的检索（BM25 + 中文二元分词）先找出相关段落，再由大模型组织答案，回答中标注 `[1]` 引用，可点击查看原文。也可以直接在问答里问“今天的任务是什么”“明天学什么”“第 3 天要掌握哪些知识点”，它会从最新的学习计划里给出当天的知识点、任务、时长和完成进度。
- **两种运行模式**：未配置大模型时使用「本地检索模式」，直接返回资料摘录与引用；配置任意 OpenAI 兼容接口后切换为完整 AI 问答与 AI 规划。
- **模型设置**：内置 DeepSeek、OpenAI、通义千问、本地 Ollama 快速预设，API Key 只保存在本机。
- **中文书院风界面**：暖纸色、朱砂印章、衬线排版，支持桌面与移动端。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | Vue 3（Composition API）、Vite 6、lucide-vue-next、marked + DOMPurify |
| 后端 | FastAPI、Uvicorn、Pydantic v2 |
| AI / RAG | LangChain（langchain-core、langchain-text-splitters、langchain-openai） |
| 文档解析 | pypdf、python-docx、python-pptx |
| 存储 | SQLite（文档、文本块、计划、聊天记录）+ 本地文件（原始上传、模型设置） |

## 快速开始

### 方式一：一键启动（推荐）

在项目根目录双击 `start.bat`，或在 PowerShell 中执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

脚本会在首次运行时自动创建 Python 虚拟环境、安装前后端依赖，然后分别打开后端与前端两个终端窗口，并自动打开浏览器。

- 前端：<http://127.0.0.1:5173>
- 后端接口文档：<http://127.0.0.1:8000/docs>

关闭新开的两个终端窗口即可停止服务。

### 方式二：手动启动

后端（PowerShell）：

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
py -m uvicorn app.main:app --reload --port 8000
```

前端（另开一个终端）：

```powershell
cd frontend
npm install
npm run dev
```

打开 <http://127.0.0.1:5173> 即可使用。前端开发服务器已把 `/api` 代理到 `http://127.0.0.1:8000`。

> 如果 PowerShell 禁止执行激活脚本，可先运行：
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 配置大模型

不配置也能用（本地检索模式）。想要完整问答和 AI 学习计划，二选一：

### 在界面中配置（推荐）

点击右上角「模型设置」或左下角的模型状态，选择预设并填写 API Key，保存后立即生效。配置写入 `backend/data/settings.json`。

### 使用 .env

```powershell
cd backend
Copy-Item .env.example .env
```

然后填写：

```dotenv
LLM_API_KEY=sk-...
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
LLM_TEMPERATURE=0.2
```

常用接口地址：

| 服务 | Base URL | 模型示例 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 本地 Ollama | `http://localhost:11434/v1` | `llama3.1` |

本地 Ollama 地址可以留空 API Key。界面中保存的设置优先级高于 `.env`。

## 使用流程

1. 在左侧「学习项目」中点击「新建学习项目」，输入名称（例如「数据结构」）即可创建。点击项目卡片可在项目之间切换，每个项目的资料、计划和对话互相独立。
2. 在左侧资料库点击「添加学习资料」，或直接把文件拖进窗口。支持一次选择多个文件。
3. 等待解析完成，资料卡片会显示页数/幻灯片数与字数。
4. 点击「学习计划」→「生成学习计划」，选择周期和开始日期。未配置模型时使用本地编排；配置模型后由 AI 生成，并优先拆出每天的核心知识点。
5. 每天完成后勾选任务，顶部进度环会同步更新。
6. 切换到「资料问答」，针对资料提问。回答中的引用编号与下方「出处」卡片可打开原文抽屉；问“今天的任务是什么”会直接给出当天的学习安排。
7. 不再需要的项目，将鼠标移到项目卡片上点击删除按钮即可。删除会同时清理该项目的资料文件、学习计划与对话记录；最后一个项目也可以删除，删光后回到空书桌，随时可以重新新建。

## 支持的文件格式

| 格式 | 说明 |
| --- | --- |
| `.pdf` | 逐页提取文字。扫描版 PDF 需要先做 OCR，否则会提示未提取到文字。 |
| `.docx` | 按标题分节，位置标注为「第 N 节 · 标题」，表格文字一并提取。 |
| `.pptx` | 逐页提取文本框与表格，位置标注为「幻灯片 N · 标题」。 |
| `.txt` / `.md` / `.markdown` | 自动尝试 UTF-8 / GB18030 编码，按 Markdown 标题或章节切分。 |

限制：单个文件不超过 **50MB**；暂不支持旧版 `.doc` / `.ppt`（请先另存为 `.docx` / `.pptx`）；单份资料最多切分 3000 个文本块。

## 问答是怎么工作的

1. 上传时把正文按约 800 字切块（重叠 120 字），存入 SQLite。
2. 提问后先判断是不是在问计划：出现“今天/明天/第 N 天/学习计划”等说法时，直接读取最近一次学习计划作答（回答标签为“计划回答”），不需要检索资料，也不依赖大模型。
3. 普通提问则用中文二元分词 + BM25 风格打分检索相关块，并对标题、短语、位置命中加权。
4. 取分数最高的若干块作为上下文：
   - **已配置模型**：交给大模型，要求只依据资料回答、用 `[1]` 标注引用，资料不足时明确说明。
   - **本地检索模式**：直接返回资料原文摘录和引用，不做生成式回答。
5. 模型调用失败时自动回退到本地摘录，不会让对话卡住。

计划类问题可以直接问：**“今天的任务是什么”“明天学什么”“第 3 天要掌握哪些知识点”“我的学习计划是什么”“学习计划有多少天”**。回答会给出当天的主题、核心知识点（含原文页码）、可勾选任务、预计时长和完成进度；如果当天不在计划范围内，会说明计划的起止日期。

## API 一览

所有接口位于 `/api` 下：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查与当前模型状态 |
| GET | `/api/projects` | 学习项目列表（含资料数、计划数） |
| POST | `/api/projects` | 新建学习项目，body：`name` |
| DELETE | `/api/projects/{id}` | 删除项目及其资料、文件、计划与对话 |
| GET | `/api/documents` | 资料列表与统计，可传 `project_id` |
| POST | `/api/documents` | 上传并解析资料（multipart，字段 `file`；可传 `project_id`） |
| DELETE | `/api/documents/{id}` | 删除资料及其文本块 |
| GET | `/api/plan` | 最近一次学习计划，可传 `project_id` |
| POST | `/api/plan/generate` | 生成计划，body：`project_id`、`days_count`、`start_date`、`document_ids` |
| PATCH | `/api/plan/{plan_id}/tasks/{task_id}` | 勾选/取消任务，body：`completed` |
| POST | `/api/chat` | 基于资料提问，body：`project_id`、`question` |
| GET | `/api/chat/history` | 聊天历史，可传 `limit`、`project_id` |
| DELETE | `/api/chat/history` | 清空聊天历史，可传 `project_id` |
| GET / PUT | `/api/settings` | 读取 / 保存模型配置（Key 仅返回掩码） |

启动后也可直接访问 <http://127.0.0.1:8000/docs> 查看交互式文档。

## 数据与隐私

- 上传的原始文件：`backend/data/uploads/`
- SQLite 数据库：`backend/data/study.db`
- 模型设置（含 API Key）：`backend/data/settings.json`
- API Key 不会返回给浏览器，前端只能看到掩码；但配置模型后，问答上下文会发送给你所配置的模型服务商。

删除 `backend/data/` 即可清空全部资料、计划与聊天记录（服务需先停止）。

## 目录结构

```
ai学习助手/
├─ start.ps1 / start.bat      # 一键启动
├─ backend/
│  ├─ requirements.txt
│  ├─ .env.example
│  └─ app/
│     ├─ main.py              # FastAPI 路由与启动
│     ├─ config.py            # 路径、格式、模型配置
│     ├─ db.py                # SQLite 表与读写
│     ├─ parser.py            # PDF/DOCX/PPTX/TXT/MD 解析
│     ├─ documents.py         # 分块与资料入库
│     ├─ projects.py          # 学习项目与按项目删除
│     ├─ retrieval.py         # 中文 BM25 检索
│     ├─ chat.py              # RAG 问答与引用
│     ├─ planner.py           # 本地/LLM 学习计划
│     └─ llm.py               # LangChain ChatOpenAI 封装
└─ frontend/
   ├─ index.html
   ├─ vite.config.js
   └─ src/
      ├─ App.vue
      ├─ components/          # 侧栏、计划、问答、弹窗
      ├─ lib/                 # API 与格式化
      └─ styles.css           # 全局设计系统
```

## 已知限制

- 扫描版 PDF 尚未接入 OCR。
- 检索为轻量本地实现，适合个人资料规模；资料量很大时可替换为向量数据库。
- 学习计划的天数分配是启发式的；未配置模型时，核心知识点依赖本地规则抽取，遇到结构松散的幻灯片可能不如 AI 模式准确。
- 多项目目前是本地单用户存储，没有账号体系；项目之间完全隔离，但不能跨设备同步。
- 这是可运行的雏形，接口鉴权、限流、生产部署配置尚未加入。

## 后续可以做什么

- 接入 OCR（如 PaddleOCR）与向量检索（FAISS / Chroma）。
- 导出学习计划为 PDF / Word，或加入日历提醒。
- 账号体系、项目导出与资料文件夹。
- 回答流式输出、追问建议、学习笔记。
