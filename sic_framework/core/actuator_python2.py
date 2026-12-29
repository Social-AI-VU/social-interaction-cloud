"""
actuator_python2.py

This module contains the SICActuator class.
"""
from abc import abstractmethod

from sic_framework.core.component_python2 import SICComponent

from .message_python2 import SICMessage


class SICActuator(SICComponent):
    """
    Abstract class for Actuators that provide physical actions for the Social Interaction Cloud.

    Actuators must implement the execute method individually.
    """

    HAS_OWN_LOOP = False
    """
    Whether the actuator runs a loop in its own thread.

    Set this to True in an actuator with such a loop. The loop must then check ``_signal_to_stop``
    and set ``_stopped`` when it ends, so that ``_cleanup()`` does not run while it is still busy.
    """

    def stop(self, *args):
        """
        Stop the actuator.

        An actuator without its own loop has nothing to wait for, except the requests and messages
        that it is still handling. See :meth:`SICComponent.stop`.
        """
        if not self.HAS_OWN_LOOP:
            self._stopped.set()
        super(SICActuator, self).stop(*args)

    def on_request(self, request):
        """
        Handle a request from the client. Calls the execute method.

        :param request: input messages
        :type request: SICRequest
        :rtype: SICMessage
        """
        reply = self.execute(request)
        return reply

    @abstractmethod
    def execute(self, request):
        """
        Main function of the Actuator. Must return a SICMessage as a reply to the user.
        
        Must be implemented by the subclass.
        
        :param request: input messages
        :type request: SICRequest
        :rtype: SICMessage
        """
        return NotImplementedError("You need to define device execution.")