# Swagger 接口文档与开发规范

## 入口与加载规则

- 管理台 → 文档手册 → 接口文档。
- 管理台独立页面：同源 `/jxai/manager/docs`；对应 OpenAPI JSON：同源 `/jxai/manager/openapi.json`。原有 `/docs` 和 `/openapi.json` 继续可用。
- 文档包含业务 API 和管理 API，按 `tags` 分组；HTML 页面不列为业务接口。
- “场景接口”分组用于满足特定场景开发的专用功能，非 jxaiAgent 常规功能；包含“数字鹰眼鹰眼速查”（`search_cj`）与“劳务驻点队伍评价ocr识别”（`ocr_evaluation`）。
- 展开接口可查看用途、权限、参数位置、字段类型、必填项、请求/响应示例、状态码和响应格式。`Schema` 展示字段说明；`Try it out` 可发送真实请求。
- 页面使用 11px 正文/控件、12px 分组标题和紧凑表单；桌面文档区随窗口高度填满可用空间，内容在内部滚动，窄屏保留独立文档滚动区。背景、边框、按钮和字段颜色跟随管理台主题。
- 外层页签与数据管理使用相同的红色选中状态和滑动下划线；未选中项保持灰色。
- “常用操作”保留向量检索、准备向量数据、Redis 和缓存四类专用表单。
- “用户自定义”支持管理员手写/编辑 Markdown 接口说明，或上传 Apipost 导出的 `.md` 文件；顶部标签用于切换文档，左侧展示章节目录。文档保存在 `JXAI_FILE_STORAGE_DIR/api-documents`，管理员共享；删除前需要确认，删除后不可恢复。
- 首次打开“接口文档”页签时获取服务端生成的分类目录，以页签展示分类并按选中分类请求和渲染接口；页签采用平面样式，当前分类使用主题浅底和描边。分类页签在接口列表滚动时保持固定。分类沿用 OpenAPI tags，包含当前分类引用的模型、鉴权和加密说明。已请求的分类在当前文档页面内复用，不写入本地持久缓存。
- 切换主题直接更新 iframe 内主题样式，不重载 Swagger 或重新请求文档。点击“刷新文档”会清空分类缓存、重新获取目录与当前分类；分类失败可重试。完整 `/jxai/manager/openapi.json` 和 `/openapi.json` 仍保留原文档语义。

新接口只需注册到 FastAPI 应用，并按下面的规范声明文档。服务重启/开发重载后，刷新接口文档即可出现，不需要修改菜单或前端列表。FastAPI 在进程内缓存 OpenAPI；仅修改 Python 路由而未重新加载进程，不会刷新文档。

## 新接口规范

1. 使用 `APIRouter` 注册真实路由，在 `run.create_app()` 中 `include_router`。
2. 声明 `tags`、`summary`、`description`；说明用途、权限、副作用和异步结果。
3. JSON 输入和输出使用 Pydantic 模型；每个字段用 `Field` 声明类型、说明、约束和示例。查询/路径参数用 `Query` / `Path` 声明。
4. 使用 `Body(openapi_examples=...)` 提供完整请求示例，通过 `responses` 提供完整响应示例及实际错误状态码。
5. 真实响应状态码与 `status_code`/`responses` 一致；异步使用 202，创建使用实际的 201。上传声明 multipart，SSE 声明 `text/event-stream`，附件声明二进制及 `Content-Disposition`。
6. 示例只用虚构数据和占位凭证，不能读取真实配置密钥、Cookie 或业务数据。

示例（放在对应领域的 `views/` 文件中；示例不直接加入生产路由）：

```python
from fastapi import APIRouter, Body
from pydantic import BaseModel, Field

router = APIRouter(prefix="/jxai/apijson/example", tags=["示例模块"])


class EchoInput(BaseModel):
    content: str = Field(min_length=1, description="需要回显的文本", examples=["你好"])


class EchoOutput(BaseModel):
    success: bool = Field(description="操作是否成功", examples=[True])
    content: str = Field(description="回显的文本", examples=["你好"])


@router.post(
    "/echo",
    summary="回显文本",
    description="返回输入文本，需要有效鉴权，不写入数据库。",
    response_model=EchoOutput,
    responses={
        200: {
            "description": "回显成功",
            "content": {"application/json": {
                "example": {"success": True, "content": "你好"}
            }},
        },
    },
)
def echo(payload: EchoInput = Body(openapi_examples={
    "basic": {"summary": "文本回显", "value": {"content": "你好"}}
})):
    return EchoOutput(success=True, content=payload.content)
```

FastAPI 自动生成字段校验失败的 422 模型；项目文档安装器补充全局鉴权说明及 401 响应。新增接口自己的权限与业务错误仍应明确声明。`include_in_schema=False` 的路由不会显示。

## 现有接口兼容

现有路由大量通过 `Request` 手工解析 JSON/form，因此仅靠 FastAPI 无法推断字段。本次在 `utils/openapi_public.py`、`utils/openapi_manager.py` 和 `utils/openapi_workspaces.py` 为这些路由补充契约，由 `utils/openapi_docs.py` 合并到同一个 OpenAPI 文档。

这些契约只影响文档，保留原有运行时解析、响应和权限。后续新增接口优先使用原生类型模型，无需加入兼容契约表。修改已有手工解析接口时，应同步更新其补充契约和契约测试。

工作流发布 API 的 URL 使用 `{workflow_id}`；运行输入随工作流开始节点声明变化，先读取“已发布 API 列表”的 `input_params`，再提交对应变量。Swagger 展示通用运行协议，不能静态推断数据库中每个工作流的动态字段。

## 路由前缀与响应加密

业务/集成 API 使用 `/jxai/apijson/{模块}/...`；管理 API 使用 `/jxai/apijson/manager/{模块}/...`。管理台页面、静态资源和 Swagger 页面继续使用 `/jxai/manager/...`，其 HTML、资源文件及 OpenAPI 原始 JSON 不加密。API 的加密规则、兼容层和明确延期清单见[接口统一与响应加密验收](13-接口统一与响应加密验收.md)。

适用的 JSON 请求必须发送 Base64 密文并携带 `X-Request-Encrypted: AES`，服务端拒绝明文及缺失标记的请求。Swagger `Try it out` 保留明文 JSON 编辑、Curl 示例与可读响应，实际请求由共享 fetch 自动加密；不能把页面中的明文 Curl 示例直接当作外部调用命令，外部调用必须自行加密请求体并设置标记。Swagger 不享有服务端明文豁免。旧接口白名单、专用凭据加密、multipart 和真正无请求体的调用保留各自协议。

## 扫描评价表 OCR 测试接口

管理台登录后可调用 `POST /jxai/apijson/scene/ocr_evaluation/parse` 或 `POST /jxai/apijson/scene/ocr_evaluation/parse_plus`。`parse` 保持现有调用契约；`parse_plus` 是独立优化入口：使用 RapidAI wired-table-rec 的 UNet 有线单元格检测及 TableRecover 恢复合并关系，标题、明细和汇总区分别恢复结构，不运行旧接口的行投影切格。请求使用 `multipart/form-data`，支持超过两页的扫描版 PDF、包含多张扫描图片或可编辑评价表格的 DOCX、可编辑单元格表格或嵌入扫描图片的 XLSX/XLSM，以及多个独立图片；Word/Excel 中能确认表头的可编辑表格直接读取全部表格行，不运行 OCR，扫描解析只使用文档前两页或图片前两张。多个图片文件使用重复的 `file` 字段上传；兼容 `input_img` 字段。图片会根据评价表表头自动调整页序；只上传一页或一张图片时尽量解析现有内容，并在 `others.warnings` 提醒缺页。最大上传总大小沿用 `WORKFLOW_MAX_FILE_BYTES`（默认 20 MiB）；当前只解析这种固定版式的劳务分包单位评价表。工作流 HTTP 节点调用本系统原接口时由后端内部调用标记跳过用户鉴权和 API 加密，上传仍必须使用 `multipart/form-data`；外部管理台调用仍需登录，响应按 API 协议加密。

单张拼接扫描图由 `parse_plus` 在降采样前检查页间留白；图片文件或单页 PDF 渲染结果中存在明显分隔时，按纵向或横向拆为两页分别识别，未检测到明显分隔时按一页处理。多页 PDF 不合并或拆分原有页面；旧 `parse` 不变。

`parse_plus` 的快速选列 OCR 同时保留评分列作为证据；评分单元格仅在缺失、置信度低于 0.9（或引擎阈值中更高者）、跨格歧义或越界时补识别；评分人及备注按缺失、置信度和内容有效性判断。已有候选值时，裁剪失败或识别冲突保留页面候选并警告，不因此重跑整页。识别结果包含同一行的“单位名称”和“得分”表头时，wired 单元格网格会交给现有汇总解析逻辑读取。Wired 推理不再把输入额外缩至 2048 像素，保持接口图像上限 3000 像素；此前大图实验观察到缩小 wired 输入会改变单元格检测数量和结果行数。以上改动只属于 `parse_plus`。

`parse_plus` 部署依赖 `wired-table-rec==1.2.0`、`scikit-image==0.26.0` 及其运行依赖；本地模型为 `OCRmodels/wired-table-unet.onnx`，来源为 [RapidAI UNet 模型](https://www.modelscope.cn/models/RapidAI/RapidTable/resolve/master/unet.onnx)，SHA-256：`0ea48d3a17e35ef5c2e498a5e799566073234d39b1079ca21d9f4fafe73c6d20`。模型目录按现有部署约定挂载，不纳入 Git；缺失模型或依赖会明确失败，不自动联网下载。UNet 未检出单元格或 TableRecover 无法恢复结构时，`parse_plus` 会尝试旧 `parse` 的整页表格识别路径，并在 `others.warnings` 说明回退；旧路径也无法识别时按原错误处理。源码复用 [RapidAI/TableStructureRec](https://github.com/RapidAI/TableStructureRec)（Apache-2.0），单元格检测与合并恢复直接调用上游实现。扫描 `parse_plus` 保留页面 OCR 作为表头、长文本和回退证据；评分、评分人、备注在单元格检测后按需补识别。结构恢复前按实际单元格宽高归一坐标，并补偿检测结果中的整体残余斜变；预测边界只在识别出跨越该行且两端与横线相交的可见线条时才校准。需要补识别的评分和姓名裁剪后批量识别；仅对缺少页面文字、低置信度或与邻格共享 OCR 框的备注格补跑文字检测，并将较小裁剪合批处理。笔迹压到裁剪边缘或边界未确认时保留原结果；评分数值冲突时保留页面候选并警告，已有完整姓名或备注与格内结果不一致时保留原结果并警告。最后按 `columns` 投影返回；选列请求仍执行整页 OCR，以保留行结构、续行和回退证据。请求评分或评分人时整页结构 OCR 保留原分辨率，避免小号手写候选在降采样后丢失；考核标准遮罩只在首页逻辑网格与标准七列映射一致时启用，8/9 列逻辑网格保留完整 OCR。4 核且页 worker 为 1 时，仅当第一页遮罩成功，才将考核标准列跨度按横向比例传给续页；续页在相同横向区间遮罩，并可把 OCR 图像裁剪到 wired 单元格并集外接框；第一页不裁剪，以保留目标格按原图补识别的证据。续页裁剪不改变返回字段，只有恰好请求评分/评分人/备注时启用；请求 title、total_score 或 others 时保留完整页面或按原逻辑处理。扫描件只执行一轮整页 OCR；评分候选、列结构或页面不确定时保留可识别内容并在 warnings 提示，不再整份重跑；没有明细时返回 HTTP 422。其他字段组合保持全分辨率。快速选列路径完成目标格补识别后不再重复运行通用评分补识别；仍额外识别评分和评分人用于续行分组。请求 `add_score`、`total_score` 或 `others` 时执行对应汇总处理。旧 `parse` 的局部 OCR 和结构识别路径保持原行为。`parse_plus` 单位名称存在冲突时，名称留空并返回警告，保留已确认明细，同时跳过单位汇总表关联；旧 `parse` 继续使用原冲突处理。

可选 multipart 文本字段 `columns` 接收 JSON 字符串数组，例如 ` ["title","pf","pf_marker","pf_bz"] `。旧 `parse` 不传或传 `null` 时仍完整识别；`parse_plus` 不传或传 `null` 时默认仅识别 `pf`、`pf_marker`、`pf_bz`，需要其他字段时显式传入数组。可选值为 `title`、`pf_id`、`pf_l1`、`pf_l2`、`points`、`khbz`、`pf`、`pf_marker`、`pf_bz`、`add_score`、`total_score`、`others`。指定后 `data` 的每项只包含请求的明细字段对应的返回字段及 `pf_id`；未请求 `title` 时返回空字符串，未请求的 `add_score` 返回空数组、`total_score` 返回 `null`，未请求 `others` 时仅保留必要的 `warnings`。选中 `add_score`、`total_score` 或 `others` 时仍先按所选明细列运行局部 OCR，并读取分类/项目列中的汇总标签；根据实际识别到的加分、总分、评级、签字或日期标签定位底部区域，补识别该区域及表格外的下方汇总表。未选中的长文本明细列继续遮蔽，不按页面固定比例猜测汇总位置。汇总区域位置未确认时回退完整 OCR；区域已确认但可选汇总值为空时保留空值，不重复识别整页。总分仍保留低置信度补识别、单位匹配和评价表/汇总表冲突校验。`parse_plus` 的评分、分值或总分存在多个可读取数字时保留首个页面候选；评分越界、姓名不完整和总分冲突通过 warnings 提示复核，不因不确定而清空已有候选。完全无数值证据或不适用的计分项仍返回 null；旧 `parse` 继续采用原有严格规则。局部识别仍会读取表格顶部两行、`category`、`item_name`；识别 `pf` 时还会内部读取 `max_score` 做范围校验，但这些内部字段不会额外返回。局部识别无法确认表头或明细时会回退完整 OCR，再按 `columns` 过滤响应。文件无法解析时返回对应客户端错误；请求明细字段但未识别到任何评价明细时返回 HTTP 422 和识别警告。

局部汇总优化验收（2026-10-19）：同进程预热后，以本地生成的单页扫描表（8 项明细、每项 3 行考核标准、加分规则及总分）交替执行完整/局部识别各 3 次。完整路径为 5.147、3.258、4.977 秒，局部路径为 2.179、3.223、4.307 秒；6 次的标题、8 项明细评分/评分人/备注、总分 72 和加分规则一致。短文本表的早期对比未呈现稳定收益，标题缺失等触发完整回退时也可能更慢，因此这些数据仅说明该合成样本的结果，不作为普遍提速比例。111 项定向回归通过，覆盖汇总字段选择、合并/非合并底部、总分空值与跨表冲突；未验收真实手写文件、Docker 或生产性能。全选所有明细列并选择汇总字段时直接使用完整路径，避免额外局部识别开销。

返回 `data` 明细字段映射：`category` → `pf_l1`、`item_name` → `pf_l2`、`max_score` → `points`、`criteria` → `khbz`、`actual_score` → `pf`、`scorer` → `pf_marker`、`remark` → `pf_bz`，不再返回这些旧字段名。每项始终增加整数 `pf_id`，按返回列表索引加 1 编号。`columns` 入参使用新字段名，不接受旧明细字段名；`pf_id` 自动生成，可在 `columns` 中指定；单独选择 `pf_id` 时按识别到的明细行返回编号；顶层字段和 `add_score`、`others` 的内容保持不变。

扫描图片从网格线与交点定位表格，再做倾斜校正（约 ±15°）、透视拉正和宽度规范化。倾斜校正扩展画布，避免截掉边缘；小表格按网格证据定位，不要求占页面固定面积。轮廓存在明显突出部分时，用靠近外框的长网格边线校正角点，避免相连污渍被当成表角；证据不足时保留原轮廓，不能用内部行列分隔线裁掉表头或评分列。横线检测兼容分段短线，避免遗漏局部项目分隔行。RapidOCR 并行识别前两页，RapidTable 3.0.2 的 SLANet Plus 提供逻辑行列、合并关系和单元格边界候选；完整可见网格优先。边界缺损或模型候选不一致时，按可见网格拆分单元格继续解析，并将受影响字段置空、在 `others.warnings` 说明，不因单个边界或评分字段不确定而拒绝整份文件；无足够网格证据时不按模板比例猜测列。

字段归属通过实际表头映射确认，支持表头前有多行说明、重复表头、不同列宽和行高；OCR 多边形与单元格的重叠面积用于文字归属。跨列文字不直接按中心点塞入一列，而是补识别实际单元格；空字段只有在 OCR 发现跨单元格边界文字线索时才补识别，避免对正常空白格重复运行 OCR。跨页续行根据项目标识、分类片段与数值一致性合并，不依赖“工资项目必须在第二页第一行”等位置。共享分值和评分人单元格按实际合并关系处理。单位名称优先根据标签所在单元格提取；标签落在检测网格外时，用同一标题行的 OCR 框匹配右侧文本，不要求名称包含“公司”。汇总表也识别实际网格和表头；无法确认的可选汇总信息留空，不按文字中心点猜测。

数字采用完整数值匹配，不能从扣分说明、姓名或其他文字中取第一个数字。总分区分印刷分值与实际值，保留跨边界的高置信度数值证据；低置信度总分先直接识别已有文字框的原始像素，避免二次检测误选印章文字；再按数字文本框及实际单元格做有限次数补识别，并尝试抑制红章。此过程不修改共享 OCR 引擎的检测开关。无法消解的评分越界、跨列冲突或多个总分冲突降级为 `null` 并写入 `others.warnings`；不把不确定数字伪装成有效值。可编辑 Word/Excel 直接读取表头及单元格；扫描表格和表格文件未填写或未确认总分时保留明细并返回 `total_score: null`，不把印刷满分或明细合计替代总分。文件整体损坏、加密、格式不支持或模型不可用时返回错误；单页或单字段无法识别时尽量保留其他页面和字段。若没有任何页面形成可映射表格，返回空明细和 warning，不伪造内容。

对于已识别总分标签、但被结构解析拆成独立格的浅行，先根据原扫描行内的竖线恢复相邻格合并关系，再进行总分校验；保留可见分隔线及不确定边界，不按数值或固定列号猜测实际总分。此步骤用于避免已识别到带单位总分、却因错误拆格被判空并重复回退整页 OCR。

模块职责：`models/ocr/evaluation.py` 负责 Word/Excel 单元格读取、上传解码、图像规范化、OCR 编排和补识别；`models/ocr/table_structure.py` 负责模型与网格融合、单元格及文字归属；`models/ocr/evaluation_parser.py` 负责扫描表格的表头映射、续行合并、数值校验及 JSON 组装。接口不调用大模型、不建立文件记录或长期保存上传内容。成功响应只包含 `title`、`data`、`add_score`、`total_score`、`others`，不返回 OCR 原文或调试信息。Word 和 Excel 嵌入图片按文档顺序只取前两张，旧版 DOC/XLS 不在支持范围。

单元格补识别先使用长边上限 960 像素的检测配置，避免默认短边放大将小块变成接近整页的推理任务；识别为空、文本置信度低于原引擎阈值或返回结构无效时，回退原检测路径。局部引擎副本共享已加载的模型会话，检测参数与正文及其他请求隔离，不重复创建 ONNX 会话。正文识别、字段校验、总分冲突处理和接口返回字段沿用原流程。本地性能分析与实施验收见 [Docker 表格 OCR 优化记录](../audits/20261021-local-docker-table-ocr-performance.md)。

### 表格模型与部署

依赖新增 `rapid-table==3.0.2`，继续使用现有 RapidOCR 和 ONNX Runtime。SLANet Plus 放在宿主机 `OCRmodels/slanet-plus.onnx`，Docker 沿用 `/app/OCRmodels:ro` 模型挂载；运行时显式读取此文件，不自动联网下载模型。模型缺失或初始化失败返回 503。`OCRmodels/` 已在 Git 忽略列表中，部署时需单独复制模型并重建依赖镜像。

- 官方项目：[RapidAI/RapidTable](https://github.com/RapidAI/RapidTable)，Apache-2.0。
- 官方模型地址：`https://www.modelscope.cn/models/RapidAI/RapidTable/resolve/v2.0.0/slanet-plus.onnx`。
- 文件大小：7,758,305 字节；SHA-256：`d57a942af6a2f57d6a4a0372573c696a2379bf5857c45e2ac69993f3b334514b`。
- 结构推理采用 `use_ocr=False`，复用当前识别结果进行单元格匹配，避免 RapidTable 再初始化并执行 OCR。
- 前两页线程数沿用 `OCR_MAX_CONCURRENCY`，所有 OCR/结构推理共用进程内限流；结构模型算子默认 2 线程，显式设置 `OCR_INTRA_OP_NUM_THREADS>0` 时使用该值。4 核服务器应实测并发 1/2 与算子线程 1/2 的组合，不能把本机耗时作为生产保证。多 Gunicorn worker 各有模型实例和限流，需按总 CPU/内存配置。

适用范围是这种可确认单元格边界的七列评价表；分页位置和行列尺寸可变化。模型和规则无法保证手写、印章遮挡或低清文字无字符错误；手写签名未可靠识别时返回空字符串。可选汇总表未确认时返回空对象。图片规范化不会恢复扫描时已经丢失的细节。

为限制大图推理峰值，纯文本 OCR 输入长边上限为 2000 像素，评价表与通用表格 OCR 为 3000 像素；超出时等比例缩小，PDF 页面按对应上限降低渲染比例。RapidOCR 检测器仍使用 2000 像素长边。真实生产图片需要继续验收表格行列与字段级准确率；降采样用于降低超大图的解码后副本、几何分析和推理开销，不代表低清图像识别质量保证。

本轮本地验收（2026-10-11）：使用同一份用户 PDF 复现边界不完整问题；改为弱边界局部降级后，完整 OCR/结构/组装耗时约 7.7 秒，接口返回 12 项明细、单位名称和总分 80。渲染原页核对，明细数和主要评分数字对应可见表格；标题行位于模型网格外，改由 OCR 行框补取；识别成单字的评分人留空并加入 warning。接口回归 30 项、鲁棒性合成回归 32 项、通用 OCR 回归 9 项均通过。该单文件结果不代表手写姓名和长文本达到字符级准确率，也未验证生产服务器性能、容器构建或真实登录链路。

定向回归命令：

```bash
./py312env/bin/python scripts/run_tests.py --functions test/data/ocr_evaluation_test.py
./py312env/bin/python scripts/run_tests.py --functions test/data/ocr_evaluation_robustness_test.py
./py312env/bin/python scripts/run_tests.py --functions test/data/ocr_evaluation_columns_test.py
./py312env/bin/python scripts/run_tests.py --functions test/data/ocr_service_test.py
```

错误状态码：未登录 `401`、文件或版式无效 `400`、超限 `413`、非 multipart 请求 `415`、OCR 模型不可用 `503`。Swagger 展示完整请求类型、主要响应结构及错误状态码；刷新运行时 OpenAPI 后可直接使用 `Try it out` 上传测试文件。

## 鉴权、资源与使用边界

`/docs` 和 `/openapi.json` 继续经过全局鉴权，推荐先登录管理台。浏览器同源请求自动携带 HttpOnly 会话 Cookie，Swagger 的 Authorize 不能手动写入该 Cookie。`bda-req-spell` 统一按应用配置的方法/路径策略校验；系统默认策略覆盖智能体、工作流发布接口和 `/jxai/apijson/sql2api/*`，并在管理页隐藏。其他业务接口按页面配置策略校验。管理接口还会检查管理身份和资源权限。

Swagger UI 5.32.0 的脚本、样式和许可证保存在 `static/vendor/swagger-ui/`，文档加载不依赖 CDN，外部 validator 已关闭。管理台其他模块的外部资源不属于此变更。

`Try it out` 调用当前服务，写入、删除、清空和执行操作会产生真实副作用。SSE 文档显示帧格式，Swagger 普通请求面板不等于专用实时聊天客户端。

## 验证

```bash
PYTHONPATH=. ./py312env/bin/python -m unittest test.manager.swagger_docs_test
node --check static/manager/api-docs/api-docs.js
node --check static/manager/api-docs/swagger.js
```

契约测试检查当前 API 覆盖、示例与参数说明、媒体类型、状态码、鉴权、原生新增路由自动发现、工作流示例校验和模板脚本语法。浏览器验收应另外检查菜单内加载、展开、Schema/示例切换、只读试调、刷新、常用操作切换和窄屏滚动；这些检查不代表全部业务依赖或生产环境已通过。

## 常用操作紧凑布局

常用操作保留 ChromaDB 检索、准备 vector_documents、Redis Key 管理、缓存管理，并新增服务健康、ChromaDB 接口检查、集合列表、集合文档数量、分页文档列表、导入任务进度，共 10 张卡片。新增操作使用现有接口与登录权限；ChromaDB 接口检查只返回运行标识，不代表存储服务连通性。

卡片正文与控件使用 11px 字体、28px 控件高度；卡片内部区域间距 10px，字段间距 8px，按钮间距 6px。宽屏三列，中等宽度两列，窄屏单列。查询提交期间禁用按钮，并展示加载、返回结果或错误；任务 ID 必填，分页参数按接口范围验证。

常用操作卡片按内容高度排序：健康检查、接口检查、集合列表在前，缓存管理、文档计数、导入进度随后，多字段表单在后。三类卡片分别使用独立网格，响应式换行时不混入其他高度组。网格只统一同一行的卡片高度，由本行内容最高的卡片决定；窄屏单列按各卡片内容自然撑高。按钮和 56px 高的结果区在行内对齐，长结果在结果框内滚动。

卡片标题使用 10 个按功能区分的本地 SVG 线性图标：检索、同步、密钥、缓存、健康、数据库检查、集合、计数、文档和进度。图标统一为 16px，置于 24px 主题色图标框内。

### 数据库工作台查询草稿

- `POST /jxai/apijson/manager/r/11`：读取当前登录账号的 `workspace`，首次为 `null`。
- `POST /jxai/apijson/manager/r/12`：保存 `database(mysql|oracle)`、`queries[{id,name,sql}]`、`activeId`；账号仅从服务端会话取得。最多 100 页、UTF-8 JSON 总大小 500 KB，超限返回 400；不执行 SQL，不保存结果及未提交的数据编辑。请求和响应沿用管理台 AES 协议。
- 草稿复用持久化设置表，Redis 仅作缓存。停止编辑 5 秒后自动保存；连续编辑时自首次未保存修改起最多 60 秒保存一次；新增、关闭、切换查询页及连接也触发保存。页面隐藏和退出登录时补充保存，失败 3 秒后自动重试，无保存按钮。刷新、重新登录或同账号换浏览器后恢复。多端并行编辑以最后成功保存的整组内容为准。
- 离开前以“已保存到账号”为成功依据；断网、浏览器强制退出或未完成的请求无法保证最后一次输入落盘。小草稿使用 keepalive，超过 40 KB 的草稿使用普通请求以避开浏览器 keepalive 容量限制。

### 数据库工作台 CSV 导出

数据库工作台 API 使用中性路径：`POST /jxai/apijson/manager/r/07` 接收 `database/table/action(drop|rename)/new_name/confirm_write`，未确认返回 409 和实际 SQL，登录用户权限沿用现有 SQL 操作规则；`POST /jxai/apijson/manager/r/08` 接收管理台 AES 加密 JSON，请求包含 `database` 和 `table`/`sql`（二选一）。200 为 `text/csv` 二进制附件，OpenAPI 声明 binary schema，响应不进入 JSON AES 信封；失败返回现有 JSON 错误。`POST /jxai/apijson/manager/r/10` 接收 `database/name/sql/confirm_write`，确认后在服务端执行 MySQL 过程替换；创建失败时尝试恢复旧定义，恢复失败返回 `partial: true` 和旧过程脚本。`POST /jxai/apijson/manager/r/14` 仅读取当前 Oracle 用户表的索引、约束和分区元数据；`/r/02` 的 `include_properties: false` 可延迟读取这些扩展属性，默认完整详情契约不变。除 SQL 补全 `/r/09` 外，数据工坊接口均要求角色拥有 `data-distribution:query`；`/r/09` 同时允许 `data-distribution:sql2api`，供 SQL2API 编辑器复用。数据查询执行接口 `POST /jxai/apijson/manager/common-tools/r/01` 要求角色拥有 `data-distribution:query`；历史 `common-tools:database`、`common-tools`、`data-distribution` 查询授权继续映射。历史独立工坊权限不再授予访问。适用 JSON 请求沿用管理台会话和 AES 加密中间件；编号只用于路由，不改变业务契约。

SQL 执行接口的 `page` 按 `page_size` 标记起始页。`page_size` 取值 1–50，接口默认 50，数据工坊查询传 20。SELECT 或只读 WITH 可通过可选整数 `page_count` 指定连续读取的页数，默认 1，且 `page_count × page_size` 不得超过 2,000。设置 `include_total: true` 才会返回 `total_count`。

- `POST /jxai/apijson/manager/runtime-logs`：已审批管理员读取最近应用日志，返回 `success`、`text`、`truncated`；沿用管理台请求/响应加密，禁止缓存，最多 1000 行 / 256 KiB。
