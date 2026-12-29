# 知识解析与学习工作台

一个本地运行的学习资料整理工具：上传文档、PPT、图片或代码项目后，自动解析结构并生成可交互的学习内容。

## 主要功能

- **资料上传与解析**：支持 Word、PPT、PDF、图片、单个代码文件和多个代码文件夹；自动保留目录结构、跳过二进制和敏感配置文件。
- **原文预览**：Word / PDF 原位阅读、代码高亮、PPT 按 16:9 幻灯片画布还原；目录、标题定位、原文笔记。
- **知识树**：生成横向知识树，支持节点笔记、跳转原文和相关知识点。
- **相关知识点**：按章节组织学习内容，每个部分旁可直接添加并展开笔记。
- **流程图 / 时序图**：按来源或自定义要求生成 Mermaid 图，支持新建、命名、图层列表、拖拽排序和初始 100% 缩放。
- **工作区**：支持向右拆分、左右独立切换模块、拖动调整宽度；左侧阅读目录收起后原文全屏显示。
- **设置**：外观配色、深浅模式、字体大小等统一收进右上角「设置」；AI 提供商在「AI 配置」中管理。
- **导出**：支持将学习内容导出为常用文档格式（入口位于对应模块工具栏）。

## 技术栈

- 前端：React 18、TypeScript、Vite 5、Tailwind CSS、TanStack Query、Mermaid
- 后端：FastAPI、SQLAlchemy、SQLite、python-docx、python-pptx、pdfplumber、RapidOCR

## 项目结构

```text
.
├─ backend/
│  ├─ app/               # FastAPI 应用、路由、解析器与业务服务
│  ├─ tests/             # 后端回归测试
│  ├─ .env.example       # 环境变量示例（可提交）
│  └─ requirements.txt
├─ frontend/
│  ├─ src/               # React 页面、组件、样式与 API 客户端
│  ├─ public/            # PWA manifest、Service Worker、图标、favicon
│  ├─ package.json
│  └─ vite.config.ts
├─ start.ps1 / start.bat # 一键构建并启动 8010 单端口服务
├─ stop.ps1 / stop.bat   # 停止单端口服务
├─ allow-lan.ps1 / .bat  # 首次让同一 Wi-Fi 的手机可访问（需管理员确认一次）
├─ data/                 # 本地上传文件、SQLite 数据库、预览与导出（不提交）
├─ .workbuddy/           # 运行备份、日志、截图（不提交）
├─ README.md
└─ .gitignore
```

## 本地运行

环境建议：Python 3.11+（当前开发环境 3.13）、Node.js 20+、npm。

### 方式一：一键启动单端口正式服务（推荐日常使用）

先确认后端依赖已安装，然后在项目根目录双击 `start.bat`。也可以在终端执行：

```powershell
cd <项目目录>
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

脚本会：

1. 检查前端源码是否比 `frontend/dist` 新：只有首次运行、源码有更新或 dist 缺失时才构建；构建先写到临时目录，成功后才替换正式 dist（中途关闭窗口或构建失败不会弄坏正在使用的页面）；
2. 启动后端，并由后端的 **8010 端口同时托管 API 和前端页面**；
3. 检查 `/api/health`，成功后自动打开浏览器；
4. 日志写到 `.workbuddy/logs/`。

访问地址：`http://127.0.0.1:8010`。同一局域网设备可通过脚本输出的局域网地址访问。

不需要打开 5173，也不需要让 Vite 常驻。停止服务时双击 `stop.bat`，或执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\stop.ps1
```

可选参数：`.\start.ps1 -SkipBuild` 跳过构建直接使用已有 dist；`.\start.ps1 -NoBrowser` 不自动打开浏览器。
如果系统 PowerShell 执行策略允许本地脚本，也可以把上面命令中的 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1` 简写为 `.\start.ps1`。

### 方式二：前后端开发模式

需要改前端代码、看热更新时使用下面两步。

### 1. 后端

在项目根目录执行：

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8010
```

后端默认地址：`http://127.0.0.1:8010`。

### 2. 前端

另开一个终端，在项目根目录执行：

```powershell
cd frontend
npm install
npm run dev
```

打开 `http://127.0.0.1:5173`。Vite 会将 `/api` 和 `/static` 代理到 8010 后端。

## AI 配置

推荐启动后在前端右上角 **AI 配置** 中添加提供商、模型和 API Key。配置保存在本机数据库的提供商信息里，不会写入源码。

也可以在 `backend/.env` 里配置兜底 Key（该文件已被 `.gitignore` 忽略）：

```dotenv
DEEPSEEK_API_KEY=
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-pro
```

**不要把真实 `.env`、API Key 或 `data/app.db` 提交到 Git。**

## 安装为桌面 / 手机应用（PWA）

正式构建通过 8010 访问时支持 PWA：

- Chrome / Edge 地址栏或浏览器菜单里选择「安装解析文件」（不同版本可能显示为「将此站点作为应用安装」）。
- 安装后以独立窗口运行，有桌面 / 开始菜单快捷方式，使用自己的 192 / 512 图标和主题色。
- 最小 Service Worker 会缓存应用外壳和带 hash 的前端静态资源；断网时仍能打开应用界面，但上传、AI 生成、资料读取等依赖后端的功能需要联网。
- `/api/`、`/static/` 和预览 iframe 永不进入 PWA 缓存，避免读到旧数据。
- 出于浏览器安全限制，Service Worker 只在 `http://localhost` / `http://127.0.0.1` 或 HTTPS 下启用；手机通过局域网纯 HTTP 可以正常使用功能，但可能无法安装为 PWA。

## 手机访问

1. 在电脑上双击 `allow-lan.bat`，Windows 弹出管理员确认时点「是」。这一步只需第一次做；脚本会放行 TCP 8010，并停用旧的针对本项目 Python 的 TCP 入站阻止规则。
2. 双击 `start.bat` 启动服务。
3. 手机和电脑连接同一个 Wi-Fi，在手机浏览器打开 `start.bat` 输出的「局域网访问」地址，例如 `http://10.38.117.122:8010`。

如果仍打不开：

- 确认手机没有使用流量，且没有连到访客 Wi-Fi / 另一个网段；电脑 IP 可能随 Wi-Fi 变化，重新看 `start.bat` 输出。
- 学校/单位 Wi-Fi 或路由器可能开启了「客户端隔离（AP Isolation）」，同一 Wi-Fi 下设备也互相访问不了。此时可以打开手机热点让电脑连接，再运行 `start.bat`，用新输出的局域网地址访问。

## 桌面快捷方式

本机桌面已创建「解析文件」快捷方式：双击会运行 `start.bat`，构建并启动服务后自动打开浏览器。需要停止时双击项目里的 `stop.bat`。

也可以把网页安装成独立窗口应用：先在电脑浏览器打开 `http://127.0.0.1:8010`，在 Chrome / Edge 地址栏右侧点击「安装」或在菜单里选择「安装此站点为应用」。PWA 只是前端界面，使用前仍需先用桌面的「解析文件」快捷方式或 `start.bat` 启动本机后端。

## 测试与构建

后端：

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

前端：

```powershell
cd frontend
npm run build
```

## 数据与隐私

- `data/` 保存上传的原始文件、解析资产、SQLite 数据库及导出结果。
- `.workbuddy/` 保存运行日志、备份和检查截图。
- 两者均在 `.gitignore` 中；克隆仓库后首次运行会自动创建所需运行数据。
- 如果准备公开仓库，请同时确认测试样例、README、截图和提交历史中没有真实密钥、个人路径或未授权上传的课程资料。
