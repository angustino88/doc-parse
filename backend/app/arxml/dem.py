"""All attributes that AUTOSAR has for an event and a DTC, also those that no file uses yet.

They are from the chapter “Configuration specification” of AUTOSAR_SWS_DiagnosticEventManager,
releases 4.0.3, 4.2.2 and R22-11. How a value is written is learned from the files if one of them
has it, see Patterns. Only for the others it comes from here.
"""

from dataclasses import dataclass

# After the name: its type, “!” if AUTOSAR wants it always, and the release if only one of 4.2.2 and
# R22-11 has it.
# Types: i whole number, f number, b true or false, s text, e(one of these), r(kinds it can name)
_SEVERITY = "CHECK_AT_NEXT_HALT CHECK_IMMEDIATELY MAINTENANCE_ONLY NO_SEVERITY"
_READY = (
    "AC BOOSTPR CAT CMPRCMPT EGSENS ERG EVAP FLSYS HCCAT HTCAT MISF NONE NOXCAT O2SENS O2SENSHT "
    "PMFLT SECAIR"
)
_COUNTER = """
    DemDebounceCounterIncrementStepSize i!
    DemDebounceCounterDecrementStepSize i!
    DemDebounceCounterFailedThreshold i!
    DemDebounceCounterPassedThreshold i!
    DemDebounceCounterJumpUp b!
    DemDebounceCounterJumpUpValue i!
    DemDebounceCounterJumpDown b!
    DemDebounceCounterJumpDownValue i!
"""
_TIME = """
    DemDebounceTimeFailedThreshold f!
    DemDebounceTimePassedThreshold f!
"""
_CALLBACKS = """
DemCallbackClearEventAllowed
    DemCallbackClearEventAllowedFnc s
    DemClearEventAllowedBehavior e(DEM_NO_STATUS_BYTE_CHANGE DEM_ONLY_THIS_CYCLE_AND_READINESS)! new
DemCallbackEventDataChanged
    DemCallbackEventDataChangedFnc s
DemCallbackEventStatusChanged
    DemCallbackEventStatusChangedFnc s 4.2
DemCallbackEventUdsStatusChanged
    DemCallbackEventUdsStatusChangedFnc s R22-11
DemCallbackMonitorStatusChanged
    DemCallbackMonitorStatusChangedFnc s R22-11
DemCallbackEventSyncStorageProcessed
    DemCallbackEventSyncStorageProcessedFnc s! R22-11
DemCallbackInitMForE
    DemCallbackInitMForEFnc s
"""

_NEW = f"""
DemEventParameter
    DemEventKind e(DEM_EVENT_KIND_BSW DEM_EVENT_KIND_SWC)!
    DemEventAvailable b!
    DemEventAvailableInVariant b R22-11
    DemOperationCycleRef r(DemOperationCycle)!
    DemEnableConditionGroupRef r(DemEnableConditionGroup)
    DemStorageConditionGroupRef r(DemStorageConditionGroup)
    DemEventFailureCycleCounterThreshold i! 4.2
    DemEventConfirmationThreshold i! R22-11
    DemEventConfirmationThresholdCounterAdaptable b R22-11
    DemEventRecoverableInSameOperationCycle b R22-11
    DemEventReportingType e(IMMEDIATE_FAIL_AND_SYNCHRONOUS_PROCESSING STANDARD_REPORTING STANDARD_REPORTING_WITH_MONITOR_DATA)! R22-11
    DemReportBehavior e(REPORT_AFTER_INIT REPORT_BEFORE_INIT)
    DemFFPrestorageSupported b!
    DemFFPrestorageInNvm b R22-11
    DemComponentClassRef r(DemComponent)
    DemComponentPriority i
    DemCausalityDelayTime f R22-11
    DemEventAssociatedIdentification i R22-11
    DemOBDGroupingAssociativeEventsRef r(DemEventParameter)
DemIndicatorAttribute
    DemIndicatorRef r(DemIndicator)!
    DemIndicatorBehaviour e(DEM_INDICATOR_BLINKING DEM_INDICATOR_BLINK_CONT DEM_INDICATOR_CONTINUOUS DEM_INDICATOR_FAST_FLASH DEM_INDICATOR_SLOW_FLASH)!
    DemIndicatorFailureCycleCounterThreshold i
    DemIndicatorHealingCycleCounterThreshold i!
{_CALLBACKS}
DemDTC
    DemDTCSeverity e({" ".join(f"DEM_SEVERITY_{s}" for s in _SEVERITY.split())})
    DemDTCFunctionalUnit i
    DemWWHOBDDTCClass e(DEM_DTC_WWHOBD_CLASS_A DEM_DTC_WWHOBD_CLASS_B1 DEM_DTC_WWHOBD_CLASS_B2 DEM_DTC_WWHOBD_CLASS_C DEM_DTC_WWHOBD_CLASS_NOCLASS)
    DemNvStorageStrategy e(DURING_SHUTDOWN IMMEDIATE_AT_FIRST_OCCURRENCE) R22-11
    DemDTCAttributesRef r(DemDTCAttributes)!
    DemObdDTCRef r(DemObdDTC)
DemDTCAttributes
    DemDTCPriority i!
    DemDTCSignificance e(DEM_EVENT_SIGNIFICANCE_FAULT DEM_EVENT_SIGNIFICANCE_OCCURRENCE)
    DemMemoryDestinationRef c(DemPrimaryMemory DemMirrorMemory DemUserDefinedMemory)
    DemAgingAllowed b! 4.2
    DemAgingCycleRef r(DemOperationCycle)
    DemAgingCycleCounterThreshold i
    DemAgingCycleCounterThresholdForTFSLC i
    DemImmediateNvStorage b! 4.2
    DemEventMemoryEntryFdcThresholdStorageValue i 4.2
    DemMaxNumberFreezeFrameRecords i
    DemFreezeFrameClassRef r(DemFreezeFrameClass)
    DemFreezeFrameRecNumClassRef r(DemFreezeFrameRecNumClass)
    DemExtendedDataClassRef r(DemExtendedDataClass)
    DemJ1939FreezeFrameClassRef r(DemJ1939FreezeFrameClass)
    DemJ1939ExpandedFreezeFrameClassRef r(DemJ1939FreezeFrameClass)
    DemJ1939DTC_J1939NodeRef r(DemJ1939Node) 4.2
    DemWWHOBDFreezeFrameClassRef r(DemFreezeFrameClass) 4.2
    DemUDSOBDFreezeFrameClassRef r(DemFreezeFrameClass) R22-11
DemObdDTC
    DemDtcValue i
    DemDtcValue3Byte i R22-11
    DemJ1939DTCValue i
    DemConsiderPtoStatus b!
    DemEventOBDReadinessGroup e({" ".join(f"DEM_OBD_RDY_{s}" for s in sorted({*_READY.split(), "FLSYS_NONCONT"}))} DEM_OBD_RDY_CSER DEM_OBD_RDY_DOR DEM_OBD_RDY_ECS DEM_OBD_RDY_EGR DEM_OBD_RDY_GPF DEM_OBD_RDY_NOXADSORB DEM_OBD_RDY_OTHER DEM_OBD_RDY_PCV DEM_OBD_RDY_VVT)
DemDebounceCounterBased
    DemDebounceCounterBasedClassRef r(DemDebounceCounterBasedClass)!
DemDebounceTimeBase
    DemDebounceTimeBaseRef r(DemDebounceTimeBaseClass)!
DemDebounceTimeBased
    DemDebounceTimeBasedClassRef r(DemDebounceTimeBasedClass)!
DemDebounceCounterBasedClass
    {_COUNTER}
    DemDebounceBehavior e(DEM_DEBOUNCE_FREEZE DEM_DEBOUNCE_RESET)!
    DemDebounceCounterStorage b!
    DemCounterBasedFdcThresholdStorageValue i R22-11
DemDebounceTimeBaseClass
    {_TIME}
    DemDebounceBehavior e(DEM_DEBOUNCE_FREEZE DEM_DEBOUNCE_RESET)!
DemDebounceTimeBasedClass
    {_TIME}
    DemDebounceBehavior e(DEM_DEBOUNCE_FREEZE DEM_DEBOUNCE_RESET)!
    DemTimeBasedFdcThresholdStorageValue f
DemDebounceMonitorInternal
DemCallbackGetFDC
    DemCallbackGetFDCFnc s
"""  # noqa: E501

_OLD = f"""
DemEventParameter
    DemEventKind e(DEM_EVENT_KIND_BSW DEM_EVENT_KIND_SWC)!
    DemMaxNumberFreezeFrameRecords i!
    DemFreezeFrameClassRef r(DemFreezeFrameClass)
    DemFreezeFrameRecNumClassRef r(DemFreezeFrameRecNumClass)!
    DemExtendedDataClassRef r(DemExtendedDataClass)
DemEventClass
    DemEventPriority i!
    DemEventSignificance e(DEM_EVENT_SIGNIFICANCE_FAULT DEM_EVENT_SIGNIFICANCE_OCCURRENCE)
    DemEventDestination e(DEM_DTC_ORIGIN_MIRROR_MEMORY DEM_DTC_ORIGIN_PERMANENT_MEMORY DEM_DTC_ORIGIN_PRIMARY_MEMORY DEM_DTC_ORIGIN_SECONDARY_MEMORY)
    DemOperationCycleRef r(DemOperationCycle)!
    DemEnableConditionGroupRef r(DemEnableConditionGroup)
    DemStorageConditionGroupRef r(DemStorageConditionGroup)
    DemAgingAllowed b!
    DemAgingCycleRef c(DemAgingCycle DemOperationCycle)
    DemAgingCycleCounterThreshold i
    DemEventFailureCycleRef r(DemOperationCycle)
    DemEventFailureCycleCounterThreshold i
    DemFFPrestorageSupported b!
    DemConsiderPtoStatus b!
    DemEventOBDReadinessGroup e({" ".join(f"DEM_OBD_RDY_{s}" for s in _READY.split())})!
DemIndicatorAttribute
    DemIndicatorRef r(DemIndicator)!
    DemIndicatorBehaviour e(DEM_INDICATOR_BLINKING DEM_INDICATOR_BLINK_CONT DEM_INDICATOR_CONTINUOUS)!
    DemIndicatorFailureCycleSource e(DEM_FAILURE_CYCLE_EVENT DEM_FAILURE_CYCLE_INDICATOR)!
    DemIndicatorFailureCycleRef r(DemOperationCycle)
    DemIndicatorFailureCycleCounterThreshold i
    DemIndicatorHealingCycleRef r(DemOperationCycle)!
    DemIndicatorHealingCycleCounterThreshold i!
DemCallbackClearEventAllowed
    DemCallbackClearEventAllowedFnc s
DemCallbackEventDataChanged
    DemCallbackEventDataChangedFnc s
DemCallbackEventStatusChanged
    DemCallbackEventStatusChangedFnc s
DemCallbackInitMForE
    DemCallbackInitMForEFnc s
DemDTCClass
    DemDTCSeverity e(DEM_DTC_SEV_CHECK_AT_NEXT_HALT DEM_DTC_SEV_IMMEDIATELY DEM_DTC_SEV_MAINTENANCE_ONLY DEM_DTC_SEV_NO_SEVERITY)
    DemDTCFunctionalUnit i!
    DemImmediateNvStorage b!
    DemObdDTC i
DemDebounceCounterBased
    {_COUNTER}
DemDebounceTimeBase
    {_TIME}
DemDebounceMonitorInternal
DemCallbackGetFDC
    DemCallbackGetFDCFnc s
"""  # noqa: E501

# Some containers can be in an event several times
SEVERAL = {
    "DemIndicatorAttribute", "DemCallbackEventStatusChanged", "DemCallbackEventUdsStatusChanged",
}  # fmt: skip
# References to a container that several events or DTCs share, and that has attributes of them
SHARED = {
    "DemDTCAttributesRef", "DemObdDTCRef", "DemDebounceCounterBasedClassRef",
    "DemDebounceTimeBaseRef", "DemDebounceTimeBasedClassRef",
}  # fmt: skip
_DEST = {
    "i": ("NUMERICAL", "INTEGER"), "f": ("NUMERICAL", "FLOAT"), "b": ("NUMERICAL", "BOOLEAN"),
    "e": ("TEXTUAL", "ENUMERATION"), "s": ("TEXTUAL", "FUNCTION-NAME"),
}  # fmt: skip


@dataclass(frozen=True)
class Attribute:
    container: str
    column: str
    type: str
    needed: bool
    choices: tuple[str, ...]  # texts, or the kinds of container that a reference can go to
    release: str  # “4.2” or “R22-11”, if only this one has it

    @property
    def reference(self) -> bool:
        return self.type in "rc"

    @property
    def tag(self) -> str:
        return "ECUC-REFERENCE-VALUE" if self.reference else f"ECUC-{self._dest[0]}-PARAM-VALUE"

    @property
    def dest(self) -> str:
        if self.reference:
            return "ECUC-CHOICE-REFERENCE-DEF" if self.type == "c" else "ECUC-REFERENCE-DEF"
        return f"ECUC-{self._dest[1]}{'-DEF' if self.type == 's' else '-PARAM-DEF'}"

    @property
    def _dest(self) -> tuple[str, str]:
        return _DEST[self.type]


def _read(table: str) -> dict[str, list[Attribute]]:
    found: dict[str, list[Attribute]] = {}
    container = ""
    for line in table.splitlines():
        if line and not line.startswith(" "):
            container = line
            found[container] = []
        elif text := line.strip():
            column, rest = text.split(" ", 1)
            type, choices, more = rest[0], "", rest[1:]
            if more.startswith("("):
                choices, more = more[1:].split(")", 1)
            release = more.replace("!", "").strip()
            found[container].append(
                Attribute(container, column, type, "!" in more, tuple(choices.split()),
                          "" if release == "new" else release)
            )  # fmt: skip
    return found


NEW, OLD = _read(_NEW), _read(_OLD)  # since AUTOSAR 4.2, and before


def parent(container: str, old: bool) -> str:
    """Where a container of an event is that can be made here. The way of debouncing cannot,
    because only one of them can be there."""
    if container == "DemIndicatorAttribute":
        return "DemEventClass" if old else "DemEventParameter"
    if container.startswith("DemCallback") and container != "DemCallbackGetFDC":
        return "DemEventParameter"
    return ""
