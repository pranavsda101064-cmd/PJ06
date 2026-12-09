# ATLAS for railway inspection

ATLAS started as a general photographic spatial-intelligence platform. This document
describes the railway layer: what it does, what it takes in, what it puts out, and
where it is deliberately different from a certified inspection product.

## What the reference system does

MVIS (and MVIS Plus), built by L2M Rail with DFCCIL and IISc, is an "AI train
examination" system in revenue service on Indian Railways. Published descriptions
and the IRICEN/IPWE technical paper give a consistent picture:

- **Capture.** Four area-scan monochrome cameras see the sides of the train from
  below the solebar to the roof; one line-scan camera images the undercarriage.
  The system works day and night and reports usable images up to about 100 kmph.
- **Examination.** Roughly 60 defect classes across lower, upper and undercarriage
  regions: axle covers, axle cover bolts, elastomeric (E.M) pads, hanging parts,
  spring assemblies, doors, painted wagon numbers, wagon delineation, undercarriage
  faults, brake beams, wheel disc damage and adaptors.
- **Outputs.** OCR of the wagon, locomotive and brake-van numbers; a component
  inventory; detected defects with the frame that shows them; a real-time GUI for
  the examining staff; SMS alerts for critical findings; records of trains that were
  stopped and repaired; and analytics over time.

Deployments cited publicly include Dehri-on-Sone (Bihar) and Daud Khan (Uttar
Pradesh). The same company ships FBG-WILD (flat wheels), HABD, Axle Counter Plus,
an in-motion weigh bridge and DOST (track-worker safety), which are outside this
project's image-to-record scope.

## What ATLAS builds

The user supplies overlapping photographs or a video of a train side; there is no
live camera. ATLAS then produces a **digital inspection record**:

1. **Capture** - images or an ffmpeg-decoded video, quality-gated and de-duplicated.
2. **Reconstruction** - COLMAP or pycolmap sparse SfM, optional dense MVS, points
   read into NumPy/Open3D, with every failure recorded rather than papered over.
3. **Perception** - GroundingDINO/SAM-style detections named in plain language.
4. **Rail layer** - `atlas/rail` assembles the detections into a record:
   - a **travel frame** from PCA on the camera centres, giving chainage along the
     train and a height datum from a low percentile of reconstructed points;
   - **vehicles** from wagon numbers the operator supplies or OCR supplies, parsed
     into type / owning railway / year / serial / check digit;
   - a **component inventory** over the MVIS component set, where each component
     is "observed", "not detected", "no capture" or "not assessed", with witness
     counts and the image that witnessed it;
   - **defects** with severity, component, confidence and an evidence frame;
   - **alerts** for major and critical findings;
   - a stated list of **what the inspection does not cover**.
5. **Deliverables** - a Markdown report, a JSON record, a wagon-register CSV and a
   defect-list CSV, all served by the API and downloadable from the UI.

## Where ATLAS is deliberately conservative

These are not gaps to be closed by guessing; they are claims this project refuses
to make without the data to support them.

| Claim a certified system can make | What ATLAS reports instead |
|---|---|
| millimetre clearance above the rail | distances in *reconstruction units* on a **relative** scale, with `scale_status: "relative"` and `georeferenced: false` |
| "the brake beam is missing" | `not_covered` when the undercarriage was never imaged, `not_detected` when it was imaged and nothing was recognised - never "missing" |
| "this wagon number is valid" | the digits are parsed and laid out, but the RDSO check-digit algorithm is not implemented, so `checksum_state` is always `not_checked` |
| "the train is safe to run" | defect severities and alerts, explicitly framed as an aid to an examiner |

Component states describe **capture evidence**, not the physical condition of a
part. A part that is absent from the record may be missing, or may simply not have
been in any photograph. Only an examiner closes that gap, which is why operator
findings are stored alongside automatic ones with `source: "examiner"` and are
never overwritten when the record is re-assembled.

## Vocabulary

Components (`atlas/rail/domain.py`): axle cover, axle bolt, elastomeric pad, spring
assembly, hanging part, door, wagon number marking, undercarriage assembly, brake
beam, wheel disc. Zones: lower, upper, undercarriage.

Documented defects (from MVIS material): hanging part, broken spring, missing
spring, E.M pad burnt, canted/damaged E.M pad, missing axle cover, missing axle
cover bolts, open or hanging door, bent brake beam, broken brake beam, wheel disc
damage, adapter damage. ATLAS extensions are marked as such in the record so a
reader can tell which taxonomy a code came from.

## Using it

On the device (see README for setup):

```bash
python -m uvicorn atlas.api.app:app --host 0.0.0.0 --port 8000
```

Then in the browser: create an environment, upload the photographs or a video, run
quality analysis and a reconstruction, and open **Rolling-stock inspection**. If
the wagon number is known, enter it before assembling; otherwise the record is
assembled for an unlabelled wagon.

Over HTTP, the same flow is:

```text
POST /api/projects/{id}/inspections         {"vehicles": [{"label": "22011712349"}]}
GET  /api/projects/{id}/inspections
GET  /api/inspections/{inspection_id}
POST /api/inspections/{inspection_id}/findings   {"defect_code": "HP-DET"}
POST /api/inspections/defects/{defect_id}/status {"status": "repaired"}
GET  /api/inspections/{inspection_id}/report.md
GET  /api/inspections/{inspection_id}/report.wagon-csv
GET  /api/inspections/{inspection_id}/report.defect-csv
GET  /api/inspections/{inspection_id}/report.json
GET  /api/rail/domain
```

## Validation status

- 53 automated tests pass, including 34 for the rail layer: vocabulary matching,
  travel-frame geometry with known ground truth, datum estimation, component-state
  rules, defect extraction, alerts, manual findings and export headers.
- End-to-end on this machine: 14 synthetic trackside photographs reconstructed
  14/14 cameras, 678 scene points at 0.127 px mean reprojection error; seeded
  detections then produced a record with 5/10 components observed, 3 defects, 3
  alerts and an undercarriage coverage gap, and all four exports downloaded.
- **Not yet validated:** the real perception models are not installed on this
  machine, so detections in the end-to-end run were seeded fixtures. On the Jetson
  the same path runs with the real detectors once the model registry entries are
  downloaded with your approval.
