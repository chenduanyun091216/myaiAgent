"""Browser cache policy and compression restricted to public static assets."""

from urllib.parse import parse_qs

from starlette.staticfiles import StaticFiles


class ManagerStaticFiles(StaticFiles):
    def __init__(self, *args, extension_package_mode='testing', **kwargs):
        self.extension_package_mode = 'production' if extension_package_mode == 'production' else 'testing'
        super().__init__(*args, **kwargs)

    async def get_response(self, path, scope):
        is_extension_package = path == 'manager/agent-studio/local-file-extension.zip'
        if is_extension_package:
            path = f'manager/agent-studio/local-file-extension-{self.extension_package_mode}.zip'
        response = await super().get_response(path, scope)
        if is_extension_package and response.status_code == 200:
            response.headers['Content-Disposition'] = f'attachment; filename="local-file-extension-{self.extension_package_mode}.zip"'
            response.headers['X-Agent-Extension-Mode'] = self.extension_package_mode
        if response.status_code in (200, 206, 304):
            version = parse_qs(scope.get('query_string', b'').decode('latin1')).get('v')
            response.headers['Cache-Control'] = ('public, max-age=3600, must-revalidate'
                                                 if version else 'public, max-age=0, must-revalidate')
        return response
