import cadquery as cq


def build(parts, p):
    t = p["板厚_壓克力"]
    a = cq.Assembly()
    a.add(parts["底板"], name="底板")
    a.add(parts["指爪座"], name="指爪座", loc=cq.Location(cq.Vector(0, -8, t)))
    for i, y in enumerate((-15, -1)):
        a.add(parts["指爪"], name=f"指爪{i + 1}", loc=cq.Location(cq.Vector(12, y, t + 8)))
    return a
