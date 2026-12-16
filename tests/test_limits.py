from niess_ditto.motor import start_within
from niess_ditto.setup_generator import device_limits

TANK = {"motorpv": "BIFRO-DtCar:MC-RotZ-01:Mtr", "description": "Rotational detector tank"}


def test_a_device_takes_the_limits_of_a_pv_it_names():
    assert device_limits(TANK, {"BIFRO-DtCar:MC-RotZ-01:Mtr": (45, 135)}) == (45, 135)


def test_a_device_without_limits_is_unlimited():
    assert device_limits(TANK, None) == (-1e9, 1e9)
    assert device_limits(TANK, {"OTHER:Mtr": (0, 1)}) == (-1e9, 1e9)


def test_a_model_default_outside_the_limits_starts_at_the_nearer_one():
    assert start_within(0.0, (45, 135)) == 45
    assert start_within(180.0, (45, 135)) == 135
    assert start_within(90.0, (45, 135)) == 90.0
