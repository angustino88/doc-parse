"""The lists as somebody in a project fills them in: plain words instead of names of AUTOSAR.

    DID | DID name | Description | Signal | Start byte | Length (byte) | Access | Read: Extended | …

`Faults` and `Items` know lists with a column for each attribute, and everything about them. A
form is only another way to write the same. It has the columns that a project decides about, and
turns each cell into what these two understand, and back:

    Yes, No               true, false
    Check at next halt    DEM_SEVERITY_CHECK_AT_NEXT_HALT
    2, or 12 bit          16, or 12, for a length in bits
    x below “Read: All”   no session at all, because AUTOSAR does not check it then
    Start response        which of the containers for signals a routine has this one in

What an attribute is called depends on the version of AUTOSAR, so a column has several names for
it, and the first one that the files use counts. Other columns go through as they are. So a list
can also have names of AUTOSAR.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import cached_property
from os.path import commonprefix

from app.arxml import faults as faults_
from app.arxml import ids
from app.arxml.attributes import plain
from app.arxml.faults import Faults
from app.arxml.lists import ABOUT, LIKE, NAME, NOTHING, Items
from app.errors import ToolError


@dataclass(frozen=True)
class Column:
    title: str
    group: str
    hint: str
    kind: str = "text"
    of: str = ""  # the attributes that it can be, the best one first
    example: str = ""
    need: bool = False  # a new one is not complete without it
    only: bool = False  # there if the files have it, or something that it can name
    line: bool = False  # for each signal, and not for the whole
    more: bool = False  # few need it, so it is folded
    also: str = ""  # other titles for it, without spaces
    width: int = 14


@dataclass(frozen=True)
class Way:
    """What somebody can do in some sessions, and with some security levels."""

    title: str
    sessions: str
    security: str
    container: str = ""  # that is there if it is possible at all
    only: bool = False


@dataclass(frozen=True)
class Form:
    title: str  # of the sheet
    what: str
    columns: tuple[Column, ...]
    ways: tuple[Way, ...] = ()
    lines: tuple[tuple[str, str], ...] = ()  # containers that one can have several of
    fixed: int = 1  # columns that stay at the left
    text: str = ""


def _c(title: str, group: str, hint: str, kind: str = "text", of: str = "", **more) -> Column:
    return Column(title, group, hint, kind, of, **more)


_LIKE = _c(
    "Same as", "New ones", "Only for a new one: take all that is empty from this one. Else the "
    "most similar one is taken.", LIKE, width=24,
)  # fmt: skip
_COUNTER, _TIME = "DemDebounceCounter", "DemDebounceTime"
_AUTHORIZATION = "DcmDspCommonAuthorization"


def _way(title: str, name: str) -> Way:
    above = f"DcmDsp{name}CommonAuthorizationRef"
    return Way(title, f"{above}/{_AUTHORIZATION}SessionRef",
               f"{above}/{_AUTHORIZATION}SecurityLevelRef", only=True)  # fmt: skip


# Attributes of a fault that few projects need: group, title, what to write, kind, name, width
_EVENT, _DTC, _CALLS, _OBD = "More: event", "More: DTC", "More: callbacks", "More: OBD and J1939"
_RARE = (
    (_EVENT, "Available in variant", "Not for each variant", "yes", "DemEventAvailableInVariant",
     12),
    (_EVENT, "Confirmed after can change", "While the software runs", "yes",
     "DemEventConfirmationThresholdCounterAdaptable", 14),
    (_EVENT, "Confirmed after (old name)", "Cycles with a failure, in AUTOSAR 4.2", "text",
     "DemEventFailureCycleCounterThreshold", 14),
    (_EVENT, "Reported before start", "Before or after Dem_Init", "enum", "DemReportBehavior", 14),
    (_EVENT, "Reporting", "How a failed test is taken over", "enum", "DemEventReportingType", 28),
    (_EVENT, "Collect freeze frame early", "Before the fault is final", "yes",
     "DemFFPrestorageSupported", 14),
    (_EVENT, "Keep early one in NvM", "", "yes", "DemFFPrestorageInNvm", 13),
    (_EVENT, "Component", "That the fault belongs to", "ref", "DemComponentClassRef", 20),
    (_EVENT, "Priority in component", "1 is the highest", "text", "DemComponentPriority", 12),
    (_EVENT, "Causality delay (s)", "", "text", "DemCausalityDelayTime", 11),
    (_EVENT, "Associated number", "", "text", "DemEventAssociatedIdentification", 12),
    (_EVENT, "Keep counter in NvM", "Of debouncing", "yes", f"{_COUNTER}Storage", 13),
    (_EVENT, "Store freeze frame at", "Value of the counter", "text",
     "DemCounterBasedFdcThresholdStorageValue", 13),
    (_CALLS, "Function: may be cleared", "C function that allows it", "text",
     "DemCallbackClearEventAllowedFnc", 26),
    (_CALLS, "If it may not be cleared", "What is cleared anyway", "enum",
     "DemClearEventAllowedBehavior", 24),
    (_CALLS, "Function: data changed", "C function", "text", "DemCallbackEventDataChangedFnc", 26),
    (_CALLS, "Function: status changed", "C function", "text",
     "DemCallbackEventStatusChangedFnc", 26),
    (_CALLS, "Function: UDS status changed", "C function", "text",
     "DemCallbackEventUdsStatusChangedFnc", 26),
    (_CALLS, "Function: monitor status changed", "C function", "text",
     "DemCallbackMonitorStatusChangedFnc", 26),
    (_CALLS, "Function: storage done", "C function", "text",
     "DemCallbackEventSyncStorageProcessedFnc", 26),
    (_CALLS, "Function: start monitor again", "C function", "text", "DemCallbackInitMForEFnc", 26),
    (_DTC, "Saved in NvM", "When", "enum", "DemNvStorageStrategy", 28),
    (_DTC, "Aging cycles for status bit", "For “failed since last clear”", "text",
     "DemAgingCycleCounterThresholdForTFSLC", 13),
    (_DTC, "Store fault at", "Value of the fault detection counter", "text",
     "DemEventMemoryEntryFdcThresholdStorageValue", 13),
    (_OBD, "OBD DTC", "", "ref", "DemObdDTCRef", 20),
    (_OBD, "OBD grouping", "Fault that stands for the group", "ref",
     "DemOBDGroupingAssociativeEventsRef", 20),
    (_OBD, "WWH-OBD class", "", "enum", "DemWWHOBDDTCClass", 12),
    (_OBD, "WWH-OBD freeze frame", "", "ref", "DemWWHOBDFreezeFrameClassRef", 20),
    (_OBD, "UDS-OBD freeze frame", "", "ref", "DemUDSOBDFreezeFrameClassRef", 20),
    (_OBD, "J1939 freeze frame", "", "ref", "DemJ1939FreezeFrameClassRef", 20),
    (_OBD, "J1939 expanded freeze frame", "", "ref", "DemJ1939ExpandedFreezeFrameClassRef", 20),
    (_OBD, "J1939 node", "", "ref", "DemJ1939DTC_J1939NodeRef", 20),
)  # fmt: skip

FORMS = {
    "faults": Form(
        "Faults", "fault", (
            _c("Fault name", "Fault", "Letters, digits and _", faults_.EVENT, need=True,
               example="OilPressure_Low", also="event eventname faultname fault", width=32),
            _c("Description", "Fault", "What is wrong, in your words", ABOUT,
               example="Oil pressure below the limit", also="faultdescription faulttext", width=36),
            _c("Event kind", "Fault", "Reported by an application (SWC) or by a BSW module", "text",
               "DemEventKind", example="SWC", width=10),
            _c("Available", "Fault", "No: it is there, but switched off", "yes",
               "DemEventAvailable", example="Yes", width=10),
            _c("DTC code", "DTC", "0xC10011 or U0100-11. Empty: no DTC", faults_.CODE,
               example="0xC10500", also="dtcnumber dtchex", width=13),
            _c("DTC name", "DTC", "If empty, it is made from the code", faults_.DTC,
               example="DTC_OilPressure", width=24),
            _c("Severity", "DTC", "", "enum", "DemDTCSeverity", example="Check at next halt",
               width=20),
            _c("Priority", "DTC", "1 is the highest", "text", "DemDTCPriority DemEventPriority",
               example="2", width=9),
            _c("Significance", "DTC", "A fault, or only something to know", "enum",
               "DemDTCSignificance DemEventSignificance", example="Fault", width=13),
            _c("Functional unit", "DTC", "Number, 0 to 255", "text", "DemDTCFunctionalUnit",
               example="16", width=11),
            _c("Stored in", "DTC", "Fault memory", "ref",
               "DemMemoryDestinationRef DemEventDestination", example="DemPrimaryMemory",
               also="faultmemory memory", width=20),
            _c("Save immediately", "DTC", "In NvM at once, and not only at shutdown", "yes",
               "DemImmediateNvStorage", example="No", width=13),
            _c("Operation cycle", "Detection", "When a test begins again", "ref",
               "DemOperationCycleRef", example="IgnitionCycle", width=18),
            _c("Enable conditions", "Detection", "Only tested if these are true", "ref",
               "DemEnableConditionGroupRef", example="Group_Driving", width=20),
            _c("Storage conditions", "Detection", "Only stored if these are true", "ref",
               "DemStorageConditionGroupRef", width=20),
            _c("Heals in same cycle", "Detection", "It can be passed again in the same cycle",
               "yes", "DemEventRecoverableInSameOperationCycle", example="Yes", width=12),
            _c("Debounce profile", "Debouncing", "Has the limits and steps", "ref",
               f"{_COUNTER}BasedClassRef", example="Debounce_Fast", only=True, width=20),
            _c("Fail limit", "Debouncing", "Counter, mostly 127", "text",
               f"{_COUNTER}FailedThreshold", example="127", width=9),
            _c("Pass limit", "Debouncing", "Counter, mostly -128", "text",
               f"{_COUNTER}PassedThreshold", example="-128", width=9),
            _c("Step up", "Debouncing", "Per failed test", "text", f"{_COUNTER}IncrementStepSize",
               example="64", width=9),
            _c("Step down", "Debouncing", "Per passed test", "text", f"{_COUNTER}DecrementStepSize",
               example="5", width=9),
            _c("Jump up", "Debouncing", "At the first failed test", "yes", f"{_COUNTER}JumpUp",
               example="Yes", width=9),
            _c("Jump up to", "Debouncing", "Counter", "text", f"{_COUNTER}JumpUpValue",
               example="0", width=9),
            _c("Jump down", "Debouncing", "At the first passed test", "yes", f"{_COUNTER}JumpDown",
               example="Yes", width=9),
            _c("Jump down to", "Debouncing", "Counter", "text", f"{_COUNTER}JumpDownValue",
               example="0", width=9),
            _c("Debounce time profile", "Debouncing", "Has the two times", "ref",
               f"{_TIME}BaseRef {_TIME}BasedClassRef", only=True, width=20),
            _c("Fail time (s)", "Debouncing", "Failed so long", "text", f"{_TIME}FailedThreshold",
               only=True, width=10),
            _c("Pass time (s)", "Debouncing", "Passed so long", "text", f"{_TIME}PassedThreshold",
               only=True, width=10),
            _c("If conditions are off", "Debouncing", "What the counter does then", "enum",
               "DemDebounceBehavior", example="Freeze", width=12),
            _c("Confirmed after", "Healing", "Cycles with a failure", "text",
               "DemEventConfirmationThreshold DemEventFailureCycleCounterThreshold", example="1",
               width=11),
            _c("Aging", "Healing", "Forget it after some good cycles", "yes", "DemAgingAllowed",
               example="Yes", width=9),
            _c("Aging cycles", "Healing", "How many", "text", "DemAgingCycleCounterThreshold",
               example="40", width=9),
            _c("Aging cycle", "Healing", "Which cycles are counted", "ref", "DemAgingCycleRef",
               example="IgnitionCycle", width=18),
            _c("Blocked functions", "Reaction", "FIDs, one in each line. Empty: blocks nothing",
               faults_.FUNCTIONS, example="Fid_EngineSpeed", also="functions fids fid", width=26),
            _c("Blocked when", "Reaction", "State of the fault", "mask", example="Last failed",
               width=18),
            _c("Warning lamp", "Warning lamp", "Name of the indicator", "ref", "DemIndicatorRef",
               width=16),
            _c("Lamp is", "Warning lamp", "", "enum", "DemIndicatorBehaviour",
               example="Continuous", width=14),
            _c("Lamp on after", "Warning lamp", "Cycles with a failure", "text",
               "DemIndicatorFailureCycleCounterThreshold", example="1", width=10),
            _c("Lamp off after", "Warning lamp", "Good cycles", "text",
               "DemIndicatorHealingCycleCounterThreshold", example="3", width=10),
            _c("Freeze frame", "Stored data", "Which data is stored with the fault", "ref",
               "DemFreezeFrameClassRef", width=20),
            _c("Freeze frames", "Stored data", "How many at most", "text",
               "DemMaxNumberFreezeFrameRecords", example="2", width=9),
            _c("Freeze frame numbers", "Stored data", "If they have fixed numbers", "ref",
               "DemFreezeFrameRecNumClassRef", width=20),
            _c("Extended data", "Stored data", "Such as counters", "ref",
               "DemExtendedDataClassRef", width=20),
            _LIKE,
            *(
                _c(title, group, hint, kind, of, more=True, width=width)
                for group, title, hint, kind, of, width in _RARE
            ),
        ),
        text="One row for each fault. Several faults can have the same DTC, and then their rows "
             "say the same about it.",
    ),
    "dids": Form(
        "DIDs", "DID", (
            _c("DID", "DID", "Hex, such as 0xF190", "id", "DcmDspDidIdentifier", need=True,
               example="0xF450", also="didnumber didhex identifier", width=10),
            _c("DID name", "DID", "Letters, digits and _", NAME, need=True, example="DID_Oil",
               width=26),
            _c("Description", "DID", "What it is for", ABOUT, example="State of the oil", width=34),
            _c("Signal", "Data", "One row for each signal of the DID", "name", "DcmDspDidSignal/",
               line=True, example="Temperature", also="signalname dataelement", width=18),
            _c("Start byte", "Data", "In the DID, from 0. Or “12 bit”", "bytes",
               "DcmDspDidDataPos DcmDspDidByteOffset", line=True, need=True, example="0",
               also="bytepos byteposition startposition", width=10),
            _c("Length (byte)", "Data", "Or “12 bit”", "bytes",
               "DcmDspData/DcmDspDataSize DcmDspData/DcmDspDataByteSize "
               "DcmDspDidSignal/DcmDspDataByteSize", line=True, need=True, example="2",
               also="lengthbytes sizebyte sizebytes", width=10),
            _c("Data type", "Data", "", "raw", "DcmDspDataType", line=True, example="UINT16",
               width=12),
            _c("Byte order", "Data", "", "enum", "DcmDspDataEndianness", line=True, only=True,
               width=14),
            _c("Interface", "Data", "How Dcm gets the data", "raw", "DcmDspDataUsePort", line=True,
               example="USE_DATA_SYNCH_FNC", width=30),
            _c("Read function", "Data", "C function", "text", "DcmDspDataReadFnc", line=True,
               example="App_ReadOilTemp", width=28),
            _c("Write function", "Data", "C function", "text", "DcmDspDataWriteFnc", line=True,
               width=28),
            _c("NvM block", "Data", "If the data is in NvM", "ref", "DcmDspDataBlockIdRef",
               line=True, only=True, width=26),
            _c("Access", "Access", "What a tester can do", "access", example="Read", width=13),
            _LIKE,
        ), (
            Way("Read", "DcmDspDidReadSessionRef", "DcmDspDidReadSecurityLevelRef",
                "DcmDspDidRead"),
            Way("Write", "DcmDspDidWriteSessionRef", "DcmDspDidWriteSecurityLevelRef",
                "DcmDspDidWrite"),
        ), (("", "DcmDspDidSignal"),), 2,
        "One row for each signal. A DID with several signals has more rows below, with the "
        "same DID and name, or with both empty.",
    ),
    "routines": Form(
        "Routines", "routine", (
            _c("RID", "Routine", "Hex, such as 0x0203", "id", "DcmDspRoutineIdentifier", need=True,
               example="0x0204", also="routineid routineidentifier identifier", width=10),
            _c("Routine name", "Routine", "Letters, digits and _", NAME, need=True,
               example="RID_OilPumpTest", also="ridname", width=26),
            _c("Description", "Routine", "What it does", ABOUT, example="Runs the oil pump",
               width=34),
            _c("Start function", "Functions", "C function", "text", "DcmDspStartRoutineFnc",
               example="App_StartOilPump", width=26),
            _c("Stop function", "Functions", "C function, if it can be stopped", "text",
               "DcmDspStopRoutineFnc", example="App_StopOilPump", width=26),
            _c("Results function", "Functions", "C function, if it has results", "text",
               "DcmDspRequestRoutineResultsFnc DcmDspRequestResultsRoutineFnc", width=26),
            _c("Parameter of", "Parameters", "One row for each parameter", "of", line=True,
               example="Start request", width=17),
            _c("Parameter", "Parameters", "Its name", "name", "/", line=True, example="Duration",
               width=18),
            _c("Start byte", "Parameters", "In this message, from 0. Or “12 bit”", "bytes",
               "DcmDspRoutineSignalPos", line=True, example="0", width=10),
            _c("Length (byte)", "Parameters", "Or “12 bit”", "bytes",
               "DcmDspRoutineSignalLength DcmDspRoutineParameterSize", line=True, example="2",
               also="lengthbytes sizebyte sizebytes", width=10),
            _c("Data type", "Parameters", "", "raw", "DcmDspRoutineSignalType", line=True,
               example="UINT16", width=12),
            _LIKE,
        ), (
            Way("Allowed", f"DcmDspCommonAuthorizationRef/{_AUTHORIZATION}SessionRef "
                "DcmDspRoutineSessionRef",
                f"DcmDspCommonAuthorizationRef/{_AUTHORIZATION}SecurityLevelRef "
                "DcmDspRoutineSecurityLevelRef"),
            _way("Start", "StartRoutine"), _way("Stop", "StopRoutine"),
            _way("Results", "RequestRoutineResults"),
        ), (
            ("Start request", "DcmDspStartRoutineInSignal"),
            ("Start response", "DcmDspStartRoutineOutSignal"),
            ("Stop request", "DcmDspStopRoutineInSignal DcmDspRoutineStopInSignal"),
            ("Stop response", "DcmDspStopRoutineOutSignal DcmDspRoutineStopOutSignal"),
            ("Results request", "DcmDspRequestRoutineResultsInSignal"),
            ("Results response",
             "DcmDspRequestRoutineResultsOutSignal DcmDspRoutineRequestResOutSignal"),
        ), 2,
        "One row for each parameter. A routine with several parameters has more rows below, with "
        "the same RID and name, or with both empty.",
    ),
    "blocks": Form(
        "NvM blocks", "block", (
            _c("Block name", "Block", "Letters, digits and _", NAME, need=True,
               example="NvM_OilPressure", also="block nvmblock nvramblock", width=30),
            _c("Description", "Block", "What is stored in it", ABOUT,
               example="Learned oil pressure", width=34),
            _c("Block ID", "Block", "If empty, the next free one", "text",
               "NvMNvramBlockIdentifier", also="nvmid id blocknumber", width=9),
            _c("Length (byte)", "Data", "Of the data, without CRC", "text", "NvMNvBlockLength",
               need=True, example="12", also="lengthbytes sizebyte sizebytes", width=10),
            _c("Type", "Data", "", "enum", "NvMBlockManagementType", example="Native",
               also="blocktype", width=12),
            _c("NV copies", "Data", "1, or 2 if redundant", "text", "NvMNvBlockNum", width=9),
            _c("CRC", "Data", "", "yes", "NvMBlockUseCrc", example="Yes", width=8),
            _c("CRC type", "Data", "", "enum", "NvMBlockCrcType", example="CRC16", width=10),
            _c("Read at start", "When", "With NvM_ReadAll", "yes", "NvMSelectBlockForReadAll",
               example="Yes", width=10),
            _c("Write at shutdown", "When", "With NvM_WriteAll", "yes",
               "NvMSelectBlockForWriteAll", example="Yes", width=10),
            _c("Write protected", "When", "", "yes", "NvMBlockWriteProt", width=10),
            _c("Job priority", "When", "0 is immediate", "text", "NvMBlockJobPriority", width=9),
            _c("Fee block", "Where", "Make it in Fee too", "ref", "NvMNameOfFeeBlock",
               example="/Demo/Fee/NvM_OilPressure", width=36),
            _c("Ea block", "Where", "Instead of Fee", "ref", "NvMNameOfEaBlock", only=True,
               width=36),
            _c("RAM address", "Software", "Of the variable", "text", "NvMRamBlockDataAddress",
               example="&OilPressure_Ram", width=24),
            _c("ROM defaults", "Software", "Of the default values", "text",
               "NvMRomBlockDataAddress", width=24),
            _c("Init callback", "Software", "C function", "text",
               "NvMBlockDescriptor/NvMInitBlockCallback NvMInitBlockCallbackFnc", width=24),
            _c("Job end callback", "Software", "C function", "text",
               "NvMBlockDescriptor/NvMSingleBlockCallback NvMSingleBlockCallbackFnc", width=24),
            _LIKE,
        ),
        text="One row for each block.",
    ),
}  # fmt: skip
ORDER = ("faults", "dids", "routines", "blocks")

_IN_BYTES = {"DcmDspDidByteOffset", "DcmDspDataByteSize", "DcmDspRoutineParameterSize"}
# Containers that others have together, which are found or made from the values in them
_SHARED = {
    "DemDTCAttributesRef", "DemDTCClassRef", "DemDTCRef", "DemEventClassRef", "DcmDspDidInfoRef",
    "DcmDspDidDataRef", "DcmDspDataInfoRef", "DcmDspRoutineInfoRef",
    "DcmDspCommonAuthorizationRef", "DcmDspStartRoutineCommonAuthorizationRef",
    "DcmDspStopRoutineCommonAuthorizationRef",
    "DcmDspRequestRoutineResultsCommonAuthorizationRef",
}  # fmt: skip
_YES, _NO = {"yes", "y", "true", "1", "x"}, {"no", "n", "false", "0"}
_ACCESS = {
    "Read": {"Read"}, "Write": {"Write"}, "Read + write": {"Read", "Write"},
}  # fmt: skip
_ACCESSES = {
    "read": {"Read"}, "r": {"Read"}, "readonly": {"Read"}, "write": {"Write"}, "w": {"Write"},
    "readwrite": {"Read", "Write"}, "rw": {"Read", "Write"}, "readandwrite": {"Read", "Write"},
}  # fmt: skip
_ALL, _TICK, _NONE = "All", "x", "None"
_KEYS = {
    NAME, LIKE, ABOUT, faults_.EVENT, faults_.CODE, faults_.DTC, faults_.FUNCTIONS,
}  # fmt: skip
_SIZE = re.compile(r"(\d+)\s*(bits?|bytes?)?", re.I)
_TECHNICAL = re.compile(r"(Dem|Dcm|NvM|FiM)[A-Z]\w*(/\w+)?")


@dataclass(eq=False)
class Shown:
    """A column as it is for these files."""

    title: str
    hint: str
    group: str
    kind: str
    column: Column
    fields: dict = field(default_factory=dict)  # for each container of signals, or for None
    choices: list[str] = field(default_factory=list)
    words: dict[str, str] = field(default_factory=dict)  # what AUTOSAR says for a choice
    session: str = ""
    way: Way | None = None

    @property
    def raw(self) -> bool:
        """If the title says already which attribute it is, and of which container."""
        return any(f.header == self.title for f in self.fields.values())

    @property
    def field(self):
        return next(iter(self.fields.values()), None)

    @property
    def autosar(self) -> str:
        """For those who know the names of AUTOSAR."""
        columns = {f.column for f in self.fields.values()}
        if len(self.fields) > 1 and len(columns - {""}) == 1:
            return ", ".join(columns)  # the same in each of the containers
        found = dict.fromkeys(
            "/".join(p for p in (_box(f), f.column) if p) for f in self.fields.values()
        )
        return ", ".join(found)

    @property
    def note(self) -> str:
        """If the build tool could not know it."""
        every = self.fields.values()
        if not every or any(f.used for f in every):
            return ""
        release = next((f.standard.release for f in every if f.standard), "")
        only = {"4.2": ", and not in R22-11", "R22-11": ", and only in newer AUTOSAR"}
        return f"Not used in your files yet{only.get(release, '')}."


def _box(field) -> str:
    kind = field.place.kind if hasattr(field, "place") else field.kind
    return kind.rpartition("/")[2]


def _texts(container, one) -> list[str]:
    return [v.text for v in container.of(one.column)]


def titles(kind: str) -> Callable[[str], bool]:
    """Says if a cell is the title of a column, to find the row with them in a file."""
    if kind not in FORMS:
        return lambda _text: False
    form = FORMS[kind]
    known = {plain(c.title) for c in form.columns} | {a for c in form.columns
                                                      for a in c.also.split()}  # fmt: skip
    known |= {"name", "event", "functions", "dtc"}
    ways = tuple(plain(w.title) for w in form.ways)

    def fits(text: str) -> bool:
        before, colon, _after = text.partition(":")
        return bool(
            plain(text) in known or _TECHNICAL.fullmatch(text.strip())
            or (colon and plain(before) in ways)
        )  # fmt: skip

    return fits


def _words(choices: list[str], also: Iterable[str] = ()) -> dict[str, str]:
    """DEM_SEVERITY_NO_SEVERITY becomes “No severity”."""
    start = commonprefix(choices)
    start = start[: start.rfind("_") + 1] if len(choices) > 1 else ""

    def said(text: str) -> str:
        if not start or not text.startswith(start):
            return text
        words = [
            w if re.search(r"\d", w) or w in ("SWC", "BSW") else w.lower()
            for w in text[len(start) :].split("_")
        ]
        text = " ".join(words)
        return text[:1].upper() + text[1:]

    return {said(text): text for text in dict.fromkeys([*choices, *also])}


class Filled:
    """A form for the files of one engine."""

    def __init__(self, engine: Faults | Items, kind: str):
        self.engine, self.kind, self.form = engine, kind, FORMS[kind]
        self.places: dict = {}  # the containers for signals, by what the form says for them
        if isinstance(engine, Items) and engine.root:
            every = [p for p in engine.root.all() if p.many]
            for title, names in self.form.lines:
                if place := next((p for n in names.split() for p in every if p.last == n), None):
                    self.places[title] = place
        # What says that a DID can be read or written at all
        self.gates = {
            w: f for w in self.form.ways if w.container and (f := self._pick(f"{w.container}/"))
        }  # fmt: skip
        self.columns: list[Shown] = []
        self.plain = False  # whether a list has the titles of the form
        for one in self.form.columns:
            if one is _LIKE:  # who can do it is next to what can be done
                self._ways()
            shown = self._shown(one)
            if shown and not (one.more and any(shown.field in c.fields.values()
                                               for c in self.columns)):  # fmt: skip
                if shown.choices and not shown.hint:
                    shown.hint = "Choose from the list"
                self.columns.append(shown)
        self.columns += self._others()

    # Which columns there are

    def _others(self) -> list[Shown]:
        """All other attributes, with their names in AUTOSAR.

        Not the containers that several share, such as DcmDspDidInfo. Which one it is follows from
        the values in it, and with both, a row could say two things that do not fit together."""
        done = {id(f) for one in self.columns for f in one.fields.values()}
        found: dict[str, Shown] = {}
        for one in self._fields():
            place = getattr(getattr(one, "place", None), "repeat", None)
            if id(one) in done or not one.column or self._is_shared(one):
                continue
            if place is not None and place not in self.places.values():
                continue
            title = one.header if place is None or len(self.places) < 2 else one.column
            if title not in found:
                name = getattr(one, "group", "") or one.place.last
                group = f"More: {name.replace('dtc', 'DTC')}" if place is None else "More: each row"
                found[title] = Shown(title, "", group, "text", Column(
                    title, group, "", line=place is not None, more=True, width=22,
                ))  # fmt: skip
            if place not in found[title].fields:
                found[title].fields[place] = one
        for one in found.values():
            self._choose(one)
        order = list(dict.fromkeys(one.group for one in found.values()))
        return sorted(found.values(), key=lambda one: order.index(one.group))

    def _fields(self) -> list:
        engine = self.engine
        return engine.fields.all if isinstance(engine, Faults) else engine.fields

    def _is_shared(self, one) -> bool:
        return one.column in _SHARED

    def _found(self, name: str, place=None) -> list:
        """The fields of an attribute. “Container/” is the name of a container."""
        box, slash, column = name.rpartition("/")
        engine = self.engine
        if isinstance(engine, Faults):
            return [
                f for f in engine.fields.all
                if f.at == 0 and f.column == column and box in ("", _box(f))
            ]  # fmt: skip
        return [
            f for f in engine.fields if f.column == column
            and (box in (f.place.label, f.place.last) or (not box and (not slash or f.place.many)))
            and (place is None or f.place.repeat is place)
        ]  # fmt: skip

    def _pick(self, names: str, place=None):
        every = [f for name in names.split() for f in self._found(name, place)]
        return next((f for f in every if f.used), every[0] if every else None)

    def _shown(self, one: Column) -> Shown | None:
        shown = Shown(one.title, one.hint, one.group, one.kind, one)
        if one.kind == "mask":
            engine = self.engine
            shown.words = _words(list(faults_._MASKS), sorted(filter(None, engine.masks)))
            shown.choices = list(shown.words)
            return shown if engine.inhibitions else None
        if one.kind == "of":
            shown.choices = list(self.places)
            return shown if self.places else None
        if one.kind == "access":
            shown.choices = list(_ACCESS)
            return shown if self.gates else None
        if one.kind in _KEYS:
            if one.kind == LIKE:
                shown.choices = [c.name for c in self._roots()]
            elif one.kind == faults_.FUNCTIONS:
                shown.choices = sorted(self.engine.of_functions)
            return shown
        for place in self.places.values() if one.line else [None]:
            if found := self._pick(one.of, place):
                shown.fields[place] = found
        if not (first := shown.field):
            return None
        self._choose(shown)
        used = any(f.used for f in shown.fields.values())
        there = self._is_reference(first) and shown.choices
        return shown if used or there or not one.only else None

    def _choose(self, shown: Shown) -> None:
        """What a cell can have."""
        first, kind = shown.field, shown.kind
        if self._is_reference(first):
            shown.choices = sorted(self._targets(first))
            return
        choices = self._choices(first) if kind != "name" else []
        if kind == "yes" or set(choices) == {"true", "false"}:
            shown.kind, shown.choices = "yes", ["Yes", "No"]
        elif kind == "raw":
            shown.choices = choices
        elif choices:
            standard = list(first.standard.choices) if first.standard else choices
            shown.words = _words(standard, choices)
            shown.choices = list(shown.words)
            shown.kind = "enum"

    def _ways(self) -> None:
        """A column for each session, and one for the security level."""
        ways = [(w, self._pick(w.sessions), self._pick(w.security)) for w in self.form.ways]
        parts = any(s and s.used for w, s, _l in ways if w.only)
        for way, sessions, security in ways:
            if way.only and not (sessions and sessions.used):
                continue
            if parts and not way.only and not (sessions and sessions.used):
                continue
            also = Column("", "Access", "", also="")
            if sessions and (names := self._sessions(sessions)):
                hint = "x: in every session"
                for name in (_ALL, *names):
                    self.columns.append(Shown(
                        f"{way.title}: {name}", hint, "Access", "tick", also, {None: sessions},
                        [_TICK], session=name, way=way,
                    ))  # fmt: skip
                    hint = "x: in this session"
            if security and (security.used or self._targets(security)):
                self.columns.append(Shown(
                    f"{way.title}: security", "Level that has to be unlocked", "Access",
                    "security", also, {None: security},
                    [_NONE, *sorted(self._targets(security))], way=way,
                ))  # fmt: skip

    def _sessions(self, sessions) -> list[str]:
        def level(path: str) -> int:
            container = self.engine._at(path)
            return ids.number(container.text("DcmDspSessionLevel")) or 999 if container else 999

        found = self._targets(sessions)
        # What is named but is not here has to stay possible, or a tick less would delete it
        named = {t for c in self.engine.kinds[sessions.place.kind] for t in _texts(c, sessions)}
        found = found | {t: [t] for t in named - {p for paths in found.values() for p in paths}}
        every = [(level(p), n if len(paths) == 1 else p) for n, paths in found.items()
                 for p in paths]  # fmt: skip
        return [name for _level, name in sorted(every)]

    def _targets(self, one) -> dict[str, list[str]]:
        if isinstance(self.engine, Faults):
            return self.engine._targets(one.kind, one.column)
        return self.engine.targets(one.place, one.column)

    def _is_reference(self, one) -> bool:
        if isinstance(self.engine, Faults):
            return self.engine._is_reference(one.kind, one.column)
        return bool(one.column) and self.engine._is_reference(one)

    def _choices(self, one) -> list[str]:
        engine = self.engine
        return engine._choices(one) if isinstance(engine, Faults) else engine.choices(one)

    def _roots(self) -> list:
        return self.engine.events if isinstance(self.engine, Faults) else self.engine.items

    # What the files have

    def lines(self) -> Iterable[dict[str, str]]:
        """The rows, with the titles of the columns."""
        if isinstance(self.engine, Faults):
            for event, row in zip(self.engine.events, self.engine.lines()):
                yield self._line(event, None, 0, row)
            return
        for root in self.engine.items:
            there = self.engine.there[root]
            rows = [
                (place, at) for place in self.places.values()
                for at in sorted(n for p, n in there if p is place)
            ]  # fmt: skip
            for number, (place, at) in enumerate(rows or [(None, 0)]):
                yield self._line(root, place, at, there, not number)

    def _line(self, root, place, at: int, there: dict, first: bool = True) -> dict[str, str]:
        found = {}
        for one in self.columns:
            if one.kind in (NAME, "id") or first or one.column.line:
                if text := self._cell(one, root, place, at, there):
                    found[one.title] = text
        return found

    def _cell(self, one: Shown, root, place, at: int, there: dict) -> str:
        if one.kind in (NAME, faults_.EVENT):
            return root.name
        if one.kind == ABOUT:
            return root.about
        if one.kind == faults_.FUNCTIONS:
            return self._functions(there.get(one.kind, ""))[0]
        if one.kind == "mask":
            return self._functions(there.get(faults_.FUNCTIONS, ""))[1]
        if one.kind in _KEYS:
            return there.get(one.kind, "") if one.kind != LIKE else ""
        if one.kind == "of":
            return next((t for t, p in self.places.items() if p is place), "")
        if one.kind == "access":
            ways = {w.title for w, f in self.gates.items() if (f.place, 0) in there}
            return next((t for t, some in _ACCESS.items() if some == ways), "")
        if not (own := one.fields.get(place if one.column.line else None)):
            return ""
        if isinstance(self.engine, Faults):
            texts = there.get(own.header, "").split("\n")
        else:
            container = there.get((own.place, at if one.column.line else 0))
            texts = self.engine._shown(own, container) if container else []
            if one.way:
                return self._allowed(one, texts, bool(container))
        return "\n".join(self._out(one, own, text) for text in texts if text)

    def _allowed(self, one: Shown, texts: list[str], there: bool) -> str:
        """If no session is named, all are allowed. The same is right if a routine names nothing
        that says it, but a DID without DcmDspDidWrite cannot be written at all."""
        if not there and one.way.container:
            return ""
        if one.kind == "security":
            return "\n".join(texts) or _NONE
        return _TICK if (one.session in texts if texts else one.session == _ALL) else ""

    @cached_property
    def _masks(self) -> dict[str, str]:
        words = _words(list(faults_._MASKS), sorted(filter(None, self.engine.masks)))
        return {raw: word for word, raw in words.items()}

    @cached_property
    def _by_name(self) -> dict:
        return {c.name: c for c in self._roots()}

    def _functions(self, text: str) -> tuple[str, str]:
        """The functions, and the mask if it is the same for all of them."""
        pairs = [tuple(p.strip() for p in t.partition(":")[::2]) for t in text.split("\n") if t]
        masks = {mask for _name, mask in pairs}
        said = self._masks
        if len(masks) == 1:
            return "\n".join(name for name, _mask in pairs), said.get(*masks, "")
        return "\n".join(f"{n}: {said.get(m, m)}" if m else n for n, m in pairs), ""

    def _out(self, one: Shown, own, text: str) -> str:
        if one.kind == "yes":
            return {"true": "Yes", "false": "No", "1": "Yes", "0": "No"}.get(text.lower(), text)
        if one.kind == "enum":
            return next((word for word, raw in one.words.items() if raw == text), text)
        if one.kind == "bytes" and own.column not in _IN_BYTES:
            number = ids.number(text)
            if number is not None and number >= 0:
                return f"{number} bit" if number % 8 else str(number // 8)
        return text

    # What somebody filled in

    def read(self, rows: list[tuple[int, dict[str, str]]]) -> tuple[list, list[str]]:
        """The rows as the engine knows them, and what is wrong in them."""
        given = rows[0][1] if rows else {}
        known: dict[str, Shown | None] = {}
        own = {plain(s.title): s for s in self.columns}
        own |= {a: s for s in self.columns for a in s.column.also.split() if a not in own}
        for title in given:
            known[title] = own.get(plain(title))
        twice = [s.title for s in self.columns if sum(k is s for k in known.values()) > 1]
        if twice:
            raise ToolError(f"Several columns are for “{twice[0]}”.")
        if not any(known.values()):
            return rows, []
        self.plain = any(s and s.kind not in _KEYS and not s.raw for s in known.values())
        key = next(s for s in self.columns if s.kind in (NAME, faults_.EVENT))
        if key not in known.values() and self.plain:
            raise ToolError(f"There is no column “{key.title}”, which is needed in each row.")
        # What the form has, but these files do not
        absent = {plain(c.title): c.title for c in self.form.columns} | {
            plain(f"{w.title}: security"): "" for w in self.form.ways
        }  # fmt: skip
        left = [t for t, s in known.items() if s is None and plain(t) in absent
                and any(row.get(t, "").strip() for _n, row in rows)]  # fmt: skip
        if left:
            self.engine.edit.notes.append(
                f"Left out, because these files have nothing for it: {', '.join(left)}."
            )
        found, errors, before = [], [], {}
        for number, row in rows:
            cells = {s: row[t].strip() for t, s in known.items() if s}
            out = {t: row[t] for t, s in known.items() if s is None and plain(t) not in absent}
            try:
                before = self._again(cells, before)
                out |= self._row(cells, out)
                found.append((number, out))
            except ToolError as error:
                errors.append(f"Row {number}: {error.message}")
        every = dict.fromkeys(key for _n, row in found for key in row)
        return [(n, {k: row.get(k, "") for k in every}) for n, row in found], errors[:50]

    def _again(self, cells: dict[Shown, str], before: dict[str, str]) -> dict[str, str]:
        """In a row for one more signal, the first cells can be empty."""
        first = {s.kind: s for s in cells if s.kind in (NAME, "id")}
        if NAME in first and self.places and not any(cells[s] for s in first.values()):
            if before and any(t for s, t in cells.items() if s.column.line):
                for kind, shown in first.items():
                    cells[shown] = before.get(kind, "")
        return {kind: cells[s] for kind, s in first.items()}

    def _row(self, cells: dict[Shown, str], more: dict[str, str]) -> dict[str, str]:
        by_kind = {s.kind: (s, text) for s, text in cells.items()}
        place = None
        if len(self.places) > 1:
            place = self._which(by_kind.get("of", (None, ""))[1], cells)
        elif self.places:
            [place] = self.places.values()
        out = {}
        mask = by_kind.get("mask")
        for one, text in cells.items():
            if one.kind in (faults_.FUNCTIONS,):
                out[one.kind] = self._with_mask(text, mask)
            elif one.kind in _KEYS:
                out[one.kind] = text
            elif one.fields and not one.way:
                for at, own in one.fields.items():
                    fits = at is None or at is place or one.raw
                    out[own.header] = self._in(one, own, text) if text and fits else ""
        name = by_kind.get(NAME, (None, ""))[1]
        self._other_class(cells, by_kind, out)
        out |= self._access(by_kind.get("access", (None, ""))[1], cells, name)
        return out

    def _other_class(self, cells: dict[Shown, str], by_kind: dict, out: dict[str, str]) -> None:
        """With another debounce profile, the limits in the row are still those of the old one.
        If nobody changed them, they are not meant."""
        now = self._lines.get(by_kind.get(faults_.EVENT, (None, ""))[1])
        if not now:
            return
        other = {
            one.field.key for one, text in cells.items()
            if one.field and text and text != now.get(one.title, "") and self._is_class(one.field)
        }  # fmt: skip
        for one, text in cells.items():
            shared = one.field and one.field.shared
            if shared and shared.key in other and text == now.get(one.title, ""):
                out[one.field.header] = ""

    def _is_class(self, one) -> bool:
        return any(one.key == shared.key for shared in self.engine.fields.shared)

    @cached_property
    def _lines(self) -> dict[str, dict[str, str]]:
        if not isinstance(self.engine, Faults):
            return {}
        return {event.name: line for event, line in zip(self.engine.events, self.lines())}

    def _which(self, text: str, cells: dict[Shown, str]):
        """In which message the parameter of a routine is."""
        found = {plain(title): place for title, place in self.places.items()}
        if text:
            if plain(text) not in found:
                raise ToolError(f"“{text}” is not one of: {', '.join(self.places)}.")
            return found[plain(text)]
        if any(t for s, t in cells.items() if s.column.line and s.kind != "of" and not s.raw):
            raise ToolError("The parameter needs a “Parameter of”, such as “Start request”.")
        return None

    def _in(self, one: Shown, own, text: str) -> str:
        if text == NOTHING:
            return text
        if one.kind == "yes":
            word = plain(text)
            return "true" if word in _YES else "false" if word in _NO else text
        if one.kind == "enum":
            words = {plain(k): v for w, raw in one.words.items() for k, v in ((w, raw), (raw, raw))}
            return words.get(plain(text), text)
        if one.kind == "bytes":
            return self._size(one, own, text)
        if self._is_reference(own):
            return "\n".join(re.split(r"[\n,;]", text))
        return text

    def _size(self, one: Shown, own, text: str) -> str:
        if not (match := _SIZE.fullmatch(text)):
            raise ToolError(f"“{text}” for “{one.title}” is no number of bytes, such as 2.")
        number = int(match[1])
        bits = number if (match[2] or "").lower().startswith("bit") else number * 8
        if own.column not in _IN_BYTES:
            return str(bits)
        if bits % 8:
            raise ToolError(f"“{text}” for “{one.title}” has to be whole bytes in these files.")
        return str(bits // 8)

    def _with_mask(self, text: str, mask: tuple[Shown, str] | None) -> str:
        done = []
        for one in re.split(r"[\n,;]", text):
            name, _, own = (part.strip() for part in one.partition(":"))
            own = own or (mask[1] if mask else "")
            if mask:
                words = {plain(w): raw for w, raw in mask[0].words.items()}
                own = words.get(plain(own), own)
            if name:
                done.append(f"{name}: {own}" if own else name)
        return "\n".join(done)

    def _access(self, text: str, cells: dict[Shown, str], name: str) -> dict[str, str]:
        """What can be done, in which sessions, and with which security level."""
        out: dict[str, str] = {}
        wanted = _ACCESSES.get(plain(text)) if text else None
        if text and wanted is None:
            raise ToolError(f"“{text}” for “Access” is not one of: {', '.join(_ACCESS)}.")
        there = self.engine.there.get(self._by_name.get(name), {}) if self.form.ways else {}
        for way in self.form.ways:
            own = self.gates.get(way)
            off = wanted is not None and way.title not in wanted
            if own and wanted is not None:
                now = there.get((own.place, 0))
                out[own.header] = NOTHING if off else now.name if now else way.container
            ticks = {s: t for s, t in cells.items() if s.way is way and s.kind == "tick"}
            if ticks:
                one = next(iter(ticks)).field
                now = there.get((one.place, 0))
                before = self.engine._shown(one, now) if now else []
                out[one.header] = "" if off else self._ticked(way, ticks, before)
            for one, level in cells.items():
                if one.way is way and one.kind == "security":
                    none = plain(level) in ("none", "no")
                    level = "\n".join(re.split(r"[\n,;]", level))
                    out[one.field.header] = "" if off else NOTHING if none else level
                elif off and own and one.field and getattr(one.field, "place", None) is own.place:
                    out[one.field.header] = ""  # what is left of it in the row
        return out

    def _ticked(self, way: Way, ticks: dict[Shown, str], before: list[str]) -> str:
        found = [s.session for s, text in ticks.items() if text and plain(text) not in _NO]
        if _ALL in found and len(found) > 1:
            raise ToolError(f"“{way.title}: {_ALL}” and a single session are both ticked.")
        found.sort(key=lambda s: before.index(s) if s in before else len(before))
        return NOTHING if found == [_ALL] else "\n".join(found)

    def say(self, text: str) -> str:
        """An error or a note with the titles of the form instead of the names of AUTOSAR."""
        names: dict[str, str] = {}
        for one in self.columns if self.plain else ():
            for own in one.fields.values() if not one.way else ():
                names[own.header] = names[own.column or own.header] = one.title
        for name in sorted(names, key=len, reverse=True):
            text = re.sub(rf"(?<![\w/]){re.escape(name)}(?![\w/])", names[name], text)
        return text
