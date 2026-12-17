from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from nicos.core import status

from niess_ditto import livedata
from niess_ditto.livedata import SimLiveDataCollector
from niess_ditto.setup_generator import LIVEDATA, livedata_devices


def test_the_real_collector_counts_on_charge_with_its_channels():
    import nicos_ess
    from niess_ditto.translator import read_setups
    setups = read_setups([Path(nicos_ess.__file__).parent / "bifrost" / "setups"])
    devices = livedata_devices(setups, "broker:9092", 3600.0)

    cls, config = devices["livedata_collector"]
    assert cls == "niess_ditto.livedata.SimLiveDataCollector"
    assert config["brokers"] == ["broker:9092"] and config["monitors"] == ["charge"]
    assert config["data_topics"] == ["bifrost_livedata_nicos_data"]
    channels = config.get("images") or config["others"]  # NICOS 3.12, or before
    for channel in channels:
        assert devices[channel][0] == f"{LIVEDATA}.DataChannel"
        assert devices[channel][1]["data_timeout"] == 3600.0
    assert "psc_monitor" in channels and "timer" in devices


@pytest.mark.parametrize("attached_as", ["images", "others"])
@pytest.mark.parametrize("first", ["livedata", "just-bin-it"])
def test_the_channels_are_the_collectors_whichever_setup_is_read_first(first, attached_as):
    # BIFROST's just-bin-it setup names its devices as livedata's does (NICOS 3.11.7)
    livedata = {
        "collector": (f"{LIVEDATA}.LiveDataCollector", {attached_as: ["image"], "timers": ["timer"]}),
        "image": (f"{LIVEDATA}.DataChannel", {}),
        "timer": ("nicos_ess.devices.timer.TimerChannel", {}),
    }
    jbi = {name: ("nicos_ess.devices.datasources.just_bin_it.JustBinItImage", {})
           for name in ("image", "timer")}
    both = {"livedata": livedata, "just-bin-it": jbi}
    setups = {first: both[first], **both}

    devices = livedata_devices(setups, "broker:9092", 60.0)
    assert devices["image"][0] == f"{LIVEDATA}.DataChannel"
    assert devices["timer"][0] == "nicos_ess.devices.timer.TimerChannel"


def _channel(name):
    return NS(name=name, _frame=None)


@pytest.fixture
def collector(monkeypatch):
    """The waiting logic alone: the base collector reports the charge preset reached."""
    monkeypatch.setattr(livedata.LiveDataCollector, "doStatus",
                        lambda self, maxage=0: (status.OK, ""))
    clock = NS(now=100.0)
    monkeypatch.setattr(livedata.time, "monotonic", lambda: clock.now)
    det = NS(_data_channels=[_channel("monitor"), _channel("image")], _counting=True,
             _point_done=None, _moved={}, settle=3.0, catchup_timeout=120.0, clock=clock)
    return det


def _status(det):
    return SimLiveDataCollector.doStatus(det)


def _arrive(det, name, when):
    """esslivedata's output for `when` reaches channel `name`, as a 3.12 frame."""
    for ch in det._data_channels:
        if ch.name == name:
            ch._frame = NS(meta={"start_time": 0.0, "time": when})


def test_the_count_waits_for_every_channel_then_for_them_to_settle(collector):
    assert _status(collector)[0] == status.BUSY  # point done, nothing reduced yet
    _arrive(collector, "image", 1)
    assert _status(collector)[0] == status.BUSY  # the monitor histogram is still due
    collector.clock.now = 101.0
    _arrive(collector, "monitor", 1)
    assert _status(collector)[0] == status.BUSY
    collector.clock.now = 103.5
    _arrive(collector, "image", 2)  # the event backlog still being reduced
    assert _status(collector)[0] == status.BUSY
    collector.clock.now = 106.0
    assert _status(collector)[0] == status.BUSY
    collector.clock.now = 106.6
    assert _status(collector)[0] == status.OK


def test_a_republished_output_is_not_progress(collector):
    _status(collector)
    _arrive(collector, "image", 1)
    _arrive(collector, "monitor", 1)
    assert _status(collector)[0] == status.BUSY
    collector.clock.now = 102.0
    _arrive(collector, "image", 1)  # a new frame with the same `time`: nothing new
    assert _status(collector)[0] == status.BUSY
    collector.clock.now = 103.0
    assert _status(collector)[0] == status.OK


def test_the_count_gives_up_waiting_and_leaves_the_channels_to_fail(collector):
    _status(collector)
    collector.clock.now = 220.0
    assert _status(collector)[0] == status.OK


def test_outside_a_count_the_status_is_the_collectors(collector):
    collector._counting = False
    assert _status(collector) == (status.OK, "")


def test_the_settled_frames_are_taken_as_they_are():
    assert SimLiveDataCollector._count_seconds(NS()) == 0.0


def test_the_collector_uses_only_what_its_nicos_provides():
    """The tests above use stand-ins; this checks them against the installed NICOS."""
    import inspect
    from nicos_ess.devices.datasources import livedata as ess
    if not hasattr(ess.LiveDataCollector, "_count_seconds"):
        pytest.skip("NICOS before 3.12: SimLiveDataCollector refuses to configure")
    assert "self._data_channels =" in inspect.getsource(ess.LiveDataCollector.doPreinit)
    assert "self._frame" in inspect.getsource(ess.DataChannel.doPreinit)
    assert "_wait_for_data(self._count_seconds())" in inspect.getsource(
        ess.LiveDataCollector.doFinish)
    from nicos_ess.devices.datasources.livedata_protocol import TIME_STAMPS
    assert "time" in TIME_STAMPS  # frames carry esslivedata's `time` in their meta
