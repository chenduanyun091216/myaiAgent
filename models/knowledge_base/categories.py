"""Stable public knowledge categories and their vector collections."""

CATEGORIES = (
    {'key': 'code', 'label': '代码开发', 'collection_name': 'myai_kb_code'},
    {'key': 'business', 'label': '业务知识', 'collection_name': 'myai_kb_business'},
    {'key': 'product', 'label': '产品项目', 'collection_name': 'myai_kb_product'},
    {'key': 'sharing', 'label': '知识共享', 'collection_name': 'myai_kb_sharing'},
    {'key': 'discussion', 'label': '沟通纪要', 'collection_name': 'myai_kb_discussion'},
    {'key': 'other', 'label': '其他', 'collection_name': 'myai_kb_other'},
)
LEGACY_COLLECTION = 'jxai_knowledge_base'
LEGACY_COLLECTIONS = (LEGACY_COLLECTION, 'jxai_kb_operations', 'jxai_kb_troubleshooting', 'jxai_kb_reference')
CATEGORY_BY_KEY = {item['key']: item for item in CATEGORIES}
CATEGORY_BY_COLLECTION = {item['collection_name']: item for item in CATEGORIES}


def selected_category(key):
    item = CATEGORY_BY_KEY.get(str(key or '').strip())
    if item is None:
        raise ValueError('请选择有效的知识分类')
    return item


def category_for_collection(name):
    return CATEGORY_BY_COLLECTION.get(name, {
        'key': 'legacy', 'label': '旧分类', 'collection_name': name,
    })
