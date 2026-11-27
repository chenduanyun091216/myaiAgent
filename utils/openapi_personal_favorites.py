"""OpenAPI contracts for the Request-based personal favorites handlers."""

from utils.openapi_schema import BINARY, UPLOAD, array, body, field, obj, operation, parameter, reply, response

PREFIX = '/myai/apijson/manager/personal-favorites'
FIELDS = {
    'title': field('string', '收藏标题，最多 120 字符', '项目资料', maxLength=120),
    'content': field('string', '文字内容或备注，最多 20000 字符；文字收藏必填', '待整理的资料', maxLength=20000),
    'url': field('string', '网址收藏必填，只允许不含账号密码的 HTTP/HTTPS 地址', 'https://example.com/', maxLength=2048),
}
ITEM = obj({
    'id': field('string', '收藏 ID', '0123456789abcdef0123456789abcdef'),
    'kind': field('string', '收藏类型', 'text', enum=['text', 'link', 'file']),
    **FIELDS,
    'filename': field('string', '原始文件名；非文件收藏为空', ''),
    'size_bytes': field('integer', '文件字节数；非文件收藏为 0', 0),
    'created_at': field('string', '列表返回的创建时间；写入响应可能省略', '2026-10-01T12:00:00'),
    'updated_at': field('string', '列表返回的修改时间；写入响应可能省略', '2026-10-01T12:00:00'),
}, '本人收藏；不返回所属账号或文件系统路径。')
ITEM_ID = parameter('item_id', ITEM['properties']['id'], 'path', True)
OWNER_RULE = '仅已批准的 Manager 登录用户可操作自己的收藏；管理员也不能访问他人收藏，客户端 username 不参与权限判断。'
CONTRACTS = {
    ('post', PREFIX + '/query'): operation('个人收藏箱', '读取本人收藏', OWNER_RULE,
        reply({'items': array(ITEM, '收藏列表'), 'total': field('integer', '筛选后总数', 1), 'max_file_bytes': field('integer', '单文件字节上限', 268435456),
               'pageSize': field('integer', '实际每页条数', 40), 'pageNum': field('integer', '从 1 开始的页码', 1)}),
        body(obj({'q': field('string', '搜索标题、文字、网址或文件名', '', maxLength=200, default=''),
                  'kind': field('string', '类型筛选，空值为全部', '', enum=['', 'text', 'link', 'file'], default=''),
                  'limit': field('integer', '每次返回条数，服务端限制为 1 到 100', 40, default=40),
                  'offset': field('integer', '起始偏移量，负值按 0 处理', 0, default=0)})), errors=(400, 500, 503)),
    ('post', PREFIX): operation('个人收藏箱', '新增文字或网址', OWNER_RULE + ' 此接口不接受文件类型。',
        reply({'item': ITEM}), body(obj({'kind': field('string', '收藏类型', 'text', enum=['text', 'link']), **FIELDS}, required=('kind', 'title'))), status=201, errors=(400, 500, 503)),
    ('post', PREFIX + '/upload'): operation('个人收藏箱', '上传个人收藏文件', OWNER_RULE + ' 附件按本人或管理员权限显示在文件管理并计入存储统计。大小上限为文件存储配置与 256 MiB 的较小值。',
        reply({'item': ITEM}), body(obj({'file': UPLOAD, 'title': field('string', '可选标题，空值使用文件名', '项目文档', maxLength=120), 'content': FIELDS['content']}, required=('file',)), 'multipart/form-data'), status=201, errors=(400, 415, 500, 503)),
    ('put', PREFIX + '/{item_id}'): operation('个人收藏箱', '编辑本人收藏', OWNER_RULE + ' 编辑标题、文字/备注和网址；文字与网址可互相转换，文件类型与附件不可替换。',
        reply({'item': ITEM}), body(obj({'kind': field('string', '可选类型，省略时保留原类型；文件类型不可转换', 'text', enum=['text', 'link']), **FIELDS}, required=('title',))), parameters=[ITEM_ID], errors=(400, 404, 500, 503)),
    ('delete', PREFIX + '/{item_id}'): operation('个人收藏箱', '删除本人收藏', OWNER_RULE + ' 文件收藏会同时删除附件；清理失败通过 file_cleanup_pending 明确反馈。',
        reply({'file_cleanup_pending': field('boolean', '记录已删除但附件清理失败；需要管理员检查文件目录', False)}), parameters=[ITEM_ID], errors=(404, 500, 503)),
}
download = operation('个人收藏箱', '下载本人收藏文件', OWNER_RULE + ' 强制附件下载，不执行 HTML 或脚本。', parameters=[ITEM_ID], errors=(404, 500, 503))
download['responses']['200'] = response(BINARY, '个人收藏文件字节', 'application/octet-stream')
download['responses']['200']['headers'] = {'Content-Disposition': {'description': 'attachment 与编码后的原始文件名', 'schema': {'type': 'string'}}}
CONTRACTS[('get', PREFIX + '/{item_id}/download')] = download

preview = operation('个人收藏箱', '预览本人收藏文件', OWNER_RULE + ' 根据文件类型返回内联媒体、HTML 预览或 JSON 文本。传 content=json 可读取结构化预览文本。',
    parameters=[ITEM_ID, parameter('content', field('string', '指定 json 时返回结构化预览内容；省略时返回浏览器预览', 'json', enum=['json']))], errors=(404, 500, 503))
preview['responses']['200'] = {
    'description': '根据文件类型返回媒体文件、HTML 预览页或 JSON 文本内容。',
    'content': {
        'text/html': {'schema': {'type': 'string', 'description': '安全预览页面 HTML'}, 'example': '<!doctype html><html><body>文件预览</body></html>'},
        'application/json': {'schema': {'type': 'object', 'description': 'content=json 时的预览文本或不支持说明'}, 'example': {'kind': 'text', 'text': '文件内容', 'language': 'plaintext'}},
    },
}
for media_type in ('application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp', 'image/bmp',
                   'video/mp4', 'video/webm', 'video/ogg', 'video/quicktime', 'audio/mpeg', 'audio/wav', 'audio/ogg'):
    preview['responses']['200']['content'][media_type] = {'schema': BINARY}
CONTRACTS[('get', PREFIX + '/{item_id}/preview')] = preview


CATALOG_PREFIX = '/myai/apijson/manager/files/personal-favorites'
CATALOG_RULE = '仅已批准的 Manager 登录用户可访问自己的收藏附件，管理员可查看全部收藏附件。'
CONTRACTS[('get', CATALOG_PREFIX + '/{item_id}/download')] = {
    **download, 'tags': ['文件管理'], 'summary': '下载收藏附件', 'description': CATALOG_RULE,
}
CONTRACTS[('get', CATALOG_PREFIX + '/{item_id}/preview')] = {
    **preview, 'tags': ['文件管理'], 'summary': '预览收藏附件', 'description': CATALOG_RULE,
}
