import cadquery as cq


def build(p):
    finger = (cq.Workplane("XY").box(p["指爪長"], p["指爪寬"], 6, centered=(False, True, False))
              .faces(">Z").workplane(centerOption="CenterOfBoundBox")
              .pushPoints([(-p["指爪長"] / 2 + 6, 0)]).hole(3.4))
    seat = (cq.Workplane("XY").box(30, 24, 8, centered=(True, True, False))
            .faces(">Z").workplane().pushPoints([(-9, 0), (9, 0)]).hole(3.4))
    return {"指爪": finger, "指爪座": seat}
