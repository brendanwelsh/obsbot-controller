"""DirectShow / kernel-streaming plumbing for UVC camera control on Windows.

Two channels to the camera, both through the same DirectShow filter:
  - IAMCameraControl: standard UVC pan/tilt/zoom (absolute, degrees / units)
  - IKsControl on the extension-unit topology node: vendor V3 frames
    (AI tracking toggle, gimbal speed moves, recenter, wake/sleep)
"""
from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, c_long, c_ulong, c_void_p, c_wchar_p
from dataclasses import dataclass

from comtypes import COMMETHOD, GUID, HRESULT, IUnknown, COMError
from pygrabber.dshow_graph import SystemDeviceEnum, DeviceCategories

# --- IAMCameraControl (standard UVC PTZ) -----------------------------------

CAM_PAN = 0
CAM_TILT = 1
CAM_ROLL = 2
CAM_ZOOM = 3
CAM_FLAGS_MANUAL = 0x2


class IAMCameraControl(IUnknown):
    _iid_ = GUID("{C6E13370-30AC-11d0-A18C-00A0C9118956}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetRange",
                  (["in"], c_long, "prop"),
                  (["out"], POINTER(c_long), "pMin"),
                  (["out"], POINTER(c_long), "pMax"),
                  (["out"], POINTER(c_long), "pStep"),
                  (["out"], POINTER(c_long), "pDefault"),
                  (["out"], POINTER(c_long), "pCaps")),
        COMMETHOD([], HRESULT, "Set",
                  (["in"], c_long, "prop"),
                  (["in"], c_long, "value"),
                  (["in"], c_long, "flags")),
        COMMETHOD([], HRESULT, "Get",
                  (["in"], c_long, "prop"),
                  (["out"], POINTER(c_long), "pValue"),
                  (["out"], POINTER(c_long), "pFlags")),
    ]


class IAMVideoProcAmp(IUnknown):
    _iid_ = GUID("{C6E13360-30AC-11d0-A18C-00A0C9118956}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetRange",
                  (["in"], c_long, "prop"),
                  (["out"], POINTER(c_long), "pMin"),
                  (["out"], POINTER(c_long), "pMax"),
                  (["out"], POINTER(c_long), "pStep"),
                  (["out"], POINTER(c_long), "pDefault"),
                  (["out"], POINTER(c_long), "pCaps")),
        COMMETHOD([], HRESULT, "Set",
                  (["in"], c_long, "prop"),
                  (["in"], c_long, "value"),
                  (["in"], c_long, "flags")),
        COMMETHOD([], HRESULT, "Get",
                  (["in"], c_long, "prop"),
                  (["out"], POINTER(c_long), "pValue"),
                  (["out"], POINTER(c_long), "pFlags")),
    ]


# VideoProcAmp property ids
PROC_BRIGHTNESS = 0
PROC_CONTRAST = 1
PROC_HUE = 2
PROC_SATURATION = 3
PROC_SHARPNESS = 4
PROC_GAMMA = 5
PROC_WHITE_BALANCE = 7
PROC_BACKLIGHT = 8
PROC_GAIN = 9
PROC_POWERLINE = 10      # anti-flicker
PROC_DIGITAL_MULT = 11
PROC_WB_COMPONENT = 13   # white-balance mode selector on this camera
FLAGS_AUTO = 0x1
FLAGS_MANUAL = 0x2


# --- Kernel streaming: XU node access --------------------------------------

class KSTOPOLOGY_CONNECTION(ctypes.Structure):
    _fields_ = [("FromNode", c_ulong), ("FromNodePin", c_ulong),
                ("ToNode", c_ulong), ("ToNodePin", c_ulong)]


class IKsControl(IUnknown):
    _iid_ = GUID("{28F54685-06FD-11D2-B27A-00A0C9223196}")
    _methods_ = [
        COMMETHOD([], HRESULT, "KsProperty",
                  (["in"], c_void_p, "Property"),
                  (["in"], c_ulong, "PropertyLength"),
                  (["in"], c_void_p, "PropertyData"),
                  (["in"], c_ulong, "DataLength"),
                  (["out"], POINTER(c_ulong), "BytesReturned")),
        COMMETHOD([], HRESULT, "KsMethod",
                  (["in"], c_void_p, "Method"),
                  (["in"], c_ulong, "MethodLength"),
                  (["in"], c_void_p, "MethodData"),
                  (["in"], c_ulong, "DataLength"),
                  (["out"], POINTER(c_ulong), "BytesReturned")),
        COMMETHOD([], HRESULT, "KsEvent",
                  (["in"], c_void_p, "Event"),
                  (["in"], c_ulong, "EventLength"),
                  (["in"], c_void_p, "EventData"),
                  (["in"], c_ulong, "DataLength"),
                  (["out"], POINTER(c_ulong), "BytesReturned")),
    ]


class IKsTopologyInfo(IUnknown):
    _iid_ = GUID("{720D4AC0-7533-11D0-A5D6-28DB04C10000}")
    _methods_ = [
        COMMETHOD([], HRESULT, "get_NumCategories", (["out"], POINTER(c_ulong), "n")),
        COMMETHOD([], HRESULT, "get_Category",
                  (["in"], c_ulong, "index"), (["out"], POINTER(GUID), "category")),
        COMMETHOD([], HRESULT, "get_NumConnections", (["out"], POINTER(c_ulong), "n")),
        COMMETHOD([], HRESULT, "get_ConnectionInfo",
                  (["in"], c_ulong, "index"),
                  (["out"], POINTER(KSTOPOLOGY_CONNECTION), "info")),
        COMMETHOD([], HRESULT, "get_NodeName",
                  (["in"], c_ulong, "nodeId"), (["in"], c_wchar_p, "name"),
                  (["in"], c_ulong, "bufSize"), (["out"], POINTER(c_ulong), "nameLen")),
        COMMETHOD([], HRESULT, "get_NumNodes", (["out"], POINTER(c_ulong), "n")),
        COMMETHOD([], HRESULT, "get_NodeType",
                  (["in"], c_ulong, "nodeId"), (["out"], POINTER(GUID), "nodeType")),
        COMMETHOD([], HRESULT, "CreateNodeInstance",
                  (["in"], c_ulong, "nodeId"), (["in"], POINTER(GUID), "riid"),
                  (["out"], POINTER(c_void_p), "obj")),
    ]


class KSPROPERTY(ctypes.Structure):
    _fields_ = [("Set", GUID), ("Id", c_ulong), ("Flags", c_ulong)]


class KSP_NODE(ctypes.Structure):
    _fields_ = [("Property", KSPROPERTY), ("NodeId", c_ulong), ("Reserved", c_ulong)]


KSPROPERTY_TYPE_GET = 0x1
KSPROPERTY_TYPE_SET = 0x2
KSPROPERTY_TYPE_TOPOLOGY = 0x10000000

KSNODETYPE_DEV_SPECIFIC = GUID("{941C7AC0-C559-11D0-8A2B-00A0C9255AC1}")
# XU descriptor GUID observed on Tiny 2; used as the KS property-set GUID.
OBSBOT_XU_GUID = GUID("{9A1E7291-6843-4683-6D92-39BC7906EE49}")
ERROR_SET_NOT_FOUND_HR = -2147023726  # 0x80070492 as signed


def list_video_devices() -> list[str]:
    sde = SystemDeviceEnum()
    return sde.get_available_filters(DeviceCategories.VideoInputDevice)


@dataclass
class XuChannel:
    ks: object          # IKsControl
    node_id: int
    set_guid: GUID

    def send(self, frame: bytes) -> None:
        self.set_raw(2, frame)  # selector 2 = framed vendor commands

    def set_raw(self, selector: int, data: bytes) -> None:
        ksp = KSP_NODE()
        ksp.Property.Set = self.set_guid
        ksp.Property.Id = selector
        ksp.Property.Flags = KSPROPERTY_TYPE_SET | KSPROPERTY_TYPE_TOPOLOGY
        ksp.NodeId = self.node_id
        buf = (ctypes.c_char * len(data)).from_buffer_copy(data)
        self.ks.KsProperty(byref(ksp), ctypes.sizeof(ksp), buf, len(data))

    def get(self, selector: int, length: int = 60) -> bytes:
        ksp = KSP_NODE()
        ksp.Property.Set = self.set_guid
        ksp.Property.Id = selector
        ksp.Property.Flags = KSPROPERTY_TYPE_GET | KSPROPERTY_TYPE_TOPOLOGY
        ksp.NodeId = self.node_id
        buf = (ctypes.c_char * length)()
        self.ks.KsProperty(byref(ksp), ctypes.sizeof(ksp), buf, length)
        return bytes(buf)


class CameraDevice:
    """A bound DirectShow video capture filter with UVC + XU access."""

    def __init__(self, name_match: str):
        sde = SystemDeviceEnum()
        names = sde.get_available_filters(DeviceCategories.VideoInputDevice)
        matches = [i for i, n in enumerate(names)
                   if name_match.lower() in n.lower() and "virtual" not in n.lower()]
        if not matches:
            raise RuntimeError(
                f"No video device matching {name_match!r}. Found: {names}")
        self.index = matches[0]
        self.name = names[self.index]
        self.filter, _ = sde.get_filter_by_index(
            DeviceCategories.VideoInputDevice, self.index)
        self.cam_ctrl = self.filter.QueryInterface(IAMCameraControl)
        try:
            self.proc_amp = self.filter.QueryInterface(IAMVideoProcAmp)
        except COMError:
            self.proc_amp = None
        self.xu = self._open_xu()

    def _open_xu(self) -> XuChannel | None:
        try:
            topo = self.filter.QueryInterface(IKsTopologyInfo)
        except COMError:
            return None
        n = topo.get_NumNodes()
        candidates: list[tuple[int, GUID]] = []
        for i in range(n):
            try:
                t = topo.get_NodeType(i)
            except COMError:
                continue
            if t == KSNODETYPE_DEV_SPECIFIC:
                # Property-set GUID is the XU descriptor GUID, not the node type.
                candidates.append((i, OBSBOT_XU_GUID))
            elif t == OBSBOT_XU_GUID:
                candidates.append((i, OBSBOT_XU_GUID))
        for node_id, set_guid in candidates:
            ks = self._ks_for_node(topo, node_id)
            if ks is None:
                continue
            chan = XuChannel(ks=ks, node_id=node_id, set_guid=set_guid)
            try:
                chan.get(6)  # flat status selector — harmless read probe
                return chan
            except COMError:
                # Some drivers only dispatch node properties via the filter's
                # own IKsControl.
                try:
                    filter_ks = self.filter.QueryInterface(IKsControl)
                    chan = XuChannel(ks=filter_ks, node_id=node_id, set_guid=set_guid)
                    chan.get(6)
                    return chan
                except COMError:
                    continue
        return None

    @staticmethod
    def _ks_for_node(topo, node_id: int):
        try:
            iid = GUID(str(IKsControl._iid_))
            obj = topo.CreateNodeInstance(node_id, byref(iid))
            return ctypes.cast(obj, POINTER(IKsControl))
        except COMError:
            return None

    # -- standard UVC -------------------------------------------------------

    def get_range(self, prop: int) -> tuple[int, int, int, int]:
        lo, hi, step, default, _caps = self.cam_ctrl.GetRange(prop)
        return lo, hi, step, default

    def get(self, prop: int) -> int:
        value, _flags = self.cam_ctrl.Get(prop)
        return value

    def set(self, prop: int, value: int) -> None:
        self.cam_ctrl.Set(prop, int(value), CAM_FLAGS_MANUAL)
