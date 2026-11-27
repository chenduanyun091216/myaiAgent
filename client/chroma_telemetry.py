"""Product telemetry backend for MyAIAgent's telemetry-disabled Chroma installation."""
from overrides import override

from chromadb.telemetry.product import ProductTelemetryClient, ProductTelemetryEvent


class DisabledProductTelemetry(ProductTelemetryClient):
    @override
    def capture(self, event: ProductTelemetryEvent) -> None:
        return None
