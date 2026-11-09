from nicos.core import MASTER, Attach, HasLimits, Moveable, Override, Param, oneof, status

from .state import SimState


class SimMotor(HasLimits, Moveable):
    """An instantaneous moveable that sets one McStas parameter.

    Nothing is written to EPICS here: before each simulated point `SimDetector` puts
    every parameter onto the PVs the NeXus file records, using mccode-plumber's own
    publisher, so the file holds what was simulated.
    """

    hardware_access = False

    attached_devices = {
        "state": Attach("Shared simulation state", SimState),
    }

    parameters = {
        "parameter": Param(
            "The McStas parameter this device sets",
            type=str,
            mandatory=True,
        ),
        "sign": Param(
            "The parameter's value is this times the device's: -1 where the real device "
            "counts the other way from the simulation (a chopper's Spd_S)",
            type=oneof(1, -1),
            default=1,
        ),
        "default": Param(
            "The parameter's value in the model, simulated until the device first moves",
            type=float,
            default=0.0,
        ),
    }

    parameter_overrides = {
        "unit": Override(mandatory=False, default=""),
    }

    def doInit(self, mode):
        # A model default the real device can't reach (the detector tank at a4=0, in
        # the direct beam) would be simulated by every count until someone moves it
        if mode != MASTER or self.parameter in self._attached_state.positions:
            return
        start = start_within(self.default, self.abslimits)
        if start != self.default:
            self.log.warning("the model's %s is outside %s; starting at %s",
                             self.default, self.abslimits, start)
            self._attached_state.set_motor(self.parameter, self.sign * start)

    def doStart(self, target):
        self._attached_state.set_motor(self.parameter, self.sign * target)

    def doRead(self, maxage=0):
        value = self._attached_state.get_motor(self.parameter, None)
        return (self.target or 0) if value is None else self.sign * value

    def doStatus(self, maxage=0):
        return status.OK, "idle"

    def simulation_parameters(self, target):
        """The parameter values moving to ``target`` would simulate."""
        return {self.parameter: self.sign * target}


def start_within(default, abslimits):
    """``default``, or the nearer of ``abslimits`` if it lies outside them."""
    low, high = abslimits
    return min(max(default, low), high)
