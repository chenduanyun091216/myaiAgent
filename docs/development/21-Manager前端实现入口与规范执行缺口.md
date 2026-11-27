# Manager 前端实现入口与规范执行缺口

版本：1.0　|　更新：2026-11-05　|　状态：实现与验收的操作说明

本文承接 [DESIGN.md](../../DESIGN.md) 中不属于视觉系统的部分：真实渲染入口、资源装载顺序、交付前检查清单，以及当前已知的规范执行缺口。视觉语言、token、组件规格和 Do's / Don'ts 全部以 DESIGN.md 为准，本文不重复。

## 为什么需要单独一篇

Manager 的最终外观不是单个 CSS 文件决定的，而是由模板基础样式、共享主题样式、模块样式、主题覆盖和运行时注入的 `<style>` 共同层叠得出。只读某一个模块文件，或读到一个未被主入口装载的"设计"文件，都会漏掉最终表现。这份文档记录"实际生效的是哪些层"，DESIGN.md 记录"应该长成什么样"。

## 实现入口

每次 Manager UI 任务开始前，先读 DESIGN.md，再针对目标页面查看真实模板、样式、脚本、入口装载顺序与相关共享组件；不需要加载与本次无关的全部页面源码。

| 职责 | 入口 |
| --- | --- |
| 页面装配、加载顺序与资源版本 | [index.html](../../templates/manager/index.html) |
| 基础样式、字体与主题运行逻辑 | [styles.html](../../templates/manager/styles.html)、[appearance.js](../../static/manager/appearance.js) |
| 共用外观 / 标题 | [manager-enterprise.css](../../static/manager/shared/manager-enterprise.css)、[manager-workspace-heading.css](../../static/manager/shared/manager-workspace-heading.css) |
| 单选与主题菜单 | [themed-select.css](../../static/manager/shared/themed-select.css)、[themed-select.js](../../static/manager/shared/themed-select.js) |
| 动效 / 焦点 / 滚动 | [manager-motion.css](../../static/manager/shared/manager-motion.css)、[manager-motion.js](../../static/manager/shared/manager-motion.js)、[manager-focus.css](../../static/manager/shared/manager-focus.css)、[manager-scrollbars.css](../../static/manager/shared/manager-scrollbars.css) |

这些文件不是相互独立的唯一来源。`index.html` 会串联基础样式、共享 CSS、页面 CSS 和主题覆盖；`appearance.js`、`workbench.js` 等运行时脚本还会注入 `<style>`。以主入口实际装载/包含的资源和最终层叠为准。

### 层叠顺序（由下至上）

1. `templates/manager/styles.html` 内联的基础样式与 `:root` 变量（`--bg`、`--panel`、`--line`、`--text`、`--muted`、`--brand`、`--danger` 等）。
2. 共享层：`manager-cache.css`、`manager-scrollbars.css`、`manager-enterprise.css`、`manager-workspace-heading.css`、`manager-syntax.css`、`themed-select.css`、`manager-x-icons.css`。
3. 模块层：各视图自己的 CSS（dashboard、knowledge-base、agent-studio、workflow、database-workbench 等）。
4. 主题覆盖层：`manager-motion.css`、`manager-midnight-controls.css`、`manager-focus.css`、`manager-aurora-theme.css`。
5. 运行时注入层：`appearance.js` 等在 head 末尾追加的 `<style>`，其中 `#shell:not([data-theme="midnight"])` 系列定义了 `--surface-glass`、`--surface-soft`、`--surface-control` 与 `--manager-dropdown-accent` 的 body 级回退。

`manager-design.css` 与 `manager-ui.css` 已归档至 docs/audits/assets/legacy-manager/，供历史验收参考。

### 主题 token 的真实来源

- 主题强调与浮层配色：`themed-select.css` 顶部按 `[data-theme]` 定义的 `--manager-dropdown-*` 七键（`surface`、`text`、`border`、`hover`、`selected`、`accent`、`muted`、`danger`），以及 `:is(html, body):has(#shell[data-theme=...])` 的 body 级回退，用于 body 挂载浮层。
- 基础语义色：`styles.html` 的 `:root`，以及 `manager-enterprise.css` 中 `#shell[data-theme="enterprise"]` 与 `manager-aurora-theme.css` 的 `#shell[data-theme="aurora"]` 覆盖块。
- 主题切换逻辑：`appearance.js` 的 `applyManagerTheme`，允许值为 `ocean`、`white`、`aurora`、`midnight`。新增主题必须同步这四个位置，不能只改其中一处。

## 交付前检查

1. **视觉**：同类组件规格一致，文字可读，按钮内容相对外框双轴居中；用实际 bounds 和计算样式确认尺寸、对齐及遮挡。
2. **交互**：覆盖默认、hover、键盘、选中、只读、disabled、loading、成功、失败、空数据和长文本；取消、关闭、重复操作行为正确。
3. **适配**：核对四主题、桌面、窄屏、低高度、内部滚动与浮层边缘定位；动画检查快速反向和 reduced-motion。
4. **证据**：运行受影响的定向检查与 `git diff --check`；源码、测试、真实浏览器、生产验证分别报告，未测不宣称通过。

浏览器认证、系统锁屏、策略或本地地址限制阻止访问时，记录"浏览器验收受阻"。Node、模板解析、HTTP 200 或源码检查均不能替代真实页面交互。

## 当前发现的规范执行缺口

- Manager 样式由模板基础 CSS、共享样式、模块样式、主题覆盖和运行时注入共同决定；只读单个模块文件或另一个未加载的"设计"文件，容易遗漏最终表现。
- 旧版 DESIGN.md 曾要求"独立页面采用本规范需要明确任务授权"，这与新 UI 默认遵循统一规范相冲突；该授权门槛已移除。
- 根目录 `AGENTS.md` 规定了 Manager 页面验收，但没有明确要求每次 UI 任务实施前必须检查 DESIGN.md、交付时按 DESIGN.md 逐项核对。仅更新 DESIGN.md 不会自动建立流程门禁。
- DESIGN.md 定义新 UI 的约束，不证明现有页面已逐页满足；页面差异需要结合具体任务、真实渲染和最终计算样式逐步修正。

### 已收敛的历史缺口

- **键盘焦点**：`manager-focus.css` 此前会清除大量控件的 `outline` 和 `box-shadow`，与可见焦点要求冲突。当前实现已改为"指针焦点安静、键盘焦点保留 2px 主题色 ring"，并为侧栏深底与 `midnight` 主题改用 `#7fd8c9`；对应回归为 `test/manager/manager_focus_test.js`，真实页面计算样式证据见[焦点环与确认弹窗键盘走查](../audits/20261105-focus-confirm-walkthrough/README.md)。
- **动作层级**：模板卡片中实心的"保存"与实心的红色"删除"曾以同等重量并排；现已收敛为一个实心主操作 + 一个安静设置触发器 + 一个幽灵危险动作，见 `manager-enterprise.css` 末尾的 template-card 规则与 `#modalOk.danger` 实心危险确认。
