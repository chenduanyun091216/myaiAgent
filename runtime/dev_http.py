"""Close WiChat event streams before the development server waits for shutdown."""
from uvicorn.protocols.http.auto import AutoHTTPProtocol


class DevHTTPProtocol(AutoHTTPProtocol):
    def shutdown(self):
        cycle = self.cycle
        if (
            cycle is not None
            and cycle.response_started
            and not cycle.response_complete
            and cycle.scope["method"] == "GET"
            and cycle.scope["path"] == "/myai/apijson/manager/wichat/events"
        ):
            # Closing the transport wakes Uvicorn's ASGI receive with http.disconnect.
            self.transport.close()
            return
        super().shutdown()
