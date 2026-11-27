"""Select documented API categories without changing the application's schema."""

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


def operation_tags(operation):
    return operation.get("tags") or ["default"]


def category_index(schema):
    counts = {}
    for item in schema.get("paths", {}).values():
        for method, operation in item.items():
            if method in HTTP_METHODS:
                for tag in dict.fromkeys(operation_tags(operation)):
                    counts[tag] = counts.get(tag, 0) + 1
    return {"categories": [{"name": tag, "count": count} for tag, count in counts.items()]}


def category_schema(schema, tag):
    paths = {}
    for path, item in schema.get("paths", {}).items():
        operations = {method: {**operation, "tags": [tag]} for method, operation in item.items()
                      if method in HTTP_METHODS and tag in operation_tags(operation)}
        if operations:
            paths[path] = {**{key: value for key, value in item.items() if key not in HTTP_METHODS}, **operations}
    if not paths:
        raise ValueError("接口分类不存在")
    result = {key: value for key, value in schema.items() if key not in {"paths", "components", "tags"}}
    result["paths"] = paths
    result["tags"] = [next((item for item in schema.get("tags", []) if item["name"] == tag), {"name": tag})]
    source = schema.get("components", {})
    components = {"securitySchemes": source["securitySchemes"]} if "securitySchemes" in source else {}
    pending = [result, components]
    seen = set()
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            ref = value.get("$ref", "")
            if ref.startswith("#/components/"):
                parts = ref.split("/")
                section, name = parts[2], parts[3].replace("~1", "/").replace("~0", "~")
                if (section, name) not in seen:
                    seen.add((section, name))
                    component = source[section][name]
                    components.setdefault(section, {})[name] = component
                    pending.append(component)
            pending.extend(value.values())
            # OpenAPI discriminator mappings may reference schemas without a $ref key.
            mapping = value.get("discriminator", {}).get("mapping", {})
            pending.extend({"$ref": ref} for ref in mapping.values() if ref.startswith("#/components/"))
        elif isinstance(value, list):
            pending.extend(value)
    if components:
        result["components"] = components
    return result
