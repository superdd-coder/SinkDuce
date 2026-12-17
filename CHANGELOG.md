# Changelog

Kept newest-first. CI extracts the section matching the release tag into
`latest.json → notes` (shown in the desktop update dialog), so headings must
stay in the exact `## vX.Y.Z` form.

## v1.7.7

- 在模型选择器中切换自定义 Agent，配置指令、技能、功能和共享范围，保存前可在预览区试用。
- 支持导入技能文件夹、拖动分组和批量开关。在聊天框输入 / 可选择当前模型或 Agent 可用的技能。
- 在聊天中生成和预览 Word、Excel 与 PowerPoint 文件。已发布的文件保留在对话中。运行 Python 脚本需单独部署隔离分析工作区。
- 改进长任务期间的聊天恢复、文件交付和引用显示。更新百炼语音转录模型选择和实时翻译。

- Choose a custom agent from the model picker. Set its instructions, skills, features and sharing permissions, then try it in preview before saving.
- Import skill folders, drag skills into groups and toggle a group at once. Type / in chat to choose a skill available to the current model or agent.
- Create and preview Word, Excel and PowerPoint files in chat. Published files stay with the conversation. Running Python scripts requires a separately configured analysis workspace.
- Improved chat recovery during long tasks, file delivery and citations. Updated DashScope transcription model selection and live translation.

## v1.7.6

- 为当前设备选择界面配色，或自定义色调。
- 知识库会记住入库时使用的向量模型。更换模型时可确认并查看重建进度。跨库搜索使用各库对应的模型，并提示哪些库无法检索。
- 重建关键词索引时仍可搜索已有内容。部分知识库暂时不可用时，聊天仍可引用其余库的原文。
- 召回评测单独列出失效的参考片段。改进共享工作区的权限检查，并修复从聊天引用跳转到会议原文的问题。

- Choose an interface accent or set a custom hue on this device.
- Each collection keeps its embedding model. Confirm a model change and follow the rebuild progress. Cross-collection search uses each collection’s model and identifies unavailable collections.
- Search existing content while the keyword index rebuilds. When some collections are unavailable, chat can still cite documents from the others.
- Recall evaluation lists unavailable reference passages separately. This release also improves shared-workspace permission checks and restores links from chat citations to meeting sources.

## v1.7.5

- 会议列表底部新增归档区，可查看和恢复已归档会议。
- 更新 Q&A 的 Excel 导入、回复编辑和 AI 草稿流程，并调整软件更新弹窗。

- View and restore archived meetings from the bottom of the meeting list.
- Update Q&A Excel import, reply editing, and AI drafting, and refine the software update dialog.

## v1.7.4

- 在同一个 Q&A 导入窗口检查 Excel 区域、行列类别和匹配结果。更新清单时，左右对照问题和每轮回复，可直接更改匹配。
- 新版缺少的回复默认留在历史中，可选择带入新版。待核对项更醒目，同一轮回复的两侧可一起展开全文。
- 切换列类别时可连续编辑，修改按顺序保存。修复 Q&A 弹窗透底、分组序号重复和部分导入无法确认的问题。

- Review the Excel range, row and column roles, and matches in one Q&A import dialog. Compare questions and each reply round side by side and adjust matches directly.
- Keep replies missing from the new workbook in history, with an option to carry them forward. Spot items that need review and expand both replies in a comparison together.
- Change column roles while edits save in order. Fix translucent Q&A dialogs, repeated group numbers, and imports blocked by obsolete review prompts.

## v1.7.3

- Chat 可检索所选项目最新版 Q&A 的问题和回复。问答和文档一起重排和评分，命中后按问题汇总整帖。
- 点击 Q&A 来源可查看问题与各轮回复，并打开回复引用的文档片段。
- 宽表格在文档片段预览中保留列宽，支持左右滚动。修复展开的左侧导航透出下方列表的问题。

- Search questions and replies from the latest Q&A lists in the projects selected in Chat. Q&A and document results are ranked and graded together, and matching threads are grouped by question.
- Open a Q&A source to read the question and its replies, then follow their citations to the referenced document excerpts.
- Scroll wide tables horizontally in document excerpt previews. Fix the expanded navigation rail showing the list underneath.

## v1.7.2

- 修复会议摘要流式输出结束时可能出现的白屏，更新生成中的占位卡片和分段按钮。
- 权限规则支持按角色切换和搜索，切换时保留未保存的勾选，最多可并排对照三个角色。
- 左侧导航在鼠标移开后延迟 0.2 秒收起，改善列表滚动边缘的渐隐效果和会议快捷对话入口的悬停反馈。

- Fix a possible blank screen when a meeting summary finishes streaming, and refresh generation placeholders and section buttons.
- Filter permission rules by role, search long role lists, and retain pending edits when switching. Compare roles side by side when there are up to three.
- Add a 200 ms delay before the navigation rail collapses, smooth list scroll fades, and improve hover feedback for Meeting Quick Chat.

## v1.7.1

- 更新 macOS 的 Dock 与菜单栏图标，并统一窗口标题栏和工作区背景。
- 对齐左侧导航和主舞台，统一会话、知识库和会议的列表标题。软件更新从左下角的版本图标打开。
- 调整权限管理的角色与规则界面，提升只读项和勾选状态的可读性，并将保存按钮固定在右下角。
- 移除 macOS 启动时的录屏权限请求，录制系统音频时沿用已有授权和音频回退方案。

- Refresh the macOS Dock and menu bar icons, and match the window title bar to the workspace background.
- Align navigation with the main panels, match list headings across Chat, Library, and Meetings, and open updates from the version icon.
- Improve readability in Permissions for both Roles and Rules, with a fixed Save button at the bottom right.
- Remove the Screen Recording prompt at macOS startup. System audio capture uses an existing grant or the audio-only fallback.

## v1.7.0

- 新增项目 Q&A 工作台，支持问题清单和版本、Excel 导入映射与匹配审阅、多轮回复、资料引用、AI 起草进度和模板导出
- 更新 Chat、知识库、会议和设置的界面，统一弹窗、单选、多选与二级菜单，并保留品牌菱形标志
- 新增 ⌘K / Ctrl+K 全局搜索，按项目、文件、笔记、会议和纪要分组
- 聊天生成期间可继续输入并排队发送。新会话使用居中的输入框，Output / Sources 从固定胶囊展开和收起
- 统一报告、会议纪要与回答中的 SVG 配色，修复重生成会议摘要时闪回旧内容的问题
- 改善 OpenAI 兼容模型不接受部分聊天和思考参数时的处理

- Add Project Q&A with versioned question lists, reviewable Excel imports and matching, multiple reply columns, source-backed drafts with live progress, and export templates
- Refresh Chat, Library, Meetings, and Settings with shared dialogs and coordinated single-select, multi-select, and nested menus
- Add workspace search with ⌘K / Ctrl+K and grouped results for projects, files, notes, meetings, and minutes
- Queue follow-up messages while Chat is generating, center the composer for new chats, and expand Output / Sources from its anchored pill
- Adapt SVG colors across answers, reports, and meeting minutes, and keep regenerated summaries visible while they stream
- Improve handling of unsupported chat and reasoning parameters with OpenAI-compatible providers

## v1.6.2

- 从独立公开源码仓库发布，全功能社区版继续统一采用 AGPL-3.0-or-later
- 更新中英文 README，补全报告批注与修订、对话附件、会议纪要导出、安装和开发说明
- 桌面下载文档改用公开发布镜像，补充安装校验、本地模型下载与数据存储说明
- Release from the independent public source repository, retaining the full-feature Community distribution under AGPL-3.0-or-later
- Refresh both READMEs with report review, chat attachments, meeting exports, installation, and development instructions
- Point desktop download instructions to the public release mirror and clarify checksums, local model downloads, and data storage

## v1.6.1

- 改善报告修订阅读：表格内直接显示文字增删，短文本改动更紧凑，修订卡片定位和选中状态更清晰
- 同一条修订的继续讨论合并展示；全文替换按段落或表格行分组，可逐处审阅或接受同一指令下的全部修改
- 整篇重写或切换报告语言时生成独立文件，保留原报告；批注答复跟随用户批注的语言
- 会议纪要更精炼，支持表格和 SVG 图示，并统一提供 Word、PDF、Markdown 下载与译文导出
- macOS 桌面版内置 PDF 转换组件和中文字体，无需另行安装办公软件
- 修复快捷聊天创建笔记后缺少结果卡片的问题
- Improve report redlines inside tables, compact local text changes, and clarify revision selection and navigation
- Keep follow-up discussions together and review broad replacements by paragraph or table row, with actions scoped to one instruction
- Preserve the source report when creating a full rewrite or translation, and reply in the language of the user's comment
- Refine meeting minutes with concise structure, tables and SVG diagrams, plus Word, PDF and Markdown downloads for summaries and translations
- Bundle PDF conversion and CJK fonts in the macOS app, removing the separate Office installation requirement
- Restore Note result cards in Quick Chat replies

## v1.6.0

- 新增聊天附件：主聊天、知识库快捷聊天和会议聊天均可上传文件，预览内容并用于问答
- 新增带引用的报告工作台：支持报告生成、批注讨论、逐项接受或拒绝修订、历史恢复与导出
- 增强 Collection Notes 编辑：支持原位修改、笔记链接与 SVG 图表预览
- 新增局域网设备配对、远程连接模式、多设备状态同步及跨知识盒 MCP 检索
- 新增知识库归档，改善检索证据保留、来源预览、文档解析与聊天恢复
- 统一发布全功能社区版，包含自定义角色、权限管理和访问控制；保留 `ee/` 模块结构，统一采用 AGPL 许可，并兼容已有权限数据
- 改善会议实时转写与 macOS 录音稳定性，支持录音权限拒绝后的恢复，并防止删除正在录制的会议
- Add conversation attachments across Chat, Collection Quick Chat, and meeting chats, with file previews and document-backed answers
- Add a cited report workspace with report generation, anchored discussions, per-change review decisions, history restoration, and exports
- Improve Collection Notes with in-place edits, note links, and SVG diagram previews
- Add LAN device pairing, remote connection mode, multi-device state sync, and cross-box MCP search
- Add collection archiving and improve retrieval evidence preservation, source previews, document parsing, and restored chat sessions
- Publish a full-feature Community distribution with custom roles, permission management, and access controls; retain the `ee/` module boundary under AGPL and preserve existing permission data
- Improve live transcription and macOS recording resilience, recover after recording permission denial, and protect actively recording meetings from deletion

## v1.5.4

- 修复 macOS 26.6.2 WebKit 下「会前准备」把手渲染异常（文字横排溢出窗口边缘）
- 新增 Windows 一键部署引导：`install.ps1` 自动装 WSL2 + Docker Desktop 并拉起 compose
- Fix meeting prepare handle rendering broken on macOS 26.6.2 WebKit (text laid out horizontally, clipped past the window edge)
- New Windows one-line bootstrap: `install.ps1` sets up WSL2 + Docker Desktop and starts compose automatically

## v1.5.3

- 修复「立即更新」被 Tauri ACL 拦截导致应用内更新失败的问题（需手动更新到本版本一次，之后的版本即可全自动应用内更新）
- Fix in-app "Update now" being blocked by Tauri's ACL ("Command not allowed") — update manually to this version once; all later versions then auto-update in-app

## v1.5.2

- 更新弹窗显示每个版本的更新内容
- 更新状态文案优化：已是最新版本不再误报为失败，失败时显示具体原因
- Docker 构建提速：依赖层与版本号解耦，发版构建 ~12 分钟 → ~5 分钟
- Update dialog now shows per-version release notes
- Clearer update states: "already latest" no longer reported as a failure; failures show the underlying reason
- Faster Docker builds: dependency layers decoupled from version bumps, ~12 min → ~5 min

## v1.5.1

- 新增应用内一键更新：下载 → 验签 → 换包 → 自动重启，全程无 Gatekeeper 弹窗
- 新增一行命令安装器：`curl -fsSL <R2>/install.sh | sh`，首次安装零弹窗
- macOS 26 液态玻璃应用图标
- In-app one-click update: download → signature check → bundle swap → auto restart, zero Gatekeeper prompts
- One-line installer: `curl -fsSL <R2>/install.sh | sh` for a quarantine-free first install
- macOS 26 Liquid Glass app icon

## v1.5.0

- 桌面版分发与更新检查迁移至 Cloudflare R2
- 更新弹窗改版：版本对比与手动下载入口
- Desktop distribution and update check moved to Cloudflare R2
- Reworked update dialog with version compare and manual download entry
