"""Counting a DITTO digital model through esslivedata, as the real instrument counts.

The real BIFROST counts with ESS' `LiveDataCollector`: esslivedata reduces the event and
monitor streams, and NICOS' channels show what it publishes. `SimLiveDataCollector` does
the same with one difference: the count is a simulation point, preset in proton charge
by `niess_ditto.detector.ChargeChannel`, rather than a time.

The collector of NICOS 3.12 resets esslivedata's workflows as a count starts and its
channels take only data from after the reset. At the end of a count it waits for data
covering the count's duration, but a point's data span its simulated pulses, not the
count's wall time. So when the point finishes, its events sent and its monitor
histograms published, the count instead waits until every channel has data from this
count and none has moved on for `settle` seconds, and then takes the frames as they are.
"""
import time

from nicos.core import ConfigurationError, Param, floatrange, status
from nicos_ess.devices.datasources.livedata import LiveDataCollector


def _time_of(frame):
    """The instant an esslivedata output refers to: its job's latest observation."""
    return frame.meta.get("time") if frame is not None else None


class SimLiveDataCollector(LiveDataCollector):
    """ESS' livedata collector, counting a simulation point on charge (NICOS >= 3.12)."""

    parameters = {
        "settle": Param("Seconds every channel's data must stand still after the "
                        "simulation before the count ends",
                        type=floatrange(0), default=3.0, settable=True, unit="s"),
        "catchup_timeout": Param("Longest wait for esslivedata after the simulation",
                                 type=floatrange(0), default=120.0, settable=True,
                                 unit="s"),
    }

    _counting = False
    _point_done = None  # monotonic time the simulation point finished
    _moved = None  # channel name -> (its frame's `time`, monotonic time it changed)

    def doPreinit(self, mode):
        if not hasattr(LiveDataCollector, "_count_seconds"):
            raise ConfigurationError(self, "needs the livedata collector of NICOS 3.12 "
                                           "or later")
        LiveDataCollector.doPreinit(self, mode)

    def doStart(self):
        self._moved = {}
        self._point_done = None
        self._counting = True
        LiveDataCollector.doStart(self)

    def doFinish(self):
        self._counting = False
        LiveDataCollector.doFinish(self)

    def doStop(self):
        self._counting = False
        LiveDataCollector.doStop(self)

    def _count_seconds(self):
        # doStatus has already waited for the data to settle: take the frames as they are
        return 0.0

    def doStatus(self, maxage=0):
        st, text = LiveDataCollector.doStatus(self, maxage)
        if not self._counting or st != status.OK:
            return st, text
        # The charge preset is reached: the simulation point is done
        now = time.monotonic()
        if self._point_done is None:
            self._point_done = now
        for ch in self._data_channels:
            stamp = _time_of(ch._frame)
            if stamp is not None and self._moved.get(ch.name, (None,))[0] != stamp:
                self._moved[ch.name] = (stamp, now)
        if now - self._point_done >= self.catchup_timeout:
            # The collector warns of the channels still without data as it finishes
            return st, text
        moved = [self._moved.get(ch.name, (None, None))[1] for ch in self._data_channels]
        if None in moved:
            return status.BUSY, "waiting for esslivedata"
        if now - max(moved + [self._point_done]) < self.settle:
            return status.BUSY, "waiting for esslivedata to settle"
        return st, text
