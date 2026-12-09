"""Railway domain model.

Vocabulary here is deliberately aligned with the published MVIS / RDSO component
and defect taxonomy, so an ATLAS inspection record can be read next to an
operator's existing inspection language instead of inventing a parallel one.

Sources for the documented entries:
  * IRICEN/IPWE paper "Development of Machine Vision Inspection System (MVIS) for
    Rolling Stock Defects" - component lists per camera zone and defect classes.
  * MVIS product material (mvis.ai): OCR of wagon numbers, component monitoring,
    real-time alerts, repair records.

Anything ATLAS adds beyond that taxonomy is marked source="atlas-extension" so it
is never mistaken for an operator requirement.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

# --------------------------------------------------------------------------- zones
# The three capture zones named in the MVIS literature: the lower area-scan
# cameras, the upper area-scan cameras, and the undercarriage line-scan camera.
ZONE_LOWER = "lower"
ZONE_UPPER = "upper"
ZONE_UNDERCARRIAGE = "undercarriage"

ZONES = (ZONE_LOWER, ZONE_UPPER, ZONE_UNDERCARRIAGE)

ZONE_DESCRIPTIONS = {
    ZONE_LOWER: "axle covers, axle bolts, EM pads, side-view hanging parts, spring assembly",
    ZONE_UPPER: "doors, painted wagon number, body side",
    ZONE_UNDERCARRIAGE: "undercarriage, brake beam, wheel disc",
}

# --------------------------------------------------------------------- components
# Component states. These are statements about evidence, never about the vehicle:
# "not observed" is not "not present".
STATE_OBSERVED = "observed"
STATE_NOT_DETECTED = "not_detected"
STATE_NOT_COVERED = "not_covered"
STATE_NOT_ASSESSED = "not_assessed"

COMPONENT_STATES = (STATE_OBSERVED, STATE_NOT_DETECTED, STATE_NOT_COVERED, STATE_NOT_ASSESSED)


@dataclass(frozen=True)
class Component:
    code: str
    name: str
    zone: str
    mvis_term: str
    prompts: tuple[str, ...] = field(default_factory=tuple)
    per_wagon: int | None = None


COMPONENTS: tuple[Component, ...] = (
    Component("AC", "axle cover", ZONE_LOWER, "Axle Covers",
              ("axle cover", "axle box cover", "bearing cover")),
    Component("AB", "axle bolt", ZONE_LOWER, "Axle Bolts",
              ("axle bolt", "axle box bolt")),
    Component("EMP", "elastomeric pad", ZONE_LOWER, "Elastomeric Pads (EM pads)",
              ("elastomeric pad", "em pad", "rubber pad")),
    Component("SPA", "spring assembly", ZONE_LOWER, "Spring Assembly",
              ("spring", "coil spring", "spring assembly")),
    Component("HP", "hanging part", ZONE_LOWER, "Hanging Parts (side view)",
              ("hanging part", "hanging wire", "loose part")),
    Component("DR", "wagon door", ZONE_UPPER, "Doors",
              ("wagon door", "door", "sliding door")),
    Component("WN", "wagon number marking", ZONE_UPPER, "Painted Wagon Numbers",
              ("wagon number", "painted number", "number plate")),
    Component("UC", "undercarriage assembly", ZONE_UNDERCARRIAGE, "Undercarriage",
              ("undercarriage", "underframe")),
    Component("BB", "brake beam", ZONE_UNDERCARRIAGE, "Brake Beam",
              ("brake beam", "brake rigging")),
    Component("WH", "wheel disc", ZONE_LOWER, "Wheel Disc",
              ("wheel", "wheel disc", "wheel tread")),
)

COMPONENTS_BY_CODE = {c.code: c for c in COMPONENTS}


def components_for_zone(zone: str) -> tuple[Component, ...]:
    return tuple(c for c in COMPONENTS if c.zone == zone)

# ------------------------------------------------------------------------ defects
SEVERITY_CRITICAL = "critical"
SEVERITY_MAJOR = "major"
SEVERITY_MINOR = "minor"

SEVERITY_RANK = {SEVERITY_CRITICAL: 3, SEVERITY_MAJOR: 2, SEVERITY_MINOR: 1}

# Severities that raise an operator alert. Mirrors the MVIS behaviour of alerting
# immediately on a defect that can stop a train.
ALERTING_SEVERITIES = (SEVERITY_CRITICAL, SEVERITY_MAJOR)


@dataclass(frozen=True)
class DefectType:
    code: str
    name: str
    severity: str
    components: tuple[str, ...]
    source: str
    detection_prompts: tuple[str, ...] = ()
    note: str = ""


MVIS_DOCUMENTED = "mvis-documented"
ATLAS_EXTENSION = "atlas-extension"

DEFECTS: tuple[DefectType, ...] = (
    DefectType("HP-DET", "hanging part", SEVERITY_CRITICAL, ("HP",), MVIS_DOCUMENTED,
               ("hanging part", "loose wire", "dangling part"),
               "documented as the primary MVIS objective"),
    DefectType("SPA-BRK", "broken spring", SEVERITY_CRITICAL, ("SPA",), MVIS_DOCUMENTED,
               ("broken spring", "fractured spring")),
    DefectType("SPA-MIS", "missing spring", SEVERITY_CRITICAL, ("SPA",), MVIS_DOCUMENTED,
               ("missing spring",)),
    DefectType("EMP-BRN", "E.M pad burnt", SEVERITY_MAJOR, ("EMP",), MVIS_DOCUMENTED,
               ("burnt pad", "scorched pad", "burnt elastomeric pad"),
               "appears in the MVIS defect statistics table"),
    DefectType("EMP-CNT", "canted E.M pad", SEVERITY_MAJOR, ("EMP",), MVIS_DOCUMENTED,
               ("canted pad", "displaced pad", "tilted pad")),
    DefectType("AC-MIS", "missing axle cover", SEVERITY_MAJOR, ("AC",), MVIS_DOCUMENTED,
               ("missing axle cover", "open axle cover")),
    DefectType("AB-MIS", "missing axle cover bolt", SEVERITY_MAJOR, ("AB",), MVIS_DOCUMENTED,
               ("missing bolt", "loose axle bolt")),
    DefectType("DR-OPN", "open or hanging door", SEVERITY_MAJOR, ("DR",), MVIS_DOCUMENTED,
               ("open door", "hanging door", "door ajar")),
    DefectType("BB-BNT", "bent brake beam", SEVERITY_CRITICAL, ("BB",), MVIS_DOCUMENTED,
               ("bent brake beam",)),
    DefectType("BB-BRK", "broken brake beam", SEVERITY_CRITICAL, ("BB",), MVIS_DOCUMENTED,
               ("broken brake beam",)),
    DefectType("WH-DMG", "wheel disc damage", SEVERITY_CRITICAL, ("WH",), MVIS_DOCUMENTED,
               ("damaged wheel", "wheel crack", "flat wheel")),
    DefectType("ADP-DMG", "adaptor damage", SEVERITY_MAJOR, ("AC",), MVIS_DOCUMENTED,
               ("damaged adaptor",)),
    # ATLAS additions, clearly marked: these are reachable with open-vocabulary
    # detectors but are not part of the published MVIS defect list.
    DefectType("WN-UNR", "wagon number unreadable", SEVERITY_MINOR, ("WN",), ATLAS_EXTENSION,
               ("faded number", "obscured number")),
    DefectType("BODY-DMG", "body side damage", SEVERITY_MINOR, ("DR",), ATLAS_EXTENSION,
               ("dented body", "damaged panel")),
)

DEFECTS_BY_CODE = {d.code: d for d in DEFECTS}


def defects_for_components(codes: Iterable[str]) -> tuple[DefectType, ...]:
    wanted = set(codes)
    return tuple(d for d in DEFECTS if wanted & set(d.components))

# --------------------------------------------------------------------- wagon label


@dataclass(frozen=True)
class WagonLabel:
    """A parsed rolling-stock number.

    Indian freight wagon numbers are eleven digits: two-digit type, two-digit
    owning railway, two-digit year of manufacture, four-digit serial, one check
    digit. The structure is reported, but the check-digit algorithm is NOT
    implemented here, so checksum_state is 'not_checked' rather than a false
    'valid'. Never report a checksum result that was not computed.
    """

    raw: str
    digits: str
    wagon_type: str | None = None
    owning_railway: str | None = None
    year_built: str | None = None
    serial: str | None = None
    check_digit: str | None = None
    checksum_state: str = "not_checked"
    notes: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return self.digits or self.raw


def parse_wagon_label(text: str | None) -> WagonLabel | None:
    if not text:
        return None
    raw = str(text).strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return WagonLabel(raw=raw, digits="", notes=("no digits in label",))

    notes: list[str] = []
    if len(digits) != 11:
        notes.append(f"expected 11 digits, found {len(digits)}")
        return WagonLabel(raw=raw, digits=digits, notes=tuple(notes))

    label = WagonLabel(
        raw=raw,
        digits=digits,
        wagon_type=digits[0:2],
        owning_railway=digits[2:4],
        year_built=digits[4:6],
        serial=digits[6:10],
        check_digit=digits[10:11],
        checksum_state="not_checked",
        notes=("check-digit algorithm not implemented; structure parsed only",),
    )
    return label


def parse_label_for_storage(text: str | None) -> dict:
    """Fields for a rail_vehicles row, safe to persist without inventing values."""
    label = parse_wagon_label(text)
    if label is None:
        return {
            "label": None, "label_source": "unlabelled", "label_confidence": None,
            "wagon_type": None, "owning_railway": None, "year_built": None,
            "serial": None, "check_digit": None, "checksum_state": "not_checked",
        }
    return {
        "label": label.label,
        "label_source": "parsed",
        "label_confidence": None,
        "wagon_type": label.wagon_type,
        "owning_railway": label.owning_railway,
        "year_built": label.year_built,
        "serial": label.serial,
        "check_digit": label.check_digit,
        "checksum_state": label.checksum_state,
    }


# ------------------------------------------------------------------------ alerts


def should_alert(severity: str) -> bool:
    return severity in ALERTING_SEVERITIES


def alert_message(vehicle_label: str | None, defect: DefectType, zone: str | None) -> str:
    subject = f"wagon {vehicle_label}" if vehicle_label else "unidentified wagon"
    where = f" ({zone} zone)" if zone else ""
    return f"{defect.severity.upper()}: {defect.name} on {subject}{where} - {defect.code}"
