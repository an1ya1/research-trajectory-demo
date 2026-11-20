# 研迹 · 科研轨迹工作台

用研究者的算力、时间、已有资产和技能约束科研构思。演示场景为低资源多模态情感识别。架构、字段定义、HTTP 路由和三份核心 Prompt 见同目录的 [SPEC.md](SPEC.md)。

## 本地启动

需要 Python 3.10 或更高版本，以及 Node.js 22 LTS 和 npm。分别在两个 PowerShell 终端进入本项目根目录。

**终端一 · Flask**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

**终端二 · Vite**

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

打开 [本地工作台](http://localhost:5173)。Vite 将同源的 `/api` 请求转发到 `127.0.0.1:5000`。可以直接访问 [工作区 JSON](http://127.0.0.1:5000/api/workspace) 查看服务器状态。macOS 或 Linux 可将以上 Python 路径换为 `.venv/bin/python`，将 `npm.cmd` 换为 `npm`。

首次读取会用 `backend/seed_data.py` 创建 `backend/data/workspace.json`。后续启动会读取已保存的图谱。工具栏的“重置演示数据”可恢复内置场景，会覆盖当前工作区。

## 模型与离线演示

留空 `OPENAI_API_KEY` 即可使用 Mock。安装依赖后，Mock 在本地完成摘要解析、建议、局部演化与简报生成。它使用规则和模板，适合演示交互。

调用兼容服务时，在启动后端的同一终端设置以下变量。将占位值替换为服务商实际提供的配置。

```powershell
$env:OPENAI_API_KEY = "<服务商密钥>"
$env:OPENAI_BASE_URL = "<兼容服务的 API 根地址，如 https://api.openai.com/v1>"
$env:OPENAI_MODEL = "<支持 JSON 对象输出的模型 ID>"
.\.venv\Scripts\python.exe app.py
```

## 建议的演示顺序

1. 选中 `I1` 全量微调方案。分别应用“单卡 3 周极限模式”和“资源充裕模式”，各获取一次情境化建议，比较诊断和实验规模。
2. 采纳一条建议。点击新节点查看高亮切面，再点击入边查看演化推理、触发来源和时间编号。
3. 为一个失败分支选择“受限于条件”或“已证伪放弃”并填写原因。在相邻活跃想法上重新获取建议，观察负向记忆的影响。
4. 从画布打开研究简报，核对路径节点，生成带个人约束与文献引用的 Markdown。

演示文献为 [MulT（Tsai et al., 2019）](https://aclanthology.org/P19-1656/) 和 [LoRA（Hu et al., 2021 年预印本）](https://arxiv.org/abs/2106.09685)。图中显存不足的记录属于演示场景。

## 前端构建

在 `frontend` 目录执行 `npm.cmd run build`，会先进行 TypeScript 检查，再生成 `dist/`。构建预览可运行 `npm.cmd run preview` 并访问 Vite 打印的地址。使用预览时也需要启动 Flask。
