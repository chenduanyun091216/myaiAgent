---
name: MyAIAgent Manager
description: 内网一体化 AI 工作台的紧凑中文业务界面
colors:
  brand: "#0b7273"
  brand-deep: "#07544f"
  brand-aurora: "#3b78c6"
  brand-midnight: "#8fb1ff"
  ink: "#172033"
  ink-soft: "#5e6a7c"
  page: "#f4f7fb"
  surface: "#ffffff"
  line: "#e5eaf1"
  rail: "#111b34"
  midnight-surface: "#162238"
  success: "#16a34a"
  danger: "#dc2626"
  danger-fill: "#c2475c"
  stop: "#f6c344"
  action-ink: "#176f66"
  action-line: "#bfe5dc"
  action-fill: "#f1fcf8"
  action-secondary-ink: "#35628a"
  action-secondary-line: "#c9dcef"
  focus-ring: "#7fd8c9"
typography:
  title:
    fontFamily: '"PingFang SC Web", -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif'
    fontSize: "20px"
    fontWeight: 600
    lineHeight: "28px"
  section-title:
    fontSize: "16px"
    fontWeight: 600
    lineHeight: "22px"
  card-title:
    fontSize: "14px"
    fontWeight: 600
    lineHeight: "20px"
  body:
    fontFamily: '"PingFang SC Web", -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif'
    fontSize: "13px"
    fontWeight: 400
    lineHeight: "1.5"
  compact:
    fontSize: "12px"
    fontWeight: 400
    lineHeight: "1.45"
  caption:
    fontSize: "11px"
    fontWeight: 400
    lineHeight: "1.45"
  eyebrow:
    fontSize: "10px"
    fontWeight: 700
    lineHeight: "1.2"
    letterSpacing: "1.6px"
  metric:
    fontFamily: '"Barlow Condensed", "DINpro-Bold", "DIN Alternate", "Arial Narrow", sans-serif'
    fontWeight: 700
    fontFeature: '"tnum"'
rounded:
  option: "7px"
  control: "10px"
  menu: "12px"
  panel: "18px"
  composer: "22px"
  floating-shell: "24px"
  pill: "999px"
spacing:
  3xs: "4px"
  2xs: "6px"
  xs: "8px"
  sm: "12px"
  md: "16px"
  lg: "24px"
  xl: "32px"
components:
  button-action:
    backgroundColor: "{colors.action-fill}"
    textColor: "{colors.action-ink}"
    rounded: "{rounded.control}"
    padding: "7px 11px"
    height: "32px"
  button-action-hover:
    backgroundColor: "#e5f8f1"
    textColor: "#0d655d"
    rounded: "{rounded.control}"
    padding: "7px 11px"
    height: "32px"
  button-action-secondary:
    backgroundColor: "#f7fbff"
    textColor: "{colors.action-secondary-ink}"
    rounded: "{rounded.control}"
    padding: "7px 11px"
    height: "32px"
  button-danger-solid:
    backgroundColor: "{colors.danger-fill}"
    textColor: "{colors.surface}"
    rounded: "{rounded.control}"
    padding: "7px 11px"
    height: "32px"
  input-text:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "10px"
    height: "36px"
  select-trigger:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "10px"
    height: "36px"
  icon-button:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.control}"
    width: "32px"
    height: "32px"
  panel-card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.panel}"
    padding: "20px"
  nav-item:
    backgroundColor: "transparent"
    textColor: "#aebbd4"
    rounded: "{rounded.control}"
    padding: "11px 12px"
  popover-menu:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.menu}"
    padding: "4px"
---

# Design System: MyAIAgent Manager

`DESIGN.md` v2.0 · 更新 2026-11-05 · 涵盖 Manager 外壳、导航、主题与全部管理台页面。

本文是 MyAIAgent Manager 的视觉语言与组件基线，按 DESIGN.md 规范格式组织：YAML frontmatter 是机器可读的 **token 事实源**，正文解释每个 token 用在哪里、为什么这样用。两者冲突时以 frontmatter 为准。它不是 CSS 源码清单，也不要求所有页面长成同一个模板。

**必须**表示新页面、新组件和本次触及的 UI 应满足；**应**表示默认做法，只有页面职责或技术约束不适用时才偏离；**可以**表示按内容选择；**不得**表示禁止行为。偏离必须在对应改动说明中写明具体原因与替代方案。

实现入口、资源装载顺序、交付前检查清单和已知规范执行缺口不在本文范围内，见 [Manager 前端实现入口与规范执行缺口](docs/development/21-Manager前端实现入口与规范执行缺口.md)。产品语境见 [PRODUCT.md](PRODUCT.md)，运行、接口与测试流程见 [AGENTS.md](AGENTS.md)。

本文覆盖 Manager 外壳与导航、主题和布局设置、Manager 内部页面、工作区、公共组件、弹窗、抽屉、菜单、提示、加载与空态，也覆盖由 Manager 页面发起或嵌入的聊天、工作流、知识库、Agent Studio、数据库工作台、文件/向量和日志页面。登录页有独立的认证布局，但品牌、字体、主题色可读性、键盘操作和状态表达仍遵守本文。Swagger 等独立文档或第三方控件的内部页面由其自身负责；Manager 提供的入口、导航、容器和外围交互仍在范围内。本文不规定 API、权限、业务规则、数据结构、路由或后端校验；独立公开聊天和 SQL Search Agent 的完整视觉不由 Manager 规范定义，也不得反向定义 Manager 公共组件。

## Overview

**Creative North Star: "青绿调度台 The Teal Dispatch Desk"**

MyAIAgent Manager 是内网的调度台：一排排可扫描的读数、始终在位的操作按钮、从不闪烁的边界。青绿不是装饰色，而是"信号正常"的颜色——它标记当前选中、当前连接、当前可以按下去的那一下。界面因此密集但不喧闹：信息量按业务需要铺满，装饰性元素几乎为零，颜色只承担语义。

密度来自克制的规格而不是更小的字。13px 正文、12px 表格、11px 说明、10px 眉题构成一条可见的刻度；同一层级永远同一个字号，用户读三屏之后不需要重新校准眼睛。表面几乎不发光：平面为主，1px 细线定界，青调 2%–3% 的低透明表面区分层次，阴影只在状态变化和浮层出现时短暂现身。

表达的空间留在细节里：按钮内图标与文字作为一个整体双轴居中、悬浮层永远不越出视口、焦点环与选中态明确区分、深色主题里连禁用态和代码高亮都跟着改。这些细节不写在页面上，但用户每次操作都会感觉到。

**Key Characteristics:**
- 紧凑、可扫描：中文业务工作台密度，同层级同字号、同规格，不为单页破例。
- 平面优先：表面靠 1px 细线与低透明青调分层，阴影是状态信号而非结构。
- 主题即语义：四套主题改的是颜色映射，不改控件语义、尺寸与交互。
- 状态永不只靠颜色：加载、空、错误、禁用、选中、无权限都有文字出口。
- 键盘是一等公民：1px 主题色焦点环与选中、校验、连接状态可区分，且永远画在控件内部。

## Colors

一套青绿主调加一条中性灰阶，语义色只在它在场时才出现。主题切换改变强调值与表面色，不改变角色分工。

### Primary

- **青绿 (brand)** (`#0b7273`)：默认 `ocean` 主题的强调色，也是 `white` 主题的强调色。用于当前选中、主操作、链接、进度与活动指示。它是全站唯一的主调，不要再引入第二个并列的强调色相。
- **深青 (brand-deep)** (`#07544f`)：青绿的按压与深底变体，用于青绿表面上的文字、图标和需要更高对比的强调。
- **极光蓝 (brand-aurora)** (`#3b78c6`)：仅 `aurora` 主题的强调值；`midnight` 主题分别使用亮青 (brand-midnight) `#8fb1ff`，因为深底上需要更高明度。

主题强调值的唯一来源是共享主题层，不是页面选择器：`--manager-dropdown-accent`（`ocean`/`white` 为 `#0b7273`、`aurora` 为 `#3b78c6`、`midnight` 为 `#8fb1ff`），以及 `--brand` 在 `manager-enterprise.css` 与 `manager-aurora-theme.css` 中的主题覆盖。这两层的具体声明见[实现入口文档](docs/development/21-Manager前端实现入口与规范执行缺口.md)。

- **主题强调色必须来源化**：列表项、角色卡片、菜单权限选项、复选框及其他控件的默认、悬停、选中、键盘焦点状态，其强调边框、底色、图标和勾选颜色必须取自当前主题变量（`--manager-dropdown-accent`、`--brand`），不得硬编码蓝色或使用未定义变量回退到固定颜色。

### Neutral

- **墨黑 (ink)** (`#172033`)：正文与标题。任何需要被读一遍以上的文字都不得比它更浅。
- **次级墨 (ink-soft)** (`#5e6a7c`)：说明、时间戳、占位、辅助标签。不承载唯一的关键操作说明。
- **页面底 (page)** (`#f4f7fb`)：内容区背景，与白色表面形成最低限度的分层。
- **表面 (surface)** (`#ffffff`)：卡片、面板、弹窗、输入框的底。
- **细线 (line)** (`#e5eaf1`)：控件、表格和区域边界，通常 1px。
- **侧栏深底 (rail)** (`#111b34`)：`rail` 布局的导航底色，四套主题下都保持深色；其上的键盘焦点环用 (focus-ring) `#7fd8c9`，因为默认青绿在深底上对比不足。
- **午夜表面 (midnight-surface)** (`#162238`)：`midnight` 主题的浮层与面板底，与 `midnight` 的页面底拉开一层。

### Semantic

- **成功 (success)** (`#16a34a`) 与 **失败 (danger)** (`#dc2626`)：必须配合结果文字成对出现，不能只显示彩色圆点。
- **危险实心 (danger-fill)** (`#c2475c`)：危险确认按钮的实心渐变起点，配白字。
- **停止 (stop)** (`#f6c344`)：停止生成的黄色圆形与深色停止符号，与删除的红色明确区分。

### 操作按钮语义

操作按钮统一使用浅表面 + 色相文字 + 同色相细边，渐变方向 135deg。frontmatter 的 `button-action*` 组件持有最终色值；下表只说明何时选哪一个，深色主题使用已有深色覆盖，不能直接套用浅色底。

| 变体 | 何时使用 | 关键 token |
| --- | --- | --- |
| 普通 | 该操作组里的主动作，一组只有一个 | `action-ink` / `action-line` / `action-fill` |
| 次级 | 与主动作并列但非首选（取消、更多、重置） | `action-secondary-ink` / `action-secondary-line` |
| 危险 | 删除、解绑、清空等不可逆动作 | `danger-fill`（实心配白字）或 `#b34c60` 系细边文字 |

hover 在同色系内适度加深文字、边框和表面，轻微增强阴影，不改变控件尺寸。常规选中状态跟随主题强调色，不新增模块专属高亮色。选中状态使用低饱和度的主题浅底和柔和的 1px 边框，不叠加醒目的外圈或多层描边；键盘 `:focus-visible` 保留清晰可辨的主题色焦点提示。错误、危险等独立语义色保留原有含义。验收须实际切换青绿、亮色白、极光蓝和午夜黑，检查最终计算颜色与选中效果。

下拉、搜索提示与多选面板复用 `--manager-dropdown-*` 七个键：`surface`、`text`、`border`、`hover`、`selected`、`accent`、`muted`。body 挂载浮层也必须同步主题，浮层不能只改页面背景。午夜黑同时适配控件、菜单、表格、代码与禁用态。

### Named Rules

**The One Voice Rule.** 每个视图只有一个强调色相在表达"当前"。同时出现两个以上并列的彩色强调（例如蓝色按钮 + 青绿选中 + 橙色徽标）即视为违反，必须收敛到一个。

**The Semantic-Only Colour Rule.** 颜色只用来编码含义：品牌、选中、成功、失败、停止、禁用。装饰性渐变、彩色阴影和"为了活泼"的色块不进入 Manager 页面。

## Typography

**Display Font:** `"PingFang SC Web", -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif`（600–900 为本地 woff2，`font-display: swap`）
**Body Font:** 同一中文栈，400
**Label/Mono Font:** `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`；指标数字用 `Barlow Condensed` 700

**Character:** 一套中文字体撑起全部界面，靠字重和字号而不是字体家族来分层；等宽字体只出现在代码、SQL 和需要逐字符对齐的地方。中文与英文、数字混排时不加空格，英文词组内部和数字与英文单位之间保留必要空格——"纯Chat""API文档""最多10个文件"，以及 "128 tokens"。

### Hierarchy

- **Display**（`Barlow Condensed` 700，`font-feature-settings: "tnum"`）：仅用于仪表盘指标数值与需要纵向比较的数字列。等宽数字让数值变化时不跳动；不做标题。
- **Headline**（600，20px/28px）：页面主标题。每页有且只有一个。
- **Title**（600，16px/22px）：区域标题；卡片标题用 14px/20px。不随模块变化。
- **Body**（400，13px/1.5）：正文、导航、普通控件；操作强调可用 500–600。
- **Compact**（400，12px/1.35–1.65）：表格、紧凑控件、选择项、代码。代码叠层必须采用完全相同的行高。
- **Caption**（400，11px/1.45）：辅助说明、徽标。不承载唯一的关键操作说明。
- **Eyebrow**（700–800，10px/1.2，字距约 1.6px）：可选英文眉题，仅限短文本。

同层级使用相同字号与字重。正文和操作标签不为迁就布局降到 10px；长文字优先换行、扩展或提供完整值提示。

### Named Rules

**The Baseline Rule.** 代码编辑器的输入层、高亮层、行号层必须共享同一组 `font-family`、`font-size`、`line-height`、`padding` 和换行策略。禁止用位移掩盖光标错位。

**The No-Shrink Rule.** 空间不足时先重排、换行、内部滚动或省略并提供完整值，最后才考虑降字号；一旦降到 10px 以下就不算"紧凑"，算损坏。

## Layout

页面 = 统一标题区（标题 + 上下文 + 主操作）+ 内容区。桌面左右分区优先 `minmax(0, 1fr)`，可滚动的 flex/grid 子项设置 `min-width: 0`、`min-height: 0`，按钮和输入区不被内容挤出视口。间距取 4 / 6 / 8 / 12 / 16 / 24 / 32px，图文间距 6px；同组控件统一间距，不按每个元素单独微调。

卡片是内容组织工具，不是默认容器：分组优先用标题和留白，必要时再画分割线。

### 页面类型与信息架构

项目中的页面承担不同任务，应从下表选择结构，不得把所有页面强制做成同一种卡片仪表盘。

| 页面类型 | 现有页面示例 | 信息与布局约束 |
| --- | --- | --- |
| 概览 / 仪表盘 | Manager 首页 | 先关键指标与趋势，再分布、近期信息与快捷入口；图表需有时间范围、单位与图例 |
| 搜索 / 内容发现 | 知识库 | 搜索和筛选优先；结果、热榜、排名、贡献流程分区；分别处理加载、空、错误和更多结果 |
| 列表 / 配置管理 | 用户角色、应用配置、调度器 | 标题和全局操作明确；筛选、列表、行操作和分页层级稳定；危险操作与普通操作区分 |
| 多栏配置工作区 | Agent Studio | 对象列表、配置编辑、试运行各有职责；当前对象、未保存状态、运行状态和错误可辨认 |
| 对话工作区 | Manager Chat、WiChat | 会话导航、消息、输入区分层；消息独立滚动；附件和发送/停止状态不被消息内容挤出 |
| 流程画布 | 工作流编辑器 | 工具栏、节点面板、画布、检查器和运行状态边界明确；缩放、平移、节点和连线状态可识别 |
| 数据编辑工作区 | Database Workbench、SQL2API | 对象导航、编辑器、结果和检查器各自负责；可调分栏；代码层对齐，结果区内部滚动 |
| 文件与资源管理 | 文件管理、向量文件页 | 路径/集合上下文、筛选、资源列表与预览分组；长名称不得遮住操作 |
| 日志与运行记录 | Runtime Logs、运行历史 | 筛选、刷新/暂停状态、时间和严重度可扫读；长日志独立滚动并可复制完整内容 |

这些页面可以有不同栏数、密度和滚动模型；公共按钮、输入、主题、焦点、反馈和危险操作语义仍保持一致。专业工作台不能成为另造公共组件外观的理由。

### 外壳与骨架

- 侧栏 `rail` 与顶栏 `topbar` 两种导航布局共用同一组导航项、图标与权限语义；切换布局不改变信息架构。
- 特殊全屏编辑器可采用自己的标题栏，但不得丢失页面名称、当前对象和主要操作的层级。
- 同层级区域对齐到一致边距；工具栏按频率排序，主操作突出，低频和危险操作不与主操作混淆。
- 标准与紧凑密度是两档全局设定，不是页面级微调开关；同一页面内不混用两档尺寸。

### 尺寸与对齐

| 对象 | 标准规格 | 紧凑规格 / 补充 |
| --- | --- | --- |
| 输入、单选与多选触发器 | 高 36px，圆角 10px，左右 padding 10px | 高 32px、字号 12px；同排按钮同步高度 |
| 操作按钮 | 最小高 32px，padding 7px 11px，圆角 10px | 高 28px、padding 0 8px、字号 12px |
| 图标按钮 | 32 × 32px，padding 0 | 28 × 28px；关闭等辅助入口可为 24 × 24px |
| 操作图标 | 15 × 15px，固定图标槽 | 紧凑 12 × 12px，图标槽同步缩小 |
| 面板 / 卡片 | 圆角 18px，padding 16–24px | 同一密度选定同一个值，不随内容临时改变 |
| 菜单 / 日历 / 提示浮层 | 圆角 12px，1px 边框，轻阴影 | 选项圆角 7–8px；徽标胶囊、头像圆形 |

上述两档是统一目标；现有 26px、34px 等局部尺寸不继续扩散。专业编辑器、画布或特殊交互有必要差异时保留职责，其普通按钮和表单仍遵守共用规则。

- 尺寸按包含边框的外框计算，固定尺寸使用 `box-sizing: border-box`；图标按钮清除默认 padding。
- 按钮内"图标 + 间距 + 文字"作为整体双轴居中，图标宽高与 `flex-basis` 一致，标签不换行，内容不被压出边框。
- 图标按钮以外边框中心为准，不只对齐文字基线；检查 SVG viewBox 空白和伪元素。实测中心差通常不超过 1 CSS px。
- 表单标签共享行高与起点；同排控件外框顶底对齐，标题同行附件垂直居中，工具栏与内容左右边界对齐。
- 优先使用 flex / grid 对齐；不把一次性 translate 或负 margin 作为通用居中方案。

### 滚动

列表、日志、消息、代码和表格在所属容器滚动，不与应用外壳争抢滚动。滚动条必须覆盖式呈现：不占内容布局宽度、不预留稳定滚动槽、不用宽度补偿制造额外边距；垂直滚动条贴近所属滚动容器的右内沿。共享滚动条统一为细尺寸（WebKit 6px，其他引擎用其最细可读尺寸），轨道透明，滑块悬停时以当前主题强调色 50% 显示；显示与隐藏不得造成内容跳动。所有 Manager 页面、抽屉、弹窗、body 挂载浮层和工作区复用共享滚动条规则，模块样式不得重新引入占位滚动槽或更宽的滚动条；覆盖式滚动条须保留容器原有滚轮、触控和键盘滚动能力。

### 断点与适配

复用当前 1000px、760px 附近的断点；新增断点必须有明确的布局原因。窄屏和低高度窗口优先调整列数、工具栏换行和面板位置，不靠缩小字号或压缩按钮硬塞。长名称可省略但完整值可查看或复制。

### 动效

| 动效 | 节奏 | 要求 |
| --- | --- | --- |
| hover、颜色、开关 | 约 .12–.18s | 局部变化，不延迟操作 |
| 系统设置、退出登录点击 | .26s | 以按钮中心等比缩到 96%，轻微回弹到 102%，最后恢复到 100% |
| 网页下拉展开 | .3s | 轻微淡入、上移 -4px 和纵向 .96 缩放恢复 |
| 对话框 / 抽屉 | 约 .3–.4s | 小幅移动或缩放，内容随容器运动 |
| 菜单 / 页签切换 | .75s | 新内容首帧为菜单页面 99%、页签内容区 99.5%，随后平缓放大到 100%，选中状态与内容立即切换 |
| 侧栏折叠 / 展开 | 约 .46s | 宽度、图标、标签和底部内容协同变化 |

展开曲线优先 `cubic-bezier(.22, 1, .36, 1)`，侧栏使用 `cubic-bezier(.4, 0, .2, 1)`。快速反向操作从当前状态连续处理，旧动画回调不覆盖新状态。菜单和页签的内容过渡始终播放。其余遵循 `prefers-reduced-motion` 的动效：禁用动画后保留最终布局与关闭清理，不因动画缺失而丢失状态。

**The Continuous-Reverse Rule.** 反向操作不重启动画，而是从当前插值状态继续。任何"先归零再播放"的实现都算缺陷。

## Elevation & Depth

平面优先。表面之间的层次由三件事承担：1px 细线边界、青调 2%–3% 的低透明表面（`--surface-glass`、`--surface-soft`、`--surface-control`），以及极轻的扩散阴影。阴影是状态信号——浮层出现、卡片 hover、按钮按下的那一刻——不是所有卡片的默认外观。

`midnight` 主题例外地不加扩散阴影而加深底色：深底上的浅灰阴影既看不见也弄脏表面。

### Shadow Vocabulary

- **面板微影** (`0 8px 28px #23395d08`)：内容面板与卡片的静止态，几乎不可见，只用来把白面从浅底上抬起一点点。
- **操作轻影** (`0 4px 10px rgba(36, 137, 119, .10)`)：操作按钮的静止态。
- **操作悬停影** (`0 7px 14px rgba(36, 137, 119, .15)`)：操作按钮 hover，与同色系加深配合，不改变尺寸。
- **浮层影** (`0 14px 34px rgba(19, 54, 57, .18), 0 2px 6px rgba(19, 54, 57, .08)`)：下拉、搜索提示、多选面板等 body 挂载浮层。
- **对话框影** (`0 24px 70px #05091499`)：`midnight` 主题的模态卡片，替代浅色主题的细边+微影。
- **危险确认影** (`0 7px 14px #b63b5229`)：实心危险按钮，与红色渐变同色系。

### Named Rules

**The Flat-By-Default Rule.** 表面静止时是平的。阴影只在三种时刻出现：hover、浮层、按下。给所有卡片默认加阴影视为装饰，不是层次。

**The No-Dark-Halo Rule.** `midnight` 主题用更深底色与更亮 1px 边界分层，不叠加浅色系阴影。跨主题复制的阴影值在深色下必然变脏。

## Shapes

控制件统一 10px 圆角——按钮、输入、下拉触发器、图标按钮用同一个值，用户不需要辨认"这个圆角属于哪类控件"。菜单与浮层 12px，面板与卡片 18px，聊天输入容器 22px，徽标、胶囊、头像、滑块一律全圆（999px）。选项与紧凑行内元素用 7–8px。

**G2 连续圆角。** 自有网页的卡片使用同一套 G2 轮廓，包括登录卡片、管理台内容卡片以及独立对话与 SQL 查询页的卡片。直边的曲率为零，接入圆角时保持为零，随后连续增加。相邻曲线段在接点处保持相同的切线方向和曲率。每个角沿用原尺寸作为过渡范围，原直角保持为直角。3D 立体 UI 的左侧菜单卡片和右侧底座共用 `floating-shell` 的 24px。普通按钮、输入框、头像、胶囊和徽标沿用各自的形状。浏览器不支持自定义边框曲线时沿用现有圆角。

管理台普通工作区面板、列表与内容卡片使用原生 1px 圆角边框，颜色取当前主题的边框变量。外框不叠加贴边阴影或内描边。工作台及知识库、文件管理、定时调度的指标卡片继续使用各自的卡片规格。选中、焦点、未保存和错误仍使用各自的状态样式。

边框是 1px，没有 2px 以上的装饰性描边；选中与焦点靠颜色和 outline 表达，不靠加粗边框。裁剪只在确实需要时使用（圆角表格、代码块、图片预览），裁剪不得切掉焦点环。

**The One Radius Rule.** 同一层级的控件共享一个圆角值。页面里出现"这个按钮 8px、那个按钮 10px"是规格漂移，不是设计选择。

## Components

### 按钮与状态

- **Shape:** 10px 圆角，最小高 32px，padding 7px 11px，图标 + 6px 间距 + 文字，整体双轴居中。
- **Primary（普通变体）:** 浅青底 + 深青字 + 浅青细边，135deg 渐变，静止态带操作轻影。
- **Hover / Focus:** hover 在同色系内加深文字、边框与表面并增强阴影，不改尺寸；键盘焦点是 1px 细 outline（主题色与白 58% 混合），按钮 offset 2px，表单控件 offset -1px 画在控件内侧。
- **点击反馈。** 系统设置和退出登录在鼠标、触屏与键盘激活时使用动效表中的回弹。缩放只作用于视觉层，按钮保持原有布局占位，操作与动效同时开始。开启系统「减少动态效果」时跳过缩放，保留操作反馈。
- **Danger:** 不可逆动作使用实心红色渐变配白字；卡片内的次要危险动作使用细边文字变体。两者不得在同一动作组内并列。
- **Disabled / Loading:** disabled 同时禁用行为并显示区别，不只是降低透明度；loading 保留占位并防重复提交。

普通、次级、危险变体按操作语义选择，同一动作保持名称和图标一致。图标只换外观时保留文字与行为。默认、hover、active、focus、disabled、loading、成功和失败状态须完整考虑。复制、保存等短反馈就近显示或使用 toast，不挤动主布局；已有自动保存交互使用状态文字，不额外增加保存按钮。

**The One Filled Action Rule.** 一个动作组里只有一个实心主动作。保存与删除不得以同等视觉重量并排；次要动作退为文字或幽灵，危险动作要么独占确认框，要么退为细边文字。

#### 侧栏底部与智能对话

| 控件 | 当前规则 |
| --- | --- |
| 系统设置、退出登录 | 桌面侧栏展开时，两按钮并排居中，每个宽度最多 104px、高 30px，图标和文字双轴居中。四套主题内两者共用悬停文字、图标、底色和边框。亮色白使用淡青绿悬停底，其余主题使用半透明浅底。 |
| 新建对话、批量操作 | 智能对话的两个按钮共用底色、字体、圆角和 1px 淡边框，悬停沿用同一套主题色。出现「删除选中」时，悬停显示危险操作提示。 |
| 发送 | 鼠标悬停时仅内部箭头放大到 112%，按钮外框保持原有位置、尺寸和底色。 |
| 批量操作与输入框 | 双栏布局中，批量操作按钮和输入框外边框底边对齐，两者各距所在栏底边 10px。 |

### 输入、标签与错误

每个输入有明确标签，placeholder 只作示例。普通文字左对齐；只读、禁用、可编辑状态明确区分。多行输入允许合理换行与内部滚动；复选框、单选框、range、file 和代码编辑器不套普通输入框的固定高度。搜索框为图标预留 padding，清除按钮不得覆盖文本。

字段错误紧贴对应输入框，指出如何修正并保留原输入；整表失败再补整体反馈。长名称、路径和标识展示可省略，编辑值不可截断，完整值应可查看或复制。

### 单选、多选与菜单

普通单选复用 `themed-select`，保留原 select 的值、input / change 事件及禁用状态。多选使用复选语义与同套主题、排版；选中回显与 hover / 键盘活动项分别表达，关闭菜单不隐式清空选择。

右键和更多操作菜单复用 WiChat 消息菜单的样式。普通操作用淡主题色高亮，删除、撤回等破坏性操作用淡红色高亮并保留红字。鼠标在可用项之间移动时，背景色块滑动，文字和图标始终保持原色。键盘聚焦使用静态高亮和描边，减少动态效果时高亮直接切换。禁用项不触发滑动。单选、多选等下拉列表共用滑动高亮，并保留各自的选中样式。

鼠标在可用操作项之间移动时，高亮底色沿菜单上下滑动，约 240 ms 到位。键盘聚焦和系统减少动态效果模式直接显示高亮。

- 选项统一 12px、最小高 30px、左右 padding 8px，预留右侧选中标记；超长标签省略并提供完整信息。
- 菜单以触发器宽度为起点，按内容扩展但不越出视口；空间不足向上展开，选项区内部滚动。
- 选项较多时提供搜索；共享单选当前阈值为 8 项。区分加载、无选项、无匹配、加载失败和禁用项。
- 保留方向键、Home / End、Enter / Space、Escape、Tab 路径、ARIA 和焦点恢复；不拦截正常键盘导航。
- 列表只展示必要的选择信息；归属、创建人等补充信息放在明确的摘要或详情位置，避免挤占选项。

### 日期、时间与范围

网页内时间、日历和范围选择器沿用普通输入的高度、字号、边框、圆角与主题；浮层共用菜单的层次和定位规则，不因模块不同另设一套外观。时间使用明确的 `HH:mm` 24 小时格式，两位数字，等宽字体；小时、分钟分区与选中态清晰。日期网格七列，起止点使用强调色与文字语义，中间区间用浅色背景，清除、取消、应用位置一致。

即时生效的单值选择在选择完成后关闭；需确认的范围选择保留草稿，应用后生效、取消不改原值。默认值、时区、精度及 Cron 属于业务契约，不因样式统一而改变。原生 date / time 面板由系统绘制，不能宣称网页 CSS 控制了其弹层颜色或动画。

### 复选框、开关与滑块

使用真实 input 并关联标签，保留 checked、disabled 与键盘语义；不使用纯装饰元素代替状态。开关沿用共享胶囊轨道和圆形滑块，同组标签、轨道中心一致；滑块移动不改变外框尺寸。滑块有名称、范围、当前值及必要单位；禁用有明确原因。展示的百分比或数值应对应真实设置，不能用装饰值伪装生效。

### 卡片、表格与编辑器

卡片按标题、说明、主体、操作组织，同组边界和操作区对齐；异类内容不强制等高。数据表面保持可读，渐变、透明度与阴影不干扰内容。

表格统一 12px，基础单元格 padding 9px 8px、垂直居中；文本左对齐、数值比较列右对齐、操作双轴居中且不换行。记录列表默认考虑序号，明确分页编号规则；宽表由自身容器横向滚动，空、加载、错误状态明确。浅色主题下表格圆角 12px、表头与行 hover 使用主题强调色 4%–7% 的低透明底。

代码保持等宽字体和缩进；输入层、高亮层、行号层的字体、行高、padding、换行与滚动偏移严格匹配。选中背景不遮掉语法色，复制保留换行与缩进，不带行号和操作文字。

### 焦点、浮层与确认

- **焦点环:** `1px solid color-mix(in srgb, var(--manager-dropdown-accent) 58%, #fff)`。按钮与链接 offset 2px；表单控件（含弹窗、WiChat、收藏抽屉、选择浮层等 body 级浮层内的控件）offset -1px，环画在控件自身边界内，不越出所在行或容器。指针焦点保持安静（不显示光环），键盘焦点必须可见。侧栏深底与 `midnight` 主题改用 (focus-ring) `#7fd8c9` 的柔和混合值，因为默认青绿在深底上约 2.1:1。
- **可区分性:** 焦点环必须与选中、展开、校验错误、连接状态在颜色或形状上可区分，不能重叠成同一个视觉。
- **浮层:** 配色与主题同步，打开不被卡片裁剪，底部可翻转，滚动 / resize 后定位正确。先检查 overflow、堆叠上下文和 top layer，不通过无限提高 z-index 修复遮挡。tooltip 不截获指针，关键说明不只依赖 hover。
- **确认:** 确认框使用统一入口和动作文案。取消必须无副作用；退出等清理状态的操作在确认前不保存草稿、不暂停轮询、不发起退出请求。抽屉 / 对话框关闭后不留透明可点击遮罩。

键盘焦点必须可见，且不能以 `blur()`、移除 tabindex 或清除 `outline` 代替修复。所有主要操作应可由键盘完成；正确使用 button、链接和表单语义，给自定义控件提供可访问名称、状态和键盘行为。动态加载、校验和提交结果应能被辅助技术感知。不得仅靠颜色、悬停、位置或动效表达重要信息。

### 导航与外壳

侧栏 `rail` 为深青黑渐变，导航项 10px 圆角、11px 12px padding、11px 图标槽；当前项以 `inset 3px 0` 主题色左标 + 700 字重表达，不改变背景色块尺寸。顶栏 `topbar` 复用同一组图标与文案，当前项以文字色与下边界表达。权限受限项明确标记禁用态与原因，不只降低透明度。

亮色白主题的左侧菜单栏采用纯白到极浅灰的渐变（`#fff` 到 `#f7f7f7`）。侧栏账号区域使用透明底，展开时在头像和用户名上方加 1px 细分隔线。头像到分隔线和到下方按钮顶边的留白相等。

Logo 与品牌字使用现有资源（`manager-logo.png`、`manager-brand-geometry.svg`、`manager-enterprise-bg.png`）；品牌强调色取自主题变量而非页面硬编码。深色主题需同步适配控件、菜单、表格与代码。

## Do's and Don'ts

### Do:

- **Do** 从主题变量取色：`--manager-dropdown-*`（七键）与 `--brand`。缺角色时补全共享映射，或在有范围的组件变量里定义。
- **Do** 在改完 UI 后实际切换青绿、亮色白、极光蓝、午夜黑四套主题，并检查标准/紧凑两档密度、侧栏/顶栏两种布局与减少动态效果偏好。
- **Do** 让每个按钮内的图标与文字作为整体双轴居中，并用真实渲染几何确认内容中心与外框中心偏差不超过 1 CSS px。
- **Do** 为加载、空结果、部分失败、超时、取消、无权限分别写出文字与可操作出口。
- **Do** 把列表、日志、消息和表格的滚动限制在自身容器内，并使用覆盖式细滚动条。
- **Do** 用等宽数字（`font-feature-settings: "tnum"`）显示会变化的指标值。
- **Do** 在同一个动作组里只保留一个实心动作。
- **Do** 让键盘焦点始终可见，并与选中、校验、连接状态可区分。

### Don't:

- **Don't** 把某个主题的固定色值写成所有主题通用值，也不要在页面里硬编码蓝色或青绿。
- **Don't** 为迁就布局把正文或操作标签降到 10px 以下；先重排、换行、滚动或省略并提供完整值。
- **Don't** 用 `blur()`、移除 tabindex 或清除 `outline` 掩盖焦点问题。
- **Don't** 给所有卡片默认加阴影，或在 `midnight` 下叠加浅色系阴影。
- **Don't** 在同一层级的控件上使用不同圆角值或不同高度。
- **Don't** 用颜色单独表达成功、失败、选中或禁用。
- **Don't** 预留占位滚动槽、加宽滚动条或用宽度补偿抵消滚动条。
- **Don't** 在不确认的情况下把 `manager-design.css`、`manager-ui.css` 当作运行中的规范——它们归档在 docs/audits/assets/legacy-manager/。

## 参考依据

页面适配、信息层级和无障碍原则参考 Apple Human Interface Guidelines；文字对比度目标参考 W3C WCAG 2.2（普通文字 4.5:1，大文字 3:1，信息图形与控件边界 3:1）。产品主题、组件基线、页面职责和实现边界均以本项目当前实际页面及代码为准。

- [Apple HIG: Layout](https://developer.apple.com/design/human-interface-guidelines/layout)
- [Apple HIG: Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility)
- [W3C WCAG 2.2: Contrast Minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)
