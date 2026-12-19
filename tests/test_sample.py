from pathlib import Path
from types import SimpleNamespace as NS

from niess_ditto.sample import nxsample, put_sample, unsettable_parameters


def test_nxsample_values_units_and_nodes():
    node = {"module": "link", "config": {"name": "depends_on", "source": "/entry/x"}}
    group = nxsample({"name": "V", "radius": (0.005, "m"), "depends_on": node})
    assert group["name"] == "sample" and group["attributes"][0]["values"] == "NXsample"
    name, radius, link = group["children"]
    assert name["config"] == {"name": "name", "values": "V", "dtype": "string"}
    assert radius["config"]["dtype"] == "double" and radius["attributes"][0]["values"] == "m"
    assert link is node


def _parameter(name, has_value):
    return NS(name=name, value=NS(has_value=has_value))


def test_only_new_parameters_without_defaults_are_unsettable():
    base = NS(parameters=[_parameter("a3", True)])
    instr = NS(parameters=[_parameter("a3", False), _parameter("t", True), _parameter("x", False)])
    assert unsettable_parameters(instr, base) == ["x"]


def test_sample_depends_on_the_frame_at_the_sample():
    link = {"module": "link", "config": {"name": "depends_on", "source": "/entry/f/depends_on"}}
    entry = {"name": "entry", "children": [{"name": "sample", "children": [], "old": True}]}
    group = put_sample(entry, nxsample({"name": "V"}), "/entry/f")
    assert entry["children"] == [group] and group["children"][-1] == link
    own = {"module": "dataset", "config": {"name": "depends_on", "values": "/elsewhere"}}
    group = put_sample(entry, nxsample({"depends_on": own}), "/entry/f")
    assert group["children"] == [own]
    entry = {"name": "entry", "children": []}
    group = put_sample(entry, None, "/entry/f")
    assert group["attributes"][0]["values"] == "NXsample" and group["children"] == [link]


def _device(tmp_path, monkeypatch):
    """SimSample's state alone; nothing is built or saved."""
    import mccode_antlr.io.json
    import mccode_plumber.mccode
    from niess_ditto.sample import SimSample

    monkeypatch.setattr(mccode_plumber.mccode, "get_mcstas_instr", lambda p: NS(parameters=[]))
    monkeypatch.setattr(mccode_antlr.io.json, "save_json", lambda instr, path: path.touch())
    params = {}
    dev = NS(builder="unused:build", builder_options={"split": True},
             base_instrument="base.json", workdir=str(tmp_path / "samples"), params=params,
             log=NS(info=lambda *a: None), read=lambda maxage=0: None,
             _setROParam=lambda k, v: params.__setitem__(k, v))
    dev.use_sample = lambda *a, **k: SimSample.use_sample(dev, *a, **k)
    return dev


def test_use_sample_takes_a_sample_built_in_the_script(tmp_path, monkeypatch):
    from niess_ditto import sample as module
    from niess_ditto.sample import SimSample

    dev = _device(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(module, "builder_function",
                        lambda spec: lambda s, **o: seen.append((s, o)) or NS(name="bifrost", parameters=[]))
    rod = object()
    SimSample.use_sample(dev, rod, {"name": "vanadium rod", "chemical_formula": "V"},
                         name="my vanadium")
    assert seen == [(rod, {"split": True})]
    assert dev.params["script"] == "my vanadium"
    assert dev.params["nexus"]["children"][0]["config"]["values"] == "vanadium rod"
    path = Path(dev.params["instrument"])
    assert path.exists() and path.name.startswith("bifrost_my_vanadium_")

    SimSample.use_sample(dev, rod)  # no nexus: the group names the sample
    assert dev.params["script"] == "user sample"
    assert dev.params["nexus"]["children"][0]["config"]["values"] == "user sample"


def test_load_sample_runs_the_script_and_hands_over(tmp_path, monkeypatch):
    from niess_ditto import sample as module
    from niess_ditto.sample import SimSample

    dev = _device(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(module, "builder_function",
                        lambda spec: lambda s, **o: seen.append(s) or NS(name="bifrost", parameters=[]))
    script = tmp_path / "powder.py"
    script.write_text("sample = ('powder', offset)\n")
    SimSample.load_sample(dev, script, offset=(0, 0.002, 0))
    assert seen == [("powder", (0, 0.002, 0))]
    assert dev.params["script"] == str(script.resolve())
    assert dev.params["nexus"]["children"][0]["config"]["values"] == "powder"
    assert Path(dev.params["instrument"]).name.startswith("bifrost_powder_")
