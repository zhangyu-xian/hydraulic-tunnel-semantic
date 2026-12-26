# Hy_tunnel

**Hy_tunnel** 是面向隧洞工程多模型信息管理与语义关联的本地 Web 应用。系统连接 IFC 几何模型、有限元网格文件和数值计算结果表，同时保留原始文件及其格式。

系统采用 Python/FastAPI 后端和 React/Vite 前端，并结合 RDF、ICDD Linkset、SPARQL 及应用定义的结果字段元数据，实现跨模型导航、信息查询和结果追溯。

> **代码发布说明：** 本仓库仅包含应用源代码及运行所需的模式资源和依赖文件，不包含任何项目专属工程模型、有限元计算文件、监测记录或案例数据。

## 主要功能

- 导入和预览 IFC、INP、CSV/TSV、XLSX、JSON、RDF、Turtle、OWL 等文件。
- 查看 IFC 实体、属性、几何及线/点表达。
- 使用随程序提供的 IFC4X4 模式资源执行支持的 IFC 转换。
- 建立 IFC 构件之间，以及分析构件与有限元单元集之间的语义关联。
- 描述位移、应力等结果字段，并关联其来源数据表和网格文档。
- 使用 ICDD 容器组织文档版本和 Linkset。
- 浏览 RDF 图谱并查询关联资源。
- 检索构件对应的数值记录，并在有限元网格上可视化支持的结果字段。
- 导出 ICDD 容器，同时保留原始工程文件格式。

## 运行环境

- Python 3.12（建议 64 位）
- IFC-to-RDF 转换功能需要 Java 17 或 21
- 从源代码构建前端需要 Node.js 22.12+ 或 24
- 建议使用较新版本的 Edge 或 Chrome

仓库仅包含前端源代码，不包含编译生成的 `frontend/dist`。启动应用前需要先安装 Node.js 并构建前端。

## Windows 启动

1. 下载并解压仓库至本地可写目录。
2. 安装 Python 3.12（64 位）和 Node.js 22.12+ 或 24。
3. 双击 `start_windows.bat`；脚本会按需安装 Python 依赖并构建前端。
4. 浏览器将打开 `http://127.0.0.1:8765/`。

## 手动启动

```bash
python -m venv .venv
```

Windows：

```powershell
.venv\Scripts\activate
python -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python run.py
```

macOS/Linux：

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python run.py
```

指定端口：`python run.py --port 8780`。不自动打开浏览器：`python run.py --no-browser`。

## 前端构建

仓库不包含编译生成的前端文件。首次运行前执行：

```bash
cd frontend
npm ci
npm test
npm run build
```

## 可选：构建 IFC-to-RDF 转换引擎

本源码发布包不包含预编译 JAR 和生成的映射表。若需启用 IFC4X4 到 RDF 的转换功能，请安装 Python 依赖以及 64 位 JDK 17 或 21，然后在仓库根目录执行：

```bash
python backend/rdf/engine/build_catalog.py
python backend/rdf/engine/build_jar.py
```

命令会在本地生成 `ifc44.tsv`、JAR 和构建清单；这些均为本地构建产物，不纳入 Git。上游 JAR 的 SHA-256 已在构建脚本中固定。

## 测试

在仓库根目录运行后端测试：

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

前端测试在 `frontend/` 目录运行：

```bash
npm test
```

测试使用代码内构造的小型合成数据或临时目录，不需要项目案例文件。

## 工程数据与隐私

- 默认导入文件和生成结果保存在本地 `workspace/` 目录。
- 可通过 `HY_TUNNEL_DATA` 指定独立的数据目录。
- `.gitignore` 已排除工作区、常见工程文件、数据库、日志和环境配置文件。
- 每次提交前请检查 `git status`，不要强制添加 IFC/IFCZIP、INP、ODB、CSV、XLSX、RVT/RFA、ICDD 或其他工程交付资料。
- 应用默认仅监听 `127.0.0.1`，且不提供用户身份认证。未经身份认证和访问控制改造，不应直接部署到共享网络或公网。

## 第三方资源与许可

仓库保留了相关第三方许可和声明，包括 `backend/rdf/engine/LICENSE-upstream`、`NOTICE`、`Apache-2.0.txt`、`frontend/NOTICE.md` 和 `frontend/assets/LUCIDE-LICENSE.txt`。IFC 模式资源保留 buildingSMART 的版权归属和声明。公开重新分发或修改这些资源前，应核对相应许可条件。

Hy_tunnel 项目自身代码尚未指定开源许可。若希望授权他人使用、修改或再分发，请在仓库中添加项目级 `LICENSE` 文件。
