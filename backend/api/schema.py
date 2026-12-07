"""OpenAPI extensions for our custom classes (loaded by ``ApiConfig.ready``)."""

from drf_spectacular.extensions import OpenApiAuthenticationExtension


class AthenaSessionScheme(OpenApiAuthenticationExtension):
    target_class = "api.authentication.AthenaSessionAuthentication"
    name = "sessionAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "cookie", "name": "sessionid"}
