###############################################################################
# Reading/Writing/Modifying RML files
from decimal import Decimal, InvalidOperation

from . import xmltools as xml
from .xmltools import XmlAttributedNameElement, XmlElement

# RML 2.0 stores the parameters of an object or group in chapters instead of
# directly below the owner. RML 1.x files use direct <param> children. Both
# layouts (and unambiguous mixtures) are accepted.
PARAMETER_CHAPTERS = (
    "placement",
    "opticalSurfaceProperties",
    "opticalSourceProperties",
)
SOURCE_CHAPTER = "opticalSourceProperties"


class AmbiguousParameterError(ValueError):
    """A parameter ID occurs in more than one place of the same owner."""


###############################################################################
class BeamlineElement(XmlAttributedNameElement):
    """The <beamline> node.

    Attribute access ``beamline.<name>`` finds direct children (objects and
    groups) by name and, if there is no direct match, a uniquely named object
    or group nested in a group.
    """

    def __init__(self, name: str, attributes: dict, **kwargs):
        super().__init__("name", name, attributes, **kwargs)

    def __getattr__(self, key):
        try:
            return super().__getattr__(key)
        except AttributeError:
            pass
        matches = [x for x in self.owners() if x.get_attribute("name") == key]
        if len(matches) == 1:
            return matches[0]
        if matches:
            return matches
        raise AttributeError("'%s' has no attribute '%s'" % (self._name, key))

    def __dir__(self):
        return [x.get_attribute("name") for x in self.owners()]

    def objects(self):
        """Return all objects in trace order (depth-first through groups)."""
        return list(_iter_objects(self))

    def groups(self):
        """Return all groups, depth-first."""
        return [x for x in _iter_owners(self) if isinstance(x, GroupElement)]

    def owners(self):
        """Return all objects and groups, depth-first, groups before their members."""
        return list(_iter_owners(self))


def _iter_objects(container):
    for child in container.children():
        if isinstance(child, ObjectElement):
            yield child
        elif isinstance(child, GroupElement):
            yield from _iter_objects(child)


def _iter_owners(container):
    for child in container.children():
        if isinstance(child, (ObjectElement, GroupElement)):
            yield child
            if isinstance(child, GroupElement):
                yield from _iter_owners(child)


###############################################################################
class _ParameterOwnerMixin:
    """Parameter lookup shared by objects and groups."""

    def _parameter_containers(self):
        yield self
        for child in self.children():
            if isinstance(child, ChapterElement):
                yield child

    def parameters(self):
        """Return the owner's own parameters, direct and in chapters, in file order."""
        result = []
        for child in self.children():
            if isinstance(child, ParamElement):
                result.append(child)
            elif isinstance(child, ChapterElement):
                result.extend(
                    c for c in child.children() if isinstance(c, ParamElement)
                )
        return result

    def _find_parameter(self, key):
        """Return the parameter(s) with ``id == key`` or ``None``.

        Repeated IDs within one container are returned as a list (as before).
        The same ID in two containers is ambiguous.
        """
        found = []
        for container in self._parameter_containers():
            matches = [
                c
                for c in container.children()
                if isinstance(c, ParamElement) and c.get_attribute("id") == key
            ]
            if matches:
                found.append(matches)
        if not found:
            return None
        if len(found) > 1:
            raise AmbiguousParameterError(
                f"Parameter '{key}' of '{self.get_attribute('name')}' occurs in more than "
                "one chapter"
            )
        matches = found[0]
        return matches[0] if len(matches) == 1 else matches

    def get_full_path(self):
        # Object and group names are addressed flat below the beamline, like
        # RAY-UI's element addresses; groups do not appear in the path.
        parent = self._parent
        while parent is not None and not isinstance(parent, BeamlineElement):
            parent = parent._parent
        if parent is None:
            return super().get_full_path()
        return parent.get_full_path() + "." + str(self.get_attribute("name"))

    def resolvable_name(self):
        return self.get_attribute("name")


###############################################################################
class GroupElement(_ParameterOwnerMixin, XmlAttributedNameElement):
    """A <group> (RML 2.0).

    ``group.<name>`` finds a member by name, otherwise one of the group's own
    parameters by ID.
    """

    def __init__(self, name: str, attributes: dict, **kwargs):
        super().__init__("name", name, attributes, **kwargs)

    def __getattr__(self, key):
        members = [x for x in self.members() if x.get_attribute("name") == key]
        if members:
            result = members[0] if len(members) == 1 else members
        else:
            result = self._find_parameter(key)
        if result is None:
            raise AttributeError("'%s' has no attribute '%s'" % (self._name, key))
        self.__dict__[key] = result
        return result

    def __dir__(self):
        names = [x.get_attribute("name") for x in self.members()]
        return names + [p.get_attribute("id") for p in self.parameters()]

    def members(self):
        """Direct members (objects and groups) in file order."""
        return [
            x for x in self.children() if isinstance(x, (ObjectElement, GroupElement))
        ]

    def objects(self):
        """All objects of the group in trace order."""
        return list(_iter_objects(self))


###############################################################################
class ChapterElement(XmlAttributedNameElement):
    """A parameter chapter such as <placement>; transparent in parameter paths."""

    def __init__(self, name: str, attributes: dict, **kwargs):
        super().__init__("id", name, attributes, **kwargs)

    def get_full_path(self):
        return self._parent.get_full_path()


###############################################################################
class TracingElement(XmlAttributedNameElement):
    """The document-level <tracing> node of RML 2.0 (holds ``numberRays``)."""

    def __init__(self, name: str, attributes: dict, **kwargs):
        super().__init__("id", name, attributes, **kwargs)


###############################################################################
class ModelElement(XmlElement):
    """Typed model or surface. Paths are relative to this node."""

    def resolvable_name(self):
        return self.name()

    def parameter(self, path: str):
        """Resolve e.g. emission/spectralSelection/photonEnergy without flattening."""
        *steps, key = path.split("/")
        nodes = [self]
        for step in steps:
            nodes = [child for node in nodes for child in node.get_elements(step)]
        matches = [
            p for node in nodes for p in node.get_elements("param") if p["id"] == key
        ]
        if not matches:
            raise KeyError(path)
        if len(matches) > 1:
            raise AmbiguousParameterError(path)
        return matches[0]

    def surface(self, surface_id: str):
        """Select one geometry surface by its document-local ID."""
        surfaces = [
            surface
            for geometry in self.get_elements("geometry")
            for surface in geometry.get_elements("opticalSurface")
            if surface.attributes().original()["id"] == surface_id
        ]
        if len(surfaces) != 1:
            raise KeyError(surface_id)
        return surfaces[0]


class ObjectElement(_ParameterOwnerMixin, XmlAttributedNameElement):
    _BOOLEAN_TOGGLES = {
        "reflectivity_enabled": {
            "param": "reflectivityType",
            "true_value": "1",
            "false_value": "0",
            "true_comment": "DerivedbyMaterial",
            "false_comment": "100%",
        },
        "slope_error_enabled": {
            "param": "slopeError",
            "true_value": "0",
            "false_value": "1",
            "true_comment": "Yes",
            "false_comment": "No",
        },
        "alignment_error_enabled": {
            "param": "alignmentError",
            "true_value": "0",
            "false_value": "1",
            "true_comment": "Yes",
            "false_comment": "No",
        },
    }

    def __init__(self, name: str, attributes: dict, **kwargs):
        super().__init__("id", name, attributes, **kwargs)

    def __getattr__(self, key):
        if key in ("sourceModel", "opticalModel") and self.get_elements(key):
            return XmlElement.__getattr__(self, key)
        if key in self._BOOLEAN_TOGGLES:
            return object.__getattribute__(self, key)
        if key == "numberRays":
            central = self._central_number_rays()
            if central is not None:
                return central
        result = self._find_parameter(key)
        if result is None:
            raise AttributeError("'%s' has no attribute '%s'" % (self._name, key))
        self.__dict__[key] = result
        return result

    def __dir__(self):
        names = [p.get_attribute("id") for p in self.parameters()]
        if "numberRays" not in names and self._central_number_rays() is not None:
            names.append("numberRays")
        return names

    def is_source(self) -> bool:
        """True for light sources: RML 2.0 source chapter or a local ``numberRays``."""
        if self.get_elements("sourceModel") or any(
            isinstance(c, ChapterElement) and c.name() == SOURCE_CHAPTER
            for c in self.children()
        ):
            return True
        return self._find_parameter("numberRays") is not None

    def _central_number_rays(self):
        """``lab/tracing/numberRays`` if this object is a source and it exists.

        Like RAY-UI, the source's ``numberRays`` is an alias of the central
        value, which wins over a source-local value.
        """
        node = self._parent
        while node is not None and node.name() != "lab":
            node = node._parent
        if node is None:
            return None
        tracing = [c for c in node.children() if isinstance(c, TracingElement)]
        if not tracing:
            return None
        params = [
            c
            for c in tracing[0].children()
            if isinstance(c, ParamElement) and c.get_attribute("id") == "numberRays"
        ]
        if len(params) != 1 or not self.is_source():
            return None
        return params[0]

    def _require_toggle_param(self, param_name: str):
        if not hasattr(self, param_name):
            element_name = self.resolvable_name()
            raise AttributeError(
                f"Beamline element '{element_name}' does not define '{param_name}' in the RML"
            )
        return getattr(self, param_name)

    def _toggle_spec(self, property_name: str):
        return self._BOOLEAN_TOGGLES[property_name]

    def _read_boolean_toggle(self, property_name: str) -> bool:
        spec = self._toggle_spec(property_name)
        param_name = spec["param"]
        param = self._require_toggle_param(param_name)
        value = str(param.cdata).strip()
        if value == spec["true_value"]:
            return True
        if value == spec["false_value"]:
            return False

        comment = str(param.attributes().get("comment", "")).strip().lower()
        if comment == spec["true_comment"].lower():
            return True
        if comment == spec["false_comment"].lower():
            return False
        raise ValueError(
            f"Beamline element '{self.resolvable_name()}' has unsupported '{param_name}' value "
            f"'{param.cdata}'"
        )

    def _write_boolean_toggle(self, property_name: str, enabled: bool) -> None:
        if not isinstance(enabled, bool):
            raise TypeError(
                f"{property_name} expects a bool, got {type(enabled).__name__}"
            )

        spec = self._toggle_spec(property_name)
        param_name = spec["param"]
        param = self._require_toggle_param(param_name)
        param.attributes()["comment"] = (
            spec["true_comment"] if enabled else spec["false_comment"]
        )
        param.cdata = spec["true_value"] if enabled else spec["false_value"]

    @property
    def reflectivity_enabled(self) -> bool:
        return self._read_boolean_toggle("reflectivity_enabled")

    @reflectivity_enabled.setter
    def reflectivity_enabled(self, enabled: bool) -> None:
        self._write_boolean_toggle("reflectivity_enabled", enabled)

    @property
    def slope_error_enabled(self) -> bool:
        return self._read_boolean_toggle("slope_error_enabled")

    @slope_error_enabled.setter
    def slope_error_enabled(self, enabled: bool) -> None:
        self._write_boolean_toggle("slope_error_enabled", enabled)

    @property
    def alignment_error_enabled(self) -> bool:
        return self._read_boolean_toggle("alignment_error_enabled")

    @alignment_error_enabled.setter
    def alignment_error_enabled(self, enabled: bool) -> None:
        self._write_boolean_toggle("alignment_error_enabled", enabled)


###############################################################################
class ParamElement(XmlElement):
    def __init__(self, name: str, attributes: dict, **kwargs):
        super().__init__(name, attributes, **kwargs)

    def __dir__(self):
        """enumerating child objects by its attibute name"""
        children_names = [x._name for x in self._children]
        attr_name = list(self._attributes.keys())
        return children_names + attr_name + ["cdata"]

    def resolvable_name(self):
        param_id = self.get_attribute("id")
        return param_id if param_id is not None else super().resolvable_name()

    def is_readout(self) -> bool:
        """Derived ``world*`` frames are written by RAY-UI and must not be set."""
        param_id = self.get_attribute("id") or ""
        return param_id.startswith("world")

    def __getattr__(self, key):
        matching_children = [x for x in self._children if x._name == key]
        if key in self._attributes:
            matching_children.append(self._attributes[key])
        if matching_children:
            if len(matching_children) == 1:
                self.__dict__[key] = matching_children[0]
                return matching_children[0]
            else:
                self.__dict__[key] = matching_children
                return matching_children
        else:
            raise AttributeError("'%s' has no attribute '%s'" % (self._name, key))


###############################################################################
def _check_count(value):
    try:
        count = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid numberRays") from exc
    if (
        not count.is_finite()
        or not 0 <= count <= 2147483647
        or count != count.to_integral_value()
    ):
        raise ValueError("numberRays must be an integer in [0, 2147483647]")


class RMLFile:
    """Read/Write wrapper for the Ray RML files

    Args:
            filename (str, optional): path to rml file. Defaults to None.
            template (str, optional): path to rml file to use as template.
                                      Defaults to None.
    """

    def __init__(self, filename: str = None, /, template: str = None) -> None:
        """
        Args:
            filename (str, optional): path to rml file. Defaults to None.
            template (str, optional): path to rml file to use as template.
                                      Defaults to None.
        """
        self._filename = filename
        self._template = template if template is not None else filename
        self.__known_classes = _known_classes()
        self.read()

    @property
    def template(self):
        return self._template

    @property
    def filename(self):
        return self._filename

    @filename.setter
    def filename(self, value):
        self._filename = value

    ###################################
    def read(self, file: str = None):
        """Read rml file

        Args:
            file (str, optional): file name to read.
                If set to None will use template file name defined during
                initilizatino of the class. Defaults to None.
        """
        if file is None:
            file = self._template
        root = xml.parse(file, known_classes=self.__known_classes)
        lab = root.lab
        beamline = getattr(lab, "beamline", None)
        component = getattr(lab, "component", None)
        if (beamline is None) == (component is None) or isinstance(
            beamline or component, list
        ):
            raise ValueError("Expected exactly one beamline or component")
        self._validate_tracing(lab)
        self._root = root
        self.beamline = beamline
        self.component = component
        self.tracing = getattr(lab, "tracing", None)

    @staticmethod
    def _validate_tracing(lab):
        versions = lab.get_elements("version")
        if not versions or versions[0].cdata.strip() != "2.0.0":
            return
        blocks = lab.get_elements("tracing")
        if lab.get_elements("component"):
            if blocks:
                raise ValueError("Components cannot contain tracing")
            return
        if len(blocks) != 1 or blocks[0].attributes():
            raise ValueError("Expected one tracing block without attributes")
        fields = blocks[0].children()
        ids = [p.attributes().original().get("id") for p in fields]
        if ids not in (["numberRays"], ["numberRays", "sourceRef"]):
            raise ValueError("Expected tracing numberRays and optional sourceRef")
        if any(
            not isinstance(p, ParamElement) or p.children() or len(p.attributes()) != 1
            for p in fields
        ):
            raise ValueError("Expected scalar tracing parameters with only an id")
        _check_count(fields[0].cdata)

    def validate_tracing(self):
        """Check the RML 2.0.0 tracing block, including edits made via cdata."""
        self._validate_tracing(self._root.lab)

    def set_number_rays(self, count: int):
        """Set the central count or its legacy source-local equivalent."""
        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError("numberRays must be an integer")
        _check_count(count)
        param = self.number_rays()
        if param is None:
            raise ValueError("No numberRays parameter")
        param.cdata = str(count)

    @property
    def version(self) -> str:
        """Content of ``<lab><version>`` (empty if absent)."""
        versions = self._root.lab.get_elements("version")
        return versions[0].cdata.strip() if versions else ""

    def number_rays(self):
        """Return the ``numberRays`` parameter that RAY-UI uses for tracing.

        ``lab/tracing/numberRays`` (RML 2.0) wins; otherwise the first source's
        own ``numberRays`` (RML 1.x). ``None`` if neither exists.
        """
        if self.tracing is not None:
            params = [
                c
                for c in self.tracing.children()
                if isinstance(c, ParamElement) and c.get_attribute("id") == "numberRays"
            ]
            if params:
                return params[0]
        for oe in (self.beamline or self.component).objects():
            if oe.is_source():
                param = oe._find_parameter("numberRays")
                if param is not None:
                    return param
        return None

    def sources(self):
        """Return all light sources in trace order."""
        return [
            oe for oe in (self.beamline or self.component).objects() if oe.is_source()
        ]

    def xml(self):
        self.validate_tracing()
        return xml.serialize(self._root).strip()

    def write(self, file: str = None):
        """Write the rml to :code:`file`

        Args:
            file (str, optional): filename . Defaults to None.
        """
        if file is None:
            file = self._filename
        content = self.xml()
        with open(file, "w", encoding="utf-8") as f:
            f.write(content)

    def __str__(self) -> str:
        return f"RMLFile('{self._filename}',template='{self._template}')"

    def __repr__(self) -> str:
        return f"RMLFile('{self._filename}',template='{self._template}')"


###############################################################################
# test function for the data parsing
def _known_classes():
    classes = {
        "beamline": BeamlineElement,
        "component": BeamlineElement,
        "sourceModel": ModelElement,
        "opticalModel": ModelElement,
        "opticalSurface": ModelElement,
        "object": ObjectElement,
        "group": GroupElement,
        "param": ParamElement,
        "tracing": TracingElement,
    }
    for chapter in PARAMETER_CHAPTERS:
        classes[chapter] = ChapterElement
    return classes


def parse(filename: str):
    xml.parse(filename, known_classes=_known_classes())
