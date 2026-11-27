"""Normalize stored and imported menu permissions."""

DATA_PERMISSIONS = tuple(f'data:{name}' for name in ('query', 'integration', 'import', 'scheduler', 'sql2api'))

_LEGACY = {
    'data-distribution': DATA_PERMISSIONS,
    'data-distribution:distribution': (),
    'data-distribution:database-workbench': (),
    'common-tools:database-workbench': (),
    'database-workbench': (),
    'common-tools:database': ('data:query',),
    **{f'data-distribution:{key.split(":")[1]}': (key,) for key in DATA_PERMISSIONS},
}


def normalize_permissions(permissions):
    return list(dict.fromkeys(
        current for key in permissions for current in _LEGACY.get(key, (key,))
    ))
