"""A sample a user describes once, for the simulation and for the NeXus file.

A NICOS script runs in the daemon, so it can build the sample itself and hand it over,
wherever the daemon runs::

    from niess.bifrost.samples import Cylinder, sample, vanadium
    rod = Cylinder(radius=0.005, height=0.02)
    sim_sample.use_sample(sample(vanadium(rod)), {"name": "vanadium rod", **rod.nexus()})

or keep it in a sample script on the daemon's machine, a Python file defining two names::

    sample = Vanadium(...)            # a niess section, put on the sample table
    nexus = {                         # the file's NXsample group
        "name": "vanadium rod",
        "chemical_formula": "V",
        "unit_cell_abc": ([3.03, 3.03, 3.03], "angstrom"),
    }

Each ``nexus`` value is a value, a ``(value, units)`` pair, or a file-writer JSON node
used as it is. ``use_sample`` (or ``load_sample("vanadium.py")``) builds the instrument around ``sample`` with
the setup's ``builder``, which the counts then simulate, and every file started after it
has ``nexus`` as ``/entry/sample``, where NICOS adds its own sample information too.

The devices were made for the setup's instrument, so a sample may not need a parameter
that instrument lacks, unless it has a default. Its primary spectrometer is unchanged, so
restage's cached primaries still serve it.
"""
import re
import runpy
from datetime import datetime
from importlib import import_module
from pathlib import Path

from nicos.core import MASTER, Override, Param, Readable, anytype, nonemptystring, usermethod


def nxsample(values: dict) -> dict:
    """The NXsample group of a sample script's ``nexus``."""
    from nicos_ess.utilities.json_utils import generate_dataset_json, generate_group_json

    children = []
    for name, value in values.items():
        if isinstance(value, dict):
            children.append(value)
            continue
        value, units = value if isinstance(value, tuple) else (value, None)
        children.append(generate_dataset_json(name, value, units))
    return generate_group_json("sample", "NXsample", children)


def _name(node):
    return node.get("name") or node.get("config", {}).get("name") if isinstance(node, dict) else None


def _child(group, name):
    return next((c for c in group.get("children", []) if _name(c) == name), None)


def put_sample(entry: dict, group: dict | None, frame: str | None) -> dict:
    """Put an NXsample group in ``entry``: ``group``, replacing any of its name, or else
    the structure's own ``sample`` or an empty one. Unless it says otherwise, its
    depends_on links to that of ``frame``, the instrument's group at the sample: that
    chain holds the sample's orientation, which reductions (SQW's psi) read. A link,
    because the dataset itself is in the file-writer's template, not the structure."""
    children = entry.setdefault("children", [])
    if group is not None:
        children[:] = [c for c in children if _name(c) != group["name"]] + [group]
    else:
        group = _child(entry, "sample")
        if group is None:
            group = nxsample({})
            children.append(group)
    if frame and not _child(group, "depends_on"):
        group.setdefault("children", []).append(
            {"module": "link", "config": {"name": "depends_on", "source": f"{frame}/depends_on"}})
    return group


def builder_function(spec: str):
    """``"path/to/file.py:function"`` or ``"module:function"``."""
    where, _, name = spec.rpartition(":")
    if not where or not name:
        raise ValueError(f"builder {spec!r} is not 'file.py:function' or 'module:function'")
    if where.endswith(".py"):
        return runpy.run_path(where, run_name="niess_ditto_builder")[name]
    return getattr(import_module(where), name)


def unsettable_parameters(instr, base) -> list[str]:
    """Parameters of ``instr`` that ``base`` lacks and nothing would give a value."""
    have = {p.name for p in base.parameters}
    return sorted(p.name for p in instr.parameters
                  if p.name not in have and not p.value.has_value)


class SimSample(Readable):
    """The simulated sample: ``use_sample(sample, nexus)``, ``load_sample(script)``, or
    ``clear_sample()`` for the setup's own."""

    hardware_access = False
    valuetype = str

    parameter_overrides = {
        "unit": Override(mandatory=False, default=""),
    }

    parameters = {
        "builder": Param("Builds the instrument around a niess sample: "
                         "'file.py:function' or 'module:function'",
                         type=nonemptystring, mandatory=True),
        "builder_options": Param("Keyword arguments for the builder, after the sample",
                                 type=anytype, default={}),
        "base_instrument": Param("The setup's instrument, which the devices were made for",
                                 type=nonemptystring, mandatory=True),
        "workdir": Param("Where the instruments built for samples go",
                         type=nonemptystring, default="/tmp/ditto/samples"),
        "script": Param("The loaded sample script, or the name use_sample was given; "
                        "empty for the setup's own sample",
                        type=str, default="", internal=True),
        "instrument": Param("The instrument built for it, empty for the setup's",
                            type=str, default="", internal=True),
        "nexus": Param("Its NXsample group, as file-writer JSON", type=anytype,
                       default={}, internal=True),
    }

    def doInit(self, mode):
        if mode == MASTER and self.instrument and not Path(self.instrument).exists():
            self.log.warning("the instrument built for %s is gone; using the setup's",
                             self.script)
            self.clear_sample()

    def doRead(self, maxage=0):
        return Path(self.script).name if self.script else "setup sample"

    @usermethod
    def use_sample(self, sample, nexus=None, name="user sample"):
        """Simulate ``sample``, a niess section, and describe it in the next files.

        ``nexus`` is the file's NXsample group, as a sample script's ``nexus`` (default:
        just ``name``). A NICOS script runs in the daemon, so it can build both itself::

            sim_sample.use_sample(sample(vanadium(rod)), {"name": "vanadium rod"})
        """
        from mccode_antlr.io.json import save_json
        from mccode_plumber.mccode import get_mcstas_instr

        group = nxsample(nexus or {"name": name})
        self.log.info("building the instrument around %s", Path(name).name)
        instr = builder_function(self.builder)(sample, **self.builder_options)
        missing = unsettable_parameters(instr, get_mcstas_instr(self.base_instrument))
        if missing:
            raise ValueError(f"the sample needs parameters no device sets: {', '.join(missing)}")
        stamp = datetime.now().strftime("%y%m%dT%H%M%S")
        stem = re.sub(r"\W+", "_", Path(name).stem).strip("_") or "sample"
        path = Path(self.workdir) / f"{instr.name}_{stem}_{stamp}.instr.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        save_json(instr, path)

        self._setROParam("script", name)
        self._setROParam("nexus", group)
        self._setROParam("instrument", str(path))
        self.read(0)

    @usermethod
    def load_sample(self, script, **values):
        """Simulate the sample the file ``script`` on the daemon's machine defines, and
        describe it in the next files.

        ``values`` are names the script sees as already defined, so one script serves
        every remount: ``load_sample("powder.py", offset=(0, 0.002, 0))`` for a sample
        mounted 2 mm higher, if the script reads ``offset``."""
        script = str(Path(script).resolve())
        defined = runpy.run_path(script, init_globals=values, run_name="niess_ditto_sample")
        if "sample" not in defined:
            raise ValueError(f"{script} defines no 'sample'")
        if values:
            self.log.info("%s with %s", Path(script).name, values)
        self.use_sample(defined["sample"], defined.get("nexus") or {"name": Path(script).stem},
                        name=script)

    @usermethod
    def clear_sample(self):
        """Go back to the setup's own sample."""
        for name, value in (("script", ""), ("nexus", {}), ("instrument", "")):
            self._setROParam(name, value)
        self.read(0)
