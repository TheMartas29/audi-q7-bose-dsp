"""mostproto.py - ridici zpravy MOST25 (32 B ridici ramec, AMS telegram).

MOST Specification 2V5, tab. 3-6 "Structure of a control data frame":
    0-3 Arbitration | 4-5 Target | 6-7 Source | 8 Message type |
    9-25 Data area (17 B) | 26-27 CRC | 28-29 Transmission status | 30-31 Reserved
Data area (AMS, kap. 3.4.6.2):
    FBlockID | InstID | FktID (12 b) + OPType (4 b) | TelID (4 b) + TelLen (4 b) | Data0..11
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

MSG_TYPES = {0x00: "Normal", 0x01: "RemoteRead", 0x02: "RemoteWrite", 0x03: "ResAllocate",
             0x04: "ResDeallocate", 0x05: "RemoteGetSource"}

FBLOCKS = {
    0x00: "NetworkService", 0x01: "NetBlock", 0x02: "NetworkMaster", 0x03: "ConnectionMaster",
    0x04: "PowerMaster", 0x05: "Vehicle", 0x06: "Diagnosis", 0x08: "Router", 0x0F: "EnhancedTestability",
    0x10: "HMI", 0x11: "SpeechRecognition", 0x12: "SpeechOutput", 0x13: "SpeechDatabase",
    0x20: "AudioMaster", 0x21: "AudioDSP", 0x22: "AudioAmplifier", 0x23: "HeadphoneAmplifier",
    0x24: "AuxiliaryInput", 0x26: "MicrophoneInput", 0x28: "HandsfreeProcessor",
    0x30: "AudioTapeRecorder", 0x31: "AudioDiskPlayer", 0x32: "ROMDiskPlayer",
    0x33: "MultimediaDiskPlayer", 0x34: "DVDVideoPlayer", 0x40: "AmFmTuner", 0x41: "TMCTuner",
    0x42: "TVTuner",
}

OPTYPES = {0x0: "Set/Start", 0x1: "Get/Abort", 0x2: "SetGet/StartResult", 0x3: "Increment",
           0x4: "Decrement", 0x5: "GetInterface", 0x6: "StartResultAck", 0x7: "AbortAck",
           0x8: "StartAck", 0x9: "ErrorAck", 0xA: "ProcessingAck", 0xB: "Processing",
           0xC: "Status/Result", 0xD: "ResultAck", 0xE: "Interface", 0xF: "Error"}
REPLY_OPS = {0xC, 0xD, 0xE, 0xF, 0x9, 0xB, 0xA}

# FktID spolecne vsem FBlockum (GeneralFBlock) + NetBlock + AudioAmplifier
FKT_COMMON = {0x000: "FktIDs", 0x001: "Notification", 0x002: "NotificationCheck",
              0x110: "SinkInfo", 0x111: "Connect", 0x112: "DisConnect", 0x113: "Mute",
              0x114: "SinkName", 0x101: "Allocate", 0x102: "DeAllocate", 0x103: "SourceInfo"}
FKT_NETBLOCK = {0x000: "FBlockIDs", 0x001: "DeviceInfo", 0x002: "NodePositionAddress",
                0x003: "NodeAddress", 0x004: "GroupAddress", 0x005: "ImplFBlockIDs",
                0x006: "ShutDown", 0x007: "RetryParameters", 0x008: "SamplingFrequency",
                0x009: "ShutDownReason", 0x00A: "FBlockInfo"}
FKT_NETWORKMASTER = {0xA00: "Configuration", 0xA01: "CentralRegistry", 0xA02: "SystemCommunicationInit",
                     0xA03: "SaveConfiguration", 0xA05: "FrameCounter"}
FKT_AMP = {0x200: "Balance", 0x201: "Loudness", 0x202: "Bass", 0x203: "Treble", 0x204: "Fader",
           0x400: "Volume", 0x461: "EqualizerSettings", 0x466: "MuteParameters", 0x46D: "SpeakerLevel"}

# na co se v aute divame hlavne (MOST_RESERSE.md, 2026-12-16)
AMP_WATCH = {0x111, 0x112, 0x113, 0x400, 0x46D, 0x466, 0x200, 0x201, 0x202, 0x203, 0x204}


def fkt_name(fblock: int, fkt: int) -> str:
    if fblock == 0x01 and fkt in FKT_NETBLOCK:
        return FKT_NETBLOCK[fkt]
    if fblock == 0x02 and fkt in FKT_NETWORKMASTER:
        return FKT_NETWORKMASTER[fkt]
    if fblock == 0x22 and fkt in FKT_AMP:
        return FKT_AMP[fkt]
    if fkt in FKT_COMMON:
        return FKT_COMMON[fkt]
    if 0xC00 <= fkt <= 0xEFF:
        return "vyrobce(0xC00-0xEFF)"
    return ""


@dataclass
class Message:
    raw: bytes
    arbitration: bytes
    target: int
    source: int
    msg_type: int
    fblock: int
    inst: int
    fkt: int
    op: int
    tel_id: int
    tel_len: int
    payload: bytes
    crc: int
    tx_status: bytes
    reserved: bytes
    t_ui: int = 0

    @property
    def empty(self) -> bool:
        return not any(self.raw[4:26])

    @property
    def key(self) -> bytes:
        """Obsah bez arbitraze, CRC a stavu prenosu (pro sluceni opakovani)."""
        return self.raw[4:26]

    def describe(self) -> str:
        fb = FBLOCKS.get(self.fblock, "")
        fn = fkt_name(self.fblock, self.fkt)
        op = OPTYPES.get(self.op, "?")
        mt = MSG_TYPES.get(self.msg_type, f"typ{self.msg_type:02X}")
        tel = "" if self.tel_id == 0 else f" TelID={self.tel_id}"
        return (f"{self.source:04X}->{self.target:04X} {mt:<8} "
                f"{self.fblock:02X}.{self.inst:02X}.{self.fkt:03X}.{self.op:X} "
                f"{fb}.{fn or '?'}.{op}{tel} len={self.tel_len} [{self.payload.hex(' ')}]"
                f" tx={self.tx_status.hex()}")


def parse_block(b: bytes, t_ui: int = 0) -> Message:
    assert len(b) == 32
    d = b[9:26]
    tel_len = d[4] & 0x0F
    return Message(raw=bytes(b), arbitration=b[0:4], target=(b[4] << 8) | b[5], source=(b[6] << 8) | b[7],
                   msg_type=b[8], fblock=d[0], inst=d[1], fkt=(d[2] << 4) | (d[3] >> 4), op=d[3] & 0x0F,
                   tel_id=d[4] >> 4, tel_len=tel_len, payload=d[5:5 + min(tel_len, 12)],
                   crc=(b[26] << 8) | b[27], tx_status=b[28:30], reserved=b[30:32], t_ui=t_ui)


def plausibility(b: bytes) -> float:
    """0..1, jak moc 32 B vypada jako ridici zprava. Prazdne bloky = 0,5 (neutralni)."""
    if not any(b[4:26]):
        return 0.5
    m = parse_block(b)
    s = 0.0
    s += 1.0 if m.msg_type in MSG_TYPES else 0.0
    s += 1.0 if m.fblock in FBLOCKS else 0.3
    s += 1.0 if m.tel_id in (0, 1, 2, 3, 8, 9) else 0.0
    s += 1.0 if m.tel_len <= 12 else 0.0
    s += 1.0 if m.target <= 0x0FFF and m.source <= 0x0FFF else 0.3
    s += 1.0 if not any(m.payload[m.tel_len:]) and not any(b[9 + 5 + min(m.tel_len, 12):26]) else 0.5
    return s / 6.0


def collapse(msgs: List[Message]) -> List[tuple]:
    """Slouci po sobe jdouci stejne zpravy (opakovani pri NAK). Vraci (zprava, pocet)."""
    out: List[list] = []
    for m in msgs:
        if out and out[-1][0].key == m.key:
            out[-1][1] += 1
        else:
            out.append([m, 1])
    return [(m, n) for m, n in out]


def highlights(msgs: List[Message]) -> Dict[str, list]:
    """Co hledame: provoz na 0x22, dotazy na chybejici uzly, alokace kanalu."""
    real = [m for m in msgs if not m.empty]
    answered_by = {m.source for m in real if m.op in REPLY_OPS}
    h: Dict[str, list] = {"amp": [], "netblock_unanswered": [], "allocate": [], "config": [],
                          "shutdown": [], "vendor": []}
    for m in real:
        if m.fblock == 0x22 or (m.fblock == 0x01 and m.payload[:1] == b"\x22" and m.op in REPLY_OPS):
            h["amp"].append(m)
        if m.fblock == 0x01 and m.op not in REPLY_OPS and m.target not in answered_by:
            h["netblock_unanswered"].append(m)
        if m.msg_type in (0x03, 0x04) or m.fkt in (0x101, 0x102) and m.fblock in (0x03,) or \
                (m.fkt in (0x111, 0x112)):
            h["allocate"].append(m)
        if m.fblock == 0x02 and m.fkt == 0xA00:
            h["config"].append(m)
        if m.fblock == 0x01 and m.fkt == 0x006:
            h["shutdown"].append(m)
        if 0xC00 <= m.fkt <= 0xEFF:
            h["vendor"].append(m)
    return h
