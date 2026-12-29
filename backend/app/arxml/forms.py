"""The lists as somebody in a project fills them in, with the technical terms as titles.

    DID | DID name | Description | Signal | Byte position | Length (byte) | Access | …

`Faults` and `Items` know lists with a column for each attribute, and everything about them. A
form is only another way to write the same. It has the columns that a project decides about, and
turns each cell into what these two understand, and back:

    Yes, No               true, false
    CHECK_AT_NEXT_HALT    DEM_SEVERITY_CHECK_AT_NEXT_HALT
    2, or 12 bit          16, or 12, for a length in bits
    x below “Read: All”   no session at all, because AUTOSAR does not check it then
    StartRoutineOut       which of the containers for signals a routine has this one in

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
    "Same as", "New ones", "Only for a new one: container that empty cells are copied from. Else "
    "the most similar one", LIKE, width=24,
)  # fmt: skip
_COUNTER, _TIME = "DemDebounceCounter", "DemDebounceTime"
_AUTHORIZATION = "DcmDspCommonAuthorization"


def _way(title: str, name: str) -> Way:
    above = f"DcmDsp{name}CommonAuthorizationRef"
    return Way(title, f"{above}/{_AUTHORIZATION}SessionRef",
               f"{above}/{_AUTHORIZATION}SecurityLevelRef", only=True)  # fmt: skip


# Attributes of a fault that few projects need: group, title, what to write, kind, name, other
# title, width
_EVENT, _DTC, _CALLS, _OBD = "More: event", "More: DTC", "More: callbacks", "More: OBD and J1939"
_RARE = (
    (_EVENT, "Event available in variant", "For post-build variants", "yes",
     "DemEventAvailableInVariant", "availableinvariant", 12),
    (_EVENT, "Event confirmation threshold counter adaptable", "At runtime", "yes",
     "DemEventConfirmationThresholdCounterAdaptable", "confirmedaftercanchange", 14),
    (_EVENT, "Event failure cycle counter threshold", "Name in AUTOSAR 4.2", "text",
     "DemEventFailureCycleCounterThreshold", "confirmedafteroldname", 14),
    (_EVENT, "Report behavior", "Before or after Dem_Init", "enum", "DemReportBehavior",
     "reportedbeforestart", 14),
    (_EVENT, "Event reporting type", "Processing of a reported event status", "enum",
     "DemEventReportingType", "reporting", 28),
    (_EVENT, "Freeze frame prestorage supported", "Dem_PrestoreFreezeFrame", "yes",
     "DemFFPrestorageSupported", "collectfreezeframeearly", 14),
    (_EVENT, "Freeze frame prestorage in NvM", "", "yes", "DemFFPrestorageInNvm",
     "keepearlyoneinnvm", 13),
    (_EVENT, "Component class", "DemComponent of the event", "ref", "DemComponentClassRef",
     "component", 20),
    (_EVENT, "Component priority", "", "text", "DemComponentPriority", "priorityincomponent", 12),
    (_EVENT, "Causality delay time (s)", "", "text", "DemCausalityDelayTime", "causalitydelays",
     11),
    (_EVENT, "Event associated identification", "", "text", "DemEventAssociatedIdentification",
     "associatednumber", 12),
    (_EVENT, "Debounce counter storage", "Counter in non-volatile memory", "yes",
     f"{_COUNTER}Storage", "keepcounterinnvm", 13),
    (_EVENT, "FDC threshold for freeze frame storage", "Fault detection counter", "text",
     "DemCounterBasedFdcThresholdStorageValue", "storefreezeframeat", 13),
    (_CALLS, "Callback ClearEventAllowed", "C function", "text",
     "DemCallbackClearEventAllowedFnc", "functionmaybecleared", 26),
    (_CALLS, "Clear event allowed behavior", "If clearing is not allowed", "enum",
     "DemClearEventAllowedBehavior", "ifitmaynotbecleared", 24),
    (_CALLS, "Callback EventDataChanged", "C function", "text", "DemCallbackEventDataChangedFnc",
     "functiondatachanged", 26),
    (_CALLS, "Callback EventStatusChanged", "C function", "text",
     "DemCallbackEventStatusChangedFnc", "functionstatuschanged", 26),
    (_CALLS, "Callback EventUdsStatusChanged", "C function", "text",
     "DemCallbackEventUdsStatusChangedFnc", "functionudsstatuschanged", 26),
    (_CALLS, "Callback MonitorStatusChanged", "C function", "text",
     "DemCallbackMonitorStatusChangedFnc", "functionmonitorstatuschanged", 26),
    (_CALLS, "Callback EventSyncStorageProcessed", "C function", "text",
     "DemCallbackEventSyncStorageProcessedFnc", "functionstoragedone", 26),
    (_CALLS, "Callback InitMonitorForEvent", "C function", "text", "DemCallbackInitMForEFnc",
     "functionstartmonitoragain", 26),
    (_DTC, "NV storage strategy", "", "enum", "DemNvStorageStrategy", "savedinnvm", 28),
    (_DTC, "Aging cycle counter threshold for TFSLC", "testFailedSinceLastClear", "text",
     "DemAgingCycleCounterThresholdForTFSLC", "agingcyclesforstatusbit", 13),
    (_DTC, "FDC threshold for event memory entry", "Fault detection counter", "text",
     "DemEventMemoryEntryFdcThresholdStorageValue", "storefaultat", 13),
    (_OBD, "OBD DTC", "", "ref", "DemObdDTCRef", "", 20),
    (_OBD, "OBD grouping associative event", "Representative event", "ref",
     "DemOBDGroupingAssociativeEventsRef", "obdgrouping", 20),
    (_OBD, "WWH-OBD DTC class", "", "enum", "DemWWHOBDDTCClass", "wwhobdclass", 12),
    (_OBD, "WWH-OBD freeze frame class", "", "ref", "DemWWHOBDFreezeFrameClassRef",
     "wwhobdfreezeframe", 20),
    (_OBD, "UDS-OBD freeze frame class", "", "ref", "DemUDSOBDFreezeFrameClassRef",
     "udsobdfreezeframe", 20),
    (_OBD, "J1939 freeze frame class", "", "ref", "DemJ1939FreezeFrameClassRef",
     "j1939freezeframe", 20),
    (_OBD, "J1939 expanded freeze frame class", "", "ref", "DemJ1939ExpandedFreezeFrameClassRef",
     "j1939expandedfreezeframe", 20),
    (_OBD, "J1939 node", "", "ref", "DemJ1939DTC_J1939NodeRef", "", 20),
)  # fmt: skip

FORMS = {
    "faults": Form(
        "Events and DTCs", "event", (
            _c("Event name", "Event", "Letters, digits and _", faults_.EVENT, need=True,
               example="OilPressure_Low", also="event eventname faultname fault", width=32),
            _c("Description", "Event", "Text of the container (DESC)", ABOUT,
               example="Oil pressure below the limit", also="faultdescription faulttext",
               width=36),
            _c("Event kind", "Event", "Reported by a SWC or by a BSW module", "text",
               "DemEventKind", example="SWC", width=10),
            _c("Event available", "Event", "No: the event is not available", "yes",
               "DemEventAvailable", example="Yes", width=10, also="available"),
            _c("DTC code", "DTC", "UDS DTC, 0xC10011 or U0100-11. Empty: event without DTC",
               faults_.CODE, example="0xC10500", also="dtcnumber dtchex", width=13),
            _c("DTC name", "DTC", "Short name of DemDTC. If empty, from the DTC code",
               faults_.DTC, example="DTC_OilPressure", width=24),
            _c("DTC severity", "DTC", "", "enum", "DemDTCSeverity",
               example="CHECK_AT_NEXT_HALT", width=20, also="severity"),
            _c("DTC priority", "DTC", "1 is the highest", "text",
               "DemDTCPriority DemEventPriority", example="2", width=9, also="priority"),
            _c("DTC significance", "DTC", "Fault or occurrence", "enum",
               "DemDTCSignificance DemEventSignificance", example="FAULT", width=13,
               also="significance"),
            _c("DTC functional unit", "DTC", "0 to 255", "text", "DemDTCFunctionalUnit",
               example="16", width=11, also="functionalunit"),
            _c("Memory destination", "DTC", "Event memory", "ref",
               "DemMemoryDestinationRef DemEventDestination", example="DemPrimaryMemory",
               also="faultmemory memory storedin", width=20),
            _c("Immediate NV storage", "DTC", "Without waiting for the shutdown", "yes",
               "DemImmediateNvStorage", example="No", width=13, also="saveimmediately"),
            _c("Operation cycle", "Event processing", "Of the event", "ref",
               "DemOperationCycleRef", example="IgnitionCycle", width=18),
            _c("Enable condition group", "Event processing",
               "Event is processed only if fulfilled", "ref", "DemEnableConditionGroupRef",
               example="Group_Driving", width=20, also="enableconditions"),
            _c("Storage condition group", "Event processing",
               "Event is stored only if fulfilled", "ref", "DemStorageConditionGroupRef",
               width=20, also="storageconditions"),
            _c("Recoverable in same operation cycle", "Event processing",
               "PASSED is accepted after FAILED in the same operation cycle", "yes",
               "DemEventRecoverableInSameOperationCycle", example="Yes", width=12,
               also="healsinsamecycle"),
            _c("Debounce counter class", "Debouncing", "Class with thresholds and step sizes",
               "ref", f"{_COUNTER}BasedClassRef", example="Debounce_Fast", only=True, width=20,
               also="debounceprofile"),
            _c("Counter failed threshold", "Debouncing", "Counter value for FAILED", "text",
               f"{_COUNTER}FailedThreshold", example="127", width=9, also="faillimit"),
            _c("Counter passed threshold", "Debouncing", "Counter value for PASSED", "text",
               f"{_COUNTER}PassedThreshold", example="-128", width=9, also="passlimit"),
            _c("Counter increment step size", "Debouncing", "Per PREFAILED", "text",
               f"{_COUNTER}IncrementStepSize", example="64", width=9, also="stepup"),
            _c("Counter decrement step size", "Debouncing", "Per PREPASSED", "text",
               f"{_COUNTER}DecrementStepSize", example="5", width=9, also="stepdown"),
            _c("Counter jump up", "Debouncing", "At PREFAILED, if below the jump up value",
               "yes", f"{_COUNTER}JumpUp", example="Yes", width=9, also="jumpup"),
            _c("Counter jump up value", "Debouncing", "Counter", "text",
               f"{_COUNTER}JumpUpValue", example="0", width=9, also="jumpupto"),
            _c("Counter jump down", "Debouncing",
               "At PREPASSED, if above the jump down value", "yes", f"{_COUNTER}JumpDown",
               example="Yes", width=9, also="jumpdown"),
            _c("Counter jump down value", "Debouncing", "Counter", "text",
               f"{_COUNTER}JumpDownValue", example="0", width=9, also="jumpdownto"),
            _c("Debounce time class", "Debouncing", "Class with the time thresholds", "ref",
               f"{_TIME}BaseRef {_TIME}BasedClassRef", only=True, width=20,
               also="debouncetimeprofile"),
            _c("Time failed threshold (s)", "Debouncing", "PREFAILED to FAILED", "text",
               f"{_TIME}FailedThreshold", only=True, width=10, also="failtimes"),
            _c("Time passed threshold (s)", "Debouncing", "PREPASSED to PASSED", "text",
               f"{_TIME}PassedThreshold", only=True, width=10, also="passtimes"),
            _c("Debounce behavior", "Debouncing", "While enable conditions are not fulfilled",
               "enum", "DemDebounceBehavior", example="FREEZE", width=12,
               also="ifconditionsareoff"),
            _c("Event confirmation threshold", "Confirmation and aging",
               "Failed operation cycles until confirmedDTC", "text",
               "DemEventConfirmationThreshold DemEventFailureCycleCounterThreshold",
               example="1", width=11, also="confirmedafter"),
            _c("Aging allowed", "Confirmation and aging", "Event memory entry is aged",
               "yes", "DemAgingAllowed", example="Yes", width=9, also="aging"),
            _c("Aging cycle counter threshold", "Confirmation and aging",
               "Number of aging cycles", "text", "DemAgingCycleCounterThreshold", example="40",
               width=9, also="agingcycles"),
            _c("Aging cycle", "Confirmation and aging", "Operation cycle that is counted",
               "ref", "DemAgingCycleRef", example="IgnitionCycle", width=18),
            _c("Function IDs (FID)", "FiM inhibition",
               "FIDs to inhibit, one in each line. Empty: no inhibition", faults_.FUNCTIONS,
               example="Fid_EngineSpeed", also="functions fids fid blockedfunctions", width=26),
            _c("Inhibition mask", "FiM inhibition", "FiMInhInhibitionMask", "mask",
               example="LAST_FAILED", width=18, also="blockedwhen"),
            _c("Indicator", "Indicator", "Such as MIL", "ref", "DemIndicatorRef", width=16,
               also="warninglamp"),
            _c("Indicator behaviour", "Indicator", "", "enum", "DemIndicatorBehaviour",
               example="CONTINUOUS", width=14, also="lampis"),
            _c("Indicator failure cycle counter threshold", "Indicator",
               "Failed operation cycles", "text",
               "DemIndicatorFailureCycleCounterThreshold", example="1", width=10,
               also="lamponafter"),
            _c("Indicator healing cycle counter threshold", "Indicator", "Healing cycles",
               "text", "DemIndicatorHealingCycleCounterThreshold", example="3", width=10,
               also="lampoffafter"),
            _c("Freeze frame class", "Freeze frame and extended data",
               "DIDs in the snapshot record", "ref", "DemFreezeFrameClassRef",
               width=20, also="freezeframe"),
            _c("Max number of freeze frame records", "Freeze frame and extended data",
               "Snapshot records of the DTC", "text", "DemMaxNumberFreezeFrameRecords", example="2",
               width=9, also="freezeframes"),
            _c("Freeze frame record number class", "Freeze frame and extended data",
               "For configured record numbers", "ref", "DemFreezeFrameRecNumClassRef",
               width=20, also="freezeframenumbers"),
            _c("Extended data class", "Freeze frame and extended data",
               "Extended data records of the DTC",
               "ref", "DemExtendedDataClassRef", width=20, also="extendeddata"),
            _LIKE,
            *(
                _c(title, group, hint, kind, of, more=True, also=also, width=width)
                for group, title, hint, kind, of, also, width in _RARE
            ),
        ),
        text="One row for each DemEventParameter. Several events can have the same DemDTC, and "
             "then their rows say the same about it.",
    ),
    "dids": Form(
        "DIDs", "DID", (
            _c("DID", "DID", "Identifier in hex, such as 0xF190", "id", "DcmDspDidIdentifier",
               need=True, example="0xF450", also="didnumber didhex identifier", width=10),
            _c("DID name", "DID", "Letters, digits and _", NAME, need=True, example="DID_Oil",
               width=26),
            _c("Description", "DID", "Text of the container (DESC)", ABOUT,
               example="State of the oil", width=34),
            _c("Signal", "Signal and data", "One row for each DcmDspDidSignal", "name",
               "DcmDspDidSignal/", line=True, example="Temperature",
               also="signalname dataelement", width=18),
            _c("Byte position", "Signal and data", "Offset in the DID, from 0. Or “12 bit”",
               "bytes", "DcmDspDidDataPos DcmDspDidByteOffset", line=True, need=True,
               example="0", also="bytepos byteposition startposition startbyte", width=10),
            _c("Length (byte)", "Signal and data", "Data size. Or “12 bit”", "bytes",
               "DcmDspData/DcmDspDataSize DcmDspData/DcmDspDataByteSize "
               "DcmDspDidSignal/DcmDspDataByteSize",
               line=True, need=True, example="2", also="lengthbytes sizebyte sizebytes",
               width=10),
            _c("Data type", "Signal and data", "", "raw", "DcmDspDataType", line=True,
               example="UINT16", width=12),
            _c("Endianness", "Signal and data", "", "enum", "DcmDspDataEndianness", line=True,
               only=True, width=14, also="byteorder"),
            _c("Data use port", "Signal and data", "Interface of Dcm to the data", "raw",
               "DcmDspDataUsePort", line=True, example="USE_DATA_SYNCH_FNC", width=30,
               also="interface"),
            _c("Read data function", "Signal and data", "DcmDspDataReadFnc", "text",
               "DcmDspDataReadFnc", line=True, example="App_ReadOilTemp", width=28,
               also="readfunction"),
            _c("Write data function", "Signal and data", "DcmDspDataWriteFnc", "text",
               "DcmDspDataWriteFnc", line=True, width=28, also="writefunction"),
            _c("NvM block ID", "Signal and data", "For USE_BLOCK_ID", "ref",
               "DcmDspDataBlockIdRef", line=True, only=True, width=26, also="nvmblock"),
            _c("Access", "Access", "UDS services 0x22 and 0x2E", "access", example="Read",
               width=13),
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
            _c("RID", "Routine", "Routine identifier in hex, such as 0x0203", "id",
               "DcmDspRoutineIdentifier", need=True, example="0x0204",
               also="routineid routineidentifier identifier", width=10),
            _c("Routine name", "Routine", "Letters, digits and _", NAME, need=True,
               example="RID_OilPumpTest", also="ridname", width=26),
            _c("Description", "Routine", "Text of the container (DESC)", ABOUT,
               example="Runs the oil pump", width=34),
            _c("Start routine function", "RoutineControl functions",
               "Subfunction 0x01 of service 0x31", "text", "DcmDspStartRoutineFnc",
               example="App_StartOilPump", width=26, also="startfunction"),
            _c("Stop routine function", "RoutineControl functions", "Subfunction 0x02",
               "text", "DcmDspStopRoutineFnc", example="App_StopOilPump", width=26,
               also="stopfunction"),
            _c("Request routine results function", "RoutineControl functions",
               "Subfunction 0x03", "text",
               "DcmDspRequestRoutineResultsFnc DcmDspRequestResultsRoutineFnc", width=26,
               also="resultsfunction"),
            _c("Signal direction", "In and out signals",
               "In: request. Out: response",
               "of", line=True, example="StartRoutineIn", width=17, also="parameterof"),
            _c("Signal", "In and out signals", "Short name, one row for each", "name", "/",
               line=True, example="Duration", width=18, also="parameter"),
            _c("Byte position", "In and out signals", "Offset, from 0. Or “12 bit”", "bytes",
               "DcmDspRoutineSignalPos", line=True, example="0", width=10, also="startbyte"),
            _c("Length (byte)", "In and out signals", "Signal length. Or “12 bit”", "bytes",
               "DcmDspRoutineSignalLength DcmDspRoutineParameterSize", line=True, example="2",
               also="lengthbytes sizebyte sizebytes", width=10),
            _c("Data type", "In and out signals", "", "raw", "DcmDspRoutineSignalType",
               line=True, example="UINT16", width=12),
            _LIKE,
        ), (
            Way("Allowed", f"DcmDspCommonAuthorizationRef/{_AUTHORIZATION}SessionRef "
                "DcmDspRoutineSessionRef",
                f"DcmDspCommonAuthorizationRef/{_AUTHORIZATION}SecurityLevelRef "
                "DcmDspRoutineSecurityLevelRef"),
            _way("Start", "StartRoutine"), _way("Stop", "StopRoutine"),
            _way("Results", "RequestRoutineResults"),
        ), (
            ("StartRoutineIn", "DcmDspStartRoutineInSignal"),
            ("StartRoutineOut", "DcmDspStartRoutineOutSignal"),
            ("StopRoutineIn", "DcmDspStopRoutineInSignal DcmDspRoutineStopInSignal"),
            ("StopRoutineOut", "DcmDspStopRoutineOutSignal DcmDspRoutineStopOutSignal"),
            ("RequestRoutineResultsIn", "DcmDspRequestRoutineResultsInSignal"),
            ("RequestRoutineResultsOut",
             "DcmDspRequestRoutineResultsOutSignal DcmDspRoutineRequestResOutSignal"),
        ), 2,
        "One row for each in or out signal. A routine with several has more rows below, with "
        "the same RID and name, or with both empty.",
    ),
    "blocks": Form(
        "NvM blocks", "block", (
            _c("Block name", "NVRAM block", "Letters, digits and _", NAME, need=True,
               example="NvM_OilPressure", also="block nvmblock nvramblock", width=30),
            _c("Description", "NVRAM block", "Text of the container (DESC)", ABOUT,
               example="Learned oil pressure", width=34),
            _c("NVRAM block identifier", "NVRAM block", "If empty, the next free one", "text",
               "NvMNvramBlockIdentifier", also="nvmid id blocknumber blockid", width=9),
            _c("NV block length (byte)", "Block management", "Without CRC", "text",
               "NvMNvBlockLength", need=True, example="12",
               also="lengthbytes sizebyte sizebytes lengthbyte", width=10),
            _c("Block management type", "Block management", "", "enum",
               "NvMBlockManagementType", example="NATIVE", also="blocktype type", width=12),
            _c("NV block num", "Block management",
               "2 for REDUNDANT", "text", "NvMNvBlockNum",
               width=9, also="nvcopies"),
            _c("Block use CRC", "Block management", "", "yes", "NvMBlockUseCrc",
               example="Yes", width=8, also="crc"),
            _c("Block CRC type", "Block management", "", "enum", "NvMBlockCrcType",
               example="CRC16", width=10, also="crctype"),
            _c("Select block for ReadAll", "ReadAll, WriteAll and jobs", "NvM_ReadAll", "yes",
               "NvMSelectBlockForReadAll", example="Yes", width=10, also="readatstart"),
            _c("Select block for WriteAll", "ReadAll, WriteAll and jobs", "NvM_WriteAll",
               "yes", "NvMSelectBlockForWriteAll", example="Yes", width=10,
               also="writeatshutdown"),
            _c("Block write protection", "ReadAll, WriteAll and jobs",
               "Initial write protection", "yes", "NvMBlockWriteProt", width=10,
               also="writeprotected"),
            _c("Block job priority", "ReadAll, WriteAll and jobs", "0 is immediate", "text",
               "NvMBlockJobPriority", width=9, also="jobpriority"),
            _c("Fee block", "Memory abstraction",
               "NvMNameOfFeeBlock. Has to be configured in Fee too", "ref",
               "NvMNameOfFeeBlock", example="/Demo/Fee/NvM_OilPressure", width=36),
            _c("Ea block", "Memory abstraction",
               "NvMNameOfEaBlock. Has to be configured in Ea too", "ref", "NvMNameOfEaBlock",
               only=True, width=36),
            _c("RAM block data address", "RAM, ROM and callbacks", "Permanent RAM block",
               "text", "NvMRamBlockDataAddress", example="&OilPressure_Ram", width=24,
               also="ramaddress"),
            _c("ROM block data address", "RAM, ROM and callbacks", "Default data", "text",
               "NvMRomBlockDataAddress", width=24, also="romdefaults"),
            _c("Init block callback", "RAM, ROM and callbacks", "C function", "text",
               "NvMBlockDescriptor/NvMInitBlockCallback NvMInitBlockCallbackFnc", width=24,
               also="initcallback"),
            _c("Single block callback", "RAM, ROM and callbacks", "C function", "text",
               "NvMBlockDescriptor/NvMSingleBlockCallback NvMSingleBlockCallbackFnc", width=24,
               also="jobendcallback"),
            _LIKE,
        ),
        text="One row for each NvMBlockDescriptor.",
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
    """DEM_SEVERITY_NO_SEVERITY becomes NO_SEVERITY, because all of them begin with the same."""
    start = commonprefix(choices)
    start = start[: start.rfind("_") + 1] if len(choices) > 1 else ""
    return {text.removeprefix(start): text for text in dict.fromkeys([*choices, *also])}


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
                hint = "x: no session check"
                for name in (_ALL, *names):
                    self.columns.append(Shown(
                        f"{way.title}: {name}", hint, "Access", "tick", also, {None: sessions},
                        [_TICK], session=name, way=way,
                    ))  # fmt: skip
                    hint = "x: allowed in this session"
            if security and (security.used or self._targets(security)):
                self.columns.append(Shown(
                    f"{way.title}: security level", "Needed security level", "Access",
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
        own |= {plain(f"{s.way.title}: security"): s for s in self.columns if s.kind == "security"}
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
            plain(f"{w.title}: security level"): "" for w in self.form.ways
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
        for title, place in self.places.items():  # StartRoutineIn is also a start request
            part = "results" if "Results" in title else title.partition("Routine")[0]
            found[plain(part + (" request" if title.endswith("In") else " response"))] = place
        if text:
            if plain(text) not in found:
                raise ToolError(f"“{text}” is not one of: {', '.join(self.places)}.")
            return found[plain(text)]
        if any(t for s, t in cells.items() if s.column.line and s.kind != "of" and not s.raw):
            raise ToolError("The signal needs a “Signal direction”, such as “StartRoutineIn”.")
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
