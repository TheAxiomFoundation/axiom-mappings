"""PolicyEngine's parameter tree read from its YAML files, without installing PolicyEngine.

    OfflineParameters(<policyengine-us checkout>/policyengine_us/parameters, version="2.162.1")

``verify parameters`` reads PolicyEngine's side through ``get_parameter(path)``. This module gives it a
tree with the same shape as policyengine-core's (``ParameterNode``, ``Parameter``, ``ParameterScale``,
``ParameterScaleBracket``, ``values_list`` items with ``instant_str`` and ``value``, ``metadata``), built
by the same loading rules (policyengine-core ``parameters/helpers.py`` and ``parameter_node.py``):

- a directory is a node; ``index.yaml`` holds the node's metadata; every other ``*.yaml`` is a child;
- in a file, a mapping with ``values`` is a parameter, one with ``brackets`` a scale, one whose keys are
  all ``YYYY-MM-DD`` instants a parameter, anything else a node;
- ``propagate_metadata_to_children`` copies metadata (not label, name, description, breakdown) down;
- a scale's ``uprating`` applies to its brackets' amounts and rates, and to thresholds only when the
  scale says so.

policyengine-us then copies each parameter's earliest value back to the start of its first modelled year
(``backdate_parameters``, ``FIRST_MODELED_YEAR`` 2015); ``backdate_to`` does the same.

Only the explicit values in the files are read. PolicyEngine extends a parameter that has ``uprating``
metadata beyond its last explicit value at run time; those projected values are not in the files, so
``explicit_until(path, selector)`` returns the last explicit instant of such a parameter, and
``verify`` treats every later PolicyEngine value as a projection. Run-time changes other than uprating
(policyengine-us ``homogenize_parameter_structures`` fills missing breakdown keys, for example) are not
reproduced either: a key that only the run time adds is reported as missing, never guessed.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COMMON_KEYS = {"description", "metadata", "documentation"}
LEGACY_KEYS = {"reference", "unit"}
NOT_PROPAGATED = {"breakdown", "label", "name", "description"}
SCALE_VALUE_KEYS = ("amount", "rate", "average_rate", "base")


class _Loader(yaml.SafeLoader):
    """Safe YAML with dates kept as text, as policyengine-core's loader keeps them."""


_Loader.add_constructor("tag:yaml.org,2002:timestamp", lambda loader, node: node.value)


def _load(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return yaml.load(f, Loader=_Loader)


class ParameterAtInstant:
    __slots__ = ("instant_str", "value")

    def __init__(self, instant_str: str, value: Any):
        self.instant_str = instant_str
        self.value = value


class Parameter:
    def __init__(self, name: str, data: dict[str, Any]):
        self.name = name
        self.metadata: dict[str, Any] = {}
        if "values" in data:
            self.metadata.update(data.get("metadata") or {})
            for key in LEGACY_KEYS:
                if key in data and key not in self.metadata:
                    self.metadata[key] = data[key]
            values = data["values"] or {}
        else:
            values = data
        out = []
        for instant, info in values.items():
            instant = str(instant)
            if not INSTANT.match(instant):
                raise ValueError(f"{name}: {instant!r} is not a YYYY-MM-DD instant")
            if info == "expected" or (isinstance(info, dict) and info.get("expected")):
                continue  # an expected value is metadata in policyengine-core, not a value
            value = info["value"] if isinstance(info, dict) else info
            out.append(ParameterAtInstant(instant, value))
        self.values_list = sorted(out, key=lambda p: p.instant_str, reverse=True)  # core keeps newest first

    def descendants(self):
        return iter(())


class ParameterNode:
    def __init__(self, name: str, *, data: dict[str, Any] | None = None, directory: Path | None = None):
        self.name = name
        self.metadata: dict[str, Any] = {}
        self.children: dict[str, Any] = {}
        if directory is not None:
            for child in sorted(directory.iterdir(), key=lambda p: p.name):
                if child.is_file():
                    stem, ext = child.stem, child.suffix
                    if ext not in (".yaml", ".yml"):
                        continue
                    if stem == "index":
                        self.metadata.update((_load(child) or {}).get("metadata") or {})
                    else:
                        self.children[stem] = _parse(_join(name, stem), _load(child))
                elif child.is_dir():
                    self.children[child.name] = ParameterNode(_join(name, child.name), directory=child)
        else:
            data = data or {}
            self.metadata.update(data.get("metadata") or {})
            for key, value in data.items():
                if key in COMMON_KEYS:
                    continue
                self.children[str(key)] = _parse(_join(name, str(key)), value)

    def descendants(self):
        for child in self.children.values():
            yield child
            yield from child.descendants()


class ParameterScaleBracket(ParameterNode):
    pass


class ParameterScale:
    def __init__(self, name: str, data: dict[str, Any]):
        self.name = name
        self.metadata: dict[str, Any] = dict(data.get("metadata") or {})
        self.brackets = [ParameterScaleBracket(f"{name}[{i}]", data=b) for i, b in enumerate(data.get("brackets") or [])]
        uprating = self.metadata.get("uprating")
        threshold_uprating = self.metadata.get("threshold_uprating") or (
            uprating if self.metadata.get("uprate_thresholds") else None)
        for bracket in self.brackets:
            own = bracket.metadata.get("uprating", uprating)
            for key, child in bracket.children.items():
                if not isinstance(child, Parameter) or "uprating" in child.metadata:
                    continue
                if key in SCALE_VALUE_KEYS and own is not None:
                    child.metadata["uprating"] = own
                elif key == "threshold" and threshold_uprating is not None:
                    child.metadata["uprating"] = threshold_uprating

    def descendants(self):
        for bracket in self.brackets:
            yield bracket
            yield from bracket.descendants()

    def get_at_instant(self, instant: str) -> _ScaleAtInstant:
        rows = []
        for bracket in self.brackets:
            values = {key: _value_at(child, instant) for key, child in bracket.children.items()
                      if isinstance(child, Parameter)}
            rows.append(values)
        kind = self.metadata.get("type")
        if kind == "single_amount":
            mode = "single_amount"
        elif any("amount" in r for r in rows):
            mode = "marginal_amount"
        elif any("average_rate" in r for r in rows):
            mode = "linear_average_rate"
        else:
            mode = "marginal_rate"
        return _ScaleAtInstant(self.name, mode, rows)


class _ScaleAtInstant:
    """The three scale kinds a mapping row can evaluate with ``parameter_calc_value``, as policyengine-core's
    tax scales compute them; any other kind raises, and verify then lists the row as not checkable."""

    def __init__(self, name: str, mode: str, rows: list[dict[str, Any]]):
        self.name, self.mode = name, mode
        self.rows = [r for r in rows if r.get("threshold") is not None]

    def calc(self, x: float) -> float:
        x = float(x)
        if self.mode == "single_amount":
            out = 0.0
            for r in self.rows:
                if r.get("amount") is not None and x >= float(r["threshold"]):
                    out = float(r["amount"])
            return out
        if self.mode == "marginal_amount":
            return float(sum(float(r["amount"]) for r in self.rows
                             if r.get("amount") is not None and x >= float(r["threshold"])))
        if self.mode == "marginal_rate":
            total = 0.0
            for i, r in enumerate(self.rows):
                low = float(r["threshold"])
                high = float(self.rows[i + 1]["threshold"]) if i + 1 < len(self.rows) else float("inf")
                rate = float(r.get("rate") or 0.0) * float(r.get("base", 1.0) or 1.0)
                total += rate * max(0.0, min(x, high) - low)
            return total
        raise ValueError(f"{self.name}: offline calc does not evaluate a {self.mode} scale")


def _value_at(parameter: Parameter, instant: str):
    for p in parameter.values_list:  # newest first
        if p.instant_str <= instant:
            return p.value
    return None


def _join(prefix: str, name: str) -> str:
    return f"{prefix}.{name}" if prefix else name


def _parse(name: str, data: Any):
    if isinstance(data, dict) and "values" in data:
        return Parameter(name, data)
    if isinstance(data, dict) and "brackets" in data:
        return ParameterScale(name, data)
    if isinstance(data, dict) and data and all(INSTANT.match(str(k)) for k in data):
        return Parameter(name, data)
    if isinstance(data, dict):
        return ParameterNode(name, data=data)
    raise ValueError(f"{name}: a {type(data).__name__} is not a parameter, a scale or a node")


def _propagate(node) -> None:
    for item in [node, *node.descendants()]:
        if (getattr(item, "metadata", None) or {}).get("propagate_metadata_to_children"):
            meta = {k: v for k, v in item.metadata.items() if k not in NOT_PROPAGATED}
            for d in item.descendants():
                d.metadata.update(meta)


class OfflineParameters:
    """The parameter tree under ``root`` (``.../policyengine_us/parameters``), loaded lazily by top branch."""

    def __init__(self, root: str | Path, version: str | None = None, backdate_to: str | None = "2015-01-01"):
        self.root = Path(root)
        if not self.root.is_dir():
            raise ValueError(f"{self.root}: not a PolicyEngine parameters directory")
        self.version = version
        self.backdate_to = backdate_to
        self._branches: dict[str, Any] = {}

    def _branch(self, name: str):
        if name not in self._branches:
            path = self.root / name
            if path.is_dir():
                node = ParameterNode(name, directory=path)
            elif path.with_suffix(".yaml").is_file():
                node = _parse(name, _load(path.with_suffix(".yaml")))
            else:
                raise KeyError(f"no parameter {name}")
            _propagate(node)
            if self.backdate_to:
                for leaf in [node, *node.descendants()]:
                    if isinstance(leaf, Parameter) and leaf.values_list:
                        earliest = leaf.values_list[-1]
                        if self.backdate_to < earliest.instant_str:
                            leaf.values_list.append(ParameterAtInstant(self.backdate_to, earliest.value))
            self._branches[name] = node
        return self._branches[name]

    def get_parameter(self, path: str):
        """The node at a dotted path, as policyengine-core's ``get_parameter``; bracket indexes as ``[i]``."""
        head, *rest = path.split(".")
        node = self._branch(head)
        for part in rest:
            m = re.fullmatch(r"([^\[\]]+)((?:\[\d+\])*)", part)
            if m is None:
                raise KeyError(f"{path}: cannot read part {part!r}")
            key, indexes = m.group(1), [int(i) for i in re.findall(r"\[(\d+)\]", m.group(2))]
            children = getattr(node, "children", None)
            if children is None or key not in children:
                raise KeyError(f"{path}: no {key!r} under {node.name}")
            node = children[key]
            for i in indexes:
                brackets = getattr(node, "brackets", None)
                if brackets is None or not 0 <= i < len(brackets):
                    raise KeyError(f"{path}: no bracket {i} under {node.name}")
                node = brackets[i]
        return node

    def explicit_until(self, leaves: list[Parameter]) -> str | None:
        """For leaves PolicyEngine uprates at run time, the last explicit instant they share (the earliest
        of their last explicit instants); None when none is uprated."""
        ends = [max(p.instant_str for p in leaf.values_list) for leaf in leaves
                if leaf.metadata.get("uprating") is not None and leaf.values_list]
        return min(ends) if ends else None
