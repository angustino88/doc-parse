"""An invented project, written the way the generators write.

It is for the tests, and for everybody who wants to see the tool before using own files. All names
and numbers are made up. It has what makes such files hard to read: #if inside of rows, commas at
the start of lines, names that are only in comments, packed bits, tables in macros, mixed line
ends, and headers that are missing.
"""

import io
import re
import zipfile
from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

_HEAD = "\n/*\n * This is an invented file.\n{extra} */\n"


@dataclass(frozen=True)
class _Kind:
    name: str
    tx: int
    rx: int
    events: int
    dtcs: int
    blocks: int
    ethernet: bool
    triggered: bool  # a switch that adds a field to each sent signal


VARIANTS = [
    _Kind("ALPHA", 14, 22, 40, 18, 12, False, False),
    _Kind("BETA", 9, 16, 55, 25, 10, True, True),
]
_TOPICS = [
    "EngineSpeed", "BrakePressure", "SteeringAngle", "WheelSpeed", "BatteryState", "DoorStatus",
    "AmbientTemp", "GearState", "YawRate", "LightRequest", "ChargeLimit", "CabinHeat",
]  # fmt: skip


def _section(module: str, kind: str, body: str) -> str:
    return (
        f'#define {module}_START_SEC_{kind}\n#include "{module}_MemMap.h"\n\n{body}\n'
        f'#define {module}_STOP_SEC_{kind}\n\n#include "{module}_MemMap.h"\n\n'
    )


def _guarded(name: str, body: str, extra: str = "") -> str:
    guard = name.replace(".", "_").upper()
    return f"{_HEAD.format(extra=extra)}\n#ifndef {guard}\n#define {guard}\n\n{body}\n#endif /* {guard} */\n"


def _banner(module: str) -> str:
    return (
        f" * $Generator__: {module} / AR45.11.0.0                Module Package Version\n"
        " * $Editor_____: DemoEditor_2026.1.0\n"
    )


def _messages(kind: _Kind, direction: str, count: int) -> list[str]:
    return [
        f"{_TOPICS[i % len(_TOPICS)]}_{i // len(_TOPICS) + 1}_{kind.name.title()}_{direction}"
        for i in range(count)
    ]


def _canif(kind: _Kind) -> dict[str, str]:
    tx, rx = _messages(kind, "OUT", kind.tx), _messages(kind, "IN", kind.rx)
    controllers = 2
    split = [kind.tx // 2, kind.tx - kind.tx // 2]
    cfg = f"""#include "Can.h"

#define CANIF_CFG_VAR_PC                                1
#define CANIF_CONFIGURATION_VARIANT         CANIF_CFG_VAR_PC
#define CANIF_PUBLIC_TXBUFFERING            STD_ON
#define CANIF_METADATA_SUPPORT              STD_OFF
#define CANIF_RB_CALIBRATION   (STD_OFF)
#define CANIF_TOTAL_TXPDUS      {kind.tx}u
#define CANIF_TOTAL_CTRLS       {controllers}u
#define CANIF_CFG_NUM_CANRXPDUIDS       {kind.rx}u
#define CANIF_CFG_TOTAL_HOH_NUM       {kind.tx + kind.rx}u

"""
    cfg += "".join(f"#define CanIfConf_CanIfTxPduCfg_{n}        {i}\n" for i, n in enumerate(tx))
    cfg += "".join(f"#define CanIfConf_CanIfRxPduCfg_{n}        {i}\n" for i, n in enumerate(rx))
    cfg += "".join(f"#define CanIf_Buffer_CustId_Bu_{n}   {i}u\n" for i, n in enumerate(tx))
    cfg += "".join(f"#define CanIf_Hth_CustId_{n}   {i}u\n" for i, n in enumerate(tx))
    cfg += "".join(f"#define CanIfConf_CanIfCtrlCfg_CanIfCtrlCfg_{i + 1}   {i}\n" for i in range(2))
    cfg += "".join(f"#define CanIf_Ctrl_CustId_CanIfCtrlCfg_{i + 1}       {i}u\n" for i in range(2))
    cfg += """
typedef enum
{
  STANDARD_CAN = 0x00, /* 11 bit */
  STANDARD_FD_CAN = 0x01,
  EXTENDED_CAN,
  EXTENDED_FD_CAN
} CanIf_Cfg_TxPduCanIdType_ten;
typedef enum { CANIF_NO_UL = 0, CAN_NM, CAN_TSYN, PDUR, XCP } CanIf_Cfg_UserType_ten;
typedef enum { CANIF_PRV_BASIC_E, CANIF_PRV_FULL_E } CanIf_Prv_HrhType_ten;

typedef struct
{
  CanIf_Prv_HrhType_ten HrhType_en;
  PduIdType PduIdx_t;
  uint32 NumRxPdus_u32;   /* how many PDUs this object receives */
  boolean RangeMask_b;
  uint8 ControllerId_u8;
} CanIf_Cfg_Hrhtype_tst;

typedef struct
{
#if (CANIF_RB_CALIBRATION == STD_ON)
  uint8 Calibration_u8;
#endif
  uint8 ReadStatus_u8;
  uint16 RxBufferIdx_u16;
  uint8 IndexForUL_u8;
  uint8 CanIdtype_u8;  /* 0x20 STANDARD_CAN, 0x31 STANDARD_FD_CAN */
  uint8 Dlc_u8;
  Can_IdType CanId_t;
  Can_HwHandleType Hrhref_t;
  PduIdType RxPduTargetId_t;
} CanIf_Cfg_RxPduType_tst;

typedef struct {
  const uint32* BufferIdPtr;
  uint32 TotalBufferCount;
  const uint32* TxPduIdPtr;
  uint32 TotalTxPduCount;
  uint8 CtrlId;
  boolean WakeupSupport;
} CanIf_Cfg_CtrlConfig_tst;

typedef struct {
  const CanIf_Cfg_CtrlConfig_tst* CanIf_CtrlConfigPtr;
  Can_HwHandleType CanObjectId;
} CanIf_Cfg_HthConfig_tst;

typedef struct {
  const CanIf_Cfg_HthConfig_tst* CanIf_HthConfigPtr;
  uint8 BufferSize;
} CanIf_Cfg_TxBufferConfig_tst;

typedef struct {
  const CanIf_Cfg_TxBufferConfig_tst* CanIf_TxBufferConfigPtr;
  PduIdType TxPduId;
  PduIdType TxPduTargetPduId;
#if (CANIF_METADATA_SUPPORT == STD_ON)
  boolean MetaData;
#endif
  CanIf_Cfg_TxPduCanIdType_ten TxPduCanIdType;
  CanIf_Cfg_UserType_ten TxPduTxUserUL;
  void (*UserTxConfirmation)(PduIdType id);
  Can_IdType TxPduCanId;
  boolean TxTruncEnabled;
  uint8 TxPduLength;
} CanIf_Cfg_TxPduConfig_tst;
"""
    lists, start = "", 0
    for index, count in enumerate(split, 1):
        ids = ", ".join(f"CanIfConf_CanIfTxPduCfg_{n}" for n in tx[start : start + count])
        buffers = ", ".join(f"CanIf_Buffer_CustId_Bu_{n}" for n in tx[start : start + count])
        lists += f"/*CanIfCtrlCfg_{index}*/\n"
        lists += f"static const uint32 CanIf_TxPdus_Ctrl_{index}[{count}] =\n{{ {ids} }};\n"
        lists += f"static const uint32 CanIf_BufferId_Ctrl_{index}[{count}] = {{ {buffers} }};\n"
        start += count
    rows = [
        f"/*{i}:CanIfCtrlCfg_{i + 1} */\n{{/*(0)*/&CanIf_BufferId_Ctrl_{i + 1}[0], /*(1)*/{c}, "
        f"/*(2)*/&CanIf_TxPdus_Ctrl_{i + 1}[0], /*(3)*/{c}, /*(4)*/{i},   /*(5)*/FALSE  }}\n"
        for i, c in enumerate(split)
    ]
    data = lists + "static const CanIf_Cfg_CtrlConfig_tst CanIf_CtrlGen_a[] =\n{\n"
    data += ",\n".join(rows) + "\n};\n\n"
    rows = [
        f"/*{i}:{n}*/\n{{ &CanIf_CtrlGen_a[CanIf_Ctrl_CustId_CanIfCtrlCfg_{1 if i < split[0] else 2}]"
        f", {i + kind.rx}u }}\n"
        for i, n in enumerate(tx)
    ]
    data += "static const CanIf_Cfg_HthConfig_tst CanIf_HthGen_a[] =\n{\n" + ",\n".join(rows)
    rows = [
        f"/*{i}:Bu_{n}*/\n{{ &CanIf_HthGen_a[CanIf_Hth_CustId_{n}], 1u }}\n"
        for i, n in enumerate(tx)
    ]
    data += "};\n\nstatic const CanIf_Cfg_TxBufferConfig_tst CanIf_TxBufferGen_a[] =\n{\n"
    data += ",\n".join(rows) + "};\n\n"
    rows = [
        f"/*{i}:{n}*/\n\n{{ /*CanIf_TxBufferConfigPtr*/&CanIf_TxBufferGen_a"
        f"[CanIf_Buffer_CustId_Bu_{n}] ,  \n/*TxPduId*/CanIfConf_CanIfTxPduCfg_{n} , "
        f"/*TxPduTargetPduId*/ {i} , \n/*TxPduCanIdType*/"
        f"{'STANDARD_FD_CAN' if i % 3 else 'STANDARD_CAN'},   /*TxPduTxUserUL*/PDUR,      "
        f"/*UserTxConfirmation*/&PduR_CanIfTxConfirmation, /*TxPduCanId*/ 0x{0x100 + 16 * i:x}    ,"
        f"/*TxTruncEnabled*/ FALSE,/*TxPduLength*/{64 if i % 3 else 8}u }}\n"
        for i, n in enumerate(tx)
    ]
    data += "const CanIf_Cfg_TxPduConfig_tst CanIf_TxPduGen_a[] =\n{\n" + ",\n".join(rows) + "};\n"
    rows = [f"  /*{i}: {n}*/\n  {{CANIF_PRV_FULL_E, {i}u, 1u, FALSE, {i % 2}u }},\n"
            for i, n in enumerate(rx)]  # fmt: skip
    data += f"\nstatic const CanIf_Cfg_Hrhtype_tst CanIf_Prv_HrhConfig_tacst[{kind.rx}] =\n{{\n"
    data += "".join(rows) + "};\n"
    rows = [
        f"/*{i}:{n}*/\n    {{\n        CANIF_READ_NONE,         0xFFFF,            5u,           "
        f"0x{'31' if i % 2 else '20'}u,            {8 + 8 * (i % 2)}u,         0x{0x300 + i:x}u,        "
        f"{i},         PduRConf_PduRSrcPdu_{n}_CanIf2PduR    }},\n"
        for i, n in enumerate(rx)
    ]
    data += f"\nstatic const CanIf_Cfg_RxPduType_tst CanIf_Prv_RxPduConfig_tacst[{kind.rx}] =\n{{\n"
    data += "".join(rows) + "};\n\n"
    data += "static const uint16 CanIf_TxPduId_MappingTable[] =\n{\n"
    data += "".join(f"/*{n}*/\n{i},\t\n" for i, n in enumerate(tx)) + "};\n"
    data += """
static const CanIf_RxCbk_Prototype CanIf_Prv_ULName_ta__fct[] =
{
{NULL_PTR},
{&PduR_CanIfRxIndication},
{&Xcp_CanIfRxIndication},

};
"""
    code = _HEAD.format(extra=_banner("CanIf"))
    code += '#include "CanIf_Prv.h"\n#include "CanIf_Cbk.h"\n\n'
    return {
        "CanIf_Cfg.h": _guarded("CanIf_Cfg.h", cfg, _banner("CanIf")),
        "CanIf_PBcfg.c": code + _section("CANIF", "CONFIG_DATA_UNSPECIFIED", data),
    }


def _pdur(kind: _Kind) -> dict[str, str]:
    tx, rx = _messages(kind, "OUT", kind.tx), _messages(kind, "IN", kind.rx)
    # The last received message goes through a gateway to the first sent one
    names = "".join(f"#define PduRConf_PduRSrcPdu_{n}_CanIf2PduR   {i}\n" for i, n in enumerate(rx))
    names += "".join(
        f"#define PduRConf_PduRDestPdu_{n}_PduR2CanIf   {i}\n" for i, n in enumerate(tx)
    )
    names += "".join(f"#define PduRConf_PduRSrcPdu_{n}_Com2PduR   {i}\n" for i, n in enumerate(tx))
    up = "".join(
        "{ 0 ,(PduR_upIfRxIndicationFP) PduR_GF_If_RxIndication},   " + f"/*{n}_CanIf2PduR*/\n"
        if i == len(rx) - 1
        else f"{{ ComConf_ComIPdu_IP_{n}_Rx, (PduR_upIfRxIndicationFP) PduR_RF_Com_RxIndication }},"
        f"   /*{n}_CanIf2PduR*/\n"
        for i, n in enumerate(rx)
    )
    confirm = "".join(
        f"{{ ComConf_ComIPdu_IP_{n}_Tx, (PduR_upTxConfirmationFP) PduR_RF_Com_TxConfirmation }},"
        f"   /*{n}_PduR2CanIf*/\n"
        for n in tx
    )
    down = "".join(
        f"/*Index: {i} Src: {n}_Com2PduR Dest: {n}_PduR2CanIf*/\n"
        f"{{ CanIfConf_CanIfTxPduCfg_{n}, PduR_RF_CanIf_Transmit }},\n"
        for i, n in enumerate(tx)
    )
    code = f"""{_HEAD.format(extra="")}
#include "PduR_Prv.h"
#include "PduR_Cfg_SymbolicNames.h"

#if defined(PDUR_CONFIG_SINGLE_IFRX)
#define PduR_CanIfRxToUp NULL_PTR
#else
static const PduR_upRxToUp PduR_CanIfRxToUp[] =
{{
{up}}};
#endif
static const PduR_upTxToUp PduR_CanIfTxToUp[] = {{
{confirm}}};
static const PduR_loTxToLo PduR_comToLo[] = {{
{down}}};
static const PduR_gwIfTxType PduR_gwIfTx[] = {{
/*Index: 0  SrcPdu: {rx[-1]}_CanIf2PduR  DestPdu: {tx[0]}_PduR2CanIf*/
{{ CanIfConf_CanIfTxPduCfg_{tx[0]}, PduR_RF_CanIf_Transmit }},
{{ NULL_PTR, PDUR_INVALID_ID }} /* Invalid entry to break the loop */
}};
"""
    return {
        "PduR_Cfg_SymbolicNames.h": _guarded("PduR_Cfg_SymbolicNames.h", names),
        "PduR_Cfg.h": _guarded(
            "PduR_Cfg.h",
            "#define PDUR_COM_SUPPORT (1)\n#define PDUR_DOIP_SUPPORT "
            f"({int(kind.ethernet)})\n#define PduR_RF_CanIf_Transmit (4)\n",
        ),
        "PduR_PBcfg.c": code,
    }


def _com(kind: _Kind) -> dict[str, str]:
    tx, rx = _messages(kind, "OUT", kind.tx), _messages(kind, "IN", kind.rx)[:-1]
    per_pdu = 3
    internal = f"""#define COM_TxFilters
{"#define COM_SigTriggeredOnChange" if kind.triggered else "/* COM_SigTriggeredOnChange: compiler switch is not enabled */"}
/* COM_TxInvalid: compiler switch is not enabled */
"""
    names = "".join(f"#  define ComConf_ComIPdu_IP_{n}_Tx {i}\n" for i, n in enumerate(tx))
    names += "".join(f"#  define ComConf_ComIPdu_IP_{n}_Rx {i}\n" for i, n in enumerate(rx))
    inner = "#ifdef COM_PBCFG_INCLUDE_INT_SYM_NAMES\n"
    inner += "".join(f"#  define   ComIPdu_Internal_IP_{n}_Tx {i}\n" for i, n in enumerate(tx))
    inner += "".join(f"#  define   ComIPdu_Internal_IP_{n}_Rx {i}\n" for i, n in enumerate(rx))
    inner += "#endif\n"

    def signals(pdus: list[str], direction: str) -> str:
        rows, handle = "", 0
        for number, pdu in enumerate(pdus):
            for index in range(per_pdu):
                rows += f"""    {{
#ifdef COM_TxInvalid
        0x0uL, /* dataInvalidVal_u32 */
#endif
        0x{index}uL, /* initVal_u32 */
        {index * 8}u, /* bitPos_uo */
        {handle}u, /* Handle Id: ComConf_ComSignal_{pdu.split("_")[0]}{number}_Sig{index} */
        8, /* bitSize_uo */
"""
                if direction == "Tx":
                    rows += f"""#ifdef COM_SigTriggeredOnChange
        {handle}, /* idxOldValue_uo */
#endif
"""
                rows += f"""        (Com_IpduId_tuo)ComIPdu_Internal_IP_{pdu}_{direction}, /* idComIPdu_uo */
        0x52 /* general_u8 */
    }},
"""
                handle += 1
        return rows

    def ipdus(pdus: list[str], direction: str) -> str:
        rows = ""
        for index, pdu in enumerate(pdus):
            router = "PduRConf_PduRSrcPdu_" + pdu + "_Com2PduR" if direction == "Tx" else "NULL_PTR"
            rows += f"""    {{   /*Ipdu: IP_{pdu}_{direction}*/
        &Com_dIP_{pdu}_{direction}Byte[0],              /*Pointer to the Ipdu Buffer*/
        {router},              /* PduR Id */
        {index * per_pdu}u,  /* First signal */
        {per_pdu}u,  /* Number of signals */
        0x1003  /*Transmission Type*/
    }},
"""
        return rows

    code = f"""{_HEAD.format(extra="")}
#define COM_DontUseExternalSymbolicNames
#include "Com_Prv.h"
#include "Com_PBcfg_Variant.h"
#define COM_PBCFG_INCLUDE_INT_SYM_NAMES
#include "Com_PBcfg_InternalSymbolicNames.h"

static VAR(uint8, COM_VAR) Com_dIP_Unused[8];

"""
    data = f"""const Com_Prv_xTxSigCfg_tst Com_Prv_xTxSigCfg_acst[COM_NUM_TX_SIGNALS] =
{{
{signals(tx, "Tx")}}};
const Com_Prv_xRxSigCfg_tst Com_Prv_xRxSigCfg_acst[COM_NUM_RX_SIGNALS] =
{{
{signals(rx, "Rx")}}};
const Com_Prv_xTxIpduInfoCfg_tst Com_Prv_xTxIpduCfg_acst[] =
{{
{ipdus(tx, "Tx")}}};
const Com_Prv_xRxIpduInfoCfg_tst Com_Prv_xRxIpduCfg_acst[] =
{{
{ipdus(rx, "Rx")}}};
"""
    data += "".join(
        f"const Com_TransModeInfo_tst Com_IP_{n}_TransModeInfo_cst = /* mode */ {{ {i + 1}u, 0u, "
        f"0x9 }};\n"
        for i, n in enumerate(tx)
    )
    return {
        "Com_Cfg_Internal.h": _guarded("Com_Cfg_Internal.h", internal),
        "Com_Cfg_SymbolicNames.h": _guarded("Com_Cfg_SymbolicNames.h", names),
        "Com_PBcfg_InternalSymbolicNames.h": inner,
        "Com_PBcfg_Variant.h": _guarded(
            "Com_PBcfg_Variant.h",
            f"#define COM_NUM_TX_SIGNALS ({len(tx) * per_pdu}u)\n"
            f"#define COM_NUM_RX_SIGNALS ({len(rx) * per_pdu}u)\n",
        ),
        "Com_PBcfg.c": code + _section("COM", "CONFIG_DATA_POSTBUILD_UNSPECIFIED", data),
    }


def _events(kind: _Kind) -> list[str]:
    causes = ["ShortToGround", "OpenLoad", "Timeout", "Implausible"]
    return [
        f"{_TOPICS[i % len(_TOPICS)]}_{causes[i % len(causes)]}_{i + 1}" for i in range(kind.events)
    ]


def _dem(kind: _Kind) -> dict[str, str]:
    events = _events(kind)
    dtcs = [f"DTC_{_TOPICS[i % len(_TOPICS)]}_{i + 1}" for i in range(kind.dtcs)]
    ids = "".join(
        f"#define DemConf_DemEventParameter_{e}   {i}u\n" for i, e in enumerate(events, 1)
    )
    ids += f"#define DEM_EVENTID_COUNT  {kind.events}u\n"
    dtc_of = [i % kind.dtcs + 1 for i in range(kind.events)]
    conditions = ["IgnitionOn", "VoltageOk", "NetworkAwake"]
    ids += "".join(
        f"#define DemConf_DemEnableCondition_{c}   {i}u\n" for i, c in enumerate(conditions)
    )
    links = ""
    links += "".join(f"#define DemConf_DemDTCClass_{d}   {i}u\n" for i, d in enumerate(dtcs, 1))
    links += f"""#define DEM_DTCID_COUNT  {kind.dtcs}u
#define DEM_CFG_EVCOMB_DISABLED 0
#define DEM_CFG_EVCOMB_ONSTORAGE 1
#define DEM_CFG_EVCOMB DEM_CFG_EVCOMB_ONSTORAGE
#if (DEM_CFG_EVCOMB == DEM_CFG_EVCOMB_DISABLED)
#define DEM_MAP_EVENTID_DTCID const Dem_DtcIdType Dem_Wrong[1] = {{ 0 }};
#else
#define DEM_MAP_EVENTID_DTCID \\
const Dem_DtcIdType Dem_MapEventIdToDtcId[DEM_EVENTID_COUNT+1u] = \\
{{ \\
   0u /* invalid */ \\
"""
    links += "".join(f"   ,DemConf_DemDTCClass_{dtcs[d - 1]} /* {e} */ \\\n"
                     for d, e in zip(dtc_of, events))  # fmt: skip
    links += "}; \\\n\n#endif\n"
    methods = ["DEM_DEBMETH_IDX_MONINTERNAL", "DEM_DEBMETH_IDX_ARTIME", "DEM_DEBMETH_IDX_ARCTR"]
    groups = ["0u", "DEM_ENCOGRPIDX_Running", "0u", "DEM_ENCOGRPIDX_Network"]
    packed32 = "".join(
        "  { ( (uint32)(DEM_EVTCAT_NONE&0xFu) << 0) + ( (uint32)(0&0x1FFu) << 4) + "
        f"( (uint32)(DEM_DEBPARAM_IDX_{e.upper()}&0x1FFu) << 13) + ( (uint32)({i % 5}&0xFu) << 22) + "
        f"( (uint32)({groups[i % 4]}&0xFu) << 28), "
        f"( (uint32)({i % 2}&0x1u) << 0) + ( (uint32)(DEM_RECOVERABLE&0x1u) << 1) + "
        f"( (uint32)({methods[i % 3]}&0x3u) << 13) }}, /* {e} */\n"
        for i, e in enumerate(events)
    )
    noise = "/* MR12 RULE 11.9 VIOLATION: the first row is not used */"
    data = f"""{_HEAD.format(extra="")}
#include "Dem_Cfg_Events_DataStructures.h"
#include "Dem_Cfg_DtcId.h"

const Dem_EvtParam_16Type Dem_EvtParam_16[{kind.events + 1}] =
{{
  {{ 0 }}, {noise}
{"".join(f"  {{ {500 + 3 * i}u }}, /* {e} */" + chr(10) for i, e in enumerate(events))}}};
const Dem_EvtParam_32Type Dem_EvtParam_32[{kind.events + 1}] =
{{
  {{ 0, 0 }}, {noise}
{packed32}}};
const Dem_Cfg_Dtc_8Type Dem_Cfg_Dtc_8[{kind.dtcs + 1}] =
{{
  {{ 0 }}, {noise}
{
        "".join(
            f"  {{ ( (uint8)({1 + i % 2}u&0x3u) << 0) + ( (uint8)({i % 2}u&0x1u) << 4) }}, /* {d} */"
            + chr(10)
            for i, d in enumerate(dtcs)
        )
    }}};
const uint8 Dem_DtcSeverity[{kind.dtcs + 1}] =
{{
  0,
{"".join(f"  {(2, 4, 8)[i % 3]}u," + chr(10) for i in range(kind.dtcs))}}};
const volatile Dem_Cfg_CalibDtc_32Type Dem_Cfg_CalibDtc_32[{kind.dtcs + 1}] =
{{
  {{ 0 }}, {noise}
{
        "".join(
            f"  {{ ( (uint32)(0x{0x510000 + 0x1111 * i:06X}u&0xFFFFFFu) << 0) }}, /* {d} */"
            + chr(10)
            for i, d in enumerate(dtcs)
        )
    }}};
DEM_MAP_EVENTID_DTCID
"""
    types = """#include "Dem_Cfg_EventId.h"
#include "Dem_Cfg_Deb.h"
#include "Dem_Cfg_EnableCondition.h"
#define DEM_RECOVERABLE 1u
#define DEM_EVTCAT_NONE 0u
#define DEM_DEBMETH_IDX_MONINTERNAL (0u)
#define DEM_DEBMETH_IDX_ARTIME (1u)
#define DEM_DEBMETH_IDX_ARCTR (2u)
typedef struct
{
   uint16 data1;  // RbaDemBfmUniqueId
} Dem_EvtParam_16Type;
typedef struct
{
   uint32 data2;  // Category, EventUserDefinedDTCOrigin, DebounceParamSettingIndex, EventPriority, EnableConditionGroupIndex
   uint32 data4;  // DebounceBehavior, IsRecoverable, DebounceMethodIndex
} Dem_EvtParam_32Type;
typedef struct { uint32 data1; } Dem_Cfg_CalibDtc_32Type;
typedef struct { uint8 data1; } Dem_Cfg_Dtc_8Type;
extern const Dem_EvtParam_32Type Dem_EvtParam_32[];

DEM_INLINE uint8 Dem_EvtParam_GetEventPriority(Dem_EventIdType id)
{
   return (uint8) RBA_DIAGLIB_GETBITS32(Dem_EvtParam_32[id].data2, 22, 4);
}
DEM_INLINE uint8 Dem_EvtParam_GetDebounceMethodIndex(Dem_EventIdType id)
{
   return (uint8) RBA_DIAGLIB_GETBITS32(Dem_EvtParam_32[id].data4, 13, 2);
}
DEM_INLINE uint8 Dem_Cfg_Dtc_GetKind(Dem_DtcIdType id)
{
   return RBA_DIAGLIB_GETBITS8(Dem_Cfg_Dtc_8[id].data1, 0, 2);
}
DEM_INLINE uint8 Dem_Cfg_Dtc_GetFuncUnit(Dem_DtcIdType id)
{
   return RBA_DIAGLIB_GETBITS8(Dem_Cfg_Dtc_8[id].data1, 4, 1);
}
"""
    enable = """#define DEM_ENCOGROUP_Running   { 0u|1u|2u }
#define DEM_ENCOGROUP_Network   { 0u|4u }
#define DEM_ENCOGRPIDX_Running   (0u+1u)
#define DEM_ENCOGRPIDX_Network   (1u+1u)
"""
    debounce = """#define DEM_CFG_DEBCOUNTERCLASS_PARAMSETS \\
{ \\
   /* FAIL, PASS, JUMP_UP */ \\
   { 200, -1, DEM_MAXSINT16 } \\
   ,{ 100, -2, 50 } /* slow */ \\
   ,DEM_DEBCOUNTERBASECLASS_INIT(10, -10, 0) \\
}
#define DEM_CFG_DEBARTIME_PARAMSET1 \\
{ \\
   /* TimeFailedThreshold, TimePassedThreshold */ \\
   { 100, 200 } \\
   ,{ 500, 1000 } \\
   ,{ 20, 20 } \\
}
#define DEM_CFG_DEBMONINTERNAL_PARAMSET \\
{ \\
   /* SUSPICIOUS_THRESHOLD, UNUSED */ \\
   { 64, 0 } \\
   ,{ 32, 0 } \\
   ,{ 16, 0 } \\
}
#define DEM_ENCOBM_IgnitionOn   {0u|1u}
#define DEM_CFG_DEBUG_OFF STD_OFF
#define DEM_CFG_DEBUG DEM_CFG_DEBUG_OFF
"""
    debounce += "".join(
        f"#define DEM_DEBPARAM_IDX_{e.upper()}   {i // 3 % 3}u\n" for i, e in enumerate(events)
    )
    times = "EventParameter;EventId;Debouncing method;CallbackGetFDC;\n"
    times += "".join(
        f"{e};{i + 1};{('MONITOR_INTERNAL', 'TIME', 'COUNTER')[i % 3]};-;\n"
        for i, e in enumerate(events)
    )
    report = (
        "EventParameter;UniqueId;EventId;DTCClassRef;DemDtcValue;Recoverable;OperationCycle;"
        "ComponentRef;CallbackEventStatusChanged;\n"
    )
    report += "".join(
        f"{e};0x{500 + 3 * i:x};{i + 1};{dtcs[d - 1]};0x{0x510000 + 0x1111 * (d - 1):06X};true;"
        f"PowerCycle;Component_{e.split('_')[0]};{'-' if i % 4 else 'Demo_StatusChanged_' + e};\n"
        for i, (e, d) in enumerate(zip(events, dtc_of))
    )
    version = "#define DEM_SW_MAJOR_VERSION 11\n#define DEM_SW_MINOR_VERSION 40\n#define DEM_SW_PATCH_VERSION 0\n"
    return {
        "Dem_Cfg_EventId.h": _guarded("Dem_Cfg_EventId.h", ids),
        "Dem_Cfg_DtcId.h": _guarded("Dem_Cfg_DtcId.h", links),
        "Dem_Cfg_Deb.h": _guarded("Dem_Cfg_Deb.h", debounce),
        "Dem_Cfg_Version.h": _guarded("Dem_Cfg_Version.h", version),
        "Dem_Cfg_Events_DataStructures.h": _guarded("Dem_Cfg_Events_DataStructures.h", types),
        "Dem_Cfg_Events_DataStructures.c": data,
        "Dem_Cfg_EnableCondition.h": _guarded("Dem_Cfg_EnableCondition.h", enable),
        "Dem_DDL.csv": report,
        "Dem_Debounce.csv": times,
    }


def _fim(kind: _Kind) -> dict[str, str]:
    events, functions = _events(kind), [f"Fid_{t}" for t in _TOPICS]
    lists = [[(i * 3 + k) % len(functions) for k in range(i % 3)] for i in range(kind.events)]
    offsets, total = "   0 /* Start Index of Event Id 0 (invalid) */\n", 0
    for index, (event, blocked) in enumerate(zip(events, lists), 1):
        offsets += f"  ,{total} /* Start Index of Event Id {index} (DemConf_DemEventParameter_{event}) */\n"
        total += len(blocked)
    offsets += f"  ,{total}\n"
    source = mask = ""
    first = True
    for event, blocked in zip(events, lists):
        for value in blocked:
            comma = " " if first else ","
            source += f"//  DemConf_DemEventParameter_{event}\n  {comma}{value}\n"
            mask += f"  {comma}0x{1 << value % 4}u\n"
            first = False
    header = f"#define FIM_CFG_NUMBEROFDEMEVENTIDS {kind.events}u\n#define FIM_CFG_NUMBEROFFIDS ({len(functions)}u)\n"
    header += f"#define FIM_CFG_MAX_TOTAL_LINKS_EVENT_CALC {total}\n"
    fids = "".join(f"    #define FiMConf_FiMFID_{f} ({i})\n" for i, f in enumerate(functions))
    code = f"""{_HEAD.format(extra="")}
#include "FiM.h"
const uint16 FiM_Cfg_NumOffsetEvent_auo[FIM_CFG_NUMBEROFDEMEVENTIDS+2u] = {{
{offsets}}};
const uint16 FiM_CfgInhibitSourceMatrix_au16[FIM_CFG_MAX_TOTAL_LINKS_EVENT_CALC] = {{
{source}}};
const uint16 FiM_CfgInhibitMaskMatrix_au16[FIM_CFG_MAX_TOTAL_LINKS_EVENT_CALC] = {{
{mask}}};
"""
    return {
        "FiM_Cfg.h": _guarded("FiM_Cfg.h", header),
        "FiM_Cfg_Fids.h": _guarded("FiM_Cfg_Fids.h", fids),
        "FiM_Cfg.c": code,
    }


def _nvm(kind: _Kind) -> dict[str, str]:
    blocks = [f"NvM_Demo_{_TOPICS[i % len(_TOPICS)]}" for i in range(kind.blocks - 1)]
    names = ["NvM_ConfigId", *blocks]
    ids = "".join(f"#define NvMConf_NvMBlockDescriptor_{n} ({i}u)\n" for i, n in enumerate(names))
    ids += f"""#define NVM_CFG_NR_ALL_BLOCKS ({len(names)}u)
#define NVM_RB_REDUNDANT_BLOCK_HANDLING_AR (STD_{"OFF" if kind.ethernet else "ON"})
#define NVM_CALC_CRC \\
    (STD_OFF)
#define NVM_MAIN_FUNCTION_PERIOD (0.01f)
#define NVM_SW_MAJOR_VERSION (28u)
"""
    sizes = [2, *(4 + 6 * i for i in range(len(blocks)))]
    rows = ""
    for index, (name, size) in enumerate(zip(names, sizes)):
        fee = f"FeeConf_FeeBlockConfiguration_{name}" if index else "0u"
        rows += f"""
    /***************************** ID: {index} / {name} *****************************/
    {{
        // idBlockMemIf_u16 - number of the block in the memory
        {fee},
        // nrBlockBytes_u16 - size of the data
        {size}u,
        // nrBlockBytesStored_u16 - size with the checksum
        {size + 2}u,
#if (NVM_RB_REDUNDANT_BLOCK_HANDLING_AR == STD_ON)
        // idDeviceSecondBlock_uo - device of the copy
        0u,
#endif
        // nrNvBlocks_u8
        1u,
        // adrRamBlock_pv
        {"(void *)&Demo_Ram_" + str(index) if index else "NULL_PTR"},
        // BlockManagementType_en
        NVM_BLOCK_NATIVE,
        // stFlags_uo
        ((uint32)NVM_PRV_BLOCK_FLAG_SELECT_FOR_READALL |
         (uint32)NVM_PRV_BLOCK_FLAG_SELECT_FOR_WRITEALL),
#if (NVM_CALC_CRC == STD_ON)
        // TypeCrc_en
        NvM_Prv_Crc_Type_Crc16_e,
#endif
    }},
"""
    persistent = "".join(
        f"    // Block descriptor of NVRAM block {n} (NvM block ID: {i}, persistent ID: {600 + i}):\n"
        f"    {{ {600 + i}u, {i}u }},\n"
        for i, n in enumerate(names) if i
    )  # fmt: skip
    code = f"""{_HEAD.format(extra="")}
#include "NvM_Prv.h"
#include "NvM_Cfg.h"
#include "Fee_Cfg_BlockDefines.h"
static const NvM_Prv_PersId_BlockId_tst NvM_Prv_PersId_BlockId_acst[{len(blocks)}] =
{{
{persistent}}};
const NvM_Prv_BlockDescriptor_tst NvM_Prv_BlockDescriptors_acst[NVM_CFG_NR_ALL_BLOCKS] =
{{{rows}}};
"""
    fee_ids = "".join(
        f"# define FeeConf_FeeBlockConfiguration_{n} ({i}u)\n" for i, n in enumerate(blocks)
    )
    rows = ",\n".join(
        f"    {{ 0x{601 + i:04X}u, 0x9u, 0x{size + 2:04X}u }}" for i, size in enumerate(sizes[1:])
    ).split("\n")
    fee_rows = "\n".join(f"{r}  /* ({i})     {n} */" for i, (r, n) in enumerate(zip(rows, blocks)))
    fee = f"""{_HEAD.format(extra="")}
#include "rba_FeeFs2_Prv_Cfg.h"
rba_FeeFs2_BlockProperties_tst rba_FeeFs2_Prv_Cfg_BlockPropertiesTable_ast[RBA_FEEFS2_PRV_CFG_NR_OF_BLOCKS] =
{{
    /* BlockPersistentId_u16, Flags_u16, Length_u16 */
{fee_rows}
}};
"""
    return {
        "NvM_Cfg.h": _guarded("NvM_Cfg.h", ids),
        "NvM_Cfg.c": code,
        "Fee_Cfg_BlockDefines.h": "\n# ifndef FEE_H\n" + fee_ids + "# endif\n",
        "rba_FeeFs2_Prv_Cfg.h": _guarded(
            "rba_FeeFs2_Prv_Cfg.h", f"#define RBA_FEEFS2_PRV_CFG_NR_OF_BLOCKS {len(blocks)}\n"
        ),
        "rba_FeeFs2_Prv_Cfg.c": fee,
    }


def _others(kind: _Kind) -> dict[str, str]:
    channels = ["ComMChannel_CAN1", "ComMChannel_CAN2"] + ["ComMChannel_Eth0"] * kind.ethernet
    rows = "\n".join(
        f"  {{\n    COMM_BUS_TYPE_{'ETH' if 'Eth' in c else 'CAN'}, /* BusType */\n"
        f"    ComMConf_ComMChannel_{c}, /* ChannelId */\n    0.005F /* Period */\n  }},"
        for c in channels
    )
    files = {
        "ComM_Cfg.h": _guarded(
            "ComM_Cfg.h",
            "".join(
                f"#define ComMConf_ComMChannel_{c} ((NetworkHandleType){i})\n"
                for i, c in enumerate(channels)
            )
            + f"#define COMM_NO_OF_CHANNELS {len(channels)}\n",
        ),
        "ComM_PBcfg.c": f'{_HEAD.format(extra="")}\n#include "ComM_Prv.h"\n'
        f"const ComM_ChannelType_tst ComM_ChanelList_acst[COMM_NO_OF_CHANNELS] =\n{{\n{rows}\n}};\n",
        "CanSM_PBcfg.c": f"""{_HEAD.format(extra=_banner("CanSM"))}
#include "CanSM_Prv.h"
/* ControllerStartIndx  BorTimeL1  BorTimeL2  BusOffErrID  Trcv_Handle  ComMChannelId */
static const CanSM_NetworkConf_tst CanSM_Network_Config_acst[] =
{{
  {{ 0u, 1u, 50u, DemConf_DemEventParameter_{_events(kind)[2]}, 0u, 0u }},
  {{ 1u, 1u, 50u, DemConf_DemEventParameter_{_events(kind)[6]}, 1u, 1u }}
}};
""",
        "CanTrcv_Cfg.h": _guarded("CanTrcv_Cfg.h", "#define CANTRCV_CFG_NUMBER_OF_CANTRCV 2u\n"),
        "CanTrcv_Cfg.c": f"""{_HEAD.format(extra="")}
#include "CanTrcv_Cfg.h"
const uint8 CanTrcv_Pins_acst[CANTRCV_CFG_NUMBER_OF_CANTRCV][2] = {{ {{ 1u, 2u }}, {{ 3u, 4u }} }};
""",
        "Xcp_Cfg.c": f"""{_HEAD.format(extra="")}
#include "Xcp_Priv.h"
static const Xcp_EventChannel_tst Xcp_EventChannel[2] =
{{
  {{ 6u, "C0_5MS", 5u /* cycle; not a comma, */ }},
  {{ 7u, "C0_10MS", 10u }}
}};
""",
        "IpduM_PBcfg.c": "/* IpduM is not configured in the project */\n",
        "Rte_Dem_Type.h": _guarded("Rte_Dem_Type.h", "typedef uint16 Dem_EventIdType;\n"),
    }
    if kind.ethernet:
        files |= {
            "b1/CanTrcv_Cfg.c": f"""{_HEAD.format(extra="")}
#include "CanTrcv_Cfg.h"
const uint8 CanTrcv_Pins_acst[CANTRCV_CFG_NUMBER_OF_CANTRCV][2] = {{ {{ 11u, 12u }}, {{ 13u, 14u }} }};
""",
            "TcpIp_PbCfg.c": f"""{_HEAD.format(extra="")}
#include "TcpIp_Priv.h"
const TcpIp_LocalAddrConfigType_tst TcpIp_LocalAddrConfig_acst[1] =
{{
  {{
    TCPIP_AF_INET, /* Domain_e */
    0xA0B0C0DuL, /* IpAddr_u32 */
    0xFFFFFF00uL, /* NetMask_u32 */
    {{0x02u, 0x00u, 0x00u, 0x00u, 0x00u, 0x01u}} /* MacAddr_au8 */
  }}
}};
""",
        }
    return files


_BSWM = """<?xml version="1.0" encoding="UTF-8"?>
<AUTOSAR xmlns="http://autosar.org/schema/r4.0"><AR-PACKAGES><AR-PACKAGE><SHORT-NAME>Demo</SHORT-NAME><ELEMENTS>
<ECUC-MODULE-CONFIGURATION-VALUES><SHORT-NAME>BswM</SHORT-NAME>
<DEFINITION-REF DEST="ECUC-MODULE-DEF">/AUTOSAR/EcucDefs/BswM</DEFINITION-REF><CONTAINERS>
<ECUC-CONTAINER-VALUE><SHORT-NAME>BswMConfig</SHORT-NAME>
<DEFINITION-REF DEST="ECUC-PARAM-CONF-CONTAINER-DEF">/AUTOSAR/EcucDefs/BswM/BswMConfig</DEFINITION-REF><SUB-CONTAINERS>
RULES
</SUB-CONTAINERS></ECUC-CONTAINER-VALUE></CONTAINERS></ECUC-MODULE-CONFIGURATION-VALUES>
</ELEMENTS></AR-PACKAGE></AR-PACKAGES></AUTOSAR>
"""
_RULE = """<ECUC-CONTAINER-VALUE><SHORT-NAME>{name}</SHORT-NAME>
<DEFINITION-REF DEST="ECUC-PARAM-CONF-CONTAINER-DEF">/AUTOSAR/EcucDefs/BswM/BswMConfig/BswMArbitration/BswMRule</DEFINITION-REF>
<PARAMETER-VALUES><ECUC-NUMERICAL-PARAM-VALUE><DEFINITION-REF>/AUTOSAR/EcucDefs/BswM/BswMRule/BswMNestedExecutionOnly</DEFINITION-REF><VALUE>false</VALUE></ECUC-NUMERICAL-PARAM-VALUE></PARAMETER-VALUES>
<REFERENCE-VALUES><ECUC-REFERENCE-VALUE><DEFINITION-REF>/AUTOSAR/EcucDefs/BswM/BswMRule/BswMRuleExpressionRef</DEFINITION-REF><VALUE-REF DEST="ECUC-CONTAINER-VALUE">/Demo/BswM/BswMConfig/Expr_{name}</VALUE-REF></ECUC-REFERENCE-VALUE>
<ECUC-REFERENCE-VALUE><DEFINITION-REF>/AUTOSAR/EcucDefs/BswM/BswMRule/BswMRuleTrueActionList</DEFINITION-REF><VALUE-REF DEST="ECUC-CONTAINER-VALUE">/Demo/BswM/BswMConfig/List_{name}</VALUE-REF></ECUC-REFERENCE-VALUE></REFERENCE-VALUES></ECUC-CONTAINER-VALUE>"""


def _parameter(module: str, name: str, value: str) -> str:
    """One value of a container. The first letter says which kind it is, as in "i 8"."""
    kind, _, text = value.partition(" ")
    if kind == "r":
        return (
            f'<ECUC-REFERENCE-VALUE>\n  <DEFINITION-REF DEST="ECUC-REFERENCE-DEF">{module}/{name}</DEFINITION-REF>\n'
            f'  <VALUE-REF DEST="ECUC-CONTAINER-VALUE">{text}</VALUE-REF>\n</ECUC-REFERENCE-VALUE>'
        )
    tag, of = {
        "i": ("NUMERICAL", "INTEGER"), "f": ("NUMERICAL", "FLOAT"), "b": ("NUMERICAL", "BOOLEAN"),
        "e": ("TEXTUAL", "ENUMERATION"), "s": ("TEXTUAL", "STRING"),
    }[kind]  # fmt: skip
    return (
        f'<ECUC-{tag}-PARAM-VALUE>\n  <DEFINITION-REF DEST="ECUC-{of}-PARAM-DEF">{module}/{name}</DEFINITION-REF>\n'
        f"  <VALUE>{text}</VALUE>\n</ECUC-{tag}-PARAM-VALUE>"
    )


def _shifted(text: str, by: int) -> str:
    return "\n".join(" " * by + line for line in text.split("\n"))


def _box(
    above: str, kind: str, name: str, values: list[tuple[str, str]], inner: tuple | list = (),
    about: str = "",
) -> str:  # fmt: skip
    """A container. Those inside are functions, which get the path of its definition."""
    own = f"{above}/{kind}"
    texts = [_parameter(own, *v) for v in values]
    blocks = [
        ("PARAMETER-VALUES", [t for t, v in zip(texts, values) if v[1][0] != "r"]),
        ("REFERENCE-VALUES", [t for t, v in zip(texts, values) if v[1][0] == "r"]),
        ("SUB-CONTAINERS", [make(own) for make in inner]),
    ]
    body = "".join(
        f"  <{tag}>\n{_shifted(chr(10).join(parts), 4)}\n  </{tag}>\n"
        for tag, parts in blocks
        if parts
    )
    said = f'  <DESC>\n    <L-2 L="EN">{about}</L-2>\n  </DESC>\n' if about else ""
    return (
        f'<ECUC-CONTAINER-VALUE UUID="{uuid5(NAMESPACE_URL, own + name + body)}">\n  <SHORT-NAME>{name}</SHORT-NAME>\n'
        f"{said}"
        f'  <DEFINITION-REF DEST="ECUC-PARAM-CONF-CONTAINER-DEF">{own}</DEFINITION-REF>\n{body}</ECUC-CONTAINER-VALUE>'
    )


def _in_words(name: str) -> str:
    """EngineSpeed_ShortToGround_1 becomes “Engine speed: short to ground”."""
    parts = [
        re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part).lower()
        for part in name.split("_") if not part.isdigit()
    ]  # fmt: skip
    return ": ".join(parts).capitalize()


def _values_file(module: str, boxes: list) -> str:
    own = f"/AUTOSAR/EcucDefs/{module}"
    inner = _shifted("\n".join(make(own) for make in boxes), 12)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- This is an invented file. -->
<AUTOSAR xmlns="http://autosar.org/schema/r4.0">
  <AR-PACKAGES>
    <AR-PACKAGE>
      <SHORT-NAME>Demo</SHORT-NAME>
      <ELEMENTS>
        <ECUC-MODULE-CONFIGURATION-VALUES>
          <SHORT-NAME>{module}</SHORT-NAME>
          <DEFINITION-REF DEST="ECUC-MODULE-DEF">{own}</DEFINITION-REF>
          <CONTAINERS>
{inner}
          </CONTAINERS>
        </ECUC-MODULE-CONFIGURATION-VALUES>
      </ELEMENTS>
    </AR-PACKAGE>
  </AR-PACKAGES>
</AUTOSAR>
"""


# name, direction, CAN ID, length, period in seconds, and signals: name, first bit, size, order, type
_BUS = [
    ("BrakePressure", "rx", 0x120, 8, "", [
        ("BrakePressure", 0, 16, "LITTLE_ENDIAN", "UINT16"), ("BrakeActive", 16, 1, "LITTLE_ENDIAN", "BOOLEAN"),
        ("YawRate", 31, 12, "BIG_ENDIAN", "SINT16")]),
    ("WheelSpeed", "rx", 0x121, 8, "", [
        ("WheelSpeedLeft", 0, 16, "LITTLE_ENDIAN", "UINT16"), ("WheelSpeedRight", 16, 16, "LITTLE_ENDIAN", "UINT16")]),
    ("EngineSpeed", "tx", 0x200, 8, "0.01", [
        ("EngineSpeed", 0, 16, "LITTLE_ENDIAN", "UINT16"), ("EngineTemp", 16, 8, "LITTLE_ENDIAN", "UINT8")]),
    ("BatteryState", "tx", 0x201, 4, "0.1", [("BatteryVoltage", 0, 12, "LITTLE_ENDIAN", "UINT16")]),
]  # fmt: skip


def _bus_files() -> dict[str, str]:
    """Four messages, each through EcuC, CanIf, PduR and Com."""

    def box(*args, **more):
        return lambda above: _box(above, *args, **more)

    pdus, canif, routes, ipdus, signals = [], [], [], [], []
    ecuc, com = "/Demo/EcuC/EcucPduCollection", "/Demo/Com/ComConfig"
    for number, (name, way, id, length, period, parts) in enumerate(_BUS):
        way_up = way == "rx"
        low, high = f"{name}_CAN1_CanIf2PduR", f"{name}_CAN1_PduR2Com"
        pdus += [box("Pdu", n, [("PduLength", f"i {length}")]) for n in (low, high)]
        word, short = ("Rx", "RX") if way_up else ("Tx", "TX")
        hardware = (
            ("CanIfRxPduHrhIdRef", "r /Demo/CanIf/CanIfInitCfg/HohCfg/Hrh_CAN1")
            if way_up
            else ("CanIfTxPduBufferRef", "r /Demo/CanIf/CanIfInitCfg/Buffer_CAN1")
        )
        canif.append(box(f"CanIf{word}PduCfg", f"{name}_CAN1_{short}", [
            (f"CanIf{word}PduCanId", f"i {id}"), (f"CanIf{word}PduCanIdType", "e STANDARD_CAN"),
            *([("CanIfRxPduDataLength", f"i {length}")] if way_up else []),
            (f"CanIf{word}PduRef", f"r {ecuc}/{low}"), hardware,
        ]))  # fmt: skip
        source, target = (low, high) if way_up else (high, low)
        routes.append(box("PduRRoutingPath", f"{name}_CAN1", [], [
            box("PduRSrcPdu", "Source", [("PduRSourcePduHandleId", f"i {number}"), ("PduRSrcPduRef", f"r {ecuc}/{source}")]),
            box("PduRDestPdu", "Target", [("PduRDestPduHandleId", f"i {number}"), ("PduRDestPduRef", f"r {ecuc}/{target}")]),
        ]))  # fmt: skip
        mode = [
            box(
                "ComTxIPdu",
                "ComTxIPdu",
                [("ComTxIPduUnusedAreasDefault", "i 0")],
                [
                    box(
                        "ComTxModeTrue",
                        "ComTxModeTrue",
                        [],
                        [
                            box(
                                "ComTxMode",
                                "ComTxMode",
                                [
                                    ("ComTxModeMode", "e PERIODIC"),
                                    ("ComTxModeTimePeriod", f"f {period}"),
                                ],
                            )
                        ],
                    )
                ],
            )
        ]
        ipdus.append(box("ComIPdu", f"{name}_CAN1_IPdu", [
            ("ComIPduDirection", "e RECEIVE" if way_up else "e SEND"), ("ComIPduHandleId", f"i {number}"),
            ("ComPduIdRef", f"r {ecuc}/{high}"), *(("ComIPduSignalRef", f"r {com}/{p[0]}_CAN1") for p in parts),
        ], [] if way_up else mode))  # fmt: skip
        for part, first, size, order, kind in parts:
            signals.append(box("ComSignal", f"{part}_CAN1", [
                ("ComBitPosition", f"i {first}"), ("ComBitSize", f"i {size}"), ("ComHandleId", f"i {len(signals)}"),
                ("ComSignalEndianness", f"e {order}"), ("ComSignalInitValue", "s 0"), ("ComSignalType", f"e {kind}"),
            ]))  # fmt: skip
    hardware = [
        box("CanIfHohCfg", "HohCfg", [], [
            box("CanIfHrhCfg", "Hrh_CAN1", [("CanIfHrhSoftwareFilter", "b true"), ("CanIfHrhCanCtrlIdRef", "r /Demo/CanIf/CanIfCtrlDrvCfg/CAN1")]),
            box("CanIfHthCfg", "Hth_CAN1", [("CanIfHthCanCtrlIdRef", "r /Demo/CanIf/CanIfCtrlDrvCfg/CAN1")])]),
        box("CanIfBufferCfg", "Buffer_CAN1", [("CanIfBufferSize", "i 4"), ("CanIfBufferHthRef", "r /Demo/CanIf/CanIfInitCfg/HohCfg/Hth_CAN1")]),
    ]  # fmt: skip
    return {
        "EcuC": _values_file("EcuC", [box("EcucPduCollection", "EcucPduCollection", [("PduLengthTypeEnum", "e UINT16")], pdus)]),
        "CanIf": _values_file("CanIf", [
            box("CanIfInitCfg", "CanIfInitCfg", [], [*hardware, *canif]),
            box("CanIfCtrlDrvCfg", "CanIfCtrlDrvCfg", [], [box("CanIfCtrlCfg", "CAN1", [("CanIfCtrlId", "i 0"), ("CanIfCtrlWakeupSupport", "b false")])])]),
        "PduR": _values_file("PduR", [box("PduRRoutingTables", "PduRRoutingTables", [], [box("PduRRoutingTable", "PduRRoutingTable", [], routes)])]),
        "Com": _values_file("Com", [box("ComConfig", "ComConfig", [("ComConfigurationId", "i 1")], [*ipdus, *signals])]),
    }  # fmt: skip


def _diagnostic_files() -> dict[str, str]:
    """Events with a DTC and the function that they block, NVRAM blocks, and what a tester can
    read. Here a container has others inside, and those of one module name those of another."""

    def box(*args, **more):
        return lambda above: _box(above, *args, **more)

    dem, dcm, fim = "/Demo/Dem", "/Demo/Dcm/DcmConfigSet/DcmDsp", "/Demo/FiM/FiMConfigSet"
    kind = VARIANTS[0]
    events, functions = _events(kind)[:8], [f"Fid_{t}" for t in _TOPICS[:4]]
    dtcs = [f"DTC_{_TOPICS[i]}_{i + 1}" for i in range(4)]
    blocks = [f"NvM_Demo_{t}" for t in _TOPICS[:4]]
    dids = [
        ("VehicleSpeed", 0xF40D, 2, "r"),
        ("BatteryVoltage", 0xF442, 2, "r"),
        ("CodingData", 0x0100, 4, "rw"),
    ]
    debounce = "DemDebounceCounterBased"
    conditions = [
        box("DemEnableCondition", c, [("DemEnableConditionId", f"i {i}"), ("DemEnableConditionStatus", "b false")])
        for i, c in enumerate(["IgnitionOn", "VoltageOk"])
    ]  # fmt: skip
    memory = "DemPrimaryMemory"
    dem_boxes = [
        box("DemGeneral", "DemGeneral", [("DemTaskTime", "f 0.01"), ("DemDevErrorDetect", "b false")], [
            *conditions,
            box("DemEnableConditionGroup", "Group_Driving", [
                ("DemEnableConditionRef", f"r {dem}/DemGeneral/{c}") for c in ("IgnitionOn", "VoltageOk")]),
            box("DemOperationCycle", "IgnitionCycle", [("DemOperationCycleId", "i 0")]),
            box(memory, memory, [("DemMaxNumberEventEntryPrimary", "i 20")]),
        ]),
        box("DemConfigSet", "DemConfigSet", [], [
            *(box("DemDTCAttributes", f"Attributes_{n}", [
                ("DemDTCPriority", f"i {p}"), ("DemAgingAllowed", "b true"), ("DemAgingCycleCounterThreshold", "i 40"),
                ("DemMemoryDestinationRef", f"r {dem}/DemGeneral/{memory}")]) for n, p in (("High", 1), ("Low", 10))),
            *(box(f"{debounce}Class", f"Debounce_{n}", [
                ("DemDebounceBehavior", "e DEM_DEBOUNCE_FREEZE"),
                ("DemDebounceCounterFailedThreshold", "i 127"), ("DemDebounceCounterPassedThreshold", "i -128"),
                ("DemDebounceCounterIncrementStepSize", f"i {step}"), ("DemDebounceCounterDecrementStepSize", "i 5")])
                for n, step in (("Fast", 64), ("Slow", 8))),
            *(box("DemDTC", d, [
                ("DemDtcValue", f"i {0xC10000 + i * 0x100}"), ("DemDTCSeverity", "e DEM_SEVERITY_CHECK_AT_NEXT_HALT"),
                ("DemDTCAttributesRef", f"r {dem}/DemConfigSet/Attributes_{'Low' if i else 'High'}")])
                for i, d in enumerate(dtcs)),
            *(box("DemEventParameter", e, [
                ("DemEventId", f"i {i + 1}"), ("DemEventKind", "e DEM_EVENT_KIND_SWC"), ("DemEventAvailable", "b true"),
                ("DemDTCRef", f"r {dem}/DemConfigSet/{dtcs[i % 4]}"),
                ("DemEnableConditionGroupRef", f"r {dem}/DemGeneral/Group_Driving"),
                ("DemOperationCycleRef", f"r {dem}/DemGeneral/IgnitionCycle")], [
                box("DemDebounceAlgorithmClass", "DemDebounceAlgorithmClass", [], [box(debounce, debounce, [
                    (f"{debounce}ClassRef", f"r {dem}/DemConfigSet/Debounce_{'Slow' if i % 3 else 'Fast'}")])]),
            ], _in_words(e)) for i, e in enumerate(events)),
        ]),
    ]  # fmt: skip
    fim_boxes = [box("FiMConfigSet", "FiMConfigSet", [], [
        *(box("FiMFID", f, [("FiMFunctionId", f"i {i}")]) for i, f in enumerate(functions)),
        *(box("FiMInhibitionConfiguration", f"Inhibit_{i + 1}", [
            ("FiMInhInhibitionMask", "e FIM_LAST_FAILED"), ("FiMInhFunctionIdRef", f"r {fim}/{functions[i % 4]}"),
            ("FiMInhEventRef", f"r {dem}/DemConfigSet/{e}")]) for i, e in enumerate(events[:6])),
    ])]  # fmt: skip
    nvm_boxes = [
        box("NvMCommon", "NvMCommon", [("NvMApiConfigClass", "e NVM_API_CONFIG_CLASS_3"), ("NvMPollingMode", "b true")]),
        *(box("NvMBlockDescriptor", n, [
            ("NvMNvramBlockIdentifier", f"i {i + 2}"), ("NvMNvBlockLength", f"i {4 + 6 * i}"),
            ("NvMBlockManagementType", "e NVM_BLOCK_NATIVE"), ("NvMBlockUseCrc", "b false"),
            ("NvMSelectBlockForReadAll", "b true"), ("NvMRamBlockDataAddress", f"s &amp;Demo_Ram_{i + 1}")], [
            box("NvMTargetBlockReference", "NvMTargetBlockReference", [], [
                box("NvMFeeRef", "NvMFeeRef", [("NvMNameOfFeeBlock", f"r /Demo/Fee/{n}")])])], _in_words(n[4:]))
            for i, n in enumerate(blocks)),
    ]  # fmt: skip
    dcm_boxes = [box("DcmConfigSet", "DcmConfigSet", [], [
        box("DcmDsd", "DcmDsd", [], [box("DcmDsdServiceTable", "ServiceTable", [("DcmDsdSidTabId", "i 0")], [
            box("DcmDsdService", n, [
                ("DcmDsdSidTabServiceId", f"i {i}"), ("DcmDsdServiceUsed", "b true"),
                ("DcmDsdSidTabSessionLevelRef", f"r {dcm}/DcmDspSession/Default"),
                ("DcmDsdSidTabSessionLevelRef", f"r {dcm}/DcmDspSession/Extended")])
            for n, i in (("ReadDTCInformation", 0x19), ("ReadDataByIdentifier", 0x22), ("WriteDataByIdentifier", 0x2E))])]),
        box("DcmDsp", "DcmDsp", [], [
            box("DcmDspSession", "DcmDspSession", [], [
                box("DcmDspSessionRow", n, [("DcmDspSessionLevel", f"i {i}"), ("DcmDspSessionP2ServerMax", "f 0.05")])
                for n, i in (("Default", 1), ("Extended", 3))]),
            *(box("DcmDspDidInfo", f"DidInfo_{n}", [("DcmDspDidDynamicallyDefined", "b false")], [
                box(f"DcmDspDid{w}", f"DcmDspDid{w}", [(f"DcmDspDid{w}SessionRef", f"r {dcm}/DcmDspSession/Extended")])
                for w in ways]) for n, ways in (("r", ("Read",)), ("rw", ("Read", "Write")))),
            *(box("DcmDspData", f"Data_{n}", [
                ("DcmDspDataSize", f"i {size * 8}"), ("DcmDspDataUsePort", "e USE_DATA_SYNCH_FNC"),
                ("DcmDspDataReadFnc", f"s Demo_Read_{n}")]) for n, _id, size, _way in dids),
            *(box("DcmDspDid", f"DID_{n}", [
                ("DcmDspDidIdentifier", f"i {id}"), ("DcmDspDidUsed", "b true"), ("DcmDspDidInfoRef", f"r {dcm}/DidInfo_{way}")], [
                box("DcmDspDidSignal", "Signal", [
                    ("DcmDspDidDataPos", "i 0"), ("DcmDspDidDataRef", f"r {dcm}/Data_{n}")])], _in_words(n))
                for n, id, _size, way in dids),
            box("DcmDspCommonAuthorization", "Authorization_Extended", [
                ("DcmDspCommonAuthorizationSessionRef", f"r {dcm}/DcmDspSession/Extended")]),
            *(box("DcmDspRoutine", f"RID_{n}", [
                ("DcmDspRoutineIdentifier", f"i {id}"), ("DcmDspRoutineUsePort", "b false"), ("DcmDspRoutineUsed", "b true"),
                ("DcmDspCommonAuthorizationRef", f"r {dcm}/Authorization_Extended")], [
                box("DcmDspStartRoutine", "Start", [("DcmDspStartRoutineFnc", f"s Demo_Start_{n}")], [
                    box("DcmDspStartRoutineOut", "Out", [], [box("DcmDspStartRoutineOutSignal", "Result", [
                        ("DcmDspRoutineSignalPos", "i 0"), ("DcmDspRoutineSignalLength", "i 8"), ("DcmDspRoutineSignalType", "e UINT8")])])])], _in_words(n))
                for n, id in (("SelfTest", 0x0203), ("EraseMemory", 0xFF00))),
        ]),
    ])]  # fmt: skip
    return {
        "Dem": _values_file("Dem", dem_boxes), "FiM": _values_file("FiM", fim_boxes),
        "NvM": _values_file("NvM", nvm_boxes), "Dcm": _values_file("Dcm", dcm_boxes),
    }  # fmt: skip


def sample_dbc() -> str:
    """A newer matrix for these messages: one signal is at another place, one is new, one message
    is longer and faster, and two messages are new."""
    return """VERSION "2"

NS_ :

BS_:

BU_: DemoEcu Gateway Cluster

BO_ 288 BrakePressure: 8 Gateway
 SG_ BrakePressure : 0|16@1+ (0.1,0) [0|6553.5] "bar" DemoEcu
 SG_ BrakeActive : 20|1@1+ (1,0) [0|1] "" DemoEcu
 SG_ YawRate : 31|12@0- (0.1,0) [-204.8|204.7] "deg/s" DemoEcu
 SG_ BrakeTemp : 48|10@1+ (1,0) [0|1023] "degC" DemoEcu

BO_ 289 WheelSpeed: 8 Gateway
 SG_ WheelSpeedLeft : 0|16@1+ (0.01,0) [0|655.35] "km/h" DemoEcu
 SG_ WheelSpeedRight : 16|16@1+ (0.01,0) [0|655.35] "km/h" DemoEcu

BO_ 290 SteeringAngle: 6 Gateway
 SG_ SteeringAngle : 7|16@0- (0.1,0) [-780|780] "deg" DemoEcu
 SG_ SteeringValid : 16|1@1+ (1,0) [0|1] "" DemoEcu
 SG_ SteeringDebug : 24|8@1+ (1,0) [0|255] "" Cluster

BO_ 512 EngineSpeed: 8 DemoEcu
 SG_ EngineSpeed : 0|16@1+ (0.25,0) [0|16383] "rpm" Gateway
 SG_ EngineTemp : 16|8@1+ (1,-40) [-40|215] "degC" Gateway

BO_ 513 BatteryState: 6 DemoEcu
 SG_ BatteryVoltage : 0|12@1+ (0.01,0) [0|40.95] "V" Gateway

BO_ 2566852096 GearState: 3 DemoEcu
 SG_ GearState : 0|4@1+ (1,0) [0|15] "" Gateway,Cluster
 SG_ GearRatio : 8|16@1- (0.001,0) [-32|32] "" Gateway

BA_DEF_ BO_ "GenMsgCycleTime" INT 0 65535;
BA_DEF_DEF_ "GenMsgCycleTime" 0;
BA_ "GenMsgCycleTime" BO_ 512 10;
BA_ "GenMsgCycleTime" BO_ 513 50;
BA_ "GenMsgCycleTime" BO_ 2566852096 20;
"""


def sample_files() -> dict[str, bytes]:
    files: dict[str, str] = {}
    for kind in VARIANTS:
        for part in (_canif, _pdur, _com, _dem, _fim, _nvm, _others):
            for name, text in part(kind).items():
                files[f"DemoEcu/bsw/gen/{kind.name}/{name}"] = text
    rules = "\n".join(
        _RULE.format(name=n) for n in ("Rule_FullCom", "Rule_Shutdown", "Rule_WakeUp")
    )
    files["DemoEcu/bsw/cfg/BswM/arxml/BswM_Common_EcucValues.arxml"] = _BSWM.replace("RULES", rules)
    for name, text in (_bus_files() | _diagnostic_files()).items():
        files[f"DemoEcu/bsw/cfg/{name}/{name}_EcucValues.arxml"] = text
    files["DemoEcu/bsw/inc/Cfg/EcuM_Cfg.h"] = _guarded(
        "EcuM_Cfg.h",
        "#define ECUM_WKSOURCE_POWER 0x1u\n#define ECUM_WKSOURCE_CAN 0x20u\n"
        "#define ECUM_KNOWN_WAKEUP_SOURCES (ECUM_WKSOURCE_POWER | \\\n   ECUM_WKSOURCE_CAN)\n",
    )
    files["DemoEcu/static/CanIf/src/CanIf_Prv.h"] = _guarded(
        "CanIf_Prv.h", '#include "CanIf_Cfg.h"\n#define CANIF_READ_NONE 0x00\n'
    )
    # All lines end as on Windows, but a few files also have some that do not.
    return {
        path: (text if "Dem_Cfg_Deb" in path else text.replace("\n", "\r\n")).encode("ascii")
        for path, text in files.items()
    }


def sample_zip() -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in sample_files().items():
            archive.writestr(path, content)
    return data.getvalue()
