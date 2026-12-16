import h5py
import numpy as np

from niess_ditto.detector import heaviest_rays


def test_the_heaviest_ray_of_each_group_in_expected_events(tmp_path):
    path = tmp_path / "bifrost.h5"
    dtype = np.dtype([("ring", "u1"), ("time", "f8"), ("weight", "f8")])
    with h5py.File(path, "w") as f:
        for name, weights, normalization in (("readout", [1.0, 50.0], 10),
                                             ("psc_monitor_collector", [2.0], 1000)):
            g = f.create_group(name)
            g["readouts"] = np.array([(0, 0.1, w) for w in weights], dtype=dtype)
            g["normalizations"] = np.array([normalization], dtype="u8")
        f.create_group("parameters")["a"] = [1.0]
    assert heaviest_rays(path, 2.0) == {"readout": 10.0, "psc_monitor_collector": 0.004}
