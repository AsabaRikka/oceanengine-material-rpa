# 巨量引擎素材起量 RPA

一个面向 Windows 的巨量引擎（Ocean Engine）素材起量自动化工具。它把账户批处理、页面导航、表单填写、进度反馈和提交确认集中到一个桌面工作流里，适合需要重复为多个广告账户创建素材起量任务的内部运营场景。

项目由两部分组成：

- **桌面端 RPA**：`oceanengine_rpa_desktop.py` 使用 Python、Tkinter 和 Playwright，按账户 ID 顺序打开巨量引擎管理页，检测页面状态，填写起量预算与调控时长，并在界面中显示当前步骤、耗时和失败原因。
- **浏览器端助手**：`oceanengine_rpa_assistant.user.js` 是 Tampermonkey 用户脚本，用于在巨量引擎页面上辅助批量创建素材起量任务。

## 功能特点

- 按账户 ID 列表串行处理，保留每个账户的执行状态。
- 自动打开对应的巨量引擎管理地址并寻找“新建任务”。
- 支持填写起量预算、调控时长等表单字段。
- 账户不可用、页面状态不满足或执行失败时记录原因并继续处理其他账户。
- 最终提交默认保留确认门：未勾选提交选项时只填写表单，不会自动点击最终确认；开启提交后仍需经过再次确认。
- 使用持久化浏览器上下文，首次运行可在弹出的浏览器中完成登录。

## 快速开始

### 环境要求

- Windows 10/11
- Python 3.10 或更高版本
- 已安装 Playwright Python 包及 Chromium 浏览器
- 对目标巨量引擎账户具有相应的广告管理权限

安装依赖：

```powershell
python -m pip install playwright
python -m playwright install chromium
```

### 启动桌面端

双击 `启动素材起量RPA.bat`，或在项目目录执行：

```powershell
python oceanengine_rpa_desktop.py
```

Windows 兼容入口：

```powershell
python oceanengine_rpa_desktop_win10.py
```

### 使用流程

1. 在“账户 ID 列表”中输入账户 ID，每行一个。
2. 检查预算、调控时长和其他选项。
3. 点击开始；首次运行时，在弹出的巨量引擎浏览器中完成登录。
4. 建议先保持“允许点击确定提交任务”关闭，确认页面填写结果无误后，再在需要时开启提交确认。
5. 根据界面中的状态、耗时和失败原因处理异常账户。

默认管理页地址格式为：

```text
https://ad.oceanengine.com/ad/web/std/manage?aadvid=<账户ID>
```

## 主要文件

| 文件 | 用途 |
| --- | --- |
| `oceanengine_rpa_desktop.py` | 桌面端 RPA 主程序（当前版本 V2.1.1） |
| `oceanengine_rpa_desktop_win10.py` | Windows 兼容启动入口 |
| `oceanengine_rpa_assistant.user.js` | Tampermonkey 浏览器助手 |
| `启动素材起量RPA.bat` | 双击启动脚本 |
| `素材起量RPA使用说明.md` | 中文操作说明 |
| `oceanengine_form.md` | 页面字段与表单记录说明 |
| `*.spec` | PyInstaller 打包配置 |
| `form_memory_assistant.user.js` | 独立的输入历史提示脚本 |

## 数据与安全

登录资料和浏览器用户数据不属于源代码，默认保存在本机用户目录下的 `OceanEngineMaterialRPA` 或 `OceanEngineMaterialRPA-Win10` 配置目录中；仓库不会提交登录资料、Cookie、缓存、日志、构建目录或打包输出。请勿把账户凭据、验证码、Cookie 或真实业务数据写入代码、Issue 或公开链接。

这是一个面向内部流程的自动化脚本，不是巨量引擎官方 SDK。巨量引擎页面结构、权限和风控策略可能变化，运行前请先用低风险账户验证；任何自动提交都应由操作者确认。

## 当前状态

- 桌面端主程序版本：`V2.1.1`
- 处理方式：单浏览器上下文、账户串行执行
- 交付形式：源代码、用户脚本、说明文档和 PyInstaller 配置
- 构建目录、浏览器缓存、运行日志和本地登录资料不纳入版本控制

## 许可证

当前仓库未附带开源许可证，默认按内部项目使用。若要对外发布，请先补充许可证和敏感信息审查。
