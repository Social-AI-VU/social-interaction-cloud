"""
NLU service.

This service finds the meaning of an answer in its text: the intent, and the entities. What does the work is a setting in
the configuration, the provider.
"""

import time
import traceback
from importlib import import_module

from sic_framework import SICComponentManager
from sic_framework.core.commands import service_command
from sic_framework.core.connector import SICConnector
from sic_framework.core.message_python2 import SICFailureMessage
from sic_framework.core.service_python2 import SICService
from sic_framework.core.utils import is_sic_instance
from sic_framework.services.deadline import get_deadline
from sic_framework.services.nlu.nlu_messages import NLUConf, NLURequest, NLUResponse
from sic_framework.services.nlu.provider import NLUError

# To add a provider, add the import path of its class and the extra with its packages. The class has the methods
# understand(request, deadline) and close(). It is only imported when it is used, because the packages of the others may
# not be installed.
PROVIDERS = {
    "local": ("sic_framework.services.nlu.language_model:LanguageModel", "nlu"),
}


def load_provider_class(name):
    """
    Import the class of a provider.

    :param name: One of the names in PROVIDERS
    :type name: str
    :raises NLUError: If the provider is unknown
    :raises ImportError: If its packages are not installed
    """
    if name not in PROVIDERS:
        raise NLUError(
            "Unknown NLU provider {!r}. Set provider in NLUConf to one of: {}".format(name, ", ".join(PROVIDERS))
        )
    path, extra = PROVIDERS[name]
    module_name, class_name = path.split(":")
    try:
        return getattr(import_module(module_name), class_name)
    except ImportError as e:
        raise ImportError(
            "provider '{}' needs an extra package on the machine that runs the service. Install it with: "
            "pip install social-interaction-cloud[{}] ({})".format(name, extra, e)
        )


class NLUComponent(SICService):
    """
    Service component that finds intents and entities.

    It answers an NLURequest with an NLUResponse. Requests are handled one by one.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._providers = {}
        # Give the error about a wrong setting when the application starts, and not at its first question
        self._get_provider(self.params.provider)

    @classmethod
    def preload(cls):
        """Import the packages before an application connects, because that can take many seconds the first time."""
        for name in PROVIDERS:
            try:
                load_provider_class(name)
            except ImportError:
                pass  # The extra is not installed. Only an application that needs it gets the error.

    @staticmethod
    def get_inputs():
        # Requests reach on_request without being listed
        return []

    @staticmethod
    def get_output():
        return NLUResponse

    @staticmethod
    def get_conf():
        return NLUConf()

    def on_request(self, request):
        """
        Find the meaning of a text.

        :param request: The request to handle
        :type request: NLURequest
        :return: The reply. Errors are in its error field.
        :rtype: SICMessage
        """
        if not is_sic_instance(request, NLURequest):
            error = "Invalid request type: {}".format(type(request))
            self.logger.error(error)
            return SICFailureMessage(error)

        start = time.monotonic()
        try:
            deadline = get_deadline(self, request)
            provider = self._get_provider(request.provider or self.params.provider)
            response = provider.understand(request, deadline)
        except Exception as e:
            return NLUResponse(error=self._report_error(e))

        # Do not log the text or the result, because they are what a person said
        self.logger.info(
            "Answered in {:.0f} ms, for {} intents and {} entities".format(
                (time.monotonic() - start) * 1000, len(request.intents or ()), len(request.entities or ())
            )
        )
        return response

    def _get_provider(self, name):
        """Return a provider, and make it the first time."""
        if name not in self._providers:
            provider_class = load_provider_class(name)
            # The model in the configuration belongs to the provider in the configuration
            model = self.params.model if name == self.params.provider else None
            try:
                self._providers[name] = provider_class(model)
            except ValueError as e:
                raise NLUError(str(e)) from None
        return self._providers[name]

    def _report_error(self, error):
        """
        Log why a request failed, and describe it for the application.

        :param error: The error
        :type error: Exception
        :return: The text for the application
        :rtype: str
        """
        if isinstance(error, (NLUError, ImportError)):
            text = str(error)
            self.logger.error("No result. {}".format(text))
            return text

        # A mistake in this service. Leave out the text of the error, because it can have a part of the request in it.
        text = "Unexpected error in the NLU service: {}".format(type(error).__name__)
        self.logger.error("{}\n{}".format(text, "".join(traceback.format_tb(error.__traceback__))))
        return text

    def _cleanup(self):
        for provider in getattr(self, "_providers", {}).values():
            provider.close()


class NLU(SICConnector):
    """
    Connector for the SIC NLU Component.
    """

    component_class = NLUComponent
    component_group = "NLU"


@service_command
def main():
    """
    Run a ComponentManager that can start the NLU Component, called by 'run-nlu'
    """
    NLUComponent.preload()
    SICComponentManager([NLUComponent], component_group="NLU")


if __name__ == "__main__":
    main()
